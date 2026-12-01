"""Distance of a render to the approved goal image, region by region (both calibration pairs).

Usage:
  .venv/bin/python tools/goal_score.py RENDER_DIR_PAIR01 RENDER_DIR_PAIR02 [--json out.json]

For every annotated target region (hair, face, eyes, mouth, neck/collar, tie, jacket/shirt)
it measures on the goal and on our render (resized to the goal's size; canvas framing is
shared):
  coverage      share of figure pixels (reference_stats.classify_pixels)
  dark / light  share of figure pixels with luma < 70 / > 190 (how tone is made: dark marks
                on paper, or dense light figures)
  tone p10/p50/p90, fine_contrast, ink_b, black_share, colour_share (tools/detail_stats.py)
  bp_corr       correlation of band-passed luminance (1.2-4 px) goal vs render: shared fine
                structure (limited by the goal's own small geometric differences)
and a weighted distance (lower is better). Heuristic statistics for development, not a
perceptual or accuracy score.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from crowd_art.color import LUMA, srgb8_to_linear  # noqa: E402
from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.evaluation.metrics import poly_mask  # noqa: E402
import detail_stats as ds  # noqa: E402

# metric -> (weight, scale): distance term = weight * |goal - ours| / scale
TERMS = {"coverage": (1.0, 0.1), "light": (1.0, 0.1), "dark": (1.0, 0.1), "tone_p10": (1.0, 0.05),
         "tone_p50": (1.5, 0.05), "tone_p90": (1.0, 0.05), "fine_contrast": (0.7, 0.02), "ink_b": (0.5, 3.0),
         "black_share": (0.5, 0.1), "colour_share": (0.5, 0.05), "bp_corr": (1.0, 0.1)}


def _bandpass(rgb8):
    Y = srgb8_to_linear(rgb8) @ LUMA
    return cv2.GaussianBlur(Y, (0, 0), 1.2) - cv2.GaussianBlur(Y, (0, 0), 4.0)


def score_pair(render_png, pair):
    ann = json.loads((ROOT / f"annotations/{pair}_target.json").read_text())
    tgt = np.asarray(Image.open(ROOT / ann["image"]).convert("RGB"))
    ren = np.asarray(Image.open(render_png).convert("RGB").resize((tgt.shape[1], tgt.shape[0]), Image.LANCZOS))
    polys = {}
    for k, pts in ann["polygons"].items():
        polys.setdefault(k.replace("_right", ""), []).append(pts)
    out = {}
    stats = {}
    for who, img in (("goal", tgt), ("ours", ren)):
        paper, _ = rs.corner_paper_estimate(img)
        _, _, fm = rs.classify_pixels(img, paper)
        luma = img.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        st = ds.region_stats(img, polys, paper)
        for reg, plist in polys.items():
            m = np.zeros(img.shape[:2], bool)
            for p in plist:
                m |= poly_mask(img.shape, p)
            f = m & fm
            st[reg].update(coverage=float(f.sum() / max(m.sum(), 1)),
                           dark=float((luma[f] < 70).mean()) if f.any() else 0.0,
                           light=float((luma[f] > 190).mean()) if f.any() else 0.0)
        stats[who] = st
    bg, br = _bandpass(tgt), _bandpass(ren)
    total = 0.0
    for reg, plist in polys.items():
        m = np.zeros(tgt.shape[:2], bool)
        for p in plist:
            m |= poly_mask(tgt.shape, p)
        c = float(np.corrcoef(bg[m], br[m])[0, 1]) if m.sum() > 50 else 0.0
        g, o = stats["goal"][reg], stats["ours"][reg]
        g["bp_corr"], o["bp_corr"] = 1.0, c
        d = sum(w * abs(g[k] - o[k]) / s for k, (w, s) in TERMS.items())
        out[reg] = dict(goal={k: g[k] for k in TERMS}, ours={k: o[k] for k in TERMS}, distance=d)
        total += d
    return dict(regions=out, distance=total / max(len(out), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pair01")
    ap.add_argument("pair02")
    ap.add_argument("--json")
    a = ap.parse_args()
    res = {}
    for pair, d in (("pair_01", a.pair01), ("pair_02", a.pair02)):
        png = Path(d) / "artwork.png" if Path(d).is_dir() else Path(d)
        res[pair] = score_pair(png, pair)
        print(f"== {pair}  distance {res[pair]['distance']:.2f}")
        keys = list(TERMS)
        print("region       " + " ".join(f"{k[:9]:>13}" for k in keys) + "   dist")
        for reg, r in res[pair]["regions"].items():
            print(f"{reg:12s} " + " ".join(f"{r['goal'][k]:5.2f}/{r['ours'][k]:<6.2f}" for k in keys) + f" {r['distance']:5.1f}")
    res["total"] = res["pair_01"]["distance"] + res["pair_02"]["distance"]
    print(f"TOTAL distance {res['total']:.2f}  (goal/ours per cell; lower distance is better)")
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
