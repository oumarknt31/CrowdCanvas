"""Compiled compositing kernel shared by the still renderer, the optimiser and the animation.

Same image model and order of operations as compositor.render_region:
  1. ground shadow S = max over figures of shadow opacity (x fg scale for non-scatter figures)
  2. ground = paper * (1 - k * S)
  3. figures in painter order, premultiplied "over": C = Q @ palette + (1 - alpha) * C
It works on any number of colour channels (3 for RGB, 1 for the optimiser's luminance)
and on any pixel region. Large regions are split into horizontal bands composited in
parallel; every band walks all figures in painter order, so each pixel sees exactly the
compositor's sequence of operations.

Sprites live in a SpriteBank: flat float32 arrays (Q, alpha, shadow) plus per-sprite
offset / size / anchor, filled from Atlas.sprite (same resampling, same cache key).

numba is optional: HAVE_NUMBA is False without it and callers keep their numpy paths.
"""
from __future__ import annotations

import threading

import numpy as np

try:
    from numba import njit, prange
    HAVE_NUMBA = True
except ImportError:
    HAVE_NUMBA = False
    prange = range


class SpriteBank:
    """Growable store of resampled sprites keyed like Atlas.sprite: (asset id, 2 x height px)."""

    def __init__(self, atlas, pixels=1 << 20, sprites=1 << 12):
        self.atlas = atlas
        self.index = {}
        self.n = 0
        self.used = 0
        self.Q = np.zeros((pixels, 5), np.float32)
        self.A = np.zeros(pixels, np.float32)
        self.S = np.zeros(pixels, np.float32)
        self.off = np.zeros(sprites, np.int64)
        self.h = np.zeros(sprites, np.int64)
        self.w = np.zeros(sprites, np.int64)
        self.ax = np.zeros(sprites, np.float64)
        self.ay = np.zeros(sprites, np.float64)

    def get(self, aid, hp):
        key = (aid, max(1, int(round(hp * 2))))
        j = self.index.get(key)
        if j is not None:
            return j
        sp = self.atlas.sprite(aid, hp)
        h, w = sp["alpha"].shape
        if self.used + h * w > len(self.A):
            cap = max(2 * len(self.A), self.used + h * w)
            self.Q = np.concatenate([self.Q, np.zeros((cap - len(self.A), 5), np.float32)])
            self.A = np.concatenate([self.A, np.zeros(cap - len(self.A), np.float32)])
            self.S = np.concatenate([self.S, np.zeros(cap - len(self.S), np.float32)])
        if self.n == len(self.off):
            for k in ("off", "h", "w", "ax", "ay"):
                a = getattr(self, k)
                setattr(self, k, np.concatenate([a, np.zeros_like(a)]))
        j = self.index[key] = self.n
        u = self.used
        self.Q[u:u + h * w] = sp["Q"].reshape(-1, 5)
        self.A[u:u + h * w] = sp["alpha"].reshape(-1)
        self.S[u:u + h * w] = sp["shadow"].reshape(-1)
        self.off[j], self.h[j], self.w[j] = u, h, w
        self.ax[j], self.ay[j] = sp["anchor"]
        self.n += 1
        self.used += h * w
        return j

    def args(self):
        return self.off, self.h, self.w, self.Q, self.A, self.S


