"""Region-conditioned style statistics for crowd-art images.

Used on the approved targets (Stage 0 measurements) and, unchanged, on our own
renders (Stage 7 comparison), so both sides are measured by the same method.
All measurements are heuristic estimates from 2D pixels; see docs/STAGE_0.md.
"""
from __future__ import annotations

import numpy as np
import cv2
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from ..color import srgb8_to_linear, LUMA


def corner_paper_estimate(rgb8, frac=0.12):
    h, w = rgb8.shape[:2]
    ph, pw = int(h * frac), int(w * frac)
    patches = [rgb8[:ph, :pw], rgb8[:ph, -pw:], rgb8[-ph:, :pw], rgb8[-ph:, -pw:]]
    px = np.concatenate([p.reshape(-1, 3) for p in patches]).astype(np.float32)
    return np.median(px, 0), np.percentile(px, [25, 75], 0)


def classify_pixels(rgb8, paper):
    """Return paper / shadow / figure masks.

    Shadows are achromatic darkenings of the paper (each channel ratio to
    paper similar); figures differ in chroma or are much darker.
    """
    rgb = rgb8.astype(np.float32)
    ratio = rgb / np.maximum(paper, 1)
    rmean = ratio.mean(-1)
    rspread = ratio.max(-1) - ratio.min(-1)
    dist = np.abs(rgb - paper).max(-1)
    paper_m = dist < 12
    shadow_m = (~paper_m) & (rmean > 0.62) & (rmean < 0.97) & (rspread < 0.06)
    figure_m = (~paper_m) & (~shadow_m)
    return paper_m, shadow_m, figure_m


def coverage_map(mask, sigma):
    return ndi.gaussian_filter(mask.astype(np.float32), sigma)


def isolated_figures(rgb8, paper, max_cov=0.15, cov_sigma=40):
    """Detect isolated miniature figures in sparse areas and measure them."""
    paper_m, shadow_m, figure_m = classify_pixels(rgb8, paper)
    nonpaper = ~paper_m
    cov = coverage_map(nonpaper, cov_sigma)
    sparse = cov < max_cov
    fig = ndi.binary_closing(figure_m, structure=np.ones((3, 1)))
    lab, n = ndi.label(fig)
    objs = ndi.find_objects(lab)
    recs = []
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        ys, xs = sl
        hgt = ys.stop - ys.start
        wid = xs.stop - xs.start
        area = int((lab[sl] == i).sum())
        cy, cx = (ys.start + ys.stop) // 2, (xs.start + xs.stop) // 2
        if not sparse[cy, cx]:
            continue
        if hgt < 7 or hgt > 60 or area < 12 or wid > hgt:
            continue
        recs.append(dict(id=i, y0=ys.start, y1=ys.stop, x0=xs.start, x1=xs.stop,
                         h=hgt, w=wid, area=area, cx=(xs.start + xs.stop - 1) / 2.0,
                         feet_y=ys.stop - 1))
    if not recs:
        return [], dict(paper=paper_m, shadow=shadow_m, figure=figure_m)
    pts = np.array([[r["cx"], (r["y0"] + r["y1"]) / 2] for r in recs])
    tree = cKDTree(pts)
    keep = []
    for k, r in enumerate(recs):
        d, _ = tree.query(pts[k], k=2)
        if d[1] < 1.6 * r["h"]:
            continue
        # Shadow: shadow pixels in a window right/below the figure, excluding the figure.
        y0, y1 = r["y0"], min(rgb8.shape[0], r["y1"] + 2 * r["h"])
        x0, x1 = max(0, int(r["x0"] - 0.5 * r["h"])), min(rgb8.shape[1], int(r["x1"] + 2 * r["h"]))
        win = shadow_m[y0:y1, x0:x1] & (lab[y0:y1, x0:x1] == 0)
        win = ndi.binary_opening(win, np.ones((2, 2)))
        sl2, ns = ndi.label(win)
        if ns == 0:
            r["shadow"] = None
        else:
            sizes = ndi.sum(win, sl2, range(1, ns + 1))
            j = int(np.argmax(sizes)) + 1
            yy, xx = np.nonzero(sl2 == j)
            yy = yy + y0
            xx = xx + x0
            fx, fy = r["cx"], r["feet_y"]
            v = np.stack([xx - fx, yy - fy], 1).astype(np.float32)
            ang = np.degrees(np.arctan2(v[:, 1].mean(), v[:, 0].mean()))
            dirv = np.array([np.cos(np.radians(ang)), np.sin(np.radians(ang))])
            proj = v @ dirv
            r["shadow"] = dict(area=int(len(xx)), angle_deg=float(ang),
                               length_px=float(np.percentile(proj, 98)),
                               darkness=float(1 - (rgb8[yy, xx].astype(np.float32).mean(0) / paper).mean()))
        keep.append(r)
    return keep, dict(paper=paper_m, shadow=shadow_m, figure=figure_m)


def figure_palette(rgb8, figure_mask, k=8, seed=0, max_px=60000):
    px = rgb8[figure_mask].astype(np.float32)
    if len(px) == 0:
        return []
    rng = np.random.default_rng(seed)
    if len(px) > max_px:
        px = px[rng.choice(len(px), max_px, replace=False)]
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.5)
    cv2.setRNGSeed(seed)
    _, labels, centers = cv2.kmeans(px, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.ravel(), minlength=k) / len(labels)
    order = np.argsort(-counts)
    return [dict(srgb8=[round(float(c), 1) for c in centers[i]], share=round(float(counts[i]), 4)) for i in order]


def region_stats(rgb8, paper, region_mask):
    paper_m, shadow_m, figure_m = classify_pixels(rgb8, paper)
    m = region_mask
    lin = srgb8_to_linear(rgb8)
    Y = lin @ LUMA
    out = dict(
        area_px=int(m.sum()),
        paper_fraction=float(paper_m[m].mean()),
        shadow_fraction=float(shadow_m[m].mean()),
        figure_fraction=float(figure_m[m].mean()),
        mean_linear_Y=float(Y[m].mean()),
        linear_Y_percentiles=[float(v) for v in np.percentile(Y[m], [5, 25, 50, 75, 95])],
    )
    for s in (2, 6, 18):
        c = coverage_map(~paper_m, s)[m]
        out[f"nonpaper_coverage_sigma{s}_pct"] = [float(v) for v in np.percentile(c, [10, 50, 90])]
    out["palette"] = figure_palette(rgb8, figure_m & m)
    return out


def blob_size_stats(rgb8, paper, region_mask):
    """Approximate motif scale inside dense regions from figure-mask blobs.

    Dense regions merge figures; we report the distribution of individual blob
    heights that are small and compact (likely single figures/heads). This is
    a rough indicator, not a manually checked count.
    """
    _, _, figure_m = classify_pixels(rgb8, paper)
    lab, n = ndi.label(figure_m & region_mask)
    objs = ndi.find_objects(lab)
    hs, ws = [], []
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        a = (lab[sl] == i).sum()
        if a >= 4 and h <= 40:
            hs.append(h)
            ws.append(w)
    if not hs:
        return {}
    hs = np.array(hs)
    return dict(n=int(len(hs)), height_px_pct=[float(v) for v in np.percentile(hs, [25, 50, 75, 90])],
                width_px_pct=[float(v) for v in np.percentile(ws, [25, 50, 75, 90])])
