"""Stage 23 evaluation boards for the aerial style.

  .venv/bin/python tools/aerial_eval.py OUT_DIR [--preset P] [--atlas A] [--photos ...] [--zoom-long 4200]

For each photo: a full run (CLI path), then a board with the photo, the artwork, and a 3x close-up of the
eyes and mouth from a 4200 px export, the way the user inspects work. Also writes contact sheets and a
summary JSON (figure counts, timing).
"""
import argparse
import json
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crowd_art.pipeline import export_project, run_project  # noqa: E402

DEFAULT_PHOTOS = [*(str(p) for p in sorted((ROOT / "references/fresh").glob("*.jpg"))),
                  str(Path.home() / "Downloads/IMG_2807.JPG"), str(Path.home() / "Downloads/Harry Kane.webp")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--preset", default=str(ROOT / "crowd_art/style/presets/aerial_v5_frozen.json"))
    ap.add_argument("--atlas", default=str(ROOT / "assets_runtime/aerial_atlas_v1"))
    ap.add_argument("--photos", nargs="+", default=DEFAULT_PHOTOS)
    ap.add_argument("--zoom-long", type=int, default=4200)
    ap.add_argument("--seed", type=int, default=104729)
    ap.add_argument("--set", nargs="*", default=[], help="settings overrides key=value (float)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    settings = dict(seed=a.seed)
    for kv in a.set:
        k, v = kv.split("=")
        settings[k] = float(v)
    summary = []
    thumbs = []
    for ph in a.photos:
        if not Path(ph).exists():
            print("missing", ph)
            continue
        name = Path(ph).stem.replace(" ", "_")
        d = out / name
        t = time.time()
        r = run_project(ph, d, settings, a.preset, a.atlas, None, log=lambda *x: None)
        secs = time.time() - t
        proj = r["project"]
        big = d / "zoom.png"
        export_project(d / "project.json", big, a.zoom_long)
        art = Image.open(d / "artwork.png").convert("RGB")
        Z = Image.open(big).convert("RGB")
        f = proj["features"]
        boards = [Image.open(ph).convert("RGB"), art]
        if "eye_left" in f:
            L = Z.width
            iod = f["iod_canvas"] * L
            cx = (f["eye_left"][0] + f["eye_right"][0]) / 2 * L
            cy = (f["eye_left"][1] + f["eye_right"][1]) / 2 * L
            boards.append(Z.crop((int(cx - 1.25 * iod), int(cy - 0.55 * iod), int(cx + 1.25 * iod), int(cy + 0.75 * iod))))
            mx, my = f["mouth_est"][0] * L, f["mouth_est"][1] * L
            boards.append(Z.crop((int(mx - 0.9 * iod), int(my - 0.5 * iod), int(mx + 0.9 * iod), int(my + 0.5 * iod))))
        H = 700
        tiles = []
        for b in boards:
            b = b.copy()
            b.thumbnail((10 ** 5, H)) if b.height > H else None
            if b.height != H:
                b = b.resize((int(b.width * H / b.height), H), Image.LANCZOS)
            tiles.append(b)
        W = sum(t.width for t in tiles) + 10 * (len(tiles) - 1)
        S = Image.new("RGB", (W, H + 34), "white")
        x = 0
        for t in tiles:
            S.paste(t, (x, 34))
            x += t.width + 10
        ImageDraw.Draw(S).text((8, 10), f"{name}: {proj['n_figures']} figures, {secs:.1f} s", fill=(0, 0, 0))
        S.save(out / f"board_{name}.jpg", quality=88)
        big.unlink()
        th = art.copy()
        th.thumbnail((600, 600))
        thumbs.append(th)
        summary.append(dict(photo=Path(ph).name, n_figures=proj["n_figures"], seconds=round(secs, 1),
                            scene_hash=proj["scene_hash"], provenance=r["scene"].provenance.get("lip_accent")))
        print(name, proj["n_figures"], f"{secs:.1f}s", flush=True)
    cols = 4
    rows = (len(thumbs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * 600, rows * 600), "white")
    for i, t in enumerate(thumbs):
        sheet.paste(t, ((i % cols) * 600, (i // cols) * 600))
    sheet.save(out / "contact_sheet.jpg", quality=88)
    (out / "summary.json").write_text(json.dumps(dict(preset=a.preset, atlas=a.atlas, settings=settings, runs=summary), indent=1))


if __name__ == "__main__":
    main()
