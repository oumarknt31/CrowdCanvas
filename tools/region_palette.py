"""Figure-pixel colour clusters per annotated region (k-means, seeded), target or render.

Usage:
  .venv/bin/python tools/region_palette.py --pair pair_01 [--render path/artwork.png]
Without --render the approved target is measured. Pixel clusters include blending and
shading, so they describe how the marks look, not the swatches that produced them.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.evaluation.metrics import poly_mask  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", required=True)
    ap.add_argument("--render")
    ap.add_argument("--k", type=int, default=8)
    a = ap.parse_args()
    ann = json.loads((ROOT / f"annotations/{a.pair}_target.json").read_text())
    tgt = Image.open(ROOT / ann["image"]).convert("RGB")
    img = np.asarray(Image.open(a.render).convert("RGB").resize(tgt.size, Image.LANCZOS) if a.render else tgt)
    paper, _ = rs.corner_paper_estimate(img)
    _, _, fm = rs.classify_pixels(img, paper)
    polys = {}
    for k, p in ann["polygons"].items():
        polys.setdefault(k.replace("_right", ""), []).append(p)
    for reg, plist in polys.items():
        m = np.zeros(img.shape[:2], bool)
        for p in plist:
            m |= poly_mask(img.shape, p)
        pal = rs.figure_palette(img, m & fm, k=a.k)
        L = [0.299 * d["srgb8"][0] + 0.587 * d["srgb8"][1] + 0.114 * d["srgb8"][2] for d in pal]
        dark = sum(d["share"] for d, l in zip(pal, L) if l < 70)
        light = sum(d["share"] for d, l in zip(pal, L) if l > 190)
        print(f"{reg:12s} fig {fm[m].mean():.2f}  dark<70 {dark:.2f}  light>190 {light:.2f}  ",
              [(tuple(int(c) for c in d["srgb8"]), round(d["share"], 2)) for d in pal])


if __name__ == "__main__":
    main()
