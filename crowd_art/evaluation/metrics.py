"""Evaluation measurements. No single 'accuracy' number is produced anywhere.

* region_tone_errors: multiscale |blur(render Y) - blur(target T)| / paper_Y on
  named foreground regions (never on the whole rectangle).
* style_stats: the Stage 0 statistics (paper / figure / shadow fractions,
  palettes, isolated-figure geometry) measured identically on any image.
* ab_region_stats: approved target vs our render inside the same canvas-space
  polygons (calibration pairs only; framing is fitted to the target).
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from ..color import srgb8_to_linear, LUMA
from . import reference_stats as rs


def region_masks(fields, target, A):
    """Named evaluation regions on the analysis raster."""
    H, W = target["T"].shape
    regs = {}
    if "face" in fields and fields["face"].any():
        regs["face"] = fields["face"].astype(bool)
        feat = fields.get("features", np.zeros((H, W)))
        regs["eyes_brows_nose_mouth"] = (feat > 0.35) & regs["face"]
        regs["hair"] = fields["hair"].astype(bool)
    regs["clothing"] = (fields["clothing"].astype(bool) & ~fields["accent"].astype(bool)) | (target["active"] & ~fields["valid"])
    if fields["accent"].any():
        regs["accent"] = fields["accent"].astype(bool)
    regs["foreground_all"] = target["active"].astype(bool)
    return {k: v for k, v in regs.items() if v.sum() > 50}


def region_tone_errors(Y, target, regions, A, scales=(0.003, 0.007, 0.015)):
    PY = target["paper_Y"]
    out = {}
    for s in scales:
        Yb = cv2.GaussianBlur(Y, (0, 0), s * A)
        Tb = cv2.GaussianBlur(target["T"], (0, 0), s * A)
        for k, m in regions.items():
            e = np.abs(Yb - Tb)[m] / PY
            out.setdefault(k, {})[f"mae_sigma{s}"] = float(e.mean())
            out[k][f"bias_sigma{s}"] = float(((Yb - Tb)[m] / PY).mean())
    return out


def style_stats(rgb8):
    paper, _ = rs.corner_paper_estimate(rgb8)
    p, s, f = rs.classify_pixels(rgb8, paper)
    figs, _ = rs.isolated_figures(rgb8, paper)
    hs = [x["h"] for x in figs]
    sh = [x["shadow"] for x in figs if x.get("shadow")]
    return dict(paper_corner_median=paper.tolist(), paper_frac=float(p.mean()), shadow_frac=float(s.mean()),
                figure_frac=float(f.mean()), isolated_n=len(figs),
                isolated_h_median_over_long=float(np.median(hs) / max(rgb8.shape[:2])) if hs else None,
                shadow_angle_median=float(np.median([x["angle_deg"] for x in sh])) if sh else None,
                shadow_len_over_h_median=float(np.median([x["shadow"]["length_px"] / x["h"] for x in figs if x.get("shadow")])) if sh else None)


def poly_mask(shape, pts, scale=1.0):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts, np.float64) * scale).astype(np.int32)], 1)
    return m.astype(bool)


def ab_region_stats(render_rgb8, target_rgb8, annotation_json, blur_frac=0.007):
    """Compare our render and the approved target inside the target's annotated polygons.

    Both images are 4:5 canvases; polygons are scaled by canvas height. Returns
    per-region mean relative luminance, blurred-Y percentiles and paper/figure
    fractions for both, plus their differences.
    """
    ann = json.loads(Path(annotation_json).read_text())
    Ht = target_rgb8.shape[0]
    out = {}
    for name, img in (("target", target_rgb8), ("render", render_rgb8)):
        H = img.shape[0]
        sc = H / Ht
        paper, _ = rs.corner_paper_estimate(img)
        PY = float(srgb8_to_linear(paper) @ LUMA)
        Y = srgb8_to_linear(img) @ LUMA
        Yb = cv2.GaussianBlur(Y, (0, 0), blur_frac * H)
        p, s, f = rs.classify_pixels(img, paper)
        polys = {}
        for k, pts in ann["polygons"].items():
            key = k.replace("_right", "")
            m = poly_mask(img.shape, pts, sc)
            polys[key] = polys.get(key, np.zeros_like(m)) | m
        allsub = np.zeros(img.shape[:2], bool)
        for m in polys.values():
            allsub |= m
        polys["fringe"] = ~cv2.dilate(allsub.astype(np.uint8), np.ones((81, 81), np.uint8)).astype(bool)
        for k, m in polys.items():
            out.setdefault(k, {})[name] = dict(
                mean_Y_rel=float(Y[m].mean() / PY),
                blurY_rel_p10_50_90=[float(v) for v in np.percentile(Yb[m] / PY, [10, 50, 90])],
                paper_frac=float(p[m].mean()), figure_frac=float(f[m].mean()), shadow_frac=float(s[m].mean()))
    for k, v in out.items():
        if "target" in v and "render" in v:
            v["diff_mean_Y_rel"] = v["render"]["mean_Y_rel"] - v["target"]["mean_Y_rel"]
            v["diff_paper_frac"] = v["render"]["paper_frac"] - v["target"]["paper_frac"]
    return out
