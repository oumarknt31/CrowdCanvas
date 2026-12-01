"""Stage 4: measured motif coverage response on uniform patches.

Usage:
  .venv/bin/python tools/stage4_coverage.py --atlas assets_runtime/people_atlas_v1 \
      --preset crowd_art/style/presets/people_v1_dev.json --out evidence/stage4

For each palette group, motif height and dimensionless density nu (figures per
h^2), a uniform patch is placed with the production sampler and rendered with
the production compositor (real sprites + shadows). The mean linear luminance
relative to paper in the patch interior gives the lookup T_rel(nu). Also
measures achieved vs requested density, texture granularity, and timing.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.target import G, GROUPS, paper_Y  # noqa: E402
from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.color import LUMA, linear_to_srgb  # noqa: E402
from crowd_art.rendering.compositor import render_scene  # noqa: E402
from crowd_art.sampling.placement import initialize_scene  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

PATCH = 0.12          # patch side in production canvas units
OUT_LONG = 1402       # production preview scale (matches the reference targets)
NUS = [0.0, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.4, 2.0, 2.8, 4.0, 5.5, 7.5]
CAL_GROUPS = ["warm_face", "dark_warm", "dark", "light_garment", "accent", "fringe", "hair", "hair_light"]


class ConstLUT:
    def __init__(self, nu):
        self.nu = nu
        self.curves = {g: None for g in GROUPS[1:]}
        self.data = {"lut_id": f"const_{nu}"}

    def nu_for(self, g, T):
        return np.full_like(T, self.nu, dtype=np.float32)


def patch_target(group, h, R=160):
    """Uniform synthetic target filling a square patch canvas (units: patch side = 1)."""
    n = (R, R)
    return dict(T_rel=np.full(n, 0.5, np.float32), group=np.full(n, G[group], np.int8), active=np.ones(n, bool),
                h_lo=np.full(n, h / PATCH, np.float32), h_hi=np.full(n, h / PATCH, np.float32),
                W=np.ones(n, np.float32), dispersal=np.ones(n, np.float32), silhouette=np.ones(n, bool),
                raster_size=(R, R), accent_srgb8=[200, 50, 45], groups=GROUPS)


def measure(preset, atlas, group, h, nu, seed, relax):
    tgt = patch_target(group, h)
    pr = StylePreset(**{**preset.to_dict()})
    pr.canvas = dict(preset.canvas, aspect=[1, 1])
    pr.scatter = dict(preset.scatter, near_density=0, far_density=0)
    sc = initialize_scene(tgt, pr, atlas, ConstLUT(nu), dict(layout=seed, wardrobe=seed + 1, scatter=seed + 2),
                          ext=(1, 1), relax_iters=relax)
    out_long = OUT_LONG * PATCH
    t0 = time.time()
    r = render_scene(sc, pr, atlas, out_long)
    dt = time.time() - t0
    Y = r["rgb"] @ LUMA
    m = int(round(2.5 * h * OUT_LONG))       # interior margin
    core = Y[m:-m, m:-m] if m > 0 else Y
    PY = paper_Y(preset)
    # achieved density in the interior (anchors counted by sampled point positions)
    xy, hh = sc.arrays()
    inner = ((xy[:, 0] > 0.2) & (xy[:, 0] < 0.8) & (xy[:, 1] > 0.2) & (xy[:, 1] < 0.8)).sum() if len(hh) else 0
    achieved_nu = inner / (0.36 * (1 / (h / PATCH)) ** 2)
    from scipy import ndimage as ndi
    sig = h * OUT_LONG
    gran = float(ndi.gaussian_filter(core, sig).std() / PY) if core.size else 0.0
    return dict(T_rel=float(core.mean() / PY), achieved_nu=float(achieved_nu), n=len(sc.objects),
                granularity_sigma_h=gran, render_s=dt), r["srgb8"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--atlas", default="assets_runtime/people_atlas_v1")
    ap.add_argument("--preset", default="crowd_art/style/presets/people_v1_dev.json")
    ap.add_argument("--out", default="evidence/stage4")
    ap.add_argument("--lut_out", default="crowd_art/style/calibration/coverage_people_atlas_v1.json")
    ap.add_argument("--extra-nus", type=float, nargs="*", default=[],
                    help="densities beyond 7.5 figures/h^2 (v7+: darker hair and lines need denser packing)")
    args = ap.parse_args()
    global NUS
    NUS = NUS + sorted(args.extra_nus)
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    preset = StylePreset.load(ROOT / args.preset)
    atlas = Atlas(ROOT / args.atlas)
    res = {}
    sheet_rows = []
    from crowd_art.sampling.placement import palette_groups
    have = set(palette_groups(patch_target("dark", 0.01), preset.family, preset))
    cal = [g for g in CAL_GROUPS + ["skin_light", "ink"] if g in have]
    for g in cal:
        res[g] = {}
        for h in (0.005, 0.0105):
            for relax in (0, preset.placement.get("relax_iters", 3)):
                key = f"h{h}_relax{relax}"
                rows = []
                tiles = []
                for k, nu in enumerate(NUS):
                    m, img = measure(preset, atlas, g, h, nu, seed=11 + k, relax=relax)
                    m2, _ = measure(preset, atlas, g, h, nu, seed=1011 + k, relax=relax)
                    m["T_rel_seeds"] = [m["T_rel"], m2["T_rel"]]
                    m["T_rel"] = (m["T_rel"] + m2["T_rel"]) / 2
                    m["nu"] = nu
                    rows.append(m)
                    if relax and h == 0.0105 and k % 2 == 0:
                        tiles.append(img[:120, :120])
                res[g][key] = rows
                if tiles:
                    sheet_rows.append((g, np.concatenate(tiles, 1)))
                print(g, key, [round(r["T_rel"], 3) for r in rows], flush=True)
    # LUT: production relaxation, mean over sizes; enforce monotone decreasing
    lut = {"lut_id": "coverage_people_atlas_v1", "atlas_id": atlas.atlas_id, "atlas_hash": atlas.atlas_hash,
           "compositor": "compositor_v1 (max shadows, premultiplied over)", "out_long_measured": OUT_LONG,
           "relax_iters": preset.placement.get("relax_iters", 3), "shadow_strength": preset.light["shadow_strength"],
           "groups": {}}
    relax = preset.placement.get("relax_iters", 3)
    size_dev = {}
    for g in cal:
        a = np.array([r["T_rel"] for r in res[g][f"h0.005_relax{relax}"]])
        b = np.array([r["T_rel"] for r in res[g][f"h0.0105_relax{relax}"]])
        t = np.minimum.accumulate((a + b) / 2)
        lut["groups"][g] = {"nu": NUS, "T_rel": t.tolist(), "min_T_rel": float(t.min())}
        size_dev[g] = float(np.max(np.abs(a - b)))
    lut["size_dependence_max_abs_T_rel"] = size_dev
    p = ROOT / args.lut_out
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(lut, indent=1))
    (out / "coverage_measurements.json").write_text(json.dumps(res, indent=1))
    # curves plot
    W, H = 900, 520
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    cols = dict(warm_face=(200, 130, 80), dark_warm=(110, 60, 40), dark=(30, 30, 40), light_garment=(170, 160, 120),
                accent=(210, 40, 40), fringe=(60, 100, 200), hair=(0, 0, 0), hair_light=(150, 110, 70),
                skin_light=(230, 190, 150), ink=(90, 0, 90))
    numax = max(8.0, NUS[-1] + 0.5)
    X = lambda nu: 60 + nu / numax * (W - 90)
    Yp = lambda t: 20 + (1 - t) / 1.0 * (H - 70)
    d.line([(60, 20), (60, H - 50), (W - 30, H - 50)], fill=(0, 0, 0))
    for t in (0.2, 0.4, 0.6, 0.8, 1.0):
        d.text((20, Yp(t) - 6), f"{t:.1f}", fill=(0, 0, 0))
    for nu in (0, 2, 4, 6, 8):
        d.text((X(nu) - 4, H - 45), str(nu), fill=(0, 0, 0))
    d.text((W // 2 - 120, H - 25), "nu = figures per h^2 ;  y = rendered Y / paper Y", fill=(0, 0, 0))
    for g in cal:
        for key, dash in ((f"h0.005_relax{relax}", 1), (f"h0.0105_relax{relax}", 2), (f"h0.0105_relax0", 3)):
            pts = [(X(r["nu"]), Yp(r["T_rel"])) for r in res[g][key]]
            d.line(pts, fill=cols[g], width=dash if dash < 3 else 1)
        d.text((X(NUS[-1] + 0.1) - 90, Yp(res[g][f'h0.0105_relax{relax}'][-1]['T_rel']) - 12), g, fill=cols[g])
    im.save(out / "coverage_curves.png")
    sheet = []
    wmax = max(r.shape[1] for _, r in sheet_rows)
    for g, r in sheet_rows:
        sheet.append(np.concatenate([r, np.full((r.shape[0], wmax - r.shape[1], 3), 255, np.uint8)], 1))
        sheet.append(np.full((4, wmax, 3), 255, np.uint8))
    Image.fromarray(np.concatenate(sheet, 0)).save(out / "coverage_patches_h0105.png")
    print("LUT written", p, "size dependence", size_dev)


if __name__ == "__main__":
    main()
