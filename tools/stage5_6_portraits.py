"""Stages 5-6: placement-only vs render-optimised portraits for the calibration pairs.

Usage:
  .venv/bin/python tools/stage5_6_portraits.py --preset crowd_art/style/presets/people_v1_dev.json \
      --out evidence/stage5_6 [--pairs pair_01 pair_02] [--opt-iterations 10]

Outputs per pair: full renders (placement-only and optimised) at 1402 px and
2804 px from the SAME scene, standard close-ups beside the approved target at
the same canvas window, per-region/per-scale tone errors, approved-target A/B
statistics inside the target polygons, optimiser trace, timing and memory.
"""
import argparse
import json
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.source import analyze  # noqa: E402
from crowd_art.analysis.target import make_target  # noqa: E402
from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.color import LUMA  # noqa: E402
from crowd_art.evaluation.metrics import ab_region_stats, region_masks, region_tone_errors, style_stats  # noqa: E402
from crowd_art.optimization.optimizer import optimize_scene  # noqa: E402
from crowd_art.rendering.compositor import render_scene, ids_to_color  # noqa: E402
from crowd_art.sampling.placement import CoverageLUT, initialize_scene  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

PAIRS = {"pair_01": "references/pair_01", "pair_02": "references/pair_02"}


def windows(features):
    el, er = np.array(features["eye_left"]), np.array(features["eye_right"])
    mid = (el + er) / 2
    iod = features["iod_canvas"]
    mouth = np.array(features["mouth_est"])
    chin = np.array(features["chin_est"])
    return {
        "eyes_brows": (mid[0] - 1.05 * iod, mid[1] - 0.55 * iod, mid[0] + 1.05 * iod, mid[1] + 0.40 * iod),
        "nose_mouth": (mouth[0] - 0.75 * iod, mouth[1] - 0.75 * iod, mouth[0] + 0.75 * iod, mouth[1] + 0.45 * iod),
        "hair": (mid[0] - 1.0 * iod, mid[1] - 2.0 * iod, mid[0] + 1.0 * iod, mid[1] - 1.05 * iod),
        "clothing": (chin[0] - 1.4 * iod, chin[1] + 0.6 * iod, chin[0] + 0.4 * iod, chin[1] + 1.6 * iod),
        "fringe": (0.03, 0.03, 0.23, 0.15),
    }


def crop(img, w, long_px):
    H = img.shape[0]
    s = H / 1.0 if img.shape[0] >= img.shape[1] else img.shape[1]
    x0, y0, x1, y1 = [int(round(v * s)) for v in w]
    return img[max(0, y0):y1, max(0, x0):x1]


