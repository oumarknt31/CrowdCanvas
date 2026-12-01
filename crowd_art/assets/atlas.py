"""Motif atlas: packing Blender pass renders and serving resampled sprites.

Per-asset channels (all premultiplied, linear light, float16 on disk):
  Q[k]    shading-weighted coverage of part k (k = top, bottom, skin, hair, shoes):
          Q_k = (shade_luminance / ALBEDO) * id_k * alpha
          A sprite's premultiplied linear color for a palette C (5x3) is Q @ C.
          This is linear in Q, so resampling Q before tinting is exact.
  alpha   body coverage
  shadow  ground shadow opacity (shadow-catcher alpha) for the shared world sun

The paper/ground never appears in an asset. Assets are cropped to the union
bbox of body and shadow with a margin; anchor_px is the projected feet point.
"""
from __future__ import annotations

import json
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

from ..color import srgb_to_linear, LUMA
from ..schemas import AtlasAsset, sha256_bytes

PARTS = ["top", "bottom", "skin", "hair", "shoes"]
ALBEDO = 0.8        # white-albedo used for the Blender shade pass
SHADOW_FLOOR = 0.03  # sky-occlusion veil removed from the shadow pass


def _read16(path):
    a = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if a is None:
        raise FileNotFoundError(path)
    a = a.astype(np.float32) / 65535.0
    if a.ndim == 3 and a.shape[2] == 4:
        a = a[..., [2, 1, 0, 3]]
    elif a.ndim == 3:
        a = a[..., [2, 1, 0]]
    return a


def pack_atlas(render_dir, out_path, atlas_id, elevation=None, margin=3):
    """Pack Blender renders into <out_path>.npz + <out_path>.json. Returns the atlas hash."""
    render_dir = Path(render_dir)
    metas = []
    arrays = {}
    for d in sorted(p for p in render_dir.iterdir() if p.is_dir()):
        mp = d / "meta.json"
        if not mp.exists():
            continue
        meta = json.loads(mp.read_text())
        if elevation is not None and abs(meta["elevation_deg"] - elevation) > 1e-6:
            continue
        shade = _read16(d / "shade.png")
        id1 = _read16(d / "id1.png")
        id2 = _read16(d / "id2.png")
        shad = _read16(d / "shadow.png")
        alpha = shade[..., 3]
        # Straight sRGB-encoded -> linear exactly once.
        shade_lum = srgb_to_linear(shade[..., :3]) @ LUMA
        ids = np.stack([id1[..., 0], id1[..., 1], id1[..., 2], id2[..., 0], id2[..., 1]], -1)
        ids = srgb_to_linear(ids)          # emission colors are encoded by the view transform
        s = ids.sum(-1, keepdims=True)
        ids = np.where(s > 1e-4, ids / np.maximum(s, 1e-4), 0.0)
        # Pixels with alpha but no id (should not happen) fall back to "top".
        missing = (s[..., 0] <= 1e-4) & (alpha > 0)
        ids[missing, 0] = 1.0
        Q = (shade_lum / ALBEDO)[..., None] * ids * alpha[..., None]
        shadow = shad[..., 3]
        # The shadow catcher also records a faint (<1 %) sky-occlusion veil over the whole
        # frame. Max-combined over thousands of figures it greys the paper, so it is
        # removed: light denoise, subtract a 3 % floor, rescale. Contact/sun shadow is kept.
        shadow = cv2.GaussianBlur(shadow, (0, 0), 0.7)
        shadow = np.clip((shadow - SHADOW_FLOOR) / (1 - SHADOW_FLOOR), 0, 1)
        occ = (alpha > 1e-3) | (shadow > 1e-3)
        ys, xs = np.nonzero(occ)
        H, W = alpha.shape
        if alpha[0, :].max() > 0 or alpha[-1, :].max() > 0 or alpha[:, 0].max() > 0 or alpha[:, -1].max() > 0:
            raise ValueError(f"{d.name}: body touches the render border; enlarge ortho_scale")
        y0, y1 = max(0, ys.min() - margin), min(H, ys.max() + 1 + margin)
        x0, x1 = max(0, xs.min() - margin), min(W, xs.max() + 1 + margin)
        ay, ax = np.nonzero(alpha > 0.02)
        ax_px = meta["anchor_px"][0] - x0
        ay_px = meta["anchor_px"][1] - y0
        fig_h = ay.max() + 1 - ay.min()      # full projected alpha-bbox height (same definition as target measurement)
        aid = meta["asset_id"].split("_", 1)[1] if elevation is not None else meta["asset_id"]
        arrays[aid + "/Q"] = Q[y0:y1, x0:x1].astype(np.float16)
        arrays[aid + "/alpha"] = alpha[y0:y1, x0:x1].astype(np.float16)
        arrays[aid + "/shadow"] = shadow[y0:y1, x0:x1].astype(np.float16)
        foot_w = (xs[(ys > meta["anchor_px"][1] - 0.15 * fig_h) & (ys < meta["anchor_px"][1] + 4)])
        metas.append(AtlasAsset(
            asset_id=aid, family=meta["family"], model_id=meta["model_id"], pose=meta["pose"],
            body=meta["body"], heading_deg=float(meta["heading_deg"]),
            sprite_size=(int(y1 - y0), int(x1 - x0)), anchor_px=(float(ax_px), float(ay_px)),
            figure_height_px=float(fig_h),
            bbox_px=(int(ax.min() - x0), int(ay.min() - y0), int(ax.max() + 1 - x0), int(ay.max() + 1 - y0)),
            footprint_radius_px=float(max(4.0, (foot_w.max() - foot_w.min()) / 2 if len(foot_w) else 6.0)),
            channels=["Q_top", "Q_bottom", "Q_skin", "Q_hair", "Q_shoes", "alpha", "shadow"],
            camera_version=f"{meta['camera_version']}_elev{meta['elevation_deg']:g}",
            light_version=meta["light_version"], asset_version=meta["atlas_version"],
        ).__dict__ | dict(elevation_deg=meta["elevation_deg"], sun=meta["sun"],
                          wardrobe=meta["wardrobe"], blender=meta["blender"]))
    if not metas:
        raise ValueError("no assets found")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_path.with_suffix(".npz"), **arrays)
    h = sha256_bytes(out_path.with_suffix(".npz").read_bytes())
    doc = dict(atlas_id=atlas_id, atlas_hash=h, parts=PARTS, albedo=ALBEDO, n_assets=len(metas),
               convention="Q,alpha premultiplied linear; shadow = ground opacity", assets=metas)
    out_path.with_suffix(".json").write_text(json.dumps(doc, indent=1))
    return h


