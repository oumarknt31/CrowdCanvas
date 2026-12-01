"""Linear-light compositor for PlacementScenes.

Inputs: a PlacementScene, the StylePreset (paper + shadow params), an Atlas.
It receives no source photograph and no target image, by construction.

Order of operations for an output region [x0, x1) x [y0, y1) in pixels:
  1. paper(x, y): shared procedural texture, evaluated in canvas units
     (resolution independent, seam-free under tiling).
  2. ground shadows: S = max over figures of shadow opacity (one sun, so
     overlapping shadows do not double-darken); ground = paper * (1 - k*S).
  3. figures, far-to-near by depth_key, premultiplied "over":
     C = Q @ palette + (1 - alpha) * C.
Limitation: shadows fall on the ground only, not onto other figures.
"""
from __future__ import annotations

import functools
import math
import time

import numpy as np
from scipy import ndimage as ndi

from ..color import srgb_to_linear, linear_to_srgb, LUMA

PART_ORDER = ["top", "bottom", "skin", "hair", "shoes"]


# ---------------------------------------------------------------- paper ----

def _lattice(seed, ny, nx, blur):
    rng = np.random.default_rng(seed)
    g = rng.standard_normal((ny, nx)).astype(np.float32)
    if blur > 0:
        g = ndi.gaussian_filter(g, blur, mode="wrap")
    return g / (g.std() + 1e-8)


_SPLINE_PAD = 12          # scipy.ndimage pads by 12 samples (mode "nearest") before prefiltering


@functools.lru_cache(maxsize=16)
def _lattice_coeffs(seed, ny, nx, blur):
    """Cubic B-spline coefficients of a lattice, exactly as map_coordinates(order=3, mode="nearest")
    prefilters it (edge-padded by _SPLINE_PAD); index (i, j) of the lattice is (i + pad, j + pad)."""
    padded = np.pad(_lattice(seed, ny, nx, blur), _SPLINE_PAD, mode="edge")
    return ndi.spline_filter(padded, order=3, mode="nearest", output=np.float64)


def _bspline_taps(u, n):
    """Indices (4, m) and weights (4, m) of cubic B-spline evaluation at coordinates u."""
    i = np.floor(u).astype(np.int64)
    t = u - i
    w = np.stack([(1 - t) ** 3 / 6, (3 * t ** 3 - 6 * t ** 2 + 4) / 6, (-3 * t ** 3 + 3 * t ** 2 + 3 * t + 1) / 6, t ** 3 / 6])
    idx = np.clip(np.stack([i - 1, i, i + 1, i + 2]), 0, n - 1)
    return idx, w


def _sample_lattice(c, gy, gx):
    """Separable cubic B-spline evaluation of coefficient grid c on the grid gy x gx (1-D coordinates).

    Same values as ndi.map_coordinates(lattice, meshgrid(gy, gx), order=3) for interior
    coordinates, at a fraction of the cost (rows first, then columns)."""
    iy, wy = _bspline_taps(gy, c.shape[0])
    ix, wx = _bspline_taps(gx, c.shape[1])
    cols = np.unique(ix)
    sub = c[:, cols]
    tmp = sum(wy[k][:, None] * sub[iy[k]] for k in range(4))                 # (H, len(cols))
    pos = np.searchsorted(cols, ix)
    return sum(wx[k][None, :] * tmp[:, pos[k]] for k in range(4))


def paper(bg, extent, out_long, region):
    """Return the linear RGB paper for a pixel region.

    bg: preset['background'] with paper_srgb8, texture octaves (scale in canvas
    units, std in sRGB8 levels), texture_seed.
    """
    x0, y0, x1, y1 = region
    ys = (np.arange(y0, y1, dtype=np.float32) + 0.5) / out_long
    xs = (np.arange(x0, x1, dtype=np.float32) + 0.5) / out_long
    base = np.array(bg["paper_srgb8"], np.float32)
    t = np.zeros((y1 - y0, x1 - x0), np.float32)
    for i, octv in enumerate(bg["texture_octaves"]):
        cell = octv["cell"]
        cell_y = octv.get("cell_y", cell)          # anisotropic octave (Stage 23 plaster streaks); default square
        nx = int(math.ceil(extent[0] / cell)) + 4
        ny = int(math.ceil(extent[1] / cell_y)) + 4
        c = _lattice_coeffs(bg["texture_seed"] + 1000 * i, ny, nx, octv.get("blur", 1.0))
        # coordinates in float32 first, as the meshgrid passed to map_coordinates used to be
        t += octv["std"] * _sample_lattice(c, (ys / cell_y + 1.5).astype(np.float64) + _SPLINE_PAD,
                                           (xs / cell + 1.5).astype(np.float64) + _SPLINE_PAD).astype(np.float32)
    srgb = (base[None, None, :] + t[..., None] * np.array(bg.get("texture_tint", [1.0, 1.0, 1.0]), np.float32)) / 255.0
    return srgb_to_linear(np.clip(srgb, 0, 1))


