"""Seeded variable-density placement of motifs.

1. Density: n(x) = nu(T_rel(x), group(x)) / h(x)^2 figures per canvas unit^2,
   where nu is the dimensionless density from the measured coverage lookup
   (Stage 4) and h the local motif height.
2. Initialisation: weighted random sampling of the density raster (seeded).
3. Relaxation: a few partial, step-capped weighted-centroid (Lloyd) moves,
   damped where importance is high so thin features are not smeared. Kept
   short on purpose: full CVT convergence changes the density mapping and
   produces visible hexagonal order.
4. Footprint constraint: anchors closer than `min_sep * h` are thinned (ground
   footprints may not coincide; projected bodies may overlap).
5. Anchor correction: each figure's visual mass sits above its feet, so the
   feet anchor is offset from the sampled point by the asset's mass offset.
6. Fringe scatter: an independent seeded layer around the silhouette.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from ..analysis.target import GROUPS, G
from ..schemas import MotifInstance, PlacementScene
from ..style.palettes import FAMILY_GROUPS, accent_group_for, sample_many, to_dict


class CoverageLUT:
    """Dimensionless density nu (figures per h^2) -> relative luminance T/paper, per group."""

    def __init__(self, data):
        self.data = data
        self.curves = {g: (np.array(c["nu"]), np.array(c["T_rel"])) for g, c in data["groups"].items()}

    def nu_for(self, group_name, T_rel):
        nu, tr = self.curves[group_name]
        # tr decreases with nu; np.interp needs increasing x
        return np.interp(T_rel, tr[::-1], nu[::-1], left=nu[-1], right=0.0)

    def min_T(self, group_name):
        return float(self.curves[group_name][1].min())


def palette_groups(target, family="people", preset=None):
    """Palette groups: embedded in the preset when frozen, else the family defaults."""
    emb = (preset.palettes or {}).get("groups") if preset is not None else None
    base = emb if emb else FAMILY_GROUPS[family]
    grp = dict(base)
    rule = (preset.palettes or {}).get("accent_params") if preset is not None else None
    if rule and emb:
        rule = {**rule, "base_group": base["dark"]}
    grp["accent"] = (accent_group_for(family, target["accent_srgb8"], rule) if target.get("accent_srgb8") is not None
                     else base["dark"])
    return grp


def detail_rule(preset, group_name):
    """The preset's detail-zone rule if it applies to this group, else None (v8+, opt-in).

    placement.detail = {"W_above": w, "prefix": "e75_", "height_scale": s, "groups": [...]}:
    where the importance map is high (eyes, brows, nose, mouth), figures of these groups are
    compact and smaller, so the features stay crisp; elsewhere they are readable standing people.
    """
    D = (preset.placement or {}).get("detail") if preset is not None else None
    if not D or group_name not in D.get("groups", ()):
        return None
    return D


def asset_pool(atlas, preset, group_name, detail=False):
    """Asset ids a palette group may use.

    Opt-in via preset.placement["group_assets"] = {group: id_prefix, "*": default_prefix}
    (v5+: compact near-top-down figures in the face, oblique figures elsewhere). Without
    the map every asset is allowed and random draws are identical to v1-v4.
    """
    gmap = (preset.placement or {}).get("group_assets") if preset is not None else None
    if not gmap:
        return atlas.ids
    prefix = gmap.get(group_name, gmap.get("*", ""))
    D = detail_rule(preset, group_name) if detail else None
    if D:
        prefix = D["prefix"]
    pool = [a for a in atlas.ids if a.startswith(prefix)]
    if not pool:
        raise ValueError(f"no atlas assets with prefix {prefix!r} for group {group_name!r} in {atlas.atlas_id}")
    return pool


def _draw_assets(atlas, preset, gnames, prng, detail=None):
    """One asset id per object; legacy single draw when no group map is set."""
    if not (preset.placement or {}).get("group_assets"):
        aids = prng.integers(len(atlas.ids), size=len(gnames))
        return [atlas.ids[k] for k in aids]
    r = prng.random(len(gnames))
    dt = [False] * len(gnames) if detail is None else [bool(v) for v in detail]
    pools = {(g, d): asset_pool(atlas, preset, g, d) for g, d in set(zip(gnames, dt))}
    return [pools[(g, d)][min(int(u * len(pools[(g, d)])), len(pools[(g, d)]) - 1)] for g, d, u in zip(gnames, dt, r)]


def density_field(target, lut, ext_long):
    """Expected figures per raster pixel, plus nu and mean h rasters."""
    Ww, Hh = target["raster_size"]
    px_area = (1.0 / max(Ww, Hh)) ** 2
    nu = np.zeros((Hh, Ww), np.float32)
    for gname in GROUPS[1:]:
        m = (target["group"] == G[gname]) & target["active"]
        if not m.any() or gname not in lut.curves:
            continue
        nu[m] = lut.nu_for(gname, target["T_rel"][m])
    fix = target.get("nu_fix")
    if fix is not None:                      # explicit densities (v7+ tonal mixture, dense hair)
        ok = np.isfinite(fix) & target["active"]
        nu[ok] = fix[ok]
    h = 0.5 * (target["h_lo"] + target["h_hi"])
    n = np.where(h > 0, nu / np.maximum(h, 1e-6) ** 2, 0.0)
    return n * px_area, nu, h


def _lloyd(pts, weight, A, iters, step, damp, rng):
    """Partial weighted-centroid relaxation on the raster (pts in raster px)."""
    Hh, Ww = weight.shape
    yy, xx = np.nonzero(weight > 0)
    w = weight[yy, xx].astype(np.float64)
    grid = np.stack([xx + 0.5, yy + 0.5], 1)
    for _ in range(iters):
        if len(pts) < 2:
            break
        tree = cKDTree(pts)
        _, own = tree.query(grid, k=1, workers=-1)
        sw = np.bincount(own, w, len(pts))
        cx = np.bincount(own, w * grid[:, 0], len(pts))
        cy = np.bincount(own, w * grid[:, 1], len(pts))
        ok = sw > 0
        cen = pts.copy()
        cen[ok, 0] = cx[ok] / sw[ok]
        cen[ok, 1] = cy[ok] / sw[ok]
        d = cen - pts
        # cap moves at half the local spacing; damp where importance is high
        nn, _ = tree.query(pts, k=2, workers=-1)
        cap = 0.5 * nn[:, 1:2]
        L = np.linalg.norm(d, axis=1, keepdims=True)
        d = np.where(L > cap, d * cap / np.maximum(L, 1e-9), d)
        pts = pts + step * d * damp[:, None]
    return pts


def initialize_scene(target, preset, atlas, lut, seeds, ext=(0.8, 1.0), scene_id="scene",
                     source_hash="", style_hash="", relax_iters=None, scatter=True):
    P = preset.placement
    Ww, Hh = target["raster_size"]
    A = max(Ww, Hh)
    rng = np.random.default_rng(seeds["layout"])
    prng = np.random.default_rng(seeds["wardrobe"])
    p, nu, hmean = density_field(target, lut, A)
    total = float(p.sum())
    N = int(rng.poisson(total)) if total > 0 else 0
    flat = p.ravel() / max(total, 1e-12)
    idx = rng.choice(flat.size, size=N, replace=True, p=flat) if N else np.zeros(0, int)
    pts = np.stack([idx % Ww + rng.random(N), idx // Ww + rng.random(N)], 1).astype(np.float64)
    iters = P.get("relax_iters", 3) if relax_iters is None else relax_iters
    if iters and N > 1:
        W = target["W"]
        imp = np.clip(W[np.clip(pts[:, 1].astype(int), 0, Hh - 1), np.clip(pts[:, 0].astype(int), 0, Ww - 1)], 1, None)
        damp = 1.0 / imp
        pts = _lloyd(pts, p, A, iters, P.get("relax_step", 0.6), damp, rng)
    xi = np.clip(pts[:, 0].astype(int), 0, Ww - 1)
    yi = np.clip(pts[:, 1].astype(int), 0, Hh - 1)
    keep = target["active"][yi, xi]
    pts, xi, yi = pts[keep], xi[keep], yi[keep]
    lo, hi = target["h_lo"][yi, xi], target["h_hi"][yi, xi]
    grp = target["group"][yi, xi]
    D = P.get("detail")
    det = None
    if D:
        det = (target["W"][yi, xi] >= D["W_above"]) & np.isin(grp, [G[g] for g in D["groups"]])
    hgt = _draw_heights(lo, hi, rng, P.get("size_law"), det)
    if det is not None:
        hgt = np.where(det, hgt * D.get("height_scale", 1.0), hgt)
    xy = pts / A
    # footprint thinning (greedy, random order, seeded)
    order = rng.permutation(len(xy))
    keep = _thin(xy, hgt, P.get("min_sep", 0.18), order)
    xy, hgt, grp = xy[keep], hgt[keep], grp[keep]
    if det is not None:
        det = det[keep]
    groups = palette_groups(target, preset.family, preset)
    pals = _palettes_for(grp, groups, prng, target["T_rel"][np.clip((xy[:, 1] * A).astype(int), 0, Hh - 1),
                                                         np.clip((xy[:, 0] * A).astype(int), 0, Ww - 1)])
    aids = _draw_assets(atlas, preset, [GROUPS[g] for g in grp], prng, det)
    jit = rng.random(len(xy))
    objs = [_make_obj(i + 1, aids[i], xy[i], hgt[i], GROUPS[grp[i]], pals[i], atlas, "foreground", jit[i])
            for i in range(len(xy))]
    # scatter layer (independent stream)
    if scatter:
        objs += scatter_layer(target, preset, atlas, seeds["scatter"], groups, ext, start_id=len(objs) + 1)
    scene = PlacementScene(scene_id=scene_id, frame_aspect=tuple(preset.canvas["aspect"]),
                           style_id=preset.preset_id, style_hash=style_hash or preset.content_hash(),
                           atlas_hash=atlas.atlas_hash, source_hash=source_hash, seeds=dict(seeds), objects=objs,
                           provenance=dict(initializer="weighted_sampling+partial_lloyd_v1", relax_iters=iters,
                                           expected_foreground=total, lut=lut.data.get("lut_id")))
    return scene


def _draw_heights(lo, hi, rng, law=None, no_tail=None):
    """Figure heights in [lo, hi] per point.

    Default (law None): uniform, as in every preset up to v7 (same random stream).
    law = {"kind": "loguniform", "tail_p": p, "tail_scale": [a, b]}: log-uniform in [lo, hi]
    (as many small as large figures, perceptually even), and a share tail_p of figures
    enlarged by a factor in [a, b]: readable motifs of clearly different sizes, as in the
    approved examples, instead of a carpet of equal dots.
    """
    u = rng.random(len(lo))
    if not law:
        return lo + (hi - lo) * u
    h = lo * np.exp(np.log(np.maximum(hi, 1e-9) / np.maximum(lo, 1e-9)) * u)
    tp = float(law.get("tail_p", 0.0))
    if tp > 0:
        a, b = law.get("tail_scale", [1.4, 2.0])
        v = rng.random(len(lo))
        w = rng.random(len(lo))
        big = v < tp
        if no_tail is not None:
            big &= ~no_tail
        h = np.where(big, h * (a + (b - a) * w), h)
    return h


def _thin(xy, h, min_sep, order):
    tree = cKDTree(xy)
    alive = np.ones(len(xy), bool)
    for i in order:
        if not alive[i]:
            continue
        for j in tree.query_ball_point(xy[i], min_sep * h[i]):
            if j != i and alive[j]:
                alive[j] = False
    return np.nonzero(alive)[0]


def _palettes_for(grp, groups, prng, tone=None):
    """Batch palette sampling per group (deterministic order: groups in GROUPS order)."""
    pals = np.zeros((len(grp), 5, 3), np.float32)
    for gi, gname in enumerate(GROUPS):
        m = np.nonzero(grp == gi)[0]
        if len(m):
            pals[m] = sample_many(groups[gname], prng, len(m), tone=None if tone is None else tone[m])
    return pals


def _make_obj(iid, aid, p, h, gname, pal, atlas, layer, jit):
    off = atlas.mass_offset(aid)            # (dx, dy) of visual mass from feet, in units of h
    ax = p[0] - off[0] * h
    ay = p[1] - off[1] * h
    return MotifInstance(instance_id=int(iid), asset_id=aid, anchor_xy=(float(ax), float(ay)),
                         projected_height=float(h), palette=to_dict(pal), palette_group=gname, layer=layer,
                         depth_key=float(ay + 1e-4 * jit))


def scatter_layer(target, preset, atlas, seed, groups, ext, start_id=1):
    """Sparse fringe figures around the silhouette and across the background."""
    S = preset.scatter
    rng = np.random.default_rng(seed)
    prng = np.random.default_rng(seed + 1)
    Ww, Hh = target["raster_size"]
    A = max(Ww, Hh)
    sil = target["silhouette"] & (target["dispersal"] > 0.5)
    dist = ndi.distance_transform_edt(~sil) / A          # canvas units from the silhouette
    rho = S["near_density"] * np.exp(-dist / S["decay"]) + S["far_density"]
    nb = S.get("near_boost")                 # opt-in (v8.5+): the bust breaks up into more walkers around it
    if nb:
        yy = (np.arange(Hh, dtype=np.float32)[:, None] + 0.5) / A
        t = np.clip((yy - nb["y0"]) / max(nb["y1"] - nb["y0"], 1e-6), 0, 1)
        t = t * t * (3 - 2 * t)
        rho = rho + nb["gain"] * S["near_density"] * np.exp(-dist / nb.get("decay", S["decay"])) * t
    rho[sil] = S["near_density"] * S.get("inside_fraction", 0.0)
    if target.get("blocked") is not None:    # areas the user cleared ("remove" correction)
        rho[target["blocked"]] = 0.0
    if "inside_min_T" in S:                  # opt-in (v7+): visitors on the subject only on open light areas,
        # i.e. light everywhere within inside_clear (canvas units) so none stands on a feature
        r = max(1, int(round(S.get("inside_clear", 0.0) * A)))
        light = ndi.minimum_filter(target["T_rel"], size=2 * r + 1) >= S["inside_min_T"]
        rho[sil & ~light] = 0.0
    px_area = (1.0 / A) ** 2
    lam = rho * px_area
    N = int(rng.poisson(lam.sum()))
    flat = lam.ravel() / max(lam.sum(), 1e-12)
    idx = rng.choice(flat.size, size=N, replace=True, p=flat) if N else np.zeros(0, int)
    pts = np.stack([idx % Ww + rng.random(N), idx // Ww + rng.random(N)], 1) / A
    hs = S["heights"][0] + (S["heights"][1] - S["heights"][0]) * rng.random(N)
    # Poisson-disk style rejection: isolated figures keep apart (dart throwing order)
    keep = _thin(pts, hs, S.get("min_sep", 1.2), rng.permutation(N))
    pts, hs = pts[keep], hs[keep]
    m = (pts[:, 0] > 0.01) & (pts[:, 0] < ext[0] - 0.01) & (pts[:, 1] > 0.015) & (pts[:, 1] < ext[1] - 0.01)
    pts, hs = pts[m], hs[m]
    pals = sample_many(groups["fringe"], prng, len(pts))
    aids = _draw_assets(atlas, preset, ["fringe"] * len(pts), prng)
    jit = rng.random(len(pts))
    return [_make_obj(start_id + i, aids[i], pts[i], hs[i], "fringe", pals[i], atlas, "scatter", jit[i])
            for i in range(len(pts))]