class Atlas:
    """Loads a packed atlas and serves sprites resampled to a target pixel height.

    The resampled-sprite cache is an LRU bounded by bytes.
    """

    def __init__(self, path, cache_bytes=512 * 2 ** 20):
        path = Path(path)
        self.meta = json.loads(path.with_suffix(".json").read_text())
        self.atlas_id = self.meta["atlas_id"]
        self.atlas_hash = self.meta["atlas_hash"]
        npz = np.load(path.with_suffix(".npz"))
        self.assets = {}
        self.ids = []
        for m in self.meta["assets"]:
            aid = m["asset_id"]
            self.assets[aid] = dict(meta=m, Q=npz[aid + "/Q"].astype(np.float32),
                                    alpha=npz[aid + "/alpha"].astype(np.float32),
                                    shadow=npz[aid + "/shadow"].astype(np.float32))
            self.ids.append(aid)
        self.cache = OrderedDict()
        self.cache_bytes = cache_bytes
        self.cache_used = 0
        self.hits = 0
        self.misses = 0

    def mass_offset(self, aid):
        """Alpha centroid minus feet anchor, in units of figure height (dy < 0: above the feet)."""
        a = self.assets[aid]
        if "mass" not in a:
            al = a["alpha"]
            ys, xs = np.mgrid[0:al.shape[0], 0:al.shape[1]]
            s = al.sum()
            m = a["meta"]
            cx, cy = (xs * al).sum() / s + 0.5, (ys * al).sum() / s + 0.5
            fh = m["figure_height_px"]
            a["mass"] = ((cx - m["anchor_px"][0]) / fh, (cy - m["anchor_px"][1]) / fh)
        return a["mass"]

    def decoded_bytes(self):
        return sum(a["Q"].nbytes + a["alpha"].nbytes + a["shadow"].nbytes for a in self.assets.values())

    def by_filter(self, **kw):
        out = []
        for aid in self.ids:
            m = self.assets[aid]["meta"]
            if all((m.get(k) in v) if isinstance(v, (list, tuple, set)) else m.get(k) == v for k, v in kw.items()):
                out.append(aid)
        return out

    def _level(self, aid, target_h):
        """Smallest mip level (successive 2x INTER_AREA reductions) still >= target height."""
        a = self.assets[aid]
        mips = a.setdefault("mips", [(1.0, a["Q"], a["alpha"], a["shadow"])])
        while mips[-1][0] * 0.5 * a["meta"]["figure_height_px"] >= target_h and min(mips[-1][2].shape) > 8:
            s, Q, al, sh = mips[-1]
            H, W = al.shape
            nh, nw = max(1, H // 2), max(1, W // 2)
            Qn = np.concatenate([cv2.resize(Q[..., :4], (nw, nh), interpolation=cv2.INTER_AREA).reshape(nh, nw, 4),
                                 cv2.resize(Q[..., 4], (nw, nh), interpolation=cv2.INTER_AREA).reshape(nh, nw, 1)], -1)
            mips.append((s * nh / H, Qn, cv2.resize(al, (nw, nh), interpolation=cv2.INTER_AREA),
                         cv2.resize(sh, (nw, nh), interpolation=cv2.INTER_AREA)))
        for lv in reversed(mips):
            if lv[0] * a["meta"]["figure_height_px"] >= target_h:
                return lv
        return mips[0]

    def sprite(self, aid, height_px, quant=2):
        """Return dict(Q, alpha, shadow, anchor) for a figure of `height_px` projected height.

        Height is quantized to 1/quant px; anchor is the feet point in sprite pixels.
        Resampling starts from the nearest mip level at or above the target size.
        """
        hq = max(1, int(round(height_px * quant)))
        key = (aid, hq)
        hit = self.cache.get(key)
        if hit is not None:
            self.cache.move_to_end(key)
            self.hits += 1
            return hit
        self.misses += 1
        a = self.assets[aid]
        m = a["meta"]
        H0, W0 = a["alpha"].shape
        lv_s, Qm, alm, shm = self._level(aid, hq / quant)
        H, W = alm.shape
        scale = (hq / quant) / (m["figure_height_px"] * lv_s)
        nh, nw = max(1, int(round(H0 * (hq / quant) / m["figure_height_px"]))), max(1, int(round(W0 * (hq / quant) / m["figure_height_px"])))
        interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        # cv2.resize handles at most 4 channels per call
        Q = np.concatenate([cv2.resize(Qm[..., :4], (nw, nh), interpolation=interp).reshape(nh, nw, 4),
                            cv2.resize(Qm[..., 4], (nw, nh), interpolation=interp).reshape(nh, nw, 1)], -1)
        al = cv2.resize(alm, (nw, nh), interpolation=interp)
        sh = cv2.resize(shm, (nw, nh), interpolation=interp)
        al = np.clip(al, 0, 1)
        # keep premultiplication valid after (cubic) resampling: no colour without coverage
        Q = np.clip(Q, 0, None) * (al > 1e-3)[..., None]
        al = np.where(al > 1e-3, al, 0.0).astype(np.float32)
        sh = np.clip(sh, 0, 1)
        sx, sy = nw / W0, nh / H0
        res = dict(Q=Q, alpha=al, shadow=sh,
                   anchor=(m["anchor_px"][0] * sx, m["anchor_px"][1] * sy))
        nbytes = Q.nbytes + al.nbytes + sh.nbytes
        self.cache[key] = res
        self.cache_used += nbytes
        while self.cache_used > self.cache_bytes and self.cache:
            _, old = self.cache.popitem(last=False)
            self.cache_used -= old["Q"].nbytes + old["alpha"].nbytes + old["shadow"].nbytes
        return res
