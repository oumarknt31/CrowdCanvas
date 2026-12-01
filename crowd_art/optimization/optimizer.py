"""Render-driven local optimisation of a PlacementScene.

Loss on the luminance actually rendered from sprites and shadows:

  E = sum_s a_s * sum_x M(x) W(x) |blur_s(Y_render) - blur_s(T)|(x) / (paper_Y * sum M W)
      + b_edge * sum_x M F(x) |grad blur_e(Y_render) - grad blur_e(T)| / (...)

M = foreground (active) mask, W = importance, F = feature weight. Scales s
are in canvas units (motif-related). Empty paper outside the subject is not
scored, so it cannot dominate.

Each proposal (insert / delete / move / palette swap / asset swap) touches one
figure. Its window = tile + sprite/shadow extent + 3 sigma blur halo is
re-rendered exactly (same compositing as the main renderer, luminance only)
and the windowed loss decides acceptance. Hard style rules are never relaxed:
group-consistent palettes, region size ranges, footprint separation, bounds.
Scatter (fringe) figures are a fixed design layer and are never edited.

Speed (with numba, see rendering/fastkernel.py):
  * windows are re-rendered by the compiled kernel from a sprite bank, with each
    figure's sprite, pixel position and luminance palette cached;
  * the loss is evaluated against cached full-image blurs of the render (one per
    scale, plus the gradient of the edge blur). A proposal's effect is computed
    by blurring only its change (the blur is linear, OpenCV's kernel and reflect-101
    border included), so the old window never has to be re-blurred. The caches are
    recomputed exactly at the start of every iteration;
  * footprint separation uses a spatial grid that is updated on every accepted
    change (no KD-tree rebuilds).
Without numba the original windowed evaluation is used.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict

import cv2
import numpy as np
from scipy.spatial import cKDTree

from ..analysis.target import GROUPS
from ..color import LUMA
from ..rendering import fastkernel
from ..rendering.compositor import PART_ORDER, paper, shadow_scale
from ..schemas import MotifInstance
from ..style.palettes import sample_palette
from ..sampling.placement import asset_pool, detail_rule, palette_groups


class FastScene:
    """Struct-of-arrays view of a scene for fast windowed luminance rendering."""

    def __init__(self, scene, atlas, preset=None):
        self.atlas = atlas
        self.preset = preset
        self.objs = list(scene.objects)
        n = len(self.objs)
        self.xy = np.array([o.anchor_xy for o in self.objs], np.float64).reshape(n, 2)
        self.h = np.array([o.projected_height for o in self.objs], np.float64)
        self.depth = np.array([o.depth_key for o in self.objs], np.float64)
        self.alive = np.ones(n, bool)
        self.fixed = np.array([o.layer == "scatter" for o in self.objs], bool)
        self.lumC = np.array([[np.dot(o.palette[p], LUMA) for p in PART_ORDER] for o in self.objs], np.float32).reshape(n, 5)
        self.next_id = max([o.instance_id for o in self.objs], default=0) + 1
        self.bank = None
        # per-figure shadow scale (None: the caller's single foreground scale, as before v7)
        self.sh = (np.array([shadow_scale(o, preset) for o in self.objs], np.float64).reshape(n)
                   if preset is not None else None)

    def use_bank(self, A, fg_scale):
        """Cache sprite index, pixel position and shadow scale per figure for the compiled kernel."""
        self.A = A
        self.bank = fastkernel.SpriteBank(self.atlas)
        n = len(self.objs)
        self.spr = np.array([self.bank.get(o.asset_id, self.h[i] * A) for i, o in enumerate(self.objs)], np.int64)
        self.px = np.round(self.xy[:, 0] * A - self.bank.ax[self.spr]).astype(np.int64).reshape(n)
        self.py = np.round(self.xy[:, 1] * A - self.bank.ay[self.spr]).astype(np.int64).reshape(n)
        self.fg_scale = fg_scale
        self.fgw = (self.sh.astype(np.float32) if self.sh is not None
                    else np.where(self.fixed, 1.0, fg_scale).astype(np.float32))

    def _cache(self, i):
        o = self.objs[i]
        self.spr[i] = j = self.bank.get(o.asset_id, self.h[i] * self.A)
        self.px[i] = int(np.round(self.xy[i, 0] * self.A - self.bank.ax[j]))
        self.py[i] = int(np.round(self.xy[i, 1] * self.A - self.bank.ay[j]))

    def add(self, obj):
        self.objs.append(obj)
        self.xy = np.vstack([self.xy, np.array(obj.anchor_xy)[None]])
        self.h = np.append(self.h, obj.projected_height)
        self.depth = np.append(self.depth, obj.depth_key)
        self.alive = np.append(self.alive, True)
        self.fixed = np.append(self.fixed, False)
        self.lumC = np.vstack([self.lumC, np.array([[np.dot(obj.palette[p], LUMA) for p in PART_ORDER]], np.float32)])
        self.next_id += 1
        sh = shadow_scale(obj, self.preset) if self.preset is not None else None
        if self.sh is not None:
            self.sh = np.append(self.sh, sh)
        if self.bank is not None:
            self.spr, self.px, self.py = np.append(self.spr, 0), np.append(self.px, 0), np.append(self.py, 0)
            self.fgw = np.append(self.fgw, np.float32(sh if sh is not None else self.fg_scale))
            self._cache(len(self.objs) - 1)
        return len(self.objs) - 1

    def set_obj(self, i, obj):
        self.objs[i] = obj
        self.xy[i] = obj.anchor_xy
        self.h[i] = obj.projected_height
        self.depth[i] = obj.depth_key
        self.lumC[i] = [np.dot(obj.palette[p], LUMA) for p in PART_ORDER]
        if self.bank is not None:
            self._cache(i)

    def boxes(self, A):
        """Pixel boxes incl. shadow for all objects (vectorised via per-asset meta)."""
        n = len(self.objs)
        out = np.zeros((n, 4))
        for i, o in enumerate(self.objs):
            m = self.atlas.assets[o.asset_id]["meta"]
            s = self.h[i] * A / m["figure_height_px"]
            H, W = m["sprite_size"]
            ax, ay = m["anchor_px"]
            px, py = self.xy[i] * A
            out[i] = (px - ax * s, py - ay * s, px + (W - ax) * s, py + (H - ay) * s)
        return out

    def box(self, i, A):
        o = self.objs[i]
        m = self.atlas.assets[o.asset_id]["meta"]
        s = self.h[i] * A / m["figure_height_px"]
        H, W = m["sprite_size"]
        ax, ay = m["anchor_px"]
        px, py = self.xy[i] * A
        return np.array((px - ax * s, py - ay * s, px + (W - ax) * s, py + (H - ay) * s))


def render_Y_window(fs, idx, region, A, paperY, k_sh, fg_scale=1.0):
    """Exact luminance render of a pixel region from objects `idx` (same rules as compositor)."""
    x0, y0, x1, y1 = region
    shadow = np.zeros((y1 - y0, x1 - x0), np.float32)
    placed = []
    for i in idx:
        if not fs.alive[i]:
            continue
        o = fs.objs[i]
        sp = fs.atlas.sprite(o.asset_id, fs.h[i] * A)
        ax, ay = sp["anchor"]
        px = int(round(fs.xy[i, 0] * A - ax))
        py = int(round(fs.xy[i, 1] * A - ay))
        hh, ww = sp["alpha"].shape
        sx0, sy0, sx1, sy1 = max(px, x0), max(py, y0), min(px + ww, x1), min(py + hh, y1)
        if sx0 >= sx1 or sy0 >= sy1:
            continue
        placed.append((fs.depth[i], i, sp, px, py, sx0, sy0, sx1, sy1))
    for _, i, sp, px, py, sx0, sy0, sx1, sy1 in placed:
        d = shadow[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
        sub = sp["shadow"][sy0 - py:sy1 - py, sx0 - px:sx1 - px]
        # python float: keeps the float32 arithmetic of earlier versions (a numpy float64 would promote)
        np.maximum(d, sub if fs.fixed[i] else sub * (float(fs.sh[i]) if fs.sh is not None else fg_scale), out=d)
    img = paperY[y0:y1, x0:x1] * (1.0 - k_sh * shadow)
    placed.sort(key=lambda t: (t[0], t[1]))
    for _, i, sp, px, py, sx0, sy0, sx1, sy1 in placed:
        ys, xs = slice(sy0 - py, sy1 - py), slice(sx0 - px, sx1 - px)
        a = sp["alpha"][ys, xs]
        col = sp["Q"][ys, xs] @ fs.lumC[i]
        dst = img[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
        img[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = col + (1.0 - a) * dst
    return img


def render_Y_fast(fs, idx, region, paperY3, k_sh):
    """render_Y_window through the compiled kernel (FastScene.use_bank must have been called)."""
    x0, y0, x1, y1 = region
    idx = np.asarray(idx, np.int64)
    idx = idx[fs.alive[idx]]
    order = idx[np.lexsort((idx, fs.depth[idx]))]
    r = fastkernel.composite(fs.bank, paperY3[y0:y1, x0:x1], x0, y0, k_sh, order, fs.spr, fs.px, fs.py, fs.fgw,
                             fs.lumC.reshape(-1, 5, 1))
    return r["img"][..., 0]


def _gauss(sigma):
    """OpenCV's own Gaussian kernel for float images (GaussianBlur with ksize (0, 0))."""
    k = int(round(sigma * 8 + 1)) | 1
    return cv2.getGaussianKernel(k, sigma, cv2.CV_64F).ravel()