def labeled_row(images, labels, scale=3):
    tiles = []
    for im, lb in zip(images, labels):
        t = Image.fromarray(im).resize((im.shape[1] * scale, im.shape[0] * scale), Image.LANCZOS)
        d = ImageDraw.Draw(t)
        d.rectangle([0, 0, 7 * len(lb) + 8, 14], fill=(255, 255, 255))
        d.text((4, 1), lb, fill=(0, 0, 0))
        tiles.append(np.asarray(t))
    h = max(t.shape[0] for t in tiles)
    tiles = [np.pad(t, ((0, h - t.shape[0]), (0, 6), (0, 0)), constant_values=255) for t in tiles]
    return np.concatenate(tiles, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="crowd_art/style/presets/people_v1_dev.json")
    ap.add_argument("--atlas", default="assets_runtime/people_atlas_v1")
    ap.add_argument("--lut", default="crowd_art/style/calibration/coverage_people_atlas_v1.json")
    ap.add_argument("--out", default="evidence/stage5_6")
    ap.add_argument("--pairs", nargs="+", default=list(PAIRS))
    ap.add_argument("--opt-iterations", type=int, default=None)
    ap.add_argument("--seed", type=int, default=104729)
    ap.add_argument("--analysis-long", type=int, default=1024)
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    preset = StylePreset.load(ROOT / args.preset)
    atlas = Atlas(ROOT / args.atlas)
    lut = CoverageLUT(json.loads((ROOT / args.lut).read_text()))
    summary = {}
    for pid in args.pairs:
        d = out / pid
        d.mkdir(exist_ok=True)
        tracemalloc.start()
        tm = {}
        t = time.time()
        sa, f = analyze(ROOT / PAIRS[pid] / "input.jpg", preset, {"analysis_long": args.analysis_long})
        tgt = make_target(sa, f, preset, {})
        tm["analysis_target_s"] = time.time() - t
        A = max(tgt["raster_size"])
        seeds = dict(layout=args.seed, wardrobe=args.seed + 1, scatter=args.seed + 2)
        t = time.time()
        sc0 = initialize_scene(tgt, preset, atlas, lut, seeds, source_hash=sa.source_hash)
        tm["placement_s"] = time.time() - t
        sc0.save(d / "scene_placement_only.json")
        t = time.time()
        res = optimize_scene(sc0, tgt, preset, atlas, budget={"iterations": args.opt_iterations} if args.opt_iterations else None,
                             seed=args.seed + 3, log=lambda m: print(pid, m, flush=True))
        tm["optimization_s"] = time.time() - t
        sc1 = res["scene"]
        sc1.save(d / "scene_optimized.json")
        (d / "optimization_trace.json").write_text(json.dumps(res["history"], indent=1))
        regs = region_masks(f, tgt, A)
        target_img = np.asarray(Image.open(ROOT / PAIRS[pid] / "target.png").convert("RGB"))
        rec = dict(n_placement=len(sc0.objects), n_optimized=len(sc1.objects), termination=res["termination"],
                   accepted=res["accepted"], tried=res["tried"], scene_hash_optimized=sc1.canonical_hash(),
                   preset_id=preset.preset_id, preset_hash=preset.content_hash(), atlas_hash=atlas.atlas_hash,
                   lut_id=lut.data["lut_id"], seeds=seeds, source_hash=sa.source_hash)
        renders = {}
        for name, sc in (("placement_only", sc0), ("optimized", sc1)):
            rY = render_scene(sc, preset, atlas, A)
            Y = rY["rgb"] @ LUMA
            rec[f"tone_errors_{name}"] = region_tone_errors(Y, tgt, regs, A)
            t = time.time()
            r = render_scene(sc, preset, atlas, 1402, want_ids=(name == "optimized"))
            tm[f"render_1402_{name}_s"] = time.time() - t
            Image.fromarray(r["srgb8"]).save(d / f"artwork_{name}_1402.png")
            renders[name] = r["srgb8"]
            if name == "optimized":
                Image.fromarray(ids_to_color(r["ids"])).save(d / "debug_object_ids_1402.png")
                t = time.time()
                r2 = render_scene(sc, preset, atlas, 2804, tile=1024)
                tm["render_2804_tiled_s"] = time.time() - t
                Image.fromarray(r2["srgb8"]).save(d / "artwork_optimized_2804_same_scene.png")
                rec["style_stats_render"] = style_stats(r["srgb8"])
                rec["ab_vs_approved_target"] = ab_region_stats(r["srgb8"], target_img, ROOT / f"annotations/{pid}_target.json")
        rec["style_stats_target"] = style_stats(target_img)
        # close-ups: approved target | placement-only | optimised, same canvas window
        rows = []
        for wname, w in windows(sa.features).items():
            ims = [crop(target_img, w, 1402), crop(renders["placement_only"], w, 1402), crop(renders["optimized"], w, 1402)]
            hmin = min(i.shape[0] for i in ims)
            wmin = min(i.shape[1] for i in ims)
            ims = [i[:hmin, :wmin] for i in ims]
            rows.append(labeled_row(ims, [f"approved target: {wname}", "ours: placement only", "ours: render-optimised"]))
            Image.fromarray(rows[-1]).save(d / f"closeup_{wname}.png")
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        rec["timing_s"] = tm
        rec["peak_python_heap_MB"] = peak / 2 ** 20
        (d / "report.json").write_text(json.dumps(rec, indent=1))
        # side-by-side full view
        sbs = np.concatenate([np.asarray(Image.fromarray(target_img).resize((561, 701), Image.LANCZOS)),
                              np.full((701, 8, 3), 255, np.uint8),
                              np.asarray(Image.fromarray(renders["placement_only"]).resize((561, 701), Image.LANCZOS)),
                              np.full((701, 8, 3), 255, np.uint8),
                              np.asarray(Image.fromarray(renders["optimized"]).resize((561, 701), Image.LANCZOS))], 1)
        Image.fromarray(sbs).save(d / "ab_target_placement_optimized.png")
        summary[pid] = dict(fg_mae_s007_placement=rec["tone_errors_placement_only"]["foreground_all"]["mae_sigma0.007"],
                            fg_mae_s007_optimized=rec["tone_errors_optimized"]["foreground_all"]["mae_sigma0.007"],
                            n=rec["n_optimized"], timing=tm)
        print(pid, json.dumps(summary[pid]), flush=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