def _composite(paper, x0, y0, k_sh, order, spr, px, py, fg, C, off, bh, bw, Q, A, S,
               img, shadow, ids, cov, inst, want_ids, nbands):
    """paper/img: (H, W, nch) region starting at pixel (x0, y0); px/py: sprite top-left (absolute px)."""
    H, W, nch = paper.shape[0], paper.shape[1], paper.shape[2]
    one = np.float32(1.0)
    for b in prange(nbands):
        r0 = b * H // nbands
        r1 = (b + 1) * H // nbands
        for y in range(r0, r1):
            for x in range(W):
                shadow[y, x] = 0.0
        for j in range(order.size):
            o = order[j]
            s = spr[o]
            h, w, sx, sy, base = bh[s], bw[s], px[o] - x0, py[o] - y0, off[s]
            for yy in range(max(0, r0 - sy), min(h, r1 - sy)):
                for xx in range(max(0, -sx), min(w, W - sx)):
                    v = S[base + yy * w + xx] * fg[o]
                    if v > shadow[sy + yy, sx + xx]:
                        shadow[sy + yy, sx + xx] = v
        for y in range(r0, r1):
            for x in range(W):
                f = one - k_sh * shadow[y, x]
                for c in range(nch):
                    img[y, x, c] = paper[y, x, c] * f
                if want_ids:
                    ids[y, x] = -1
                    cov[y, x] = 0.0
        for j in range(order.size):
            o = order[j]
            s = spr[o]
            h, w, sx, sy, base = bh[s], bw[s], px[o] - x0, py[o] - y0, off[s]
            for yy in range(max(0, r0 - sy), min(h, r1 - sy)):
                for xx in range(max(0, -sx), min(w, W - sx)):
                    p = base + yy * w + xx
                    a = A[p]
                    if a <= 0.0:
                        continue
                    for c in range(nch):
                        col = (Q[p, 0] * C[o, 0, c] + Q[p, 1] * C[o, 1, c] + Q[p, 2] * C[o, 2, c]
                               + Q[p, 3] * C[o, 3, c] + Q[p, 4] * C[o, 4, c])
                        img[sy + yy, sx + xx, c] = col + (one - a) * img[sy + yy, sx + xx, c]
                    if want_ids:
                        if a > 0.5:
                            ids[sy + yy, sx + xx] = inst[o]
                        cov[sy + yy, sx + xx] = a + (one - a) * cov[sy + yy, sx + xx]


def _to_srgb8(img, lut, out):
    """Linear [0, 1] -> sRGB8 through a 65536-step table (within 1 level of the exact encoding)."""
    H = img.shape[0]
    for y in prange(H):
        for x in range(img.shape[1]):
            for c in range(img.shape[2]):
                v = min(max(img[y, x, c], np.float32(0.0)), np.float32(1.0))
                out[y, x, c] = lut[int(v * np.float32(65535.0) + np.float32(0.5))]


if HAVE_NUMBA:
    _composite_par = njit(nogil=True, cache=True, parallel=True)(_composite)
    _composite_ser = njit(nogil=True, cache=True)(_composite)
    _to_srgb8_par = njit(nogil=True, cache=True, parallel=True)(_to_srgb8)

# numba's default (workqueue) threading layer must not run parallel regions from two threads
# at once; the app renders from several worker threads, so parallel calls are serialised.
_PARALLEL_LOCK = threading.Lock()

_EMPTY_I = np.zeros((1, 1), np.int32)
_EMPTY_F = np.zeros((1, 1), np.float32)
_EMPTY_INST = np.zeros(1, np.int64)


def composite(bank, paper, x0, y0, k_sh, order, spr, px, py, fg, C, inst=None, want_ids=False, parallel=None):
    """Composite figures `order` (painter order, indices into the per-figure arrays) over `paper`.

    Returns dict(img, shadow[, ids, coverage]) for the region; img has paper's channel count.
    """
    H, W = paper.shape[:2]
    img = np.empty_like(paper)
    shadow = np.empty((H, W), np.float32)
    ids = np.empty((H, W), np.int32) if want_ids else _EMPTY_I
    cov = np.empty((H, W), np.float32) if want_ids else _EMPTY_F
    par = (H * W > 128 * 128) if parallel is None else parallel
    args = (paper, int(x0), int(y0), np.float32(k_sh), np.ascontiguousarray(order, np.int64), spr, px, py, fg, C,
            *bank.args(), img, shadow, ids, cov, _EMPTY_INST if inst is None else inst, want_ids, min(H, 64) if par else 1)
    if par:
        with _PARALLEL_LOCK:
            _composite_par(*args)
    else:
        _composite_ser(*args)
    out = dict(img=img, shadow=shadow)
    if want_ids:
        out["ids"], out["coverage"] = ids, cov
    return out


def srgb8_lut():
    from ..color import srgb_to_linear
    edges = srgb_to_linear((np.arange(1, 256, dtype=np.float32) - 0.5) / 255.0)
    return np.searchsorted(edges, np.arange(65536, dtype=np.float32) / 65535.0, side="right").astype(np.uint8)


def to_srgb8(img, lut):
    out = np.empty(img.shape, np.uint8)
    with _PARALLEL_LOCK:
        _to_srgb8_par(img, lut, out)
    return out
