"""Stage 2: production atlas and compositor checks.

Usage:
  .venv/bin/python tools/stage2_atlas_checks.py --atlas assets_runtime/people_atlas_v1 --out evidence/stage2
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.color import LUMA  # noqa: E402
from crowd_art.rendering.compositor import render_scene, ids_to_color  # noqa: E402
from crowd_art.schemas import MotifInstance, PlacementScene, StylePreset  # noqa: E402
from crowd_art.style.palettes import DEFAULT_GROUPS, sample_palette  # noqa: E402

PRESET = "crowd_art/style/presets/people_v1_dev.json"


def mk_scene(objs, aspect, preset, atlas):
    return PlacementScene("check", aspect, preset.preset_id, preset.content_hash(), atlas.atlas_hash, "none", {}, objs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--atlas", default="assets_runtime/people_atlas_v1")
    ap.add_argument("--out", default="evidence/stage2")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    preset = StylePreset.load(ROOT / PRESET)
    t0 = time.time()
    atlas = Atlas(ROOT / args.atlas)
    load_s = time.time() - t0
    rep = dict(atlas_id=atlas.atlas_id, atlas_hash=atlas.atlas_hash, n_assets=len(atlas.ids),
               decoded_MB=atlas.decoded_bytes() / 2 ** 20, load_s=load_s)
    rng = np.random.default_rng(5)
    models = sorted({atlas.assets[a]["meta"]["model_id"] for a in atlas.ids})
    headings = sorted({atlas.assets[a]["meta"]["heading_deg"] for a in atlas.ids})

    # 1. contact sheet: rows = models, cols = world headings, inspection scale (~120 px figures)
    cell = 0.06
    objs = []
    for r, m in enumerate(models):
        pal = sample_palette(DEFAULT_GROUPS["fringe"], np.random.default_rng(r))
        for c, hd in enumerate(headings):
            aid = [a for a in atlas.ids if atlas.assets[a]["meta"]["model_id"] == m and atlas.assets[a]["meta"]["heading_deg"] == hd][0]
            objs.append(MotifInstance(len(objs) + 1, aid, ((c + 0.35) * cell, (r + 0.75) * cell), 0.04, pal, "fringe", "scatter", r))
    W, H = len(headings) * cell, len(models) * cell
    L = max(W, H)
    for o in objs:
        o.anchor_xy = (o.anchor_xy[0] / L, o.anchor_xy[1] / L)
        o.projected_height /= L
    sc = mk_scene(objs, (W, H), preset, atlas)
    r = render_scene(sc, preset, atlas, int(3000 * L / 1.0 * 1.0))
    Image.fromarray(r["srgb8"]).save(out / "contact_sheet_models_x_headings.png")
    rep["contact_sheet"] = dict(models=models, headings=headings, px=r["size"])

    # 2. halo / premultiplication check: straight edge colour must lie within interior range
    worst = 0.0
    frac_out = []
    for aid in atlas.ids:
        a = atlas.assets[aid]
        al = a["alpha"]
        lum = a["Q"].sum(-1)                         # palette = white, luminance of straight colour * alpha
        edge = (al > 0.08) & (al < 0.92)
        inner = al > 0.98
        if edge.sum() == 0 or inner.sum() == 0:
            continue
        st_edge = lum[edge] / al[edge]
        lo, hi = np.percentile(lum[inner], [0.5, 99.5])
        out_frac = float(((st_edge < lo - 0.08) | (st_edge > hi + 0.08)).mean())
        frac_out.append(out_frac)
        worst = max(worst, out_frac)
    rep["halo_check"] = dict(method="edge straight colour (Q/alpha) outside interior [p0.5,p99.5] +-0.08",
                             mean_fraction_out=float(np.mean(frac_out)), worst_asset_fraction_out=worst)
    # visual: one figure over black and over white backgrounds, x6
    aid = atlas.ids[3]
    a = atlas.assets[aid]
    pal = np.array([[0.5, 0.1, 0.1], [0.05, 0.08, 0.2], [0.4, 0.25, 0.15], [0.02, 0.02, 0.02], [0.3, 0.3, 0.3]], np.float32)
    col = a["Q"] @ pal
    from crowd_art.color import linear_to_srgb
    tiles = []
    for bgv in (0.0, 1.0, 0.8):
        img = col + (1 - a["alpha"][..., None]) * bgv
        tiles.append((linear_to_srgb(img) * 255).astype(np.uint8))
    t = np.concatenate(tiles, 1)
    Image.fromarray(t).resize((t.shape[1] * 3, t.shape[0] * 3), Image.NEAREST).save(out / "halo_check_black_white_paper_x3.png")

    # 3. one world light: shadow centroid direction from the feet, per asset, by heading
    angs = {}
    for aid in atlas.ids:
        m = atlas.assets[aid]["meta"]
        s = atlas.assets[aid]["shadow"] * (1 - atlas.assets[aid]["alpha"])
        ys, xs = np.mgrid[0:s.shape[0], 0:s.shape[1]]
        cx, cy = (xs * s).sum() / s.sum(), (ys * s).sum() / s.sum()
        ang = float(np.degrees(np.arctan2(cy - m["anchor_px"][1], cx - m["anchor_px"][0])))
        angs.setdefault(m["heading_deg"], []).append(ang)
    rep["shadow_direction_by_heading_deg"] = {str(k): [round(float(np.median(v)), 1), round(float(np.std(v)), 1)] for k, v in sorted(angs.items())}
    allang = np.concatenate([v for v in angs.values()])
    rep["shadow_direction_all"] = dict(median=float(np.median(allang)), std=float(np.std(allang)),
                                       note="centroid of shadow-not-under-body relative to feet; varies with body silhouette but never with a rotated light")

    # 4. scenes: dense cluster, overlap pair, shadow-only, ID pass, background-only
    objs = []
    for i in range(260):
        p = (0.05 + 0.18 * rng.random(), 0.06 + 0.16 * rng.random())
        objs.append(MotifInstance(i + 1, atlas.ids[rng.integers(len(atlas.ids))], p, 0.018, sample_palette(DEFAULT_GROUPS["dark"], rng),
                                  "dark", "foreground", p[1]))
    for i in range(2):
        p = (0.33 + 0.012 * i, 0.12 + 0.01 * i)
        objs.append(MotifInstance(len(objs) + 1, atlas.ids[10 + i], p, 0.05, sample_palette(DEFAULT_GROUPS["fringe"], rng),
                                  "fringe", "foreground", p[1]))
    sc = mk_scene(objs, (0.42, 0.26), preset, atlas)
    L = 0.42
    for o in objs:
        o.anchor_xy = (o.anchor_xy[0] / L, o.anchor_xy[1] / L)
        o.projected_height /= L
    r = render_scene(sc, preset, atlas, 1400, want_ids=True)
    Image.fromarray(r["srgb8"]).save(out / "dense_cluster_and_overlap.png")
    Image.fromarray(ids_to_color(r["ids"])).save(out / "dense_cluster_ids.png")
    rs = render_scene(sc, preset, atlas, 1400, figures=False)
    Image.fromarray(rs["srgb8"]).save(out / "shadow_only.png")
    rb = render_scene(sc, preset, atlas, 1400, motifs=False)
    Image.fromarray(rb["srgb8"]).save(out / "background_only.png")
    # every changed pixel explained by an object's alpha or its shadow
    diff_vs_paper = np.abs(r["rgb"] - rb["rgb"]).max(-1)
    changed = diff_vs_paper > 0.5 / 255
    explained = (r["coverage"] > 1e-3) | (r["shadow"] > 1e-4)
    rep["id_pass"] = dict(changed_pixels=int(changed.sum()), unexplained=int((changed & ~explained).sum()))
    from crowd_art.rendering.compositor import paper
    pap = paper(preset.background, sc.extent, 1400, (0, 0, rb["size"][0], rb["size"][1]))
    rep["background_only_equals_paper_maxabs"] = float(np.abs(rb["rgb"] - pap).max())

    # 5. tiled vs monolithic
    rt = render_scene(sc, preset, atlas, 1400, tile=128)
    rep["tiled_vs_monolithic_maxabs_linear"] = float(np.abs(rt["rgb"] - r["rgb"]).max())
    rep["tiled_vs_monolithic_srgb8_maxabs"] = int(np.abs(rt["srgb8"].astype(int) - r["srgb8"].astype(int)).max())
    rep["cache"] = dict(entries=len(atlas.cache), used_MB=atlas.cache_used / 2 ** 20, hits=atlas.hits, misses=atlas.misses,
                        bound_MB=atlas.cache_bytes / 2 ** 20)
    (out / "stage2_report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
