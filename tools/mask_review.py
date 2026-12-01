"""Mask review sheet: subject outline (magenta) and part tints over the framed source.

Usage:
  .venv/bin/python tools/mask_review.py --out sheet.png [--segmenter auto|classical] IMAGE [IMAGE ...]
Tints: face/neck yellow, hair blue, clothing green, garment accent red. Prints the
segmenter used and the timing per image (first run of a photo includes the networks;
later runs read the per-photo cache).
"""
import argparse
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.source import analyze  # noqa: E402
from crowd_art.color import linear_to_srgb  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

TINTS = (("face", (255, 200, 0)), ("hair", (0, 110, 255)), ("clothing", (0, 210, 110)), ("accent", (255, 0, 0)))


def sheet(images, segmenter, height=420, analysis_long=1024):
    preset = StylePreset.load(ROOT / "crowd_art/style/presets/people_v5_frozen.json")
    tiles = []
    for p in images:
        t = time.time()
        sa, f = analyze(p, preset, {"analysis_long": analysis_long, "segmenter": segmenter})
        dt = time.time() - t
        rgb = (linear_to_srgb(f["rgb_lin"]) * 255).astype(np.uint8)
        im = rgb.copy()
        for k, col in TINTS:
            if k in f:
                m = np.asarray(f[k]).astype(bool)
                im[m] = (0.55 * im[m] + 0.45 * np.array(col)).astype(np.uint8)
        cnts, _ = cv2.findContours(np.asarray(f["subject"]).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(im, cnts, -1, (255, 0, 255), 2)
        pair = np.concatenate([rgb, np.full((rgb.shape[0], 6, 3), 255, np.uint8), im], 1)
        T = Image.fromarray(pair)
        tiles.append(T.resize((int(T.width * height / T.height), height), Image.LANCZOS))
        print(f"{Path(p).name:28s} {sa.masks_provenance.get('subject')}  {dt:5.1f}s", flush=True)
    W = sum(t.width + 12 for t in tiles)
    B = Image.new("RGB", (W, height), "white")
    x = 0
    for t in tiles:
        B.paste(t, (x, 0))
        x += t.width + 12
    return B


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--segmenter", default="auto", choices=["auto", "classical"])
    ap.add_argument("images", nargs="+")
    a = ap.parse_args()
    sheet(a.images, a.segmenter).save(a.out)


if __name__ == "__main__":
    main()