def _mirror(s, m, N, r):
    """Position of image m (0: itself, 1: left mirror, 2: right mirror) of source index s under
    reflect-101 borders, or a sentinel when that image cannot reach the image within r."""
    if m == 0:
        return s
    if m == 1:
        return -s if 1 <= s <= r else -(1 << 30)
    return 2 * (N - 1) - s if N - 1 - r <= s <= N - 2 else -(1 << 30)


def _blur_patch(D, x0, y0, Wimg, Himg, g):
    """Gaussian blur (reflect-101 borders, as cv2.GaussianBlur) of an image that is zero
    except for the patch D at (x0, y0). Returns (blurred patch, bx0, by0)."""
    r = (g.size - 1) // 2
    h, w = D.shape
    bx0, bx1 = max(0, x0 - r), min(Wimg, x0 + w + r)
    by0, by1 = max(0, y0 - r), min(Himg, y0 + h + r)
    T1 = np.zeros((h, bx1 - bx0))
    for i in range(h):
        for j in range(w):
            v = D[i, j]
            if v == 0.0:
                continue
            for m in range(3):
                u = _mirror(x0 + j, m, Wimg, r)
                if u == -(1 << 30):
                    continue
                for k in range(-r, r + 1):
                    x = u - k
                    if bx0 <= x < bx1:
                        T1[i, x - bx0] += g[k + r] * v
    out = np.zeros((by1 - by0, bx1 - bx0))
    for i in range(h):
        for m in range(3):
            u = _mirror(y0 + i, m, Himg, r)
            if u == -(1 << 30):
                continue
            for k in range(-r, r + 1):
                y = u - k
                if by0 <= y < by1:
                    gk = g[k + r]
                    for x in range(bx1 - bx0):
                        out[y - by0, x] += gk * T1[i, x]
    return out, bx0, by0


