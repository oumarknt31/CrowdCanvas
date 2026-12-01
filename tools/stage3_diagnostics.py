"""Stage 3 diagnostics: framing overlay, masks, gamma view, target fields.

Usage:
  .venv/bin/python tools/stage3_diagnostics.py --out evidence/stage3 [--preset PATH]

The panels are diagnostics only. They are NOT inputs to the renderer.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.source import analyze, save_analysis  # noqa: E402
from crowd_art.color import linear_to_srgb, apply_gamma  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

PAIRS = {"pair_01": "references/pair_01/input.jpg", "pair_02": "references/pair_02/input.jpg"}


def to8(x):
    return (np.clip(x, 0, 1) * 255).astype(np.uint8)


def label(img, text):
    from PIL import ImageDraw
    im = Image.fromarray(img if img.ndim == 3 else np.stack([img] * 3, -1))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 8 * len(text) + 8, 16], fill=(255, 255, 255))
    d.text((4, 2), text, fill=(0, 0, 0))
    return np.asarray(im)


def panels(sa, f, target=None):
    rgb = to8(linear_to_srgb(f["rgb_lin"]))
    ov = rgb.astype(np.float32).copy()
    cols = dict(face=(0, 255, 0), hair=(255, 0, 0), clothing=(0, 80, 255), accent=(255, 255, 0))
    for k, c in cols.items():
        if k in f:
            m = f[k].astype(bool)
            ov[m] = 0.5 * ov[m] + 0.5 * np.array(c)
    ov[~f["subject"]] *= 0.35
    ov = ov.astype(np.uint8)
    for k in ("eye_left", "eye_right", "nose_est", "mouth_est", "chin_est"):
        if k in sa.features:
            x, y = (np.array(sa.features[k]) * max(f["Y"].shape)).astype(int)
            ov[max(0, y - 3):y + 4, max(0, x - 3):x + 4] = (255, 0, 255)
    out = [label(rgb, "framed source (diagnostic only)"), label(ov, "masks: face/hair/cloth/accent")]
    for g in (0.6, 1.0, 1.6):
        out.append(label(to8(linear_to_srgb(apply_gamma(f["Y"], g))), f"gamma {g}"))
    if "importance" in f:
        imp = f["importance"] / f["importance"].max()
        out.append(label(to8(np.stack([imp] * 3, -1)), "importance W"))
    if "r_face" in f:
        r = np.clip(f["r_face"] / 2, 0, 1) * f["face"]
        out.append(label(to8(np.stack([r] * 3, -1)), "face Y / local illum"))
    if target is not None:
        out += target
    return out


def grid(imgs, ncol=4):
    h, w = imgs[0].shape[:2]
    rows = []
    for i in range(0, len(imgs), ncol):
        row = imgs[i:i + ncol]
        row = [im if im.ndim == 3 else np.stack([im] * 3, -1) for im in row]
        row += [np.full((h, w, 3), 255, np.uint8)] * (ncol - len(row))
        rows.append(np.concatenate(row, 1))
    return np.concatenate(rows, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evidence/stage3")
    ap.add_argument("--preset", default="crowd_art/style/presets/people_v0_uncalibrated.json")
    ap.add_argument("--annotations", default="annotations")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    preset = StylePreset.load(ROOT / args.preset)
    summary = {}
    for pid, p in PAIRS.items():
        annp = ROOT / args.annotations / f"{pid}_source.json"
        sa, f = analyze(ROOT / p, preset, {"analysis_long": 640}, annp if annp.exists() else None)
        save_analysis(sa, f, out / pid)
        target_panels = None
        try:
            from crowd_art.analysis.target import make_target, target_panels as tp
            tgt = make_target(sa, f, preset, {})
            target_panels = tp(tgt)
        except (ImportError, NotImplementedError, KeyError):
            pass
        g = grid(panels(sa, f, target_panels))
        Image.fromarray(g).save(out / f"{pid}_diagnostics.png")
        summary[pid] = dict(features=sa.features, provenance=sa.masks_provenance,
                            framing={k: sa.framing[k] for k in ("scale_canvas_per_src_px", "iod_src_px", "rotation")},
                            area_fraction={k: float(np.mean(f[k])) for k in ("subject", "face", "hair", "clothing", "accent") if k in f})
    (out / "analysis_summary.json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
