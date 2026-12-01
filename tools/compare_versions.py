"""Side-by-side boards and region statistics: approved target vs two of our renders.

Usage:
  .venv/bin/python tools/compare_versions.py --a evidence/stage12_user_review/v4_pair_01 \
      --b evidence/stage12_user_review/v5_pair_01 --pair pair_01 --out evidence/stage12_user_review/pair_01

Writes <out>_full.png (target | a | b), <out>_<window>.png close-ups at 3x for the eyes,
nose/mouth, beard/chin, cheek, jacket/shirt and tie windows (canvas framing is shared),
and <out>_stats.json with tools/detail_stats.py and fine-structure agreement numbers.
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

from detail_stats import compare  # noqa: E402
from crowd_art.color import LUMA, srgb8_to_linear  # noqa: E402

WINDOWS = {  # target-canvas pixels (1122 x 1402); both calibration pairs share the framing
    "eyes": (330, 460, 790, 620), "nose_mouth": (400, 600, 720, 860), "chin": (420, 760, 700, 920),
    "cheek": (300, 600, 460, 760), "garment": (150, 860, 450, 1060), "tie": (470, 920, 640, 1120),
}


def fine_agreement(job):
    """Correlation of band-pass detail (sigma 1.5-6 px) between our tone target T and the render."""
    proj = json.loads((Path(job) / "project.json").read_text())
    T = cv2.resize(np.load(Path(job) / "analysis/target.npz")["T_rel"], (1122, 1402), interpolation=cv2.INTER_CUBIC)
    im = np.asarray(Image.open(Path(job) / "artwork.png").convert("RGB").resize((1122, 1402), Image.LANCZOS))
    Y = ((srgb8_to_linear(im) @ LUMA) / (srgb8_to_linear(np.array([239, 231, 221])) @ LUMA)).astype(np.float32)
    bp = lambda x: cv2.GaussianBlur(x, (0, 0), 1.5) - cv2.GaussianBlur(x, (0, 0), 6.0)
    f = proj["features"]
    iod = f["iod_canvas"]
    mid = (np.array(f["eye_left"]) + np.array(f["eye_right"])) / 2
    mo = np.array(f["mouth_est"])
    out = {}
    for k, (x0, y0, x1, y1) in {"eyes": (mid[0] - 1.05 * iod, mid[1] - 0.55 * iod, mid[0] + 1.05 * iod, mid[1] + 0.4 * iod),
                                 "nose_mouth": (mo[0] - 0.75 * iod, mo[1] - 0.75 * iod, mo[0] + 0.75 * iod, mo[1] + 0.45 * iod)}.items():
        s = (slice(int(y0 * 1402), int(y1 * 1402)), slice(int(x0 * 1402), int(x1 * 1402)))
        out[k] = round(float(np.corrcoef(bp(T)[s].ravel(), bp(Y)[s].ravel())[0, 1]), 3)
    return out


def row(images, gap=10):
    W = sum(i.width for i in images) + gap * (len(images) - 1)
    c = Image.new("RGB", (W, images[0].height), "white")
    x = 0
    for i in images:
        c.paste(i, (x, 0))
        x += i.width + gap
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--pair", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    tgt = Image.open(ROOT / f"references/{args.pair}/target.png").convert("RGB")
    ims = [tgt] + [Image.open(Path(p) / "artwork.png").convert("RGB").resize(tgt.size, Image.LANCZOS) for p in (args.a, args.b)]
    full = row(ims)
    full.resize((full.width // 2, full.height // 2), Image.LANCZOS).save(f"{args.out}_full.png")
    for name, box in WINDOWS.items():
        if name == "tie" and args.pair != "pair_01":
            continue
        crops = [i.crop(box) for i in ims]
        crops = [c.resize((c.width * 3, c.height * 3), Image.LANCZOS) for c in crops]
        row(crops).save(f"{args.out}_{name}.png")
    stats = dict(order=["approved target", args.a, args.b],
                 a=compare(Path(args.a) / "artwork.png", args.pair), b=compare(Path(args.b) / "artwork.png", args.pair),
                 fine_structure_corr_T_vs_render=dict(a=fine_agreement(args.a), b=fine_agreement(args.b)))
    Path(f"{args.out}_stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats["fine_structure_corr_T_vs_render"]))


if __name__ == "__main__":
    main()
