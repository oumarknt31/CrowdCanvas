"""Stage 7: jointly fit the shared regional tone curves on both calibration pairs.

Usage:
  .venv/bin/python tools/stage7_fit.py --preset crowd_art/style/presets/people_v1_dev.json \
      --out-preset crowd_art/style/presets/people_v2_candidate.json --report evidence/stage7/fit_report.json

Model: ~9 shared scalars (face f0/k/alpha_local/fmin, hair f0/k, clothing
fmin/power, accent f_rel). Data: blurred relative luminance percentiles
(p10/p50/p90, sigma = 0.007 x canvas) of the APPROVED targets inside the
annotated polygons, vs the same statistics of our predicted tone target T in
the same canvas-space polygons (framing is shared). Objective: weighted
squared percentile error over both pairs + a ridge penalty toward the
starting values. Bounded Powell search (derivative-free, reproducible).

Not fitted here: anything per-pixel, per-photo, per-filename. Rendered
verification of the fit is done separately by stage5_6_portraits.py.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.optimize import minimize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.source import analyze  # noqa: E402
from crowd_art.analysis.target import make_target  # noqa: E402
from crowd_art.color import LUMA, srgb8_to_linear  # noqa: E402
from crowd_art.evaluation import reference_stats as rs  # noqa: E402
from crowd_art.evaluation.metrics import poly_mask  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

PARAMS = [  # (path in preset.regions, lower, upper, prior scale)
    (("face", "curve", "x_mid"), 0.6, 1.1, 0.15),
    (("face", "curve", "slope"), 2.0, 9.0, 2.0),
    (("face", "curve", "alpha_local"), 0.3, 1.0, 0.3),
    (("face", "curve", "fmin"), 0.10, 0.45, 0.15),
    (("hair", "curve", "f0"), 0.15, 0.6, 0.15),
    (("hair", "curve", "k"), 0.0, 1.0, 0.4),
    (("clothing", "curve", "fmin"), 0.12, 0.55, 0.15),
    (("clothing", "curve", "power"), 0.3, 1.6, 0.4),
    (("accent", "f_rel"), 0.25, 0.8, 0.2),
]
OPTIONAL_PARAMS = [  # fitted only when the preset already has the key (v5+), so older fits reproduce
    (("face", "local_contrast", "beta"), 0.0, 1.5, 0.5),
]
REGION_WEIGHTS = dict(face=3.0, eyes=2.0, mouth=1.5, hair=1.5, neck_collar=0.5, tie=1.0, jacket=1.0, shirt=1.0)
SIGMA = 0.007


def get(d, path):
    for k in path:
        d = d[k]
    return d


def set_(d, path, v):
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = float(v)


def target_region_stats(pid):
    ann = json.loads((ROOT / f"annotations/{pid}_target.json").read_text())
    img = np.asarray(Image.open(ROOT / ann["image"]).convert("RGB"))
    paper, _ = rs.corner_paper_estimate(img)
    PY = float(srgb8_to_linear(paper) @ LUMA)
    Y = srgb8_to_linear(img) @ LUMA
    Yb = cv2.GaussianBlur(Y, (0, 0), SIGMA * img.shape[0]) / PY
    stats = {}
    for k, pts in ann["polygons"].items():
        key = k.replace("_right", "")
        stats.setdefault(key, []).append(pts)
    out = {}
    for key, polys in stats.items():
        m = np.zeros(img.shape[:2], bool)
        for pts in polys:
            m |= poly_mask(img.shape, pts)
        out[key] = dict(pct=np.percentile(Yb[m], [10, 50, 90]).tolist(), polys=polys, H=img.shape[0])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="crowd_art/style/presets/people_v1_dev.json")
    ap.add_argument("--out-preset", default="crowd_art/style/presets/people_v2_candidate.json")
    ap.add_argument("--report", default="evidence/stage7/fit_report.json")
    ap.add_argument("--ridge", type=float, default=0.05)
    args = ap.parse_args()
    preset = StylePreset.load(ROOT / args.preset)
    for p in OPTIONAL_PARAMS:
        try:
            get(preset.regions, p[0])
            PARAMS.append(p)
        except KeyError:
            pass
    data = {}
    for pid in ("pair_01", "pair_02"):
        sa, f = analyze(ROOT / f"references/{pid}/input.jpg", preset, {"analysis_long": 640})
        tst = target_region_stats(pid)
        A = max(f["Y"].shape)
        masks = {}
        for key, st in tst.items():
            m = np.zeros(f["Y"].shape, bool)
            for pts in st["polys"]:
                m |= poly_mask(f["Y"].shape, pts, A / st["H"])
            masks[key] = m
        data[pid] = dict(sa=sa, f=f, tst=tst, masks=masks, A=A)
    theta0 = np.array([get(preset.regions, p[0]) for p in PARAMS])
    lo = np.array([p[1] for p in PARAMS])
    hi = np.array([p[2] for p in PARAMS])
    sc = np.array([p[3] for p in PARAMS])

    def predict(theta):
        regions = json.loads(json.dumps(preset.regions))
        for (path, *_), v in zip(PARAMS, theta):
            set_(regions, path, v)
        pr = StylePreset(**{**preset.to_dict(), "regions": regions})
        res = {}
        for pid, D in data.items():
            t = make_target(D["sa"], D["f"], pr, {})
            Tb = cv2.GaussianBlur(t["T_rel"], (0, 0), SIGMA * D["A"])
            res[pid] = {k: np.percentile(Tb[m], [10, 50, 90]).tolist() for k, m in D["masks"].items() if m.sum() > 20}
        return res

    def objective(theta):
        theta = np.clip(theta, lo, hi)
        pred = predict(theta)
        e = 0.0
        for pid, D in data.items():
            for k, p in pred[pid].items():
                w = REGION_WEIGHTS.get(k, 1.0)
                e += w * float(np.sum((np.array(p) - np.array(D["tst"][k]["pct"])) ** 2))
        return e + args.ridge * float(np.sum(((theta - theta0) / sc) ** 2))

    e0 = objective(theta0)
    print("initial objective", e0, flush=True)
    r = minimize(objective, theta0, method="Powell", bounds=list(zip(lo, hi)),
                 options=dict(maxiter=6, xtol=1e-3, ftol=1e-4, disp=True))
    theta = np.clip(r.x, lo, hi)
    pred0, pred1 = predict(theta0), predict(theta)
    regions = json.loads(json.dumps(preset.regions))
    for (path, *_), v in zip(PARAMS, theta):
        set_(regions, path, v)
    d = preset.to_dict()
    d.update(regions=regions, preset_id=Path(args.out_preset).stem, status="CANDIDATE_FITTED_ON_2_RELATED_CALIBRATION_PAIRS_NOT_VALIDATED")
    Path(ROOT / args.out_preset).write_text(json.dumps(d, indent=2))
    rep = dict(method=__doc__.strip().splitlines()[0], objective_initial=e0, objective_final=float(r.fun),
               evaluations=int(r.nfev), params={".".join(p[0]): dict(start=float(a), fitted=float(b), bounds=[p[1], p[2]])
                                                for p, a, b in zip(PARAMS, theta0, theta)},
               per_region={pid: {k: dict(target=data[pid]["tst"][k]["pct"], before=pred0[pid].get(k), after=pred1[pid].get(k))
                                 for k in data[pid]["tst"]} for pid in data},
               note="Percentiles of blurred Y/paper (sigma=0.007 canvas). Our side is the predicted tone target T, "
                    "not yet a render; rendered verification is in evidence/stage7/*.")
    p = ROOT / args.report
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep["params"], indent=1))


if __name__ == "__main__":
    main()