def _abs_change(d, bx0, by0, B, T, W):
    """sum W * (|B + d - T| - |B - T|) over the patch."""
    tot = 0.0
    for y in range(d.shape[0]):
        for x in range(d.shape[1]):
            wv = W[by0 + y, bx0 + x]
            if wv == 0.0:
                continue
            b = B[by0 + y, bx0 + x] - T[by0 + y, bx0 + x]
            tot += wv * (abs(b + d[y, x]) - abs(b))
    return tot


def _edge_change(de, bx0, by0, G0, G1, Tg0, Tg1, F):
    """Change of sum F * (|G1 - Tg0| + |G0 - Tg1|) when the edge-blurred render changes by `de`.

    G0/G1 are np.gradient (axis 0 / axis 1) of the edge blur; the pairing with Tg0/Tg1
    reproduces Loss.terms exactly. Also returns the gradient increments for apply()."""
    H, W = G0.shape
    h, w = de.shape
    ex0, ex1 = max(0, bx0 - 1), min(W, bx0 + w + 1)
    ey0, ey1 = max(0, by0 - 1), min(H, by0 + h + 1)
    g0 = np.zeros((ey1 - ey0, ex1 - ex0))
    g1 = np.zeros((ey1 - ey0, ex1 - ex0))
    tot = 0.0
    for y in range(ey0, ey1):
        for x in range(ex0, ex1):
            # value of the (zero-extended) increment patch at (yy, xx)
            if y == 0:
                a0 = _pv(de, bx0, by0, 1, x) - _pv(de, bx0, by0, 0, x)
            elif y == H - 1:
                a0 = _pv(de, bx0, by0, H - 1, x) - _pv(de, bx0, by0, H - 2, x)
            else:
                a0 = 0.5 * (_pv(de, bx0, by0, y + 1, x) - _pv(de, bx0, by0, y - 1, x))
            if x == 0:
                a1 = _pv(de, bx0, by0, y, 1) - _pv(de, bx0, by0, y, 0)
            elif x == W - 1:
                a1 = _pv(de, bx0, by0, y, W - 1) - _pv(de, bx0, by0, y, W - 2)
            else:
                a1 = 0.5 * (_pv(de, bx0, by0, y, x + 1) - _pv(de, bx0, by0, y, x - 1))
            g0[y - ey0, x - ex0] = a0
            g1[y - ey0, x - ex0] = a1
            f = F[y, x]
            if f == 0.0:
                continue
            o1, o0 = G1[y, x] - Tg0[y, x], G0[y, x] - Tg1[y, x]
            tot += f * (abs(o1 + a1) + abs(o0 + a0) - abs(o1) - abs(o0))
    return tot, g0, g1, ex0, ey0


