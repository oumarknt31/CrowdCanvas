"""Debug panel for the aerial face drawing (head crop):
photo | drawing map D | keep-out | face mask | hair mask | subject mask   (+ feature chains drawn on D)

  .venv/bin/python tools/aerial_debug_maps.py PHOTO OUT.jpg [--preset P]
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crowd_art.analysis.source import analyze  # noqa: E402
from crowd_art.sampling import aerial as ae  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("out")
    ap.add_argument("--preset", default=str(ROOT / "crowd_art/style/presets/aerial_v4_dev.json"))
    ap.add_argument("--long", type=int, default=1024)
    a = ap.parse_args()
    preset = StylePreset.load(a.preset)
    sa, f = analyze(a.photo, preset, {"analysis_long": a.long, "segmenter": "auto"}, None)
    P = preset.placement["aerial"]
    m = ae.drawing_map(sa, f, P, {}, np.random.default_rng(0))
    A = max(f["Y"].shape)
    iod = sa.features["iod_canvas"] * A
    rgb = np.clip(f["rgb_lin"], 0, 1) ** (1 / 2.2)
    cx, cy = np.mean([sa.features["eye_left"], sa.features["eye_right"]], 0) * A
    box = (int(cx - 1.9 * iod), int(cy - 1.9 * iod), int(cx + 1.9 * iod), int(cy + 2.4 * iod))
    keep = ae._face_debug.get("keep", np.zeros_like(m["D"]))
    tiles = [rgb, 1 - m["D"], 1 - keep, 1 - f.get("face", np.zeros_like(m["D"])).astype(float),
             1 - m["hair"].astype(float), 1 - m["subject"].astype(float)]
    ims = []
    W = 420
    sc = W / (box[2] - box[0])
    for k, t in enumerate(tiles):
        arr = (255 * np.clip(t, 0, 1)).astype(np.uint8)
        im = Image.fromarray(arr).convert("RGB").crop(box)
        im = im.resize((W, int(W * (box[3] - box[1]) / (box[2] - box[0]))))
        if k == 1:
            dr = ImageDraw.Draw(im)
            for ch in m.get("chains", []):
                q = [((x - box[0]) * sc, (y - box[1]) * sc) for x, y in ch["pts"]]
                if len(q) > 1:
                    dr.line(q, fill=(220, 30, 30), width=2)
        ims.append(im)
    S = Image.new("RGB", (sum(i.width for i in ims) + 6 * len(ims), ims[0].height), "white")
    x = 0
    for i in ims:
        S.paste(i, (x, 0))
        x += i.width + 6
    S.save(a.out, quality=90)
    print("chains:", [(c["kind"], len(c["pts"])) for c in m.get("chains", [])])


if __name__ == "__main__":
    main()