# ------------------------------------------------------------- geometry ----

def sprite_pixel_boxes(scene, atlas, out_long):
    """Pixel bounding boxes (x0, y0, x1, y1) of every object's sprite incl. shadow."""
    xy, h = scene.arrays()
    boxes = np.zeros((len(h), 4), np.float64)
    for i, o in enumerate(scene.objects):
        m = atlas.assets[o.asset_id]["meta"]
        s = h[i] * out_long / m["figure_height_px"]
        H, W = m["sprite_size"]
        ax, ay = m["anchor_px"]
        px, py = xy[i] * out_long
        boxes[i] = (px - ax * s, py - ay * s, px + (W - ax) * s, py + (H - ay) * s)
    return boxes


def shadow_scale(o, preset):
    """Ground-shadow opacity multiplier of a figure: 1 for the scatter (fringe) layer, else the
    foreground scale times an optional per-palette-group factor (preset.light
    "group_shadow_scale", v7+: light skin figures cast faint shadows, as in the approved style)."""
    if o.layer == "scatter":
        return 1.0
    return preset.light.get("foreground_shadow_scale", 1.0) * preset.light.get("group_shadow_scale", {}).get(o.palette_group, 1.0)


def palette_matrix(o):
    return np.array([o.palette[p] for p in PART_ORDER], np.float32)   # 5x3 linear


# --------------------------------------------------------------- render ----

def render_region(scene, preset, atlas, out_long, region, want_ids=False, motifs=True,
                  shadows=True, luminance_only=False, objects_idx=None, figures=True):
    """Render one pixel region. Returns dict with 'rgb' (linear) or 'Y', and optional passes."""
    x0, y0, x1, y1 = region
    extent = scene.extent
    pap = paper(preset.background, extent, out_long, region)
    Hh, Ww = y1 - y0, x1 - x0
    shadow = np.zeros((Hh, Ww), np.float32)
    k_sh = preset.light["shadow_strength"]
    idbuf = np.full((Hh, Ww), -1, np.int32) if want_ids else None
    cov = np.zeros((Hh, Ww), np.float32) if want_ids else None   # 1 - prod(1 - alpha)
    objs = scene.objects
    idx = np.arange(len(objs)) if objects_idx is None else np.asarray(objects_idx)
    placed = []
    for i in idx:
        o = objs[i]
        hp = o.projected_height * out_long
        sp = atlas.sprite(o.asset_id, hp)
        ax, ay = sp["anchor"]
        px = int(round(o.anchor_xy[0] * out_long - ax))
        py = int(round(o.anchor_xy[1] * out_long - ay))
        h, w = sp["alpha"].shape
        # intersect with region
        sx0, sy0 = max(px, x0), max(py, y0)
        sx1, sy1 = min(px + w, x1), min(py + h, y1)
        if sx0 >= sx1 or sy0 >= sy1:
            continue
        placed.append((o.depth_key, int(i), sp, px, py, sx0, sy0, sx1, sy1))
    if shadows and motifs:
        for _, i, sp, px, py, sx0, sy0, sx1, sy1 in placed:
            sub = sp["shadow"][sy0 - py:sy1 - py, sx0 - px:sx1 - px]
            if objs[i].layer != "scatter":
                sub = sub * shadow_scale(objs[i], preset)
            dst = shadow[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0]
            np.maximum(dst, sub, out=dst)
    ground = pap * (1.0 - k_sh * shadow)[..., None]
    if luminance_only:
        img = ground @ LUMA
    else:
        img = ground
    if motifs and figures:
        placed.sort(key=lambda t: (t[0], t[1]))
        for _, i, sp, px, py, sx0, sy0, sx1, sy1 in placed:
            o = objs[i]
            ys = slice(sy0 - py, sy1 - py)
            xs = slice(sx0 - px, sx1 - px)
            Q = sp["Q"][ys, xs]
            a = sp["alpha"][ys, xs]
            C = palette_matrix(o)
            dy = slice(sy0 - y0, sy1 - y0)
            dx = slice(sx0 - x0, sx1 - x0)
            if luminance_only:
                col = Q @ (C @ LUMA)
                img[dy, dx] = col + (1.0 - a) * img[dy, dx]
            else:
                col = Q @ C
                img[dy, dx] = col + (1.0 - a)[..., None] * img[dy, dx]
            if want_ids:
                sel = a > 0.5
                idbuf[dy, dx][sel] = o.instance_id
                cov[dy, dx] = a + (1.0 - a) * cov[dy, dx]
    out = {"Y" if luminance_only else "rgb": img, "shadow": shadow, "ground": ground}
    if want_ids:
        out["ids"] = idbuf
        out["coverage"] = cov
    return out


