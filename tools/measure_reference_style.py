"""Stage 0: measure style statistics of the approved targets.

Usage:
    .venv/bin/python tools/measure_reference_style.py --out evidence/stage0

Writes reference_measurements.json plus overlay images showing the annotated
regions, the paper/shadow/figure classification and detected isolated figures.
Measurements are estimates; see docs/STAGE_0.md for their limits.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import cv2
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.evaluation import reference_stats as rs  # noqa: E402


def poly_mask(shape, pts):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.array(pts, np.int32)], 1)
    return m.astype(bool)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evidence/stage0")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    result = {}
    for pid in ["pair_01", "pair_02"]:
        ann = json.loads((ROOT / f"annotations/{pid}_target.json").read_text())
        rgb8 = np.asarray(Image.open(ROOT / ann["image"]).convert("RGB"))
        H, W = rgb8.shape[:2]
        paper, iqr = rs.corner_paper_estimate(rgb8)
        rec = dict(size=[W, H], paper_corner_median_srgb8=paper.tolist(), paper_corner_iqr_srgb8=iqr.tolist())
        paper_m, shadow_m, figure_m = rs.classify_pixels(rgb8, paper)
        # paper texture in verified-unmarked paper (far from any non-paper pixel)
        from scipy import ndimage as ndi
        far = ~ndi.binary_dilation(~paper_m, iterations=6)
        pv = rgb8[far].astype(np.float32)
        lum = pv @ np.array([0.2126, 0.7152, 0.0722])
        rec["paper_unmarked_median_srgb8"] = np.median(pv, 0).tolist()
        rec["paper_unmarked_luma_std_srgb8"] = float(lum.std())
        # texture spectrum: std after blurs (fine grain vs mottling)
        g = cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY).astype(np.float32)
        fine = g - cv2.GaussianBlur(g, (0, 0), 2)
        coarse = cv2.GaussianBlur(g, (0, 0), 2) - cv2.GaussianBlur(g, (0, 0), 24)
        rec["paper_texture_fine_std"] = float(fine[far].std())
        rec["paper_texture_mottle_std"] = float(coarse[far].std())

        figs, _ = rs.isolated_figures(rgb8, paper)
        hs = np.array([f["h"] for f in figs])
        ws = np.array([f["w"] for f in figs])
        sh = [f["shadow"] for f in figs if f.get("shadow")]
        angs = np.array([s["angle_deg"] for s in sh])
        lens = np.array([s["length_px"] for f in figs if f.get("shadow") for s in [f["shadow"]]])
        lens_rel = np.array([f["shadow"]["length_px"] / f["h"] for f in figs if f.get("shadow")])
        dark = np.array([s["darkness"] for s in sh])
        rec["isolated_figures"] = dict(
            n=int(len(figs)),
            height_px_pct_10_25_50_75_90=np.percentile(hs, [10, 25, 50, 75, 90]).tolist(),
            height_over_longest_edge_median=float(np.median(hs) / max(W, H)),
            width_px_median=float(np.median(ws)),
            aspect_h_over_w_median=float(np.median(hs / ws)),
            shadow_detected=int(len(sh)),
            shadow_angle_deg_median=float(np.median(angs)) if len(angs) else None,
            shadow_angle_deg_iqr=np.percentile(angs, [25, 75]).tolist() if len(angs) else None,
            shadow_length_over_height_median=float(np.median(lens_rel)) if len(lens_rel) else None,
            shadow_length_over_height_iqr=np.percentile(lens_rel, [25, 75]).tolist() if len(lens_rel) else None,
            shadow_darkness_median=float(np.median(dark)) if len(dark) else None,
            angle_definition="0 = screen right, 90 = screen down; vector from feet to shadow centroid",
        )
        # nearest-neighbour spacing of isolated fringe figures
        regions = {}
        subject = np.zeros((H, W), bool)
        for name, pts in ann["polygons"].items():
            m = poly_mask(rgb8.shape, pts)
            regions[name] = m
            subject |= m
        # merge paired polygons
        if "eyes_right" in regions:
            regions["eyes"] = regions["eyes"] | regions.pop("eyes_right")
        if "jacket_right" in regions:
            regions["jacket"] = regions["jacket"] | regions.pop("jacket_right")
        fringe = ~ndi.binary_dilation(subject, iterations=40)
        regions["fringe"] = fringe
        rec["regions"] = {}
        for name, m in regions.items():
            st = rs.region_stats(rgb8, paper, m)
            st["blob_sizes"] = rs.blob_size_stats(rgb8, paper, m)
            rec["regions"][name] = st
        result[pid] = rec

        # ---- diagnostics
        vis = rgb8.copy()
        cls = np.zeros_like(rgb8)
        cls[paper_m] = (235, 228, 218)
        cls[shadow_m] = (120, 160, 255)
        cls[figure_m] = (30, 30, 30)
        Image.fromarray(cls).save(out / f"{pid}_pixel_classes.png")
        ov = rgb8.copy()
        colors = dict(hair=(255, 0, 0), face=(0, 200, 0), eyes=(0, 0, 255), mouth=(255, 0, 255),
                      neck_collar=(0, 200, 200), tie=(255, 128, 0), jacket=(128, 0, 255), shirt=(128, 0, 255))
        for name, pts in ann["polygons"].items():
            key = name.replace("_right", "")
            cv2.polylines(ov, [np.array(pts, np.int32)], True, colors.get(key, (0, 0, 0)), 2)
        for nm, p in ann["points"].items():
            cv2.circle(ov, tuple(int(v) for v in p), 5, (0, 0, 255), -1)
        for f in figs:
            cv2.rectangle(ov, (f["x0"], f["y0"]), (f["x1"], f["y1"]), (0, 160, 0), 1)
            if f.get("shadow"):
                a = np.radians(f["shadow"]["angle_deg"])
                L = f["shadow"]["length_px"]
                p0 = (int(f["cx"]), int(f["feet_y"]))
                p1 = (int(f["cx"] + L * np.cos(a)), int(f["feet_y"] + L * np.sin(a)))
                cv2.line(ov, p0, p1, (0, 0, 255), 1)
        Image.fromarray(ov).save(out / f"{pid}_annotation_overlay.png")
    (out / "reference_measurements.json").write_text(json.dumps(result, indent=2))
    for pid, rec in result.items():
        f = rec["isolated_figures"]
        print(pid, "paper", [round(v, 1) for v in rec["paper_corner_median_srgb8"]],
              "isolated n", f["n"], "h pct", f["height_px_pct_10_25_50_75_90"],
              "shadow ang", f["shadow_angle_deg_median"], "len/h", f["shadow_length_over_height_median"])
        for name, st in rec["regions"].items():
            print("  ", name, "paper", round(st["paper_fraction"], 3), "fig", round(st["figure_fraction"], 3),
                  "shadow", round(st["shadow_fraction"], 3), "meanY", round(st["mean_linear_Y"], 3),
                  "blobs", st["blob_sizes"].get("height_px_pct"))


if __name__ == "__main__":
    main()
