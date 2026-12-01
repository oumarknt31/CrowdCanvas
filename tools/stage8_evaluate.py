"""Stage 8: evaluate the FROZEN preset on a benchmark split.

Usage:
  .venv/bin/python tools/stage8_evaluate.py --split development --out evidence/stage8
  .venv/bin/python tools/stage8_evaluate.py --split heldout --out evidence/stage8

Reads the frozen preset/threshold record (evidence/stage7/FROZEN.json) and
refuses to run if the preset, atlas or lookup hashes differ from it. Every
input in the split is processed in the fully automatic workflow (no manual
edits); failures and rejections stay in the denominator.
"""
import argparse
import json
import sys
import time
import traceback
import tracemalloc
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.color import LUMA  # noqa: E402
from crowd_art.evaluation.metrics import region_masks, region_tone_errors, style_stats  # noqa: E402
from crowd_art.pipeline import load_atlas, run_project  # noqa: E402
from crowd_art.rendering.compositor import render_scene  # noqa: E402
from crowd_art.schemas import EvaluationReport, StylePreset, sha256_file  # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
from stage5_6_portraits import crop, windows  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", required=True, choices=["development", "heldout"])
    ap.add_argument("--out", default="evidence/stage8")
    ap.add_argument("--frozen", default="evidence/stage7/FROZEN.json")
    args = ap.parse_args()
    fz = json.loads((ROOT / args.frozen).read_text())
    preset_path = ROOT / fz["preset"]
    atlas_path = ROOT / fz["atlas"]
    lut_path = ROOT / fz["lut"]
    if sha256_file(preset_path) != fz["preset_file_sha256"] or sha256_file(lut_path) != fz["lut_file_sha256"]:
        raise SystemExit("frozen preset or lookup changed since freezing; refusing to evaluate")
    preset = StylePreset.load(preset_path)
    atlas = load_atlas(atlas_path)
    if atlas.atlas_hash != fz["atlas_hash"]:
        raise SystemExit("atlas changed since freezing; refusing to evaluate")
    TH = fz["thresholds"]
    man = json.loads((ROOT / f"benchmarks/{args.split}/manifest.json").read_text())
    out = ROOT / args.out / args.split
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    thumbs = []
    for item in man["items"]:
        src = ROOT / f"benchmarks/{args.split}" / item["file"]
        d = out / Path(item["file"]).stem
        rec = dict(input=item["file"], title=item["title"], license=item["license"], source_sha256=item["sha256"])
        failures = []
        tracemalloc.start()
        t0 = time.time()
        try:
            res = run_project(src, d, dict(seed=fz["seed"]), str(preset_path), str(atlas_path), str(lut_path), log=lambda m: None)
            proj = res["project"]
            A = max(res["target"]["raster_size"])
            rY = render_scene(res["scene"], preset, atlas, A)
            Y = rY["rgb"] @ LUMA
            regs = region_masks(res["fields"], res["target"], A)
            te = region_tone_errors(Y, res["target"], regs, A)
            st = style_stats(res["render"]["srgb8"])
            sa = res["analysis"]
            rec.update(mode=sa.mode, eye_source=sa.features.get("eye_source"), n_figures=proj["n_figures"],
                       masks=sa.masks_provenance, tone_errors=te, style=st, scene_hash=proj["scene_hash"],
                       accent_detected=sa.features.get("accent_srgb8") is not None)
            # automatic checks against thresholds frozen BEFORE this evaluation
            if sa.mode != "portrait":
                failures.append("no face detected: general mode used (portrait support not demonstrated)")
            elif sa.features.get("eye_source") != "haar_detected":
                failures.append("eyes not detected; framing from face-box ratio estimate")
            fg = te["foreground_all"]["mae_sigma0.007"]
            if fg > TH["foreground_tone_mae_sigma0.007_max"]:
                failures.append(f"foreground tone MAE {fg:.3f} > {TH['foreground_tone_mae_sigma0.007_max']}")
            if "face" in te and te["face"]["mae_sigma0.007"] > TH["face_tone_mae_sigma0.007_max"]:
                failures.append(f"face tone MAE {te['face']['mae_sigma0.007']:.3f} > {TH['face_tone_mae_sigma0.007_max']}")
            pc = np.array(st["paper_corner_median"])
            if np.abs(pc - np.array(TH["paper_srgb8"])).max() > TH["paper_tolerance_srgb8"]:
                failures.append(f"corner paper {pc.tolist()} outside tolerance")
            if st["isolated_h_median_over_long"] and abs(st["isolated_h_median_over_long"] / TH["fringe_height"] - 1) > TH["fringe_height_rel_tol"]:
                failures.append("fringe figure height outside tolerance")
            if st["shadow_angle_median"] is not None and abs(st["shadow_angle_median"] - TH["shadow_angle_deg"]) > TH["shadow_angle_tol_deg"]:
                failures.append("shadow direction outside tolerance")
            # close-ups
            art = res["render"]["srgb8"]
            if sa.mode == "portrait":
                tiles = []
                for wn, w in windows(sa.features).items():
                    c = crop(art, w, 1402)
                    tiles.append(np.asarray(Image.fromarray(c).resize((int(c.shape[1] * 220 / c.shape[0]), 220), Image.LANCZOS)))
                Image.fromarray(np.concatenate(tiles, 1)).save(d / "closeups.png")
            thumbs.append((item["file"], np.asarray(Image.fromarray(art).resize((360, 450), Image.LANCZOS)),
                           np.asarray(Image.open(src).convert("RGB").resize((360, 450), Image.LANCZOS)), failures))
        except Exception as ex:
            failures.append(f"pipeline error: {type(ex).__name__}: {ex}")
            rec["traceback"] = traceback.format_exc()
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        rec.update(seconds=time.time() - t0, peak_python_heap_MB=peak / 2 ** 20, auto_failures=failures,
                   auto_pass=not failures)
        EvaluationReport(report_id=f"{args.split}/{item['file']}", protocol_version="acceptance_v1_automatic_checks",
                         input_id=item["file"], split=args.split, preset_id=preset.preset_id, preset_hash=preset.content_hash(),
                         scene_hash=rec.get("scene_hash", ""), metrics=dict(tone=rec.get("tone_errors"), style=rec.get("style")),
                         technical_checks=dict(auto_failures=failures), human_review="NOT_INDEPENDENTLY_REVIEWED",
                         failures=failures, timing_s=dict(total=rec["seconds"]), peak_memory_mb=rec["peak_python_heap_MB"],
                         notes="Automatic checks only. Agent visual notes are in docs/STAGE_8.md and are not independent review.").save(d / "evaluation_report.json") if d.exists() else None
        rows.append(rec)
        print(item["file"], "PASS" if not failures else "FAIL", failures, f"{rec['seconds']:.0f}s", flush=True)
    (out / "results.json").write_text(json.dumps(rows, indent=1, default=str))
    # contact sheet: source | artwork, with automatic verdict
    from PIL import ImageDraw
    tiles = []
    for name, art, srcim, fails in thumbs:
        t = np.concatenate([srcim, np.full((450, 6, 3), 255, np.uint8), art], 1)
        im = Image.fromarray(t)
        dr = ImageDraw.Draw(im)
        dr.rectangle([0, 0, 360, 16], fill=(255, 255, 255))
        dr.text((4, 2), f"{name}: {'auto-pass' if not fails else 'auto-FAIL: ' + fails[0][:40]}", fill=(0, 0, 0))
        tiles.append(np.asarray(im))
    if tiles:
        rowsimg = [np.concatenate(tiles[i:i + 2] + [np.full_like(tiles[0], 255)] * (2 - len(tiles[i:i + 2])), 1) for i in range(0, len(tiles), 2)]
        Image.fromarray(np.concatenate(rowsimg, 0)).save(out / "contact_sheet.png")
    n = len(rows)
    k = sum(r["auto_pass"] for r in rows)
    summary = dict(split=args.split, n=n, auto_pass=k, auto_fail=n - k,
                   one_sided_95_lower_bound_if_all_pass=(0.05 ** (1 / n)) if k == n and n else None,
                   note="Automatic checks only; small, correlated sample (NASA portraits); not a 99% claim.")
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