def output_size(scene, out_long):
    ex = scene.extent
    return int(round(ex[0] * out_long)), int(round(ex[1] * out_long))


class ViewRenderer:
    """Renders any pixel region of a scene at any output size with the compiled kernel.

    Per-figure data is prepared once, so a zoomable viewer can ask for just the visible
    area at screen resolution (figures stay crisp people instead of magnified pixels).
    Same image model and result as render_region.
    """

    def __init__(self, scene, preset, atlas):
        objs = scene.objects
        n = self.n = len(objs)
        self.scene, self.preset, self.atlas = scene, preset, atlas
        self.xy = np.array([o.anchor_xy for o in objs], np.float64).reshape(n, 2)
        self.h = np.array([o.projected_height for o in objs], np.float64)
        self.depth = np.array([o.depth_key for o in objs], np.float64)
        self.fg = np.array([shadow_scale(o, preset) for o in objs], np.float32)
        self.C = np.array([[o.palette[k] for k in PART_ORDER] for o in objs], np.float32).reshape(n, 5, 3)
        self.inst = np.array([o.instance_id for o in objs], np.int64)
        self.aids = [o.asset_id for o in objs]
        metas = [atlas.assets[a]["meta"] for a in self.aids]
        self.fh = np.array([m["figure_height_px"] for m in metas], np.float64)
        self.size = np.array([m["sprite_size"] for m in metas], np.float64).reshape(n, 2)      # (H, W)
        self.anchor = np.array([m["anchor_px"] for m in metas], np.float64).reshape(n, 2)    # (x, y)

    def boxes(self, out_long):
        """Pixel boxes incl. shadow (as sprite_pixel_boxes), vectorised."""
        s = self.h * out_long / self.fh
        px, py = self.xy[:, 0] * out_long, self.xy[:, 1] * out_long
        return np.stack([px - self.anchor[:, 0] * s, py - self.anchor[:, 1] * s,
                         px + (self.size[:, 1] - self.anchor[:, 0]) * s, py + (self.size[:, 0] - self.anchor[:, 1]) * s], 1)

    def region(self, out_long, reg, want_ids=False, boxes=None):
        """dict(rgb, shadow, ground[, ids, coverage]) for pixel region reg = (x0, y0, x1, y1)."""
        from .fastkernel import SpriteBank, composite
        x0, y0, x1, y1 = reg
        W, H = output_size(self.scene, out_long)
        if (x0, y0, x1, y1) == (0, 0, W, H):
            idx = np.arange(self.n)
        else:
            b = self.boxes(out_long) if boxes is None else boxes
            idx = np.nonzero((b[:, 2] > x0 - 2) & (b[:, 0] < x1 + 2) & (b[:, 3] > y0 - 2) & (b[:, 1] < y1 + 2))[0]
        bank = SpriteBank(self.atlas)
        spr = np.zeros(self.n, np.int64)
        hp = self.h * out_long
        for i in idx:
            spr[i] = bank.get(self.aids[i], hp[i])
        # same pixel snapping (round half to even) and painter order (depth, index) as render_region
        px = np.round(self.xy[:, 0] * out_long - bank.ax[spr]).astype(np.int64)
        py = np.round(self.xy[:, 1] * out_long - bank.ay[spr]).astype(np.int64)
        order = idx[np.lexsort((idx, self.depth[idx]))]
        pap = paper(self.preset.background, self.scene.extent, out_long, reg)
        k_sh = self.preset.light["shadow_strength"]
        r = composite(bank, pap, x0, y0, k_sh, order, spr, px, py, self.fg, self.C, inst=self.inst, want_ids=want_ids)
        out = dict(rgb=r["img"], shadow=r["shadow"], ground=pap * (1.0 - k_sh * r["shadow"])[..., None])
        if want_ids:
            out["ids"], out["coverage"] = r["ids"], r["coverage"]
        return out

    def render_srgb8(self, out_long, reg):
        return np.round(linear_to_srgb(self.region(out_long, reg)["rgb"]) * 255).astype(np.uint8)


