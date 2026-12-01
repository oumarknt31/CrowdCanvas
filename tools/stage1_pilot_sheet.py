"""Stage 1: compare camera candidates against isolated target figures.

Usage:
  .venv/bin/python tools/stage1_pilot_sheet.py --renders .tmp/pilot --out evidence/stage1

For each rendered elevation it packs a pilot atlas, lays out every pilot asset
on paper at the measured fringe height (0.0183 x longest edge at 1402 px), and
places the same number of isolated figure crops from the pair_01 target above
them at identical pixel scale. Also measures our figures with the SAME
isolated-figure statistics used on the target in Stage 0.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.assets.atlas import Atlas, pack_atlas  # noqa: E402
from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.rendering.compositor import render_scene  # noqa: E402
from crowd_art.schemas import MotifInstance, PlacementScene, StylePreset  # noqa: E402
from crowd_art.style.palettes import DEFAULT_GROUPS, sample_palette  # noqa: E402

OUT_LONG = 1402
FIG_H = 0.0183


def target_crops(n, cw=44, ch=56):
    rgb8 = np.asarray(Image.open(ROOT / "references/pair_01/target.png").convert("RGB"))
    paper, _ = rs.corner_paper_estimate(rgb8)
    figs, _ = rs.isolated_figures(rgb8, paper)
    figs = [f for f in figs if 20 <= f["h"] <= 32]
    figs.sort(key=lambda f: (f["y0"], f["x0"]))
    step = max(1, len(figs) // n)
    crops = []
    for f in figs[::step][:n]:
        cx, fy = int(f["cx"]), int(f["feet_y"])
        y0 = fy - 34
        x0 = cx - 14
        c = rgb8[max(0, y0):y0 + ch, max(0, x0):x0 + cw]
        if c.shape[:2] == (ch, cw):
            crops.append(c)
    return crops


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--renders", default=".tmp/pilot")
    ap.add_argument("--out", default="evidence/stage1")
    ap.add_argument("--elevations", type=float, nargs="+", default=[50, 58, 65])
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    preset = StylePreset.load(ROOT / "crowd_art/style/presets/people_v0_uncalibrated.json")
    rows_1x = []
    tcrops = target_crops(24)
    rows_1x.append(("approved target pair_01 (isolated fringe figures, 1x)", np.concatenate(tcrops, 1)))
    stats = {}
    for e in args.elevations:
        ap_ = ROOT / f".tmp/pilot_atlas_e{int(e)}"
        pack_atlas(ROOT / args.renders, ap_, f"pilot_e{int(e)}", elevation=e)
        atlas = Atlas(ap_)
        ids = atlas.ids
        rng = np.random.default_rng(3)
        objs = []
        n = len(ids)
        cw = 44 / OUT_LONG
        for i, aid in enumerate(ids):
            x = (i + 0.5) * cw - (14 + 22 - 22) / OUT_LONG + 0 * cw
            objs.append(MotifInstance(i + 1, aid, (i * cw + 14 / OUT_LONG, 34 / OUT_LONG), FIG_H,
                                      sample_palette(DEFAULT_GROUPS["fringe"], rng), "fringe", "scatter", 0.0))
        W = n * cw
        scene = PlacementScene("pilot", (W, 56 / OUT_LONG), preset.preset_id, preset.content_hash(),
                               atlas.atlas_hash, "none", {}, objs)
        # frame_aspect is (w,h) with longest edge = 1 => W>1 needs normalisation
        ext_long = max(W, 56 / OUT_LONG)
        scene.frame_aspect = (W / ext_long, (56 / OUT_LONG) / ext_long)
        for o in objs:
            o.anchor_xy = (o.anchor_xy[0] / ext_long, o.anchor_xy[1] / ext_long)
            o.projected_height = o.projected_height / ext_long
        r = render_scene(scene, preset, atlas, OUT_LONG * ext_long)
        img = r["srgb8"]
        rows_1x.append((f"pilot camera elevation {int(e)} deg (1x, same scale)", img[:56, :24 * 44]))
        # identical measurement method as the target
        big = np.concatenate([img] * 1, 0)
        pad = np.full((300, big.shape[1], 3), preset.background["paper_srgb8"], np.uint8)
        canvas = np.concatenate([pad, big, pad], 0)
        paper, _ = rs.corner_paper_estimate(canvas)
        figs, _ = rs.isolated_figures(canvas, paper, max_cov=0.5)
        hs = [f["h"] for f in figs]
        sh = [f["shadow"] for f in figs if f.get("shadow")]
        stats[int(e)] = dict(
            n_detected=len(figs), height_px_median=float(np.median(hs)) if hs else None,
            aspect_h_over_w_median=float(np.median([f["h"] / f["w"] for f in figs])) if figs else None,
            shadow_angle_median=float(np.median([s["angle_deg"] for s in sh])) if sh else None,
            shadow_len_over_h_median=float(np.median([f["shadow"]["length_px"] / f["h"] for f in figs if f.get("shadow")])) if sh else None,
            shadow_darkness_median=float(np.median([s["darkness"] for s in sh])) if sh else None,
            atlas_decoded_mb=atlas.decoded_bytes() / 2 ** 20,
        )
    # compose sheets
    width = max(r.shape[1] for _, r in rows_1x)
    blocks = []
    for label, r in rows_1x:
        pad = np.full((r.shape[0], width - r.shape[1], 3), 255, np.uint8)
        blocks.append(np.concatenate([r, pad], 1))
        blocks.append(np.full((6, width, 3), 255, np.uint8))
    sheet = np.concatenate(blocks, 0)
    Image.fromarray(sheet).save(out / "pilot_sheet_1x.png")
    Image.fromarray(sheet).resize((sheet.shape[1] * 4, sheet.shape[0] * 4), Image.LANCZOS).save(out / "pilot_sheet_x4.png")
    # half-width x4 crop for easy viewing
    half = sheet[:, : 10 * 44]
    Image.fromarray(half).resize((half.shape[1] * 4, half.shape[0] * 4), Image.LANCZOS).save(out / "pilot_sheet_x4_left.png")
    tstats = json.loads((ROOT / "evidence/stage0/reference_measurements.json").read_text())
    stats["target_pair_01"] = {k: tstats["pair_01"]["isolated_figures"][k] for k in
                               ["height_px_pct_10_25_50_75_90", "aspect_h_over_w_median", "shadow_angle_deg_median",
                                "shadow_length_over_height_median", "shadow_darkness_median"]}
    (out / "pilot_measurements.json").write_text(json.dumps(stats, indent=2))
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
