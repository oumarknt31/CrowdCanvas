"""Region detail statistics: our render vs the approved target (same canvas, same polygons).

Usage:
  .venv/bin/python tools/detail_stats.py --render path/artwork.png --pair pair_01 [--json out.json]

Measures, inside each annotated target polygon (canvas framing is shared, so
the same polygons apply to our 4:5 render after resizing it to the target size):
  tone_p10/p50/p90  blurred Y/paper percentiles (sigma 0.007 x canvas), as in Stage 7
  fine_contrast     std of the high-pass Y/paper (Y - Gaussian 2 px): mark crispness
  mark_width_px     median horizontal run length of ink pixels (Y/paper < 0.6):
                    thin vertical streaks give ~2 px, legible figures/blobs give more
  ink_b             mean CIE b* of ink pixels (warmth)
  black_share       share of ink pixels with L* < 22 (near-black marks)
  colour_share      share of ink pixels with chroma > 30 (saturated marks)
  light_fig_share   share of non-paper pixels lighter than L* 75 but not paper-coloured
Heuristic image statistics, not a perceptual or accuracy score.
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

from crowd_art.color import LUMA, srgb8_to_linear  # noqa: E402
from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.evaluation.metrics import poly_mask  # noqa: E402


def _runs(mask):
    """Horizontal run lengths of True pixels."""
    m = np.pad(mask.astype(np.int8), ((0, 0), (1, 1)))
    d = np.diff(m, axis=1)
    starts = np.argwhere(d == 1)
    ends = np.argwhere(d == -1)
    return ends[:, 1] - starts[:, 1]


def region_stats(rgb8, polys, paper):
    PY = float(srgb8_to_linear(paper) @ LUMA)
    Y = srgb8_to_linear(rgb8) @ LUMA / PY
    H = rgb8.shape[0]
    Yb = cv2.GaussianBlur(Y, (0, 0), 0.007 * H)
    hp = Y - cv2.GaussianBlur(Y, (0, 0), 2.0)
    lab = cv2.cvtColor(rgb8, cv2.COLOR_RGB2LAB).astype(np.float32)
    L, a, b = lab[..., 0] / 2.55, lab[..., 1] - 128, lab[..., 2] - 128
    paper_lab = cv2.cvtColor(paper.reshape(1, 1, 3).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)[0, 0]
    dpaper = np.linalg.norm(lab - paper_lab, axis=-1)
    out = {}
    for key, plist in polys.items():
        m = np.zeros(rgb8.shape[:2], bool)
        for pts in plist:
            m |= poly_mask(rgb8.shape, pts)
        ink = m & (Y < 0.6)
        runs = _runs(ink)
        nonpaper = m & (dpaper > 12)
        chroma = np.hypot(a, b)
        out[key] = dict(
            tone_p10=float(np.percentile(Yb[m], 10)), tone_p50=float(np.percentile(Yb[m], 50)),
            tone_p90=float(np.percentile(Yb[m], 90)), fine_contrast=float(hp[m].std()),
            mark_width_px=float(np.median(runs)) if len(runs) else 0.0,
            ink_b=float(b[ink].mean()) if ink.any() else 0.0,
            black_share=float((L[ink] < 22).mean()) if ink.any() else 0.0,
            colour_share=float((chroma[ink] > 30).mean()) if ink.any() else 0.0,
            light_fig_share=float(((L > 75) & nonpaper)[m].sum() / max(nonpaper.sum(), 1)),
        )
    return out


def compare(render_path, pair):
    ann = json.loads((ROOT / f"annotations/{pair}_target.json").read_text())
    tgt = np.asarray(Image.open(ROOT / ann["image"]).convert("RGB"))
    ren = np.asarray(Image.open(render_path).convert("RGB").resize((tgt.shape[1], tgt.shape[0]), Image.LANCZOS))
    polys = {}
    for k, pts in ann["polygons"].items():
        polys.setdefault(k.replace("_right", ""), []).append(pts)
    paper_t, _ = rs.corner_paper_estimate(tgt)
    paper_r, _ = rs.corner_paper_estimate(ren)
    return dict(target=region_stats(tgt, polys, paper_t), render=region_stats(ren, polys, paper_r))


def table(res):
    keys = ["tone_p10", "tone_p50", "fine_contrast", "mark_width_px", "ink_b", "black_share", "colour_share",
            "light_fig_share"]
    lines = ["region        " + " ".join(f"{k[:12]:>14}" for k in keys)]
    for reg in res["target"]:
        t, r = res["target"][reg], res["render"][reg]
        lines.append(f"{reg:13s} " + " ".join(f"{t[k]:6.2f}/{r[k]:<7.2f}" for k in keys))
    return "\n".join(lines) + "\n(target/ours)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", required=True)
    ap.add_argument("--pair", required=True)
    ap.add_argument("--json")
    args = ap.parse_args()
    res = compare(args.render, args.pair)
    print(table(res))
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