def render_scene(scene, preset, atlas, out_long, tile=None, want_ids=False, motifs=True, shadows=True,
                 cancel=None, figures=True, fast=True):
    """Full render (optionally tiled). Returns dict(rgb, srgb8, ids?, timing).

    With numba installed the compiled kernel (fastkernel) renders full renders with motifs;
    fast=False, or a partial pass (no motifs / shadows / figures), uses render_region.
    """
    from .fastkernel import HAVE_NUMBA
    t0 = time.time()
    W, H = output_size(scene, out_long)
    if fast and HAVE_NUMBA and motifs and shadows and figures:
        if tile is None:
            regions = [(0, 0, W, H)]
        else:
            regions = [(tx, ty, min(W, tx + tile), min(H, ty + tile)) for ty in range(0, H, tile) for tx in range(0, W, tile)]
        rgb = np.zeros((H, W, 3), np.float32) if tile is not None else None
        ids = np.full((H, W), -1, np.int32) if (want_ids and tile is not None) else None
        extra = {}
        vr = ViewRenderer(scene, preset, atlas)
        boxes = vr.boxes(out_long) if tile is not None else None
        for reg in regions:
            if cancel is not None and cancel():
                raise InterruptedError("render cancelled")
            r = vr.region(out_long, reg, want_ids, boxes)
            if tile is None:
                rgb, ids = r["rgb"], r.get("ids")
                extra = dict(coverage=r.get("coverage"), ground=r["ground"], shadow=r["shadow"])
            else:
                rgb[reg[1]:reg[3], reg[0]:reg[2]] = r["rgb"]
                if want_ids:
                    ids[reg[1]:reg[3], reg[0]:reg[2]] = r["ids"]
        srgb8 = np.round(linear_to_srgb(rgb) * 255).astype(np.uint8)
        return dict(rgb=rgb, srgb8=srgb8, ids=ids, size=(W, H), seconds=time.time() - t0, **extra)
    if tile is None:
        r = render_region(scene, preset, atlas, out_long, (0, 0, W, H), want_ids, motifs, shadows, figures=figures)
        rgb = r["rgb"]
        ids = r.get("ids")
        extra = dict(coverage=r.get("coverage"), ground=r["ground"], shadow=r["shadow"])
    else:
        rgb = np.zeros((H, W, 3), np.float32)
        ids = np.full((H, W), -1, np.int32) if want_ids else None
        boxes = sprite_pixel_boxes(scene, atlas, out_long)
        for ty in range(0, H, tile):
            for tx in range(0, W, tile):
                if cancel is not None and cancel():
                    raise InterruptedError("render cancelled")
                reg = (tx, ty, min(W, tx + tile), min(H, ty + tile))
                hit = np.nonzero((boxes[:, 2] > reg[0] - 2) & (boxes[:, 0] < reg[2] + 2) &
                                 (boxes[:, 3] > reg[1] - 2) & (boxes[:, 1] < reg[3] + 2))[0]
                r = render_region(scene, preset, atlas, out_long, reg, want_ids, motifs, shadows,
                                  objects_idx=hit, figures=figures)
                rgb[reg[1]:reg[3], reg[0]:reg[2]] = r["rgb"]
                if want_ids:
                    ids[reg[1]:reg[3], reg[0]:reg[2]] = r["ids"]
        extra = {}
    srgb8 = np.round(linear_to_srgb(rgb) * 255).astype(np.uint8)
    return dict(rgb=rgb, srgb8=srgb8, ids=ids, size=(W, H), seconds=time.time() - t0, **extra)


def ids_to_color(ids, seed=1):
    rng = np.random.default_rng(seed)
    lut = rng.integers(40, 255, size=(int(ids.max()) + 2, 3), dtype=np.uint8)
    out = lut[np.clip(ids, -1, None) + 1]
    out[ids < 0] = (255, 255, 255)
    return out
