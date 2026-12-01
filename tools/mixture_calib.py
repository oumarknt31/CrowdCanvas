"""Calibrate the face tonal mixture (regions.face.mixture) on uniform patches.

Usage:
  .venv/bin/python tools/mixture_calib.py --preset P.json --atlas assets_runtime/people_atlas_v2 [--json out.json]

For each tone level of the preset's mixture table, a uniform patch gets that level's density
and palette-level probabilities (same dithering as analysis/target.py), is placed with the
production sampler and rendered with the production compositor. Reports rendered tone
(Y/paper), figure coverage and light/dark figure-pixel shares next to the approved targets'
measured values (tools/goal_score.py bands), so the table can be adjusted.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from crowd_art.analysis.target import G, GROUPS, paper_Y  # noqa: E402
from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.color import LUMA  # noqa: E402
from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.rendering.compositor import render_scene  # noqa: E402
from crowd_art.sampling.placement import initialize_scene  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402
from stage4_coverage import ConstLUT, OUT_LONG, PATCH  # noqa: E402

SIZE_KEY = {"skin_light": "skin_light", "warm_face": "face", "dark_warm": "feature", "ink": "ink"}


def patch(preset, mx, i, seed, R=160):
    P = np.array([mx["p"][g][i] for g in mx["groups"]], np.float64)
    P /= P.sum()
    rng = np.random.default_rng(seed)
    k = (rng.random(R * R)[:, None] > np.cumsum(P)).sum(1)
    grp = np.array([G[g] for g in mx["groups"]], np.int8)[np.minimum(k, len(P) - 1)].reshape(R, R)
    lo = np.zeros((R, R), np.float32)
    hi = np.zeros((R, R), np.float32)
    for g in mx["groups"]:
        m = grp == G[g]
        key = SIZE_KEY.get(g, "face")
        lo[m], hi[m] = np.array(preset.regions.get(key, preset.regions["face"])["heights"]) / PATCH
    return dict(T_rel=np.full((R, R), 0.5, np.float32), group=grp, active=np.ones((R, R), bool), h_lo=lo, h_hi=hi,
                W=np.ones((R, R), np.float32), dispersal=np.ones((R, R), np.float32), silhouette=np.ones((R, R), bool),
                raster_size=(R, R), accent_srgb8=[200, 50, 45], groups=GROUPS)


# approved targets, face polygons, mean of pair_01 and pair_02 (tools/goal_score.py tone bands)
GOAL_T = [0.25, 0.42, 0.57, 0.72, 0.85, 0.95]
GOAL_LIGHT = [0.035, 0.155, 0.385, 0.63, 0.77, 0.90]
GOAL_DARK = [0.45, 0.22, 0.11, 0.05, 0.035, 0.01]


def measure_patch(pr, atlas, tgt, nu, seed, PY, paper):
    sc = initialize_scene(tgt, pr, atlas, ConstLUT(nu), dict(layout=seed, wardrobe=seed + 1, scatter=seed + 2), ext=(1, 1))
    r = render_scene(sc, pr, atlas, OUT_LONG * PATCH)
    m = int(round(2.5 * 0.006 * OUT_LONG))
    img = r["srgb8"][m:-m, m:-m]
    Y = (r["rgb"] @ LUMA)[m:-m, m:-m]
    _, _, fm = rs.classify_pixels(img, paper)
    luma = img.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    return np.array([Y.mean() / PY, fm.mean(), (luma[fm] > 190).mean(), (luma[fm] < 70).mean()])


def solve(preset, pr, atlas, mx, PY, paper, out_json):
    """Per density level: tone/light/dark of each pure palette level, then non-negative weights
    (sum 1) matching T exactly-ish and the goal's light/dark shares (interpolated at T)."""
    from scipy.optimize import minimize
    groups = mx["groups"]
    table = {"T": [], "nu": [], "p": {g: [] for g in groups}}
    for i, t in enumerate(mx["T"]):
        pure = []
        for g in groups:
            one = dict(mx, p={h: [1.0 if h == g else 0.0] * len(mx["T"]) for h in groups})
            tgt = patch(preset, one, i, 5)
            pure.append(np.mean([measure_patch(pr, atlas, tgt, mx["nu"][i], s, PY, paper) for s in (5, 1005)], 0))
        pure = np.array(pure)                       # (groups, [tone, cov, light, dark])
        gl, gd = np.interp(t, GOAL_T, GOAL_LIGHT), np.interp(t, GOAL_T, GOAL_DARK)
        fig_w = pure[:, 1]                          # light/dark shares are per figure pixel: weight by coverage

        def obj(w):
            w = np.abs(w) / np.abs(w).sum()
            tone = w @ pure[:, 0]
            cw = w * fig_w
            light = cw @ pure[:, 2] / max(cw.sum(), 1e-9)
            dark = cw @ pure[:, 3] / max(cw.sum(), 1e-9)
            return 30 * (tone - t) ** 2 + (light - gl) ** 2 + (dark - gd) ** 2
        best = min((minimize(obj, x0, method="Nelder-Mead", options=dict(xatol=1e-4, fatol=1e-8, maxiter=4000))
                    for x0 in np.eye(len(groups)) * 0.9 + 0.1 / len(groups)), key=lambda r: r.fun)
        w = np.abs(best.x) / np.abs(best.x).sum()
        cw = w * fig_w
        print(f"T {t:4.2f} nu {mx['nu'][i]:5.1f}  pure tones " + " ".join(f"{g}={v:.2f}" for g, v in zip(groups, pure[:, 0]))
              + f"  ->  p " + " ".join(f"{g}={v:.2f}" for g, v in zip(groups, w))
              + f"  tone {w @ pure[:, 0]:.2f}  light {cw @ pure[:, 2] / cw.sum():.2f}/{gl:.2f}"
              f"  dark {cw @ pure[:, 3] / cw.sum():.2f}/{gd:.2f}", flush=True)
        table["T"].append(t)
        table["nu"].append(mx["nu"][i])
        for g, v in zip(groups, w):
            table["p"][g].append(round(float(v), 3))
    if out_json:
        Path(out_json).write_text(json.dumps(table, indent=1))
    return table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", required=True)
    ap.add_argument("--atlas", default="assets_runtime/people_atlas_v2")
    ap.add_argument("--json")
    ap.add_argument("--write", action="store_true", help="with --solve: write the solved probabilities into --preset")
    ap.add_argument("--solve", action="store_true",
                    help="measure every palette level alone at each density and solve the probabilities so "
                         "rendered tone = T and light/dark shares follow the approved targets")
    a = ap.parse_args()
    preset = StylePreset.load(a.preset)
    atlas = Atlas(a.atlas)
    mx = preset.regions["face"]["mixture"]
    pr = StylePreset(**preset.to_dict())
    pr.canvas = dict(preset.canvas, aspect=[1, 1])
    pr.scatter = dict(preset.scatter, near_density=0, far_density=0)
    PY = paper_Y(preset)
    paper = np.array(preset.background["paper_srgb8"], np.float32)
    if a.solve:
        table = solve(preset, pr, atlas, mx, PY, paper, a.json)
        if a.write:
            d = json.loads(Path(a.preset).read_text())
            d["regions"]["face"]["mixture"]["p"] = table["p"]
            Path(a.preset).write_text(json.dumps(d, indent=2))
            print("wrote probabilities into", a.preset)
        return
    rows = []
    for i, t in enumerate(mx["T"]):
        res = []
        for seed in (3, 1003):
            tgt = patch(preset, mx, i, seed)
            sc = initialize_scene(tgt, pr, atlas, ConstLUT(mx["nu"][i]), dict(layout=seed, wardrobe=seed + 1, scatter=seed + 2),
                                  ext=(1, 1))
            r = render_scene(sc, pr, atlas, OUT_LONG * PATCH)
            m = int(round(2.5 * 0.006 * OUT_LONG))
            img = r["srgb8"][m:-m, m:-m]
            Y = (r["rgb"] @ LUMA)[m:-m, m:-m]
            _, _, fm = rs.classify_pixels(img, paper)
            luma = img.astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
            res.append([float(Y.mean() / PY), float(fm.mean()), float((luma[fm] > 190).mean()), float((luma[fm] < 70).mean())])
        tone, cov, light, dark = np.mean(res, 0)
        rows.append(dict(T=t, nu=mx["nu"][i], tone=tone, coverage=cov, light=light, dark=dark))
        print(f"T {t:4.2f} nu {mx['nu'][i]:5.1f}  rendered tone {tone:4.2f} (err {tone - t:+.2f})  coverage {cov:4.2f}"
              f"  light {light:4.2f}  dark {dark:4.2f}", flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