def _overlapping(boxes, x0, y0, x1, y1):
    """Indices of boxes (x0, y0, x1, y1 rows) that overlap the open pixel box, ascending."""
    n = 0
    for i in range(boxes.shape[0]):
        if boxes[i, 2] > x0 and boxes[i, 0] < x1 and boxes[i, 3] > y0 and boxes[i, 1] < y1:
            n += 1
    out = np.empty(n, np.int64)
    n = 0
    for i in range(boxes.shape[0]):
        if boxes[i, 2] > x0 and boxes[i, 0] < x1 and boxes[i, 3] > y0 and boxes[i, 1] < y1:
            out[n] = i
            n += 1
    return out


def _members(tix, editable, t):
    """Indices i with tix[i] == t and editable[i], ascending."""
    n = 0
    for i in range(tix.shape[0]):
        if tix[i] == t and editable[i]:
            n += 1
    out = np.empty(n, np.int64)
    n = 0
    for i in range(tix.shape[0]):
        if tix[i] == t and editable[i]:
            out[n] = i
            n += 1
    return out


def _add_patch(B, d, bx, by):
    for y in range(d.shape[0]):
        for x in range(d.shape[1]):
            B[by + y, bx + x] += d[y, x]


def _pv(d, bx0, by0, y, x):
    yy, xx = y - by0, x - bx0
    if 0 <= yy < d.shape[0] and 0 <= xx < d.shape[1]:
        return d[yy, xx]
    return 0.0


if fastkernel.HAVE_NUMBA:
    from numba import njit
    _pv = njit(cache=True, inline="always")(_pv)
    _mirror = njit(cache=True, inline="always")(_mirror)
    _blur_patch = njit(cache=True)(_blur_patch)
    _abs_change = njit(cache=True)(_abs_change)
    _edge_change = njit(cache=True)(_edge_change)
    _overlapping = njit(cache=True)(_overlapping)
    _members = njit(cache=True)(_members)
    _add_patch = njit(cache=True)(_add_patch)


class IncrementalLoss:
    """Loss.terms on the whole image, kept as blurred caches; delta() prices a local change."""

    def __init__(self, loss, Y):
        self.L = loss
        self.g = [_gauss(s) for s in loss.scales]
        self.ge = _gauss(loss.edge_sigma)
        self.reset(Y)

    def reset(self, Y):
        L = self.L
        self.B = [cv2.GaussianBlur(Y, (0, 0), s) for s in L.scales]
        self.G0, self.G1 = np.gradient(cv2.GaussianBlur(Y, (0, 0), L.edge_sigma))

    def delta(self, D, x0, y0):
        """Loss change if the render changes by D (float patch) at pixel (x0, y0)."""
        L = self.L
        H, W = L.T.shape
        D = D.astype(np.float64)
        tot, upd = 0.0, []
        for a, g, B, Tb in zip(L.weights, self.g, self.B, L.Tb):
            d, bx, by = _blur_patch(D, x0, y0, W, H, g)
            tot += a * _abs_change(d, bx, by, B, Tb, L.W) / (L.PY * L.norm)
            upd.append((d, bx, by))
        de, bx, by = _blur_patch(D, x0, y0, W, H, self.ge)
        ee, g0, g1, ex, ey = _edge_change(de, bx, by, self.G0, self.G1, L.Tgx, L.Tgy, L.F)
        tot += L.b_edge * ee / (L.PY * L.normF)
        return tot, (upd, (g0, g1, ex, ey))

    def apply(self, update):
        upd, (g0, g1, ex, ey) = update
        for B, (d, bx, by) in zip(self.B, upd):
            _add_patch(B, d, bx, by)
        _add_patch(self.G0, g0, ex, ey)
        _add_patch(self.G1, g1, ex, ey)


