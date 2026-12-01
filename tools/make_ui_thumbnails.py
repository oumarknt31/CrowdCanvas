"""Stage 20: build the small style-card thumbnails shipped with the desktop app.

Usage: .venv/bin/python tools/make_ui_thumbnails.py [--photo "references/People Motif Style/pair_01/input.jpg"]
                                                   [--work .tmp/ui_thumbs] [--no-optimize]

Renders the same photo once in each of the three main styles with the engine
(crowd_art.pipeline.run_project, the normal path), crops a head-and-shoulders
window around the detected eyes, and writes crowd_art/ui/assets/style_<name>.jpg
(about 280 x 350 px, ~40 kB each) plus style_<name>_detail.jpg, a close-up of the
eye rendered from the saved scene at 1700 px so the motifs themselves are visible on
the style cards (220 x 264 px). Run once; the app only reads the JPEGs.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from crowd_art.cli.__main__ import STYLES  # noqa: E402
from crowd_art.pipeline import run_project  # noqa: E402

MAIN = ("people", "butterflies", "pin_nails", "aerial")
TW, TH = 280, 350


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--photo", default="references/People Motif Style/pair_01/input.jpg")
    ap.add_argument("--work", default=".tmp/ui_thumbs")
    ap.add_argument("--no-optimize", action="store_true")
    ap.add_argument("--only", nargs="+", default=None, help="styles to (re)build, e.g. --only aerial")
    a = ap.parse_args()
    out_dir = ROOT / "crowd_art/ui/assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in (a.only or MAIN):
        st = STYLES[name]
        job = ROOT / a.work / name
        if not (job / "project.json").exists():
            run_project(str(ROOT / a.photo), str(job), dict(style=name, optimize=not a.no_optimize),
                        str(ROOT / st["preset"]), str(ROOT / st["atlas"]), str(ROOT / st["lut"]), log=print)
        art = Image.open(job / "artwork.png").convert("RGB")
        W, H = art.size
        L = max(W, H)
        f = json.loads((job / "analysis/analysis.json").read_text())["features"]
        cx = 0.5 * (f["eye_left"][0] + f["eye_right"][0]) * L
        cy = 0.5 * (f["eye_left"][1] + f["eye_right"][1]) * L
        iod = f.get("iod_canvas", 0.14) * L
        h = min(H, 5.2 * iod)                       # forehead to shoulders
        w = h * TW / TH
        x0 = float(np.clip(cx - w / 2, 0, W - w))
        y0 = float(np.clip(cy - 0.40 * h, 0, H - h))
        crop = art.crop((int(x0), int(y0), int(x0 + w), int(y0 + h))).resize((TW, TH), Image.LANCZOS)
        p = out_dir / f"style_{name}.jpg"
        crop.save(p, quality=86, optimize=True, progressive=True)
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size / 1024:.0f} kB")
        # motif close-up: the eye and cheek at 1700 px long edge (figures ~10-20 px tall)
        from crowd_art.pipeline import _checked_project
        from crowd_art.rendering.compositor import ViewRenderer
        _, scene, preset, atlas = _checked_project(job / "project.json")
        DL, DW, DH = 1700, 220, 264
        ex, ey = f["eye_left"][0] + 0.02, f["eye_left"][1] + 0.03
        x0, y0 = int(ex * DL - DW / 2), int(ey * DL - DH / 2)
        img = ViewRenderer(scene, preset, atlas).render_srgb8(DL, (x0, y0, x0 + DW, y0 + DH))
        p = out_dir / f"style_{name}_detail.jpg"
        Image.fromarray(img).save(p, quality=88, optimize=True, progressive=True)
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size / 1024:.0f} kB")


if __name__ == "__main__":
    main()