class _Grid:
    """Footprint-separation queries on the current alive, editable figures."""

    def __init__(self, cell):
        self.cell = cell
        self.cells = defaultdict(set)
        self.pos = {}

    def _key(self, x, y):
        return int(math.floor(x / self.cell)), int(math.floor(y / self.cell))

    def add(self, i, x, y):
        self.pos[i] = (x, y)
        self.cells[self._key(x, y)].add(i)

    def remove(self, i):
        x, y = self.pos.pop(i)
        self.cells[self._key(x, y)].discard(i)

    def move(self, i, x, y):
        if i in self.pos:
            self.remove(i)
        self.add(i, x, y)

    def any_within(self, x, y, r, exclude=-1):
        kx0, ky0 = self._key(x - r, y - r)
        kx1, ky1 = self._key(x + r, y + r)
        r2 = r * r
        for kx in range(kx0, kx1 + 1):
            for ky in range(ky0, ky1 + 1):
                for i in self.cells.get((kx, ky), ()):
                    if i != exclude:
                        px, py = self.pos[i]
                        if (px - x) ** 2 + (py - y) ** 2 <= r2:
                            return True
        return False


class Loss:
    def __init__(self, target, preset, A):
        O = preset.optimization
        self.A = A
        self.scales = [s * A for s in O["scales"]]           # sigma in px
        self.weights = O["scale_weights"]
        self.b_edge = O.get("b_edge", 0.5)
        self.edge_sigma = O.get("edge_scale", 0.004) * A
        self.PY = target["paper_Y"]
        self.M = target["active"].astype(np.float32)
        self.W = target["W"] * self.M
        self.F = (target["W"] - 1.0).clip(0) * self.M
        self.T = target["T"]
        self.Tb = [cv2.GaussianBlur(self.T, (0, 0), s) for s in self.scales]
        Te = cv2.GaussianBlur(self.T, (0, 0), self.edge_sigma)
        self.Tgx, self.Tgy = np.gradient(Te)
        self.norm = float(self.W.sum()) + 1e-6
        self.normF = float(self.F.sum()) + 1e-6
        self.halo = int(np.ceil(3 * max(self.scales + [self.edge_sigma])))

    def terms(self, Y, region=None, core=None):
        """Loss terms on full image or a region (core = sub-box inside region that is scored)."""
        if region is None:
            region = (0, 0, Y.shape[1], Y.shape[0])
        x0, y0, x1, y1 = region
        cx0, cy0, cx1, cy1 = core if core is not None else region
        cs = (slice(cy0 - y0, cy1 - y0), slice(cx0 - x0, cx1 - x0))
        gs = (slice(cy0, cy1), slice(cx0, cx1))
        out = {}
        tot = 0.0
        for s, a, Tb in zip(self.scales, self.weights, self.Tb):
            Yb = cv2.GaussianBlur(Y, (0, 0), s)
            e = float((self.W[gs] * np.abs(Yb[cs] - Tb[gs])).sum()) / (self.PY * self.norm)
            out[f"tone_s{s / self.A:.4f}"] = e
            tot += a * e
        Ye = cv2.GaussianBlur(Y, (0, 0), self.edge_sigma)
        gy, gx = np.gradient(Ye)
        ee = float((self.F[gs] * (np.abs(gx[cs] - self.Tgx[gs]) + np.abs(gy[cs] - self.Tgy[gs]))).sum()) / (self.PY * self.normF)
        out["edge"] = ee
        tot += self.b_edge * ee
        out["total"] = tot
        return out


def optimize_scene(scene, target, preset, atlas, budget=None, cancel=None, seed=0, log=print):
    """Return dict(scene, history, accepted, timing, termination)."""
    O = preset.optimization
    budget = budget or {}
    iters = int(budget.get("iterations", O.get("iterations", 12)))
    t_limit = float(budget.get("seconds", O.get("seconds", 600)))
    A = max(target["raster_size"])
    Ww, Hh = target["raster_size"]
    t0 = time.time()
    rng = np.random.default_rng(seed)
    prng = np.random.default_rng(seed + 7)
    fs = FastScene(scene, atlas, preset)
    if budget.get("editable") is not None:         # local corrections: only these figures may change
        fs.fixed |= ~np.asarray(budget["editable"], bool)
    confine = budget.get("editable") is not None
    ext = scene.extent
    pap = paper(preset.background, ext, A, (0, 0, Ww, Hh))
    paperY = (pap @ LUMA).astype(np.float32)
    k_sh = preset.light["shadow_strength"]
    fgs = preset.light.get("foreground_shadow_scale", 1.0)
    loss = Loss(target, preset, A)
    groups = palette_groups(target, preset.family, preset)
    min_sep = preset.placement.get("min_sep", 0.18)
    boxes = fs.boxes(A)
    fast = fastkernel.HAVE_NUMBA and not budget.get("reference", False)
    if fast:
        fs.use_bank(A, fgs)
        paperY3 = paperY[..., None]
        Y = render_Y_fast(fs, np.arange(len(fs.objs)), (0, 0, Ww, Hh), paperY3, k_sh)
        inc = IncrementalLoss(loss, Y)
    else:
        Y = render_Y_window(fs, np.arange(len(fs.objs)), (0, 0, Ww, Hh), A, paperY, k_sh, fgs)
    hist = [dict(iter=0, **loss.terms(Y), n=int(fs.alive.sum()), t=time.time() - t0)]
    log(f"opt init loss {hist[0]['total']:.5f} n={hist[0]['n']}")
    tile = int(O.get("tile", 0.03) * A)
    acc = dict(insert=0, delete=0, move=0, palette=0, asset=0)
    tried = dict(insert=0, delete=0, move=0, palette=0, asset=0)
    term = "iterations"
    mid_sigma = loss.scales[min(1, len(loss.scales) - 1)]
    mid = min(1, len(loss.scales) - 1)
    if fast:
        # footprint separation grid; cell >= the largest separation radius any figure can have
        cell = min_sep * max(float(fs.h.max(initial=0.0)), float(target["h_hi"].max())) + 1e-9
        grid = _Grid(cell)
        for i in np.nonzero(fs.alive & ~fs.fixed)[0]:
            grid.add(int(i), fs.xy[i, 0], fs.xy[i, 1])
        mass = np.array([atlas.mass_offset(o.asset_id) for o in fs.objs]).reshape(-1, 2)
        mpts = fs.xy + mass * fs.h[:, None]
    for it in range(1, iters + 1):
        if cancel is not None and cancel():
            term = "cancelled"
            break
        if time.time() - t0 > t_limit:
            term = "time_budget"
            break
        if fast:
            inc.reset(Y)                                   # exact caches each iteration: no drift
            R = inc.B[mid] - loss.Tb[mid]                  # >0: too light
            tree = None
        else:
            R = cv2.GaussianBlur(Y, (0, 0), mid_sigma) - loss.Tb[mid]   # >0: too light
            alive_idx = np.nonzero(fs.alive & ~fs.fixed)[0]
            tree = cKDTree(fs.xy[alive_idx]) if len(alive_idx) else None
            # mass points of figures (where their ink lands)
            mass = np.array([atlas.mass_offset(fs.objs[i].asset_id) for i in range(len(fs.objs))])
            mpts = fs.xy + mass * fs.h[:, None]
        editable = fs.alive & ~fs.fixed
        ntx = -(-Ww // tile)
        mx, my = mpts[:, 0] * A, mpts[:, 1] * A
        tix = np.where((mx >= 0) & (mx < Ww) & (my >= 0) & (my < Hh),
                       (np.floor(my / tile) * ntx + np.floor(mx / tile)), -1).astype(np.int64)
        tiles = [(tx, ty) for ty in range(0, Hh, tile) for tx in range(0, Ww, tile)]
        order = rng.permutation(len(tiles))
        step_scale = 1.0 - 0.6 * (it - 1) / max(1, iters - 1)       # coarse-to-fine moves
        for ti in order:
            tx, ty = tiles[ti]
            cx1, cy1 = min(Ww, tx + tile), min(Hh, ty + tile)
            Mt = loss.M[ty:cy1, tx:cx1]
            if Mt.mean() < 0.05:
                continue
            Rt = R[ty:cy1, tx:cx1] * Mt
            mR = float(Rt.sum() / max(Mt.sum(), 1))
            thr = O.get("residual_threshold", 0.015) * loss.PY
            if fast:
                in_tile = _members(tix, editable, (ty // tile) * ntx + tx // tile)
            else:
                in_tile = np.nonzero((tix == (ty // tile) * ntx + tx // tile) & editable)[0]
            # choose proposal type from the residual sign
            if mR > thr:
                kind = "insert" if rng.random() < 0.8 or len(in_tile) == 0 else rng.choice(["move", "palette"])
            elif mR < -thr and len(in_tile):
                kind = "delete" if rng.random() < 0.7 else rng.choice(["move", "palette"])
            elif len(in_tile):
                kind = rng.choice(["move", "palette", "asset"], p=[0.6, 0.25, 0.15])
            else:
                continue
            tried[kind] += 1
            backup = None
            if kind == "insert":
                ly, lx = np.unravel_index(int(np.argmax(Rt)), Rt.shape)
                py, px = ty + ly + rng.random(), tx + lx + rng.random()
                yi, xi = int(py), int(px)
                g = int(target["group"][yi, xi])
                if g == 0 or not target["active"][yi, xi]:
                    continue
                h = float(target["h_lo"][yi, xi] + (target["h_hi"][yi, xi] - target["h_lo"][yi, xi]) * rng.random())
                Dr = detail_rule(preset, GROUPS[g])
                det = bool(Dr and target["W"][yi, xi] >= Dr["W_above"])
                if det:
                    h *= Dr.get("height_scale", 1.0)
                pool = asset_pool(atlas, preset, GROUPS[g], det)
                aid = pool[prng.integers(len(pool))]
                off = atlas.mass_offset(aid)
                anc = (px / A - off[0] * h, py / A - off[1] * h)
                if fast:
                    if grid.any_within(anc[0], anc[1], min_sep * h):
                        continue
                elif tree is not None and tree.query_ball_point(anc, min_sep * h):
                    continue
                obj = MotifInstance(fs.next_id, aid, anc, h, sample_palette(groups[GROUPS[g]], prng, tone=float(target["T_rel"][yi, xi])), GROUPS[g],
                                    "foreground", float(anc[1] + 1e-4 * rng.random()))
                j = fs.add(obj)
                boxes = np.vstack([boxes, fs.box(j, A)[None]])
                mpts = np.vstack([mpts, np.array([[px / A, py / A]])])
                tix = np.append(tix, -1)
                editable = np.append(editable, False)
                changed = j
            elif kind == "delete":
                vals = R[np.clip((mpts[in_tile, 1] * A).astype(int), 0, Hh - 1), np.clip((mpts[in_tile, 0] * A).astype(int), 0, Ww - 1)]
                j = int(in_tile[int(np.argmin(vals))])
                fs.alive[j] = False
                changed = j
            else:
                j = int(rng.choice(in_tile))
                o = fs.objs[j]
                backup = o
                if kind == "move":
                    gy_, gx_ = np.gradient(R[max(0, ty - 2):cy1 + 2, max(0, tx - 2):cx1 + 2])
                    li = (min(int(mpts[j, 1] * A) - max(0, ty - 2), gy_.shape[0] - 1), min(int(mpts[j, 0] * A) - max(0, tx - 2), gy_.shape[1] - 1))
                    gvec = np.array([gx_[li], gy_[li]])
                    # move toward where ink is needed (residual increasing = lighter than target)
                    dirv = gvec / (np.linalg.norm(gvec) + 1e-9)
                    d = (0.35 * dirv + 0.25 * rng.normal(size=2)) * fs.h[j] * step_scale
                    anc = (o.anchor_xy[0] + d[0], o.anchor_xy[1] + d[1])
                    if not (0 <= anc[0] <= ext[0] and 0 <= anc[1] <= ext[1]):
                        continue
                    if confine:                    # local correction: new figures stay in the area
                        mq = (mpts[j] + d) * A
                        if not (0 <= mq[0] < Ww and 0 <= mq[1] < Hh and target["active"][int(mq[1]), int(mq[0])]):
                            continue
                    if fast:
                        if grid.any_within(anc[0], anc[1], min_sep * fs.h[j], exclude=j):
                            continue
                    else:
                        nb = tree.query_ball_point(anc, min_sep * fs.h[j]) if tree is not None else []
                        if any(alive_idx[k] != j for k in nb):
                            continue
                    new = MotifInstance(o.instance_id, o.asset_id, anc, o.projected_height, o.palette, o.palette_group,
                                        o.layer, float(anc[1] + (o.depth_key - o.anchor_xy[1])))
                elif kind == "palette":
                    new = MotifInstance(o.instance_id, o.asset_id, o.anchor_xy, o.projected_height,
                                        sample_palette(groups[o.palette_group], prng, tone=float(target["T_rel"][
                                            min(int(mpts[j, 1] * A), Hh - 1), min(int(mpts[j, 0] * A), Ww - 1)])),
                                        o.palette_group, o.layer, o.depth_key)
                else:
                    Dr = detail_rule(preset, o.palette_group)
                    det = bool(Dr and target["W"][min(int(mpts[j, 1] * A), Hh - 1), min(int(mpts[j, 0] * A), Ww - 1)]
                               >= Dr["W_above"])
                    pool = asset_pool(atlas, preset, o.palette_group, det)
                    aid = pool[prng.integers(len(pool))]
                    new = MotifInstance(o.instance_id, aid, o.anchor_xy, o.projected_height, o.palette,
                                        o.palette_group, o.layer, o.depth_key)
                old_box = boxes[j].copy()
                fs.set_obj(j, new)
                boxes[j] = fs.box(j, A)
                changed = j
            # evaluation window = union of old/new sprite boxes + blur halo
            b = boxes[changed] if backup is None else np.array([min(old_box[0], boxes[changed][0]), min(old_box[1], boxes[changed][1]),
                                                               max(old_box[2], boxes[changed][2]), max(old_box[3], boxes[changed][3])])
            core = (max(0, int(b[0]) - 1), max(0, int(b[1]) - 1), min(Ww, int(np.ceil(b[2])) + 1), min(Hh, int(np.ceil(b[3])) + 1))
            if core[0] >= core[2] or core[1] >= core[3]:
                ok = False
            else:
                hl = loss.halo
                reg = (max(0, core[0] - hl), max(0, core[1] - hl), min(Ww, core[2] + hl), min(Hh, core[3] + hl))
                score_core = (max(0, core[0] - hl // 2), max(0, core[1] - hl // 2), min(Ww, core[2] + hl // 2), min(Hh, core[3] + hl // 2))
                if fast:
                    hit = _overlapping(boxes, core[0], core[1], core[2], core[3])
                    Ynew_core = render_Y_fast(fs, hit, core, paperY3, k_sh)
                    dE, update = inc.delta(Ynew_core - Y[core[1]:core[3], core[0]:core[2]], core[0], core[1])
                    ok = dE < -1e-9
                else:
                    hit = np.nonzero((boxes[:, 2] > core[0]) & (boxes[:, 0] < core[2]) & (boxes[:, 3] > core[1]) & (boxes[:, 1] < core[3]))[0]
                    Ynew_core = render_Y_window(fs, hit, core, A, paperY, k_sh, fgs)
                    Yold_reg = Y[reg[1]:reg[3], reg[0]:reg[2]]
                    Ynew_reg = Yold_reg.copy()
                    Ynew_reg[core[1] - reg[1]:core[3] - reg[1], core[0] - reg[0]:core[2] - reg[0]] = Ynew_core
                    e_old = loss.terms(Yold_reg, reg, score_core)["total"]
                    e_new = loss.terms(Ynew_reg, reg, score_core)["total"]
                    ok = e_new < e_old - 1e-9
            if ok:
                acc[kind] += 1
                Y[core[1]:core[3], core[0]:core[2]] = Ynew_core
                mpts[changed] = fs.xy[changed] + np.array(atlas.mass_offset(fs.objs[changed].asset_id)) * fs.h[changed]
                mxc, myc = mpts[changed] * A
                tix[changed] = (int(myc // tile) * ntx + int(mxc // tile)) if (0 <= mxc < Ww and 0 <= myc < Hh) else -1
                editable[changed] = fs.alive[changed]
                if fast:
                    inc.apply(update)
                    if kind == "delete":
                        grid.remove(changed)
                    elif kind in ("insert", "move"):
                        grid.move(changed, fs.xy[changed, 0], fs.xy[changed, 1])
                elif kind in ("insert", "move") and tree is not None:
                    alive_idx = np.nonzero(fs.alive & ~fs.fixed)[0]
                    tree = cKDTree(fs.xy[alive_idx])
            else:
                if kind == "insert":
                    fs.alive[changed] = False
                elif kind == "delete":
                    fs.alive[changed] = True
                elif backup is not None:
                    fs.set_obj(changed, backup)
                    boxes[changed] = old_box
        rec = dict(iter=it, **loss.terms(Y), n=int(fs.alive.sum()), t=time.time() - t0,
                   accepted=dict(acc), tried=dict(tried))
        hist.append(rec)
        log(f"opt iter {it} loss {rec['total']:.5f} n={rec['n']} acc={acc} t={rec['t']:.1f}s")
        if it > 2 and hist[-2]["total"] - rec["total"] < O.get("min_rel_improvement", 0.002) * hist[-2]["total"]:
            term = "converged"
            break
    from copy import copy
    out = copy(scene)
    keep = [fs.objs[i] for i in range(len(fs.objs)) if fs.alive[i]]
    for k, o in enumerate(keep):
        o.instance_id = k + 1
    out.objects = keep
    out.provenance = dict(scene.provenance, optimizer="tile_local_v1", optimizer_seed=seed, termination=term,
                          iterations=len(hist) - 1, final_loss=hist[-1]["total"])
    return dict(scene=out, history=hist, accepted=acc, tried=tried, seconds=time.time() - t0, termination=term)
