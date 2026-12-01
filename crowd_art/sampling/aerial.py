"""Aerial-crowd drawing engine (Stage 23).

A different family from the tonal people style: the portrait is DRAWN by a sparse crowd
seen from above, the way a stipple drawing is made of dots. Only the dark shapes and
the contour lines of the subject are populated; light areas stay bare ground.

    photo analysis ─▶ drawing map D (0 = bare ground, 1 = packed crowd)
                         = max(tone darkness, dark-line strength, shadow-side outline)
                  ─▶ variable-radius blue-noise darts (radius ∝ 1/√D)
                  ─▶ headings that follow the local contour direction (streams of walkers),
                     lying figures on thin horizontal lines, a pose mix, wardrobe groups
                  ─▶ a few stray walkers on the open ground and a dissolving lower edge

The result is an ordinary PlacementScene, so the existing renderer, export, film,
mockup and caption code work unchanged. Deterministic for a seed.
"""
from __future__ import annotations

import math

import cv2
import numpy as np
from scipy import ndimage as ndi

from ..analysis.target import dark_ridges
from ..color import srgb8_to_linear
from ..schemas import MotifInstance, PlacementScene
from ..style.palettes import PARTS, SKIN, HAIR, SHOES, sample_many, to_dict


# ------------------------------------------------------------------ palettes ----

DARK_TOPS = [[18, 18, 20, 6], [30, 30, 34, 5], [44, 44, 48, 3], [26, 30, 44, 2], [58, 58, 62, 1.5], [40, 34, 30, 1.5]]
DARK_BOTTOMS = [[16, 16, 18, 6], [28, 28, 32, 4], [44, 46, 52, 2], [36, 44, 64, 1.5], [70, 70, 74, 0.8]]
LIGHT_TOPS = [[232, 232, 228, 4], [196, 198, 200, 3], [150, 152, 156, 2], [214, 206, 192, 1.5]]
BRIGHT_TOPS = [[214, 40, 44, 3], [36, 92, 196, 3], [242, 196, 40, 2], [40, 160, 90, 2], [130, 60, 170, 2],
               [236, 110, 40, 2], [40, 170, 196, 1.5], [222, 80, 150, 1.5], [120, 200, 70, 1]]
BRIGHT_BOTTOMS = [[30, 30, 34, 4], [44, 60, 104, 3], [160, 150, 130, 1], [90, 90, 94, 1]]


def aerial_groups(accent_srgb8=None):
    g = {
        # dark-clad figures: the line work of the drawing
        "ink": dict(top=DARK_TOPS, bottom=DARK_BOTTOMS, skin=SKIN, hair=HAIR, shoes=SHOES),
        # a white / grey shirt here and there catches the light inside the dark masses
        "shirt": dict(top=LIGHT_TOPS, bottom=DARK_BOTTOMS, skin=SKIN, hair=HAIR, shoes=SHOES),
        # bright tops sprinkled through the crowd (confetti colour)
        "colour": dict(top=BRIGHT_TOPS, bottom=BRIGHT_BOTTOMS, skin=SKIN, hair=HAIR, shoes=SHOES),
    }
    if accent_srgb8 is not None:
        r, gg, b = [float(v) for v in accent_srgb8]
        sw = [[r, gg, b, 4], [r * 0.82, gg * 0.82, b * 0.82, 2], [min(255, r * 1.1), min(255, gg * 1.1), min(255, b * 1.1), 2]]
        g["accent"] = dict(top=sw, bottom=[[r * 0.7, gg * 0.7, b * 0.7, 3], [26, 26, 30, 1]], skin=SKIN, hair=HAIR,
                           shoes=[[r * 0.6, gg * 0.6, b * 0.6, 2], [24, 24, 26, 2]])
    return g


# ------------------------------------------------------------- drawing map ----

def _norm01(x, m=None, lo=2, hi=98):
    v = x[m] if m is not None and m.any() else x.ravel()
    a, b = np.percentile(v, lo), np.percentile(v, hi)
    return np.clip((x - a) / max(b - a, 1e-6), 0, 1)


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def strand_field(theta, h_px, rng, length_h=2.2, width_h=0.45, n_orient=8):
    """Streaky noise aligned with the local contour direction theta (screen angle): long along the
    strokes, narrow across. Built from white noise blurred by n_orient oriented anisotropic Gaussian
    kernels; each pixel takes the kernel nearest its orientation. Returns values in [0, 1]."""
    H, W = theta.shape
    noise = rng.standard_normal((H, W)).astype(np.float32)
    sl, sw = max(1.0, length_h * h_px / 2.5), max(0.6, width_h * h_px / 2.5)
    r = int(3 * sl) + 1
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    out = np.zeros((H, W), np.float32)
    best = np.full((H, W), 1e9, np.float32)
    for k in range(n_orient):
        a = math.pi * k / n_orient
        u = xx * math.cos(a) + yy * math.sin(a)
        v = -xx * math.sin(a) + yy * math.cos(a)
        ker = np.exp(-0.5 * ((u / sl) ** 2 + (v / sw) ** 2)).astype(np.float32)
        ker /= np.sqrt((ker ** 2).sum())
        resp = cv2.filter2D(noise, -1, ker, borderType=cv2.BORDER_REFLECT)
        d = np.abs(((theta - a) + math.pi / 2) % math.pi - math.pi / 2)
        sel = d < best
        out[sel] = resp[sel]
        best[sel] = d[sel]
    return 0.5 + 0.5 * np.tanh(out / 1.0)


def drawing_map(sa, f, P, user, rng=None):
    """D in [0, 1] on the analysis raster + auxiliary maps. P = preset.placement['aerial']."""
    Y = f["Y"].astype(np.float32)
    subj = f["subject"].astype(bool)
    Ha, Wa = Y.shape
    A = max(Ha, Wa)
    feats = sa.features
    iod = float(feats.get("iod_canvas", 0.15)) * A if sa.mode == "portrait" else 0.15 * A
    h_px = float(P["height"]) * float(user.get("size", 1.0)) * A
    # lightness, normalised over the subject (robust to exposure), then local contrast
    L = np.cbrt(np.clip(Y, 1e-5, 1.0))
    Ln = _norm01(L, subj, 3, 99)
    # the face is exposed for itself (as an artist would): its lightness is judged against the face's
    # own range, so a dark-skinned face next to a white shirt is drawn by its features and shadows,
    # not filled solid. Soft blend at the face boundary.
    face0 = f.get("face", np.zeros_like(subj)).astype(bool)
    if face0.sum() > 200 and P.get("face_exposure", 1.0) > 0:
        Lf = _norm01(L, face0, P.get("face_lo_pct", 2), P.get("face_hi_pct", 99.5))
        wf = np.clip(ndi.gaussian_filter(face0.astype(np.float32), 0.08 * iod) * 1.6, 0, 1) * P.get("face_exposure", 1.0)
        Ln = Ln * (1 - wf) + Lf * wf
    loc = ndi.gaussian_filter(Ln, P.get("local_sigma_iod", 0.22) * iod)
    Lc = np.clip(Ln + P.get("local_gain", 0.55) * (Ln - loc), 0, 1)
    g = float(user.get("gamma", 1.0))
    Lc = Lc ** (1.0 / max(g, 1e-3))
    c = float(user.get("contrast", 1.0))
    t_dark, t_light = P.get("tone_dark", 0.18), P.get("tone_light", 0.56)
    mid = 0.5 * (t_dark + t_light)
    half = 0.5 * (t_light - t_dark) / max(c, 1e-3)
    tone = 1.0 - _smoothstep(mid - half, mid + half, Lc)              # 1 = dark
    tone = tone ** P.get("tone_power", 1.25)
    # dark lines (lids, lash line, lip line, nostrils, brow edges, hair strands) at figure scale
    logY = np.log(np.maximum(Y, 1e-4)).astype(np.float32)
    rid = np.zeros_like(Y)
    for s_mul, w in P.get("ridge_scales", [[0.18, 1.0], [0.32, 0.8]]):
        r = dark_ridges(logY, max(0.7, s_mul * h_px))
        rid = np.maximum(rid, w * _norm01(r, subj, 50, 99.5))
    rid = _smoothstep(P.get("ridge_lo", 0.35), P.get("ridge_hi", 0.85), rid)
    # outline: the subject silhouette where the photo shows an edge, stronger on the shadow side
    sil = np.zeros_like(Y)
    if P.get("outline", 0.0) > 0:
        band = subj ^ ndi.binary_erosion(subj, iterations=max(1, int(0.25 * h_px)))
        gx = ndi.gaussian_filter(L, 1.2, order=(0, 1))
        gy = ndi.gaussian_filter(L, 1.2, order=(1, 0))
        gm = _norm01(np.hypot(gx, gy), band, 20, 98)
        dark_side = 1.0 - _norm01(ndi.gaussian_filter(L, 0.08 * iod), subj, 5, 95)
        sil = band * gm * (0.35 + 0.65 * dark_side) * P["outline"]
        sil = ndi.gaussian_filter(sil, 0.18 * h_px)
        sil = _norm01(sil, band, 5, 99) * band
    face = f.get("face", np.zeros_like(subj)).astype(bool)
    hair = f.get("hair", np.zeros_like(subj)).astype(bool)
    clothing = f.get("clothing", np.zeros_like(subj)).astype(bool)
    w_tone = np.where(face, P.get("face_tone_weight", 0.85), 1.0)
    D = np.maximum.reduce([tone * w_tone, rid * P.get("ridge_weight", 1.0), sil])
    zone = np.zeros_like(Y)
    beard = np.zeros_like(Y)
    keepout = np.zeros_like(Y)
    eyez = np.zeros_like(Y)
    chains = []
    if (P.get("landmarks") and sa.mode == "portrait" and "landmarks" in feats and "face_a" in f and face.sum() > 200):
        lm = np.asarray(feats["landmarks"], float) * A
        Dface, zone, keepout, domain, eyez, chains = _face_drawing_lm(f, P, L, face, subj, rid, iod, h_px, lm)
        if P.get("hair_outside_face_model", False):
            # Stage 26 (user: "I liked the hair on the previous one"): the face model ends where the hair
            # begins, so the hair keeps the v2 drawing (tone, strands, temples and sideburns)
            domain = domain * (1 - (hair & (f["face_b"] < P.get("beard_from_b", 0.2))))
        wf = np.clip(ndi.gaussian_filter(domain, 0.04 * iod) * 1.4, 0, 1)
        D = D * (1 - wf) + Dface * wf
        hair = hair & ~((domain > 0.5) & (f["face_b"] > 0.2))      # beards are drawn by the face model
    elif P.get("skin_mode") == "features" and sa.mode == "portrait" and "face_a" in f and face.sum() > 200:
        Dface, zone, beard = _face_drawing(f, P, L, face, rid, iod)
        wf = np.clip(ndi.gaussian_filter(face.astype(np.float32), 0.05 * iod) * 1.4, 0, 1)
        D = D * (1 - wf) + Dface * wf
    # hair reads as a flowing mass: a floor of density inside the hair, modulated by its strands
    if hair.any():
        D = np.where(hair, np.maximum(D, P.get("hair_floor", 0.35) * (0.5 + 0.5 * _norm01(-L, hair))), D)
    # clothing: Alan-style garments are drawn by their dark folds and edges, lighter fabric stays open
    if clothing.any():
        D = np.where(clothing, D * P.get("clothing_weight", 0.9), D)
    # the drawing lives on the subject (slightly dilated so outlines can sit on the edge)
    reach = ndi.binary_dilation(subj, iterations=max(1, int(0.3 * h_px)))
    D = D * reach
    # bottom dissolve: below the chest the crowd thins out and scatters
    dis = np.ones_like(Y)
    if sa.mode == "portrait" and "chin_est" in feats:
        chin_y = feats["chin_est"][1] * A
        y0 = chin_y + P.get("dissolve_start_iod", 1.1) * iod
        Ld = P.get("dissolve_len_iod", 1.4) * iod
        yy = np.arange(Ha, dtype=np.float32)[:, None]
        dis = np.clip(1.0 - (yy - y0) / max(Ld, 1.0), P.get("dissolve_floor", 0.0), 1.0) * np.ones((1, Wa), np.float32)
        D = D * dis
    # broad dark masses (hair, dark garments) are not packed solid: they are capped and broken into
    # strands that follow the contour flow, so open ground shows between streams of walkers
    feat_map = np.clip(f["features"], 0, 1) * face if "features" in f else np.zeros_like(Y)
    if zone.any():
        feat_map = zone * face
    keep_full = np.maximum(rid, feat_map)                     # lines and facial features may pack fully
    cap = P.get("mass_cap", 0.72)
    D = np.minimum(D, cap + (1 - cap) * keep_full)
    if P.get("strand_amp", 0.0) > 0:
        sg0 = max(0.8, P.get("flow_sigma_h", 0.9) * h_px)
        Tx = ndi.gaussian_filter(L, 1.0, order=(0, 1))
        Ty = ndi.gaussian_filter(L, 1.0, order=(1, 0))
        Jxx0, Jyy0, Jxy0 = (ndi.gaussian_filter(v, sg0) for v in (Tx * Tx, Ty * Ty, Tx * Ty))
        th0 = 0.5 * np.arctan2(2 * Jxy0, Jxx0 - Jyy0) + math.pi / 2
        st = strand_field(th0, h_px, rng if rng is not None else np.random.default_rng(0),
                          P.get("strand_len_h", 2.2), P.get("strand_width_h", 0.45))
        mass = ndi.gaussian_filter(tone * (1 - keep_full), 0.6 * h_px)
        amp = P["strand_amp"] * np.clip(mass * 1.3, 0, 1)
        D = D * (1 - amp + amp * 2.0 * st).clip(0, 1.25)
    # fade where the photograph ends (a crop edge is not part of the subject's contour)
    valid = f.get("valid")
    if valid is not None and P.get("photo_edge_fade_h", 0) > 0:
        dv = ndi.distance_transform_edt(valid)
        D = D * np.clip(dv / (P["photo_edge_fade_h"] * h_px), 0, 1) ** 1.5
    D = ndi.gaussian_filter(D, P.get("blur_h", 0.12) * h_px)
    # facial features (eyes, brows, nose, mouth) are drawn with the densest, tightest masses
    if "features" in f and P.get("feature_gain", 0.0):
        fg = zone if zone.any() else np.clip(f["features"], 0, 1)
        D = D * (1.0 + P["feature_gain"] * fg * (D > P.get("floor", 0.06)))
    D = np.clip(D * P.get("gain", 1.0), 0, 1)
    D = D * (1 - keepout)                                   # the white of the eye, teeth: open ground
    if P.get("chains") and sa.mode == "portrait" and "face_a" in f and P.get("head_outline", 0) > 0:
        chains = chains + _head_outline(f, P, L, subj, hair, h_px, iod, chains)
    open_side = None
    if sa.mode == "portrait" and P.get("effects", False):
        from . import aerial_effects as FX
        eff = FX.resolve_settings(user.get("effects"))
        o = eff["open_side"]
        if eff["mode"] != "off" and o["on"]:
            side, contrast = FX.light_side(f, sa)
            if o["side"] != "auto":
                side, contrast = o["side"], 1.0
            if side and (contrast >= P.get("effect_open_side_contrast", 0.12) or eff["mode"] == "custom"):
                open_side = dict(kind="open_side", side=side, amount=float(o["amount"]), contrast=round(float(contrast), 3),
                                 auto=o["side"] == "auto")
                chains, D = FX.apply_open_side(chains, D, f, open_side, h_px)
    if chains:
        D = D * (1 - chain_band(D.shape, chains, h_px, P))
    D[D < P.get("floor", 0.06)] = 0.0
    # contour direction: structure tensor of the drawing (tangent = along the strokes)
    sg = max(0.8, P.get("flow_sigma_h", 0.9) * h_px)
    Dx = ndi.gaussian_filter(D, 1.0, order=(0, 1))
    Dy = ndi.gaussian_filter(D, 1.0, order=(1, 0))
    Jxx, Jyy, Jxy = (ndi.gaussian_filter(v, sg) for v in (Dx * Dx, Dy * Dy, Dx * Dy))
    theta = 0.5 * np.arctan2(2 * Jxy, Jxx - Jyy) + math.pi / 2      # tangent angle (screen, y down)
    lam1 = 0.5 * (Jxx + Jyy + np.sqrt((Jxx - Jyy) ** 2 + 4 * Jxy ** 2))
    lam2 = 0.5 * (Jxx + Jyy - np.sqrt((Jxx - Jyy) ** 2 + 4 * Jxy ** 2))
    coh = np.where(lam1 > 1e-9, ((lam1 - lam2) / np.maximum(lam1 + lam2, 1e-12)) ** 2, 0.0)
    line = np.clip(rid * (1 - tone * 0.6), 0, 1)                       # thin dark lines (not masses)
    accent = f.get("accent", np.zeros_like(subj)).astype(bool)
    return dict(D=D.astype(np.float32), theta=theta.astype(np.float32), coh=coh.astype(np.float32),
                line=line.astype(np.float32), dissolve=dis.astype(np.float32), h_px=h_px, iod_px=iod,
                face=face, hair=hair, accent=accent, subject=subj, zone=zone.astype(np.float32),
                eyez=eyez.astype(np.float32), chains=chains, open_side=open_side)


def _head_outline(f, P, L, subj, hair, h_px, iod, chains):
    """The head's silhouette where no hair draws it (bald scalp, shaved sides, ears): a file of walkers
    along the subject edge above the jaw, weighted by the edge contrast. Parts already drawn by the face
    contour or covered by hair are left out."""
    a, b = f["face_a"], f["face_b"]
    valid = f.get("valid", np.ones_like(subj))
    m = subj.astype(np.uint8)
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return []
    near_hair = _grow(hair.astype(np.float32), max(1, int(P.get("head_outline_hair_gap_h", 0.6) * h_px))) > 0.5
    drawn = chain_band(subj.shape, [c for c in chains if c["kind"] == "contour"], h_px, P) > 0.05
    drawn = _grow(drawn.astype(np.float32), max(1, int(0.6 * h_px))) > 0.5
    dv = ndi.distance_transform_edt(valid)
    Ls = ndi.gaussian_filter(L, 0.6 * h_px)
    gx = ndi.gaussian_filter(Ls, 1.0, order=(0, 1))
    gy = ndi.gaussian_filter(Ls, 1.0, order=(1, 0))
    gm = np.hypot(gx, gy)
    out = []
    for c in cs:
        q = c[:, 0, :].astype(float)
        if len(q) < 20:
            continue
        aa, bb = _samp(a, q), _samp(b, q)
        ok = ((bb < P.get("head_outline_to_b", 1.0)) & (np.abs(aa) < P.get("head_outline_half_width", 1.9)) &
              ~_samp(near_hair, q) & ~_samp(drawn, q) & (_samp(dv, q) > 2.5 * h_px))
        g = _samp(gm, q)
        ref = np.percentile(g[ok], 90) if ok.sum() > 10 else 1.0
        wv = P.get("head_outline", 0.8) * (0.45 + 0.55 * np.clip(g / max(ref, 1e-6), 0, 1))
        # contiguous runs (the contour is closed: rotate so a run does not straddle the start)
        if not ok.all():
            k0 = int(np.argmin(ok))
            q, ok, wv = np.roll(q, -k0, 0), np.roll(ok, -k0), np.roll(wv, -k0)
        run = []
        for i in range(len(q) + 1):
            if i < len(q) and ok[i]:
                run.append(i)
            else:
                if len(run) * 1.0 > 2.5 * h_px:
                    rp = q[run][:: max(1, int(0.25 * h_px))]
                    if len(rp) > 5:                                      # smooth the pixel staircase
                        rp = ndi.gaussian_filter1d(rp, 1.5, axis=0, mode="nearest")
                    out.append(_chain("head", rp, wv[run][:: max(1, int(0.25 * h_px))], P.get("head_step_h", 0.42),
                                      1, 1.0, min_w=0.2))
                run = []
    return out


NOSE_IOD, MOUTH_IOD, CHIN_IOD = 0.52, 0.89, 1.62      # same face geometry as analysis/source.py
_face_debug = {}                                        # last face maps (debug tool only)


def _face_drawing(f, P, L, face, rid, iod):
    """Feature-first drawing of the face (Stage 24).

    In the reference works the face is drawn only by its features: eyes, brows, nostrils and the nose's
    shadow edge, the lips, ears, a beard or moustache, and anything that sits on the skin (glasses,
    scars, moles). Bare skin (forehead, cheeks, jaw, neck) stays open ground, whatever its shading.

    Darkness is measured against the local skin (a skin-weighted blur of face-normalised lightness), so
    broad shading on a cheek or a dark complexion does not count; only marks darker than the skin around
    them do. Inside feature zones a moderate mark is drawn; on bare skin only a strong one is.
    Returns (D_face, feature_zone, beard), each in [0, 1]."""
    a, b = f["face_a"], f["face_b"]
    Lf = _norm01(L, face, 2, 99.5)
    q = np.percentile(Lf[face], P.get("skin_ref_pct", 40))
    w = face * (1.0 / (1.0 + np.exp(-(Lf - q) / 0.04)))           # skin pixels, not the dark marks
    s = P.get("skin_ref_sigma_iod", 0.18) * iod
    S = ndi.gaussian_filter(Lf * w, s) / np.maximum(ndi.gaussian_filter(w, s), 1e-4)
    rel_big = np.clip(S - Lf, 0, 1)                                # darker than the lit skin (beard test)
    rel = rel_big
    if P.get("mark_close_iod", 0) > 0:
        # marks are NARROW dark shapes: a grey closing removes dark shapes narrower than the kernel, so
        # (closing - L) keeps lids, irises, nostrils, the lip line, glasses frames and scars, while a broad
        # shadow (a shaded half-face, a cheek in shade) counts as skin and stays open ground
        kd = max(3, int(round(P["mark_close_iod"] * iod)) | 1)
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kd, kd))
        C = cv2.morphologyEx(Lf.astype(np.float32), cv2.MORPH_CLOSE, ker)
        C = ndi.gaussian_filter(C, 0.03 * iod)
        rel = np.clip(C - Lf, 0, 1)

    def ell(ca, cb, ra, rb):                                       # flat-topped soft ellipse
        return np.exp(-(((a - ca) / ra) ** 2 + ((b - cb) / rb) ** 2) ** 2)
    zones = dict(
        eyes=np.maximum(ell(-0.5, 0.0, 0.33, 0.19), ell(0.5, 0.0, 0.33, 0.19)),
        brows=np.maximum(ell(-0.5, -0.30, 0.38, 0.15), ell(0.5, -0.30, 0.38, 0.15)),
        nose=np.maximum(ell(0.0, NOSE_IOD + 0.02, 0.30, 0.14), 0.7 * ell(0.0, 0.28, 0.20, 0.22)),
        mouth=ell(0.0, MOUTH_IOD, 0.48, 0.20),
        ears=np.maximum(ell(-1.12, 0.25, 0.24, 0.42), ell(1.12, 0.25, 0.24, 0.42)),
    )
    zone = np.maximum.reduce(list(zones.values())).astype(np.float32)
    # per-feature thresholds: the lip line is a faint mark and needs a low bar; the shadow under the
    # nose is broad and dark and needs a higher one, or it swallows the nostrils and the upper lip
    kz = P.get("zone_threshold_scale", {"eyes": 1.0, "brows": 1.0, "nose": 1.0, "mouth": 1.0, "ears": 1.0})
    k = (sum(zones[n] * kz.get(n, 1.0) for n in zones) + 1e-3) / (sum(zones.values()) + 1e-3)
    d_feat = _smoothstep(P.get("feat_rel_lo", 0.08) * k, P.get("feat_rel_hi", 0.36) * k, rel)
    d_skin = _smoothstep(P.get("skin_rel_lo", 0.30), P.get("skin_rel_hi", 0.55), rel) * P.get("skin_weight", 0.7)
    r_skin = _smoothstep(P.get("skin_ridge_lo", 0.75), 1.0, rid) * P.get("skin_ridge_weight", 0.5)
    Dface = zone * np.maximum(d_feat, rid) + (1 - zone) * np.maximum(d_skin, r_skin)
    # beard / moustache: a textured mass darker than the skin in the lower face
    breg = (b > NOSE_IOD + P.get("beard_start_iod", 0.12)) & (b < CHIN_IOD + 0.35) & (np.abs(a) < 1.05)
    # hair texture: fine-scale grain well above the cheek skin's (smooth shading under the chin has none)
    hp = Lf - ndi.gaussian_filter(Lf, max(0.6, 0.02 * iod))
    tex = np.sqrt(ndi.gaussian_filter(hp * hp, 0.05 * iod))
    cheek = face & (np.abs(a) > 0.3) & (np.abs(a) < 0.8) & (b > 0.3) & (b < 0.65) & (rel < 0.1)
    t_ref = float(np.median(tex[cheek])) if cheek.sum() > 50 else float(np.median(tex[face]))
    tex_r = tex / max(t_ref, 1e-4)
    bpx = (breg & (rel_big > P.get("beard_rel", 0.16)) & (tex_r > P.get("beard_tex", 1.6))).astype(np.float32)
    _face_debug.update(rel=rel, tex=np.clip(tex_r / 4, 0, 1))
    bfrac = ndi.gaussian_filter(bpx, 0.07 * iod)
    beard = _smoothstep(0.35, 0.6, bfrac) * breg
    beard = beard * (1 - ell(0.0, MOUTH_IOD, 0.40, 0.09))          # keep the lips' own shape readable
    # a faint moustache or stubble is drawn lighter than a full beard (density follows the hair grain)
    bt = P.get("beard_tex", 1.6)
    thick = _smoothstep(bt, 2.5 * bt, ndi.gaussian_filter(tex_r, 0.1 * iod))
    beard = beard * (0.35 + 0.65 * thick)
    Dface = np.maximum(Dface, beard * P.get("beard_density", 0.5) * (0.45 + 0.55 * _smoothstep(0.1, 0.45, rel_big)))
    return Dface.astype(np.float32), zone, beard.astype(np.float32)


# ------------------------------------------------- landmark face drawing (Stage 25) ----

def _smooth(pts, n=5):
    """Catmull-Rom densification of a landmark polyline (n samples per segment)."""
    P = np.asarray(pts, float)
    if len(P) < 3:
        return P
    Q = np.vstack([P[0], P, P[-1]])
    out = []
    for i in range(1, len(Q) - 2):
        p0, p1, p2, p3 = Q[i - 1], Q[i], Q[i + 1], Q[i + 2]
        for t in np.linspace(0, 1, n, endpoint=False):
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(P[-1])
    return np.array(out)


def _raster(shape, pts, width=0.0, closed=False, fill=False):
    m = np.zeros(shape, np.uint8)
    q = np.round(np.asarray(pts, float) * 16).astype(np.int32).reshape(-1, 1, 2)
    if fill:
        cv2.fillPoly(m, [q], 255, cv2.LINE_AA, shift=4)
    else:
        cv2.polylines(m, [q], closed, 255, max(1, int(round(width))), cv2.LINE_AA, shift=4)
    return m.astype(np.float32) / 255.0


def _disc(shape, c, r):
    m = np.zeros(shape, np.uint8)
    cv2.circle(m, (int(round(c[0] * 16)), int(round(c[1] * 16))), max(1, int(round(r * 16))), 255, -1, cv2.LINE_AA, shift=4)
    return m.astype(np.float32) / 255.0


def _grow(m, px):
    if px <= 0:
        return m
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(px) + 1, 2 * int(px) + 1))
    return cv2.dilate(m.astype(np.float32), k)


def _shrink(m, px):
    if px <= 0:
        return m
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(px) + 1, 2 * int(px) + 1))
    return cv2.erode(m.astype(np.float32), k)


def _samp(img, pts):
    """Nearest-pixel samples of img at (n, 2) points (x, y)."""
    q = np.asarray(pts, float)
    xi = np.clip(np.round(q[:, 0]).astype(int), 0, img.shape[1] - 1)
    yi = np.clip(np.round(q[:, 1]).astype(int), 0, img.shape[0] - 1)
    return img[yi, xi]


def _chain(kind, pts, w, step, rows=1, scale=1.0, min_w=None, lie=None):
    """A feature line drawn as a file of walkers (Stage 26). pts (n, 2) analysis px, w per-vertex weight
    in [0, 1] (spacing widens where the line is faint; below min_w the line is left open), step in figure
    heights between neighbours at full weight, rows parallel files, scale = figure size multiplier."""
    pts = np.asarray(pts, float)
    w = np.broadcast_to(np.asarray(w, float), (len(pts),)).copy()
    return dict(kind=kind, pts=pts, w=np.clip(w, 0, 1), step=float(step), rows=int(rows), scale=float(scale),
                min_w=min_w, lie=lie)


def _hex_cluster(kind, c, r, step_px, inside=None, scale=1.0, min_pts=1, max_pts=None):
    """A compact cluster of walkers (iris, nostril): hexagonal packing in the disc of radius r around c,
    kept where `inside` (a mask) allows. At least min_pts points (along the disc's horizontal axis)."""
    c = np.asarray(c, float)
    pts = []
    n = int(math.ceil(r / max(step_px, 1e-3))) + 1
    for j in range(-n, n + 1):
        for i in range(-n, n + 1):
            q = c + np.array([(i + 0.5 * (j % 2)) * step_px, j * step_px * 0.866])
            if np.hypot(*(q - c)) <= r + 1e-6:
                pts.append(q)
    pts = np.array(pts) if pts else np.zeros((0, 2))
    if inside is not None and len(pts):
        pts = pts[_samp(inside, pts) > 0.5]
    if len(pts) < min_pts:
        k = np.arange(min_pts) - 0.5 * (min_pts - 1)
        pts = c + np.outer(k * step_px, [1.0, 0.0])
    if max_pts is not None and len(pts) > max_pts:
        pts = pts[np.argsort(np.hypot(*(pts - c).T), kind="stable")[:max_pts]]
    return dict(kind=kind, pts=pts, w=np.ones(len(pts)), step=0.0, rows=1, scale=float(scale), min_w=0.0, lie=0.0,
                exact=True)


def chain_points(chains, h_px, P, rng):
    """Walkers placed in file along each chain: arc-length stepping, the step widened by 1 / w^p where the
    line is faint, gaps where w < min_w. Returns (pts (n, 2), tangent angle (n,), lie share (n,), kinds)."""
    out_p, out_t, out_l, out_k = [], [], [], []
    pw = P.get("chain_weight_power", 0.8)
    for ch in chains:
        q, w = ch["pts"], ch["w"]
        if ch.get("exact"):                                  # a cluster: the points as given
            for pt in q:
                out_p.append(np.asarray(pt, float))
                out_t.append(rng.uniform(-math.pi, math.pi))
                out_l.append(0.0)
                out_k.append(ch["kind"])
            continue
        if len(q) < 2:
            continue
        seg = np.linalg.norm(np.diff(q, axis=0), axis=1)
        sl = np.concatenate([[0.0], np.cumsum(seg)])
        if sl[-1] < 0.3 * h_px:
            continue
        step0 = ch["step"] * h_px * ch["scale"]
        min_w = ch["min_w"] if ch["min_w"] is not None else P.get("chain_min_w", 0.22)
        lie = ch["lie"] if ch["lie"] is not None else P.get("chain_lie_share", 0.3)
        gap = P.get("chain_row_gap_h", 0.36) * h_px * ch["scale"]
        t = 0.5 * step0 * rng.random()
        while t <= sl[-1]:
            k = int(np.clip(np.searchsorted(sl, t) - 1, 0, len(seg) - 1))
            u = (t - sl[k]) / max(seg[k], 1e-9)
            pt = q[k] + u * (q[k + 1] - q[k])
            wt = w[k] + u * (w[k + 1] - w[k])
            d = (q[k + 1] - q[k]) / max(seg[k], 1e-9)
            if wt >= min_w:
                nrm = np.array([-d[1], d[0]])
                for r in range(ch["rows"]):
                    off = (r - 0.5 * (ch["rows"] - 1)) * gap
                    shift = 0.5 * step0 * (r % 2)                     # rows staggered like a crowd, not a grid
                    out_p.append(pt + nrm * off + d * shift)
                    out_t.append(math.atan2(d[1], d[0]))
                    out_l.append(lie)
                    out_k.append(ch["kind"])
                t += step0 / max(wt, 1e-3) ** pw
            else:
                t += step0
    if not out_p:
        return np.zeros((0, 2)), np.zeros(0), np.zeros(0), []
    # where two files meet (lid and iris, nose base and nostril) drop walkers that would stand on each other
    pts = np.array(out_p)
    dmin = P.get("chain_min_dist_h", 0.2) * h_px
    cell = {}
    keep = np.zeros(len(pts), bool)
    for i, (x, y) in enumerate(pts):
        cx, cy = int(x // dmin), int(y // dmin)
        hit = False
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for j in cell.get((gx, gy), ()):
                    if (pts[j, 0] - x) ** 2 + (pts[j, 1] - y) ** 2 < dmin * dmin:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        if not hit:
            keep[i] = True
            cell.setdefault((cx, cy), []).append(i)
    return pts[keep], np.array(out_t)[keep], np.array(out_l)[keep], [k for k, f in zip(out_k, keep) if f]


def chain_band(shape, chains, h_px, P):
    """Where the chains run: the drawing map is cleared there (plus a clearance) so the scattered crowd does
    not blur the files of walkers."""
    band = np.zeros(shape, np.float32)
    for ch in chains:
        if len(ch["pts"]) < 2 or ch.get("exact"):
            continue
        wd = ((ch["rows"] - 1) * P.get("chain_row_gap_h", 0.36) + 2 * P.get("chain_clear_h", 0.32)) * h_px * ch["scale"]
        band = np.maximum(band, _raster(shape, ch["pts"], wd))
    return band


def _skin_measures(f, P, L, face, iod):
    """Face-normalised lightness and three skin-relative measures:
    rel      narrow-mark darkness (grey closing minus L): lids, irises, nostrils, lip line, frames, scars
    rel_big  darkness against the lit skin around (broad: brows, lips, beards)
    tex_r    fine hair grain relative to the cheek skin (beards, moustaches, stubble)"""
    a, b = f["face_a"], f["face_b"]
    Lf = _norm01(L, face, 2, 99.5)
    q = np.percentile(Lf[face], P.get("skin_ref_pct", 40))
    w = face * (1.0 / (1.0 + np.exp(-(Lf - q) / 0.04)))
    s = P.get("skin_ref_sigma_iod", 0.18) * iod
    S = ndi.gaussian_filter(Lf * w, s) / np.maximum(ndi.gaussian_filter(w, s), 1e-4)
    rel_big = np.clip(S - Lf, 0, 1)
    kd = max(3, int(round(P.get("mark_close_iod", 0.25) * iod)) | 1)
    C = cv2.morphologyEx(Lf.astype(np.float32), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kd, kd)))
    rel = np.clip(ndi.gaussian_filter(C, 0.03 * iod) - Lf, 0, 1)
    hp = Lf - ndi.gaussian_filter(Lf, max(0.6, 0.02 * iod))
    tex = np.sqrt(ndi.gaussian_filter(hp * hp, 0.05 * iod))
    cheek = face & (np.abs(a) > 0.3) & (np.abs(a) < 0.8) & (b > 0.3) & (b < 0.65) & (rel < 0.1)
    t_ref = float(np.median(tex[cheek])) if cheek.sum() > 50 else float(np.median(tex[face]))
    return Lf, rel, rel_big, tex / max(t_ref, 1e-4), cheek


def _face_drawing_lm(f, P, L, face, subj, rid, iod, h_px, lm):
    """Draw THIS face's own features from its landmarks (Stage 25, after the user's second review).

    Each feature is drawn the way the reference works draw it, and only if the photo shows it:
      eyes      upper lid as a line of walkers, the iris/pupil as a packed cluster, the white of the
                eye kept open (keep-out), a light lower lid; sunglasses become filled lenses
      brows     filled shape, density from how dark the brow is (light brows stay sparse)
      nose      the side line (stronger on the shadow side), the nose base and the nostrils
      mouth     the lip line, mouth corners, the upper lip if darker than the skin, the shadow under the
                lower lip; an open mouth shows its teeth as open ground
      beard     moustache / goatee / beard / stubble from hair grain plus colour difference from the skin
                (grey and white beards count), kept apart from the lips by a gap of open ground
      contour   jaw line, cheeks and temples along the face oval, weighted by the photo's edge
      ears      outline and inner marks of skin outside the face oval
      marks     scars, moles, glasses frames: narrow marks on the bare skin
    Returns (D_face, zone, keepout, domain)."""
    from ..analysis import landmarks as LM
    shape = L.shape
    a, b = f["face_a"], f["face_b"]
    Lf, rel, rel_big, tex_r, cheek = _skin_measures(f, P, L, face, iod)
    g = lambda idx: lm[idx]
    wl = P.get("lm_line_h", 0.42) * h_px
    D = np.zeros(shape, np.float32)
    zone = np.zeros(shape, np.float32)
    keep = np.zeros(shape, np.float32)
    protect = np.zeros(shape, np.float32)                 # lid lines and irises: never cleared by a keep-out
    mx = lambda *xs: np.maximum.reduce([D, *xs])
    oval = _raster(shape, g(LM.FACE_OVAL), fill=True)
    use_chains = bool(P.get("chains", False))
    chains = []
    # --- marks on the bare skin (scars, moles, glasses frames, deep lines)
    D = mx(face * _smoothstep(P.get("skin_rel_lo", 0.30), P.get("skin_rel_hi", 0.55), rel) * P.get("skin_weight", 0.7),
           face * _smoothstep(P.get("skin_ridge_lo", 0.8), 1.0, rid) * P.get("skin_ridge_weight", 0.4))
    # --- eyes
    sun_any = False
    lid_lines = []
    eyez = np.zeros(shape, np.float32)
    for up, lo, iris in [(LM.EYE_L_UP, LM.EYE_L_LO, LM.IRIS_L), (LM.EYE_R_UP, LM.EYE_R_LO, LM.IRIS_R)]:
        U, Lo = _smooth(g(up)), _smooth(g(lo))
        opening = _raster(shape, np.vstack([U, Lo[::-1]]), fill=True)
        c = g(iris[0])
        r_iris = float(np.mean(np.linalg.norm(g(iris[1:]) - c, axis=1)))
        open_h = float(np.linalg.norm(g(up[4]) - g(lo[4])))
        around = _grow(opening, int(0.14 * iod)) * face
        sun = (around.sum() > 20 and float((rel_big * around).sum() / around.sum()) > P.get("sunglass_rel", 0.42)
               and float(Lf[opening > 0.5].mean() if (opening > 0.5).any() else 1) < P.get("sunglass_L", 0.22))
        zone = np.maximum(zone, _grow(opening, int(0.12 * iod)))
        eyez = np.maximum(eyez, _grow(opening, max(1, int(0.3 * h_px))))
        if sun:
            sun_any = True
            lens = _grow(opening, int(0.3 * iod)) * (rel_big > 0.25) * subj
            lens = ndi.binary_closing(lens > 0.5, iterations=3).astype(np.float32)
            D = mx(lens * 0.85, _raster(shape, U, wl))
            continue
        lidU = _raster(shape, U, wl)
        lid_lines.append(_raster(shape, U, 1.0))
        protect = np.maximum(protect, lidU)
        es = P.get("eye_scale", 1.0)
        if use_chains:
            # upper lid: a dense file of small walkers, a little past the outer corner (the lash line);
            # two files when the lash line is dark. Lower lid: a sparse file, only where it is marked.
            d0 = U[0] - U[min(3, len(U) - 1)]
            wing = U[0] + d0 / max(np.linalg.norm(d0), 1e-6) * P.get("lid_wing_iod", 0.05) * iod
            Uw = np.vstack([wing, U])
            dark = float(np.mean(_samp(ndi.gaussian_filter(rel_big, 0.03 * iod), U)))
            rows = 2 if dark > P.get("lid_two_rows_rel", 0.22) and open_h > 0.9 * h_px else 1
            chains.append(_chain("lid", Uw, P.get("lid_upper", 1.0), P.get("lid_step_h", 0.34), rows, es, lie=P.get("line_lie_share", 0.22)))
            wlo = _smoothstep(0.04, 0.22, _samp(ndi.gaussian_filter(rel, 0.03 * iod), Lo)) * P.get("lid_lower", 0.35)
            chains.append(_chain("lid_lower", Lo[1:-1], wlo[1:-1], P.get("lid_lower_step_h", 0.55), 1, es,
                                 min_w=P.get("lid_lower_min_w", 0.12), lie=0.2))
        else:
            D = mx(lidU * P.get("lid_upper", 1.0), _raster(shape, Lo, 0.8 * wl) * P.get("lid_lower", 0.35))
        if use_chains:
            # the iris/pupil: a compact dark cluster of small walkers inside the opening (Stage 26). A narrow
            # or smiling eye still gets its small clump under the lid, as in the references.
            ist = P.get("iris_step_h", 0.3) * h_px * es
            chains.append(_hex_cluster("iris", c, r_iris * P.get("iris_scale", 0.95), ist,
                                       _grow(opening, max(1, int(0.1 * h_px))), es,
                                       min_pts=2 if open_h > 0.25 * h_px else 1))
        if open_h > P.get("eye_open_min_h", 0.35) * h_px:
            iris_m = _disc(shape, c, r_iris * P.get("iris_scale", 0.95)) * _grow(opening, max(1, int(0.08 * h_px)))
            if not use_chains:
                D = mx(iris_m * P.get("iris_density", 1.0))
            protect = np.maximum(protect, iris_m)
            sclera = _shrink(opening, max(1, int(P.get("sclera_margin_h", 0.22) * h_px))) * \
                (1 - _grow(iris_m, max(1, int(P.get("iris_margin_h", 0.18) * h_px))))
            keep = np.maximum(keep, sclera)
        # crease and socket marks just around the eye (strong ones only, so the eye stays legible)
        band = _grow(opening, int(0.22 * iod)) * (1 - opening) * face
        if use_chains and P.get("eye_band_above_only", True):
            # Stage 26: only the crease above the eye; under-eye shadows and bags are not drawn
            u_ax = g(up[-1]) - g(up[0])
            nrm_e = np.array([-u_ax[1], u_ax[0]]) / max(np.linalg.norm(u_ax), 1e-6)
            if nrm_e[1] < 0:
                nrm_e = -nrm_e
            yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
            band = band * (((xx - c[0]) * nrm_e[0] + (yy - c[1]) * nrm_e[1]) < -0.2 * open_h)
        D = mx(band * _smoothstep(P.get("eye_band_lo", 0.14), P.get("eye_band_hi", 0.36), rel) * P.get("eye_band", 0.8))
        # glasses frames: narrow dark lines in a wider ring around the eye
        ring = _grow(opening, int(0.45 * iod)) * (1 - opening)
        D = mx(ring * _smoothstep(0.2, 0.42, rel) * 0.85)
    # --- brows
    for up, lo in [(LM.BROW_L_UP, LM.BROW_L_LO), (LM.BROW_R_UP, LM.BROW_R_LO)]:
        m = _grow(_raster(shape, np.vstack([_smooth(g(up)), _smooth(g(lo))[::-1]]), fill=True), int(0.1 * h_px))
        dark = float((rel_big * m).sum() / max(m.sum(), 1))
        dens = P.get("brow_min", 0.3) + (1 - P.get("brow_min", 0.3)) * _smoothstep(0.03, 0.25, dark)
        D = mx(m * dens * (0.45 + 0.55 * _smoothstep(0.02, 0.2, rel_big)))
        zone = np.maximum(zone, m)
    # --- a band of open lid skin above every upper lid, so brow and eye never merge into one mass
    #     (hooded eyes included); only a strong mark (a deep crease, a scar) survives in it
    if P.get("brow_gap", 0) > 0 and not sun_any and len(lid_lines) == 2:
        for line1, bl, eu, (bu, blo) in zip(lid_lines, (LM.BROW_L_LO, LM.BROW_R_LO), (LM.EYE_L_UP, LM.EYE_R_UP),
                                            ((LM.BROW_L_UP, LM.BROW_L_LO), (LM.BROW_R_UP, LM.BROW_R_LO))):
            above = np.maximum(_raster(shape, np.vstack([_smooth(g(bl)), _smooth(g(eu))[::-1]]), fill=True),
                               _raster(shape, np.vstack([_smooth(g(bu)), _smooth(g(blo))[::-1]]), fill=True))
            band = (_grow(line1, int(P.get("brow_gap_h", 0.8) * h_px)) - _grow(line1, max(1, int(0.24 * h_px)))) * above
            lid = _shrink(_raster(shape, np.vstack([_smooth(g(bl)), _smooth(g(eu))[::-1]]), fill=True), max(1, int(0.3 * h_px)))
            keep = np.maximum(keep, np.maximum(band, lid) * (1 - _smoothstep(0.45, 0.7, rel)) * P["brow_gap"])
    # --- nose
    def side_L(idx, out):
        pts = g(idx)
        n = np.array([pts[-1][1] - pts[0][1], -(pts[-1][0] - pts[0][0])])
        n = n / max(np.linalg.norm(n), 1e-6) * out
        samp = pts[len(pts) // 2:] + n * 0.15 * iod
        xi = np.clip(samp[:, 0].astype(int), 0, shape[1] - 1)
        yi = np.clip(samp[:, 1].astype(int), 0, shape[0] - 1)
        return float(Lf[yi, xi].mean())
    lL = side_L(LM.NOSE_SIDE_L, -1 if g(LM.NOSE_SIDE_L)[-1][0] < g(LM.NOSE_TIP)[0] else 1)
    lR = side_L(LM.NOSE_SIDE_R, 1 if g(LM.NOSE_SIDE_R)[-1][0] > g(LM.NOSE_TIP)[0] else -1)
    diff = lR - lL
    wb, wr = P.get("nose_side_base", 0.5), P.get("nose_side_range", 0.3)
    wsL = wb + np.clip(diff * 4, -0.25, wr)             # left side darker (diff > 0) -> left line stronger
    wsR = wb + np.clip(-diff * 4, -0.25, wr)
    relb = ndi.gaussian_filter(rel, 0.03 * iod)
    for idx, ws in [(LM.NOSE_SIDE_L, wsL), (LM.NOSE_SIDE_R, wsR)]:
        pts = _smooth(g(idx)[P.get("nose_side_start", 5):])
        if use_chains:
            wv = ws * P.get("nose_side", 1.0) * (0.55 + 0.45 * _smoothstep(0.02, 0.18, _samp(relb, pts)))
            chains.append(_chain("nose_side", pts, np.clip(wv, 0, 1), P.get("nose_step_h", 0.4), 1, 1.0))
        else:
            D = mx(_raster(shape, pts, 0.9 * wl) * ws * P.get("nose_side", 1.0) * (0.55 + 0.45 * _smoothstep(0.02, 0.18, rel)))
    base = _smooth(g(LM.NOSE_BASE))
    if use_chains:
        # the bottom of the nose, ala to ala under the tip (the nostril clusters sit on it)
        wv = P.get("nose_base", 0.55) * (0.45 + 0.55 * _smoothstep(0.03, 0.2, _samp(relb, base)))
        chains.append(_chain("nose_base", base, np.clip(wv / max(P.get("nose_base", 0.55), 1e-3), 0, 1),
                             P.get("nose_step_h", 0.4), 1, 1.0))
    else:
        D = mx(_raster(shape, base, 0.9 * wl) * P.get("nose_base", 0.55) * (0.45 + 0.55 * _smoothstep(0.03, 0.2, rel)))
    sub, aL, aR = g(LM.SUBNASALE), g(LM.ALA_L), g(LM.ALA_R)
    for al in (aL, aR):
        cN = 0.5 * (al + sub) + 0.15 * (g(LM.NOSE_TIP) - sub)
        rN = 0.32 * float(np.linalg.norm(al - sub))
        nm = _disc(shape, cN, rN)
        if use_chains:
            dk = float(np.mean(rel[nm > 0.5])) if (nm > 0.5).any() else 0.0
            if dk > P.get("nostril_min_rel", 0.04):
                n_max = int(round(P.get("nostril_max", 2) + 2 * _smoothstep(0.08, 0.3, dk)))
                chains.append(_hex_cluster("nostril", cN, rN * P.get("nostril_scale", 0.7),
                                           P.get("nostril_step_h", 0.36) * h_px, None, 1.0, min_pts=1, max_pts=n_max))
        else:
            D = mx(nm * np.maximum(_smoothstep(0.06, 0.28, rel), 0.45 * _disc(shape, cN, 0.55 * rN)) * P.get("nostril", 1.0))
    nose_poly = np.vstack([g(LM.NOSE_SIDE_L)[2:], g(LM.NOSE_BASE)[::-1][1:-1], g(LM.NOSE_SIDE_R)[2:][::-1]])
    zone = np.maximum(zone, _grow(_raster(shape, nose_poly, fill=True), int(0.1 * h_px)))
    # --- mouth
    uo, lo_, ui, li = (_smooth(g(x)) for x in (LM.LIP_UP_OUT, LM.LIP_LO_OUT, LM.LIP_UP_IN, LM.LIP_LO_IN))
    mw = float(np.linalg.norm(g(61) - g(291)))
    gap = float(np.linalg.norm(g(13) - g(14)))
    lips = _raster(shape, np.vstack([uo, lo_[::-1]]), fill=True)
    up_lip = _raster(shape, np.vstack([uo, ui[::-1]]), fill=True)
    lo_lip = _raster(shape, np.vstack([li, lo_[::-1]]), fill=True)
    is_open = gap > P.get("mouth_open_ratio", 0.12) * mw
    if use_chains:
        # the lip line as a file of walkers; an open mouth has two (upper and lower inner contours)
        chains.append(_chain("lip_line", ui, P.get("lip_line", 1.0), P.get("lip_step_h", 0.34), 1, 1.0, lie=P.get("line_lie_share", 0.22)))
        if is_open:
            chains.append(_chain("lip_line", li, 0.85, P.get("lip_step_h", 0.34), 1, 1.0, lie=P.get("line_lie_share", 0.22)))
    else:
        D = mx(_raster(shape, ui, wl) * P.get("lip_line", 1.0))
        if is_open:
            D = mx(_raster(shape, li, wl) * 0.85)
    if is_open:                                          # open mouth: teeth stay open ground, the dark cavity is drawn
        inner = _raster(shape, np.vstack([ui, li[::-1]]), fill=True)
        if (inner > 0.5).any():
            if use_chains:
                # per pixel (Stage 26): teeth are the light part of the opening, gums and cavity the dark part
                skin_q = float(np.percentile(Lf[cheek], 50)) if cheek.sum() > 50 else 0.5
                tl = ndi.gaussian_filter(Lf, 0.02 * iod)
                teeth = (inner > 0.5) & (tl > min(skin_q + P.get("teeth_over_skin", 0.0), P.get("teeth_L", 0.5)))
                teeth = ndi.binary_closing(teeth, iterations=2)
                keep = np.maximum(keep, _grow(teeth.astype(np.float32), max(1, int(0.1 * h_px))) * inner)
                cav = inner * (1 - _grow(teeth.astype(np.float32), max(1, int(0.25 * h_px))))
                D = mx(cav * 0.8 * _smoothstep(0.1, 0.3, rel_big))
            else:
                teeth = float(Lf[inner > 0.5].mean())
                if teeth > 0.55:
                    keep = np.maximum(keep, _shrink(inner, max(1, int(0.2 * h_px))))
                else:
                    D = mx(inner * 0.8)
    for cpt in (g(61), g(291)):
        D = mx(_disc(shape, cpt, 0.35 * h_px) * P.get("mouth_corner", 0.7))
    for m, wgt in [(up_lip, P.get("upper_lip", 0.7)), (lo_lip, P.get("lower_lip", 0.35))]:
        dark = float((rel_big * m).sum() / max(m.sum(), 1))
        D = mx(m * wgt * _smoothstep(0.04, 0.25, dark) * (0.5 + 0.5 * _smoothstep(0.02, 0.2, rel_big)))
    shadow = lo_[2:-2] + np.array([0.0, 0.22 * h_px])
    if use_chains:
        wv = P.get("lip_shadow", 0.45) * (0.4 + 0.6 * _smoothstep(0.03, 0.2, _samp(relb, shadow)))
        chains.append(_chain("lip_lower", shadow, np.clip(wv, 0, 1), P.get("lip_lower_step_h", 0.45), 1, 1.0,
                             min_w=P.get("lip_lower_min_w", 0.2)))
    else:
        D = mx(_raster(shape, shadow, 0.9 * wl) * P.get("lip_shadow", 0.45) * (0.4 + 0.6 * _smoothstep(0.03, 0.2, rel)))
    zone = np.maximum(zone, _grow(lips, int(0.12 * h_px)))
    # --- beard / moustache / goatee / stubble (hair grain + colour difference from the skin)
    b_sub = float(b[int(np.clip(sub[1], 0, shape[0] - 1)), int(np.clip(sub[0], 0, shape[1] - 1))])
    region = (b > b_sub + 0.03) & (_grow(oval, int(0.35 * iod)) > 0.5) & subj
    region &= ~(_grow(lips, int(P.get("beard_lip_gap_h", 0.35) * h_px)) > 0.5)
    for al in (aL, aR):
        region &= ~(_disc(shape, 0.5 * (al + sub), 0.4 * float(np.linalg.norm(al - sub))) > 0.5)
    rgb = np.clip(f["rgb_lin"], 0, 1) ** (1 / 2.2)
    lab = cv2.cvtColor((rgb * 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    ref = np.median(lab[cheek], 0) if cheek.sum() > 50 else np.median(lab[face], 0)
    dE = np.sqrt((0.6 * (lab[..., 0] - ref[0])) ** 2 + (lab[..., 1] - ref[1]) ** 2 + (lab[..., 2] - ref[2]) ** 2)
    dE = ndi.gaussian_filter(dE, 0.03 * iod)
    bt = P.get("beard_tex", 1.6)
    # facial hair is darker than the skin, or greyer (less colourful) than it, as grey and white beards
    # are; redness around the lips, smile folds or make-up are neither, so they are not mistaken for a beard
    chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
    cdrop = ndi.gaussian_filter(np.hypot(ref[1] - 128, ref[2] - 128) - chroma, 0.03 * iod)
    hair_px = region & (tex_r > bt) & ((cdrop > P.get("beard_chroma_drop", 7.0)) | (rel_big > P.get("beard_rel", 0.16)))
    bfrac = ndi.gaussian_filter(hair_px.astype(np.float32), 0.07 * iod)
    beard = _smoothstep(0.3, 0.55, bfrac) * region
    thick = _smoothstep(bt, 2.5 * bt, ndi.gaussian_filter(tex_r, 0.1 * iod))
    strength = _smoothstep(6, 30, ndi.gaussian_filter(dE, 0.08 * iod))
    D = mx(beard * P.get("beard_density", 0.55) * (0.3 + 0.7 * thick) * (0.55 + 0.45 * strength))
    # --- face contour: jaw, cheeks, temples (below the brows), weighted by the photo's edge
    ov = g(LM.FACE_OVAL)
    yi = np.clip(ov[:, 1].astype(int), 0, shape[0] - 1)
    xi = np.clip(ov[:, 0].astype(int), 0, shape[1] - 1)
    low = b[yi, xi] > P.get("contour_from_b", -0.45)
    gx = ndi.gaussian_filter(Lf, 0.03 * iod, order=(0, 1))
    gy = ndi.gaussian_filter(Lf, 0.03 * iod, order=(1, 0))
    gm = _grow(np.hypot(gx, gy), int(0.06 * iod))
    gnorm = gm / max(np.percentile(gm[face], 95), 1e-4)
    n_ov = len(ov)
    start = int(np.argmin(low))                          # first index above the brows, so the run is contiguous
    cf = P.get("contour_floor", 0.4)
    if use_chains:
        feat_stop = _grow(np.maximum.reduce([lips, _raster(shape, nose_poly, fill=True), eyez]),
                          max(1, int(P.get("contour_feature_gap_h", 0.5) * h_px)))
        # jaw, cheeks, temples: one file of walkers along the oval, dense where the photo shows the edge
        # (the shadow side), thinning or open where the cheek melts into the light (as in the references)
        run = []
        for k in range(n_ov + 1):
            i0 = (start + k) % n_ov
            if low[i0] and k < n_ov:
                run.append(i0)
            elif len(run) > 1:
                rp = _smooth(ov[run], 4)
                wv = P.get("contour", 0.8) * (cf + (1 - cf) * np.clip(_samp(gnorm, rp), 0, 1))
                # a turned face's far cheek line stops at the features it passes (lips, nose, eye)
                wv = wv * (1 - _samp(feat_stop, rp))
                chains.append(_chain("contour", rp, np.clip(wv, 0, 1), P.get("contour_step_h", 0.42), 1, 1.0,
                                     min_w=P.get("contour_min_w", 0.3)))
                if P.get("contour_inner_min_w", 0) > 0:
                    # the shadow side is a band, not a pen line: a second file just inside where the edge is strong
                    ctr = ov.mean(0)
                    inn = rp + (ctr - rp) / np.maximum(np.linalg.norm(ctr - rp, axis=1, keepdims=True), 1e-6) * \
                        P.get("chain_row_gap_h", 0.36) * h_px
                    chains.append(_chain("contour", inn, np.clip(wv, 0, 1), P.get("contour_step_h", 0.42), 1, 1.0,
                                         min_w=P["contour_inner_min_w"]))
                run = []
            else:
                run = []
    else:
        for k in range(n_ov):
            i0, i1 = (start + k) % n_ov, (start + k + 1) % n_ov
            if low[i0] and low[i1]:
                seg = np.vstack([ov[i0], ov[i1]])
                e = float(np.clip(0.5 * (gnorm[yi[i0], xi[i0]] + gnorm[yi[i1], xi[i1]]), 0, 1))
                D = mx(_raster(shape, seg, 0.9 * wl) * P.get("contour", 0.8) * (cf + (1 - cf) * e))
    # --- ears: skin outside the face oval at ear height
    ear = (face & ~(_grow(oval, int(0.06 * iod)) > 0.5) & (b > -0.45) & (b < 0.95)).astype(np.float32)
    ear = ndi.binary_opening(ear > 0.5, iterations=2).astype(np.float32)
    if ear.sum() > 30:
        rim = ear * (1 - _shrink(ear, max(1, int(0.35 * h_px))))
        D = mx(rim * P.get("ear_rim", 0.6), ear * _smoothstep(0.1, 0.32, rel) * 0.85)
        zone = np.maximum(zone, ear)
    keep = keep * (1 - np.clip(protect * 1.5, 0, 1))
    domain = np.maximum(_grow(oval, int(0.4 * iod)) * subj, face).astype(np.float32)
    _face_debug.update(rel=rel, tex=np.clip(tex_r / 4, 0, 1), beard=beard, keep=keep, eyez=eyez)
    return np.clip(D, 0, 1).astype(np.float32), np.clip(zone, 0, 1), np.clip(keep, 0, 1), domain, eyez, chains


def lip_accent(sa, f, P):
    """Red-lip accent: saturated red pixels in the mouth zone become accent figures (if present)."""
    if sa.mode != "portrait" or "mouth_est" not in sa.features or "rgb_lin" not in f:
        return None, None
    Ha, Wa = f["Y"].shape
    A = max(Ha, Wa)
    iod = sa.features["iod_canvas"] * A
    mx, my = np.array(sa.features["mouth_est"]) * A
    yy, xx = np.mgrid[0:Ha, 0:Wa]
    zone = (((xx - mx) / (0.55 * iod)) ** 2 + ((yy - my) / (0.30 * iod)) ** 2) < 1.0
    rgb = np.clip(f["rgb_lin"], 0, 1) ** (1 / 2.2)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx_, mn_ = rgb.max(-1), rgb.min(-1)
    sat = (mx_ - mn_) / np.maximum(mx_, 1e-4)
    # only clearly red (lipstick-like) lips: strong red dominance, saturated, not dark
    red = zone & (r > g * P.get("lip_rg", 1.9)) & (r > b * P.get("lip_rb", 1.7)) & \
        (sat > P.get("lip_min_sat", 0.55)) & (r > 0.40)
    red = ndi.binary_opening(red, iterations=1)
    if red.sum() < P.get("lip_min_px", 25):
        return None, None
    if "landmarks" in sa.features and "face_a" in f:
        # with the exact lip outline: lipstick covers most of the lips and is far redder than the skin
        # (natural lips are only a little redder, and must stay ink like the rest of the drawing)
        from ..analysis import landmarks as LM
        lmp = np.asarray(sa.features["landmarks"], float) * A
        lips = _raster((Ha, Wa), np.vstack([_smooth(lmp[LM.LIP_UP_OUT]), _smooth(lmp[LM.LIP_LO_OUT])[::-1]]), fill=True) > 0.5
        lab = cv2.cvtColor((rgb * 255).astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
        a_, b_ = f["face_a"], f["face_b"]
        cheek = f["face"].astype(bool) & (np.abs(a_) > 0.3) & (np.abs(a_) < 0.8) & (b_ > 0.3) & (b_ < 0.65)
        if lips.sum() < 20 or cheek.sum() < 50:
            return None, None
        red = red & lips
        da = float(np.median(lab[..., 1][lips]) - np.median(lab[..., 1][cheek]))
        if red.sum() < P.get("lip_cover", 0.3) * lips.sum() or da < P.get("lip_da", 18.0):
            return None, None
    col = (np.median(rgb[red], 0) * 255).tolist()
    return red, col


# ------------------------------------------------------------------ sampling ----

def blue_noise(D, r_of, rng, n_cand_mul=14, max_n=12000, smap=None):
    """Variable-radius dart throwing: candidates drawn ∝ D, accepted if no accepted point lies
    within min(r_i, r_j). Returns (n, 2) points in raster px. Deterministic for rng."""
    Ha, Wa = D.shape
    tot = float(D.sum())
    if tot <= 0:
        return np.zeros((0, 2))
    r_min = float(r_of(np.array([1.0]))[0])
    est = tot / (math.pi * r_min ** 2 / 2.3)
    n_c = int(min(max(est * n_cand_mul, 2000), 400000))
    flat = D.ravel() / tot
    idx = rng.choice(flat.size, size=n_c, replace=True, p=flat)
    pts = np.stack([idx % Wa + rng.random(n_c), idx // Wa + rng.random(n_c)], 1)
    # prefer darker candidates first so the strongest strokes are laid down before the halo
    dv = D[idx // Wa, idx % Wa]
    order = np.argsort(-(dv + 0.35 * rng.random(n_c)), kind="stable")
    pts, dv = pts[order], dv[order]
    r = r_of(dv).astype(np.float64)
    if smap is not None:                                  # per-place spacing multiplier (finer walkers in the eyes)
        pi = np.clip(pts[:, 1].astype(int), 0, Ha - 1), np.clip(pts[:, 0].astype(int), 0, Wa - 1)
        r = r * smap[pi]
        r_min = min(r_min, float(r.min())) if len(r) else r_min
    keep = _darts(pts.astype(np.float64), r, float(r_min), int(Wa), int(Ha), int(max_n))
    return pts[keep]


def _darts_py(pts, r, cell, Wa, Ha, max_n):
    """Accept points in order if no accepted point lies within min(r_i, r_j) (pure-Python reference)."""
    gw, gh = int(Wa / cell) + 2, int(Ha / cell) + 2
    k = int(math.ceil(r.max() / cell))
    grid = {}
    acc = []
    for i in range(len(pts)):
        x, y = pts[i]
        cx, cy = int(x / cell), int(y / cell)
        ok = True
        for gx in range(max(0, cx - k), min(gw, cx + k + 1)):
            for gy in range(max(0, cy - k), min(gh, cy + k + 1)):
                for j in grid.get((gx, gy), ()):
                    rr = min(r[i], r[j])
                    if (pts[j, 0] - x) ** 2 + (pts[j, 1] - y) ** 2 < rr * rr:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                break
        if ok:
            grid.setdefault((cx, cy), []).append(i)
            acc.append(i)
            if len(acc) >= max_n:
                break
    return np.array(acc, np.int64)


try:
    import numba

    @numba.njit(cache=True)
    def _darts_nb(pts, r, cell, Wa, Ha, max_n):
        gw, gh = int(Wa / cell) + 2, int(Ha / cell) + 2
        k = int(math.ceil(r.max() / cell))
        cap = 64
        cnt = np.zeros((gh, gw), np.int32)
        slots = np.empty((gh, gw, cap), np.int64)
        out = np.empty(min(max_n, len(pts)), np.int64)
        n_acc = 0
        for i in range(len(pts)):
            x, y = pts[i, 0], pts[i, 1]
            cx, cy = int(x / cell), int(y / cell)
            ok = True
            for gy in range(max(0, cy - k), min(gh, cy + k + 1)):
                for gx in range(max(0, cx - k), min(gw, cx + k + 1)):
                    for q in range(cnt[gy, gx]):
                        j = slots[gy, gx, q]
                        rr = min(r[i], r[j])
                        dx, dy = pts[j, 0] - x, pts[j, 1] - y
                        if dx * dx + dy * dy < rr * rr:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if ok and cnt[cy, cx] < cap:
                slots[cy, cx, cnt[cy, cx]] = i
                cnt[cy, cx] += 1
                out[n_acc] = i
                n_acc += 1
                if n_acc >= len(out):
                    break
        return out[:n_acc]

    def _darts(pts, r, cell, Wa, Ha, max_n):
        return _darts_nb(pts, r, cell, Wa, Ha, max_n)
except ImportError:          # numba is optional (as in the renderer): same result, slower
    _darts = _darts_py


def _heading_from_dir(dx, dy, elev_deg):
    """World heading (deg; 0 = toward the camera / down the screen, 90 = right) for a screen direction."""
    gy = dy / max(math.sin(math.radians(elev_deg)), 0.3)
    return (np.degrees(np.arctan2(dx, gy)) + 360.0) % 360.0


def _nearest_heading(h, available):
    av = np.array(sorted(available), float)
    d = np.abs(((h[:, None] - av[None, :]) + 180.0) % 360.0 - 180.0)
    return av[d.argmin(1)]


class AssetIndex:
    def __init__(self, atlas, elevation):
        self.by = {}
        self.headings = set()
        for aid in atlas.ids:
            m = atlas.assets[aid]["meta"]
            if abs(m.get("elevation_deg", elevation) - elevation) > 1e-6:
                continue
            self.by[(m["body"], m["pose"], float(m["heading_deg"]))] = aid
            self.headings.add(float(m["heading_deg"]))
        self.bodies = sorted({k[0] for k in self.by})
        self.poses = sorted({k[1] for k in self.by})

    def get(self, body, pose, heading):
        aid = self.by.get((body, pose, float(heading)))
        if aid is None:          # pose missing for this body: fall back to a walk frame
            aid = self.by.get((body, "walk_a", float(heading))) or next(iter(self.by.values()))
        return aid


def _pick(rng, names, weights, n):
    w = np.array(weights, float)
    return np.array(names, object)[rng.choice(len(names), size=n, p=w / w.sum())]


def build_scene(sa, f, preset, atlas, settings, seeds, scene_id="scene", log=print):
    P = preset.placement["aerial"]
    user = settings
    Ha, Wa = f["Y"].shape
    A = max(Ha, Wa)
    rng = np.random.default_rng(seeds["layout"])
    prng = np.random.default_rng(seeds["wardrobe"])
    srng = np.random.default_rng(seeds["scatter"])
    m = drawing_map(sa, f, P, user, np.random.default_rng(seeds["layout"] + 11))
    D, h_px = m["D"], m["h_px"]
    # spacing: a fully dark area packs figures at ~pack_spacing figure heights; lighter areas thin out
    dens = float(user.get("density", 1.0))
    s_min = P.get("pack_spacing", 0.42) * h_px / math.sqrt(dens)
    s_pow = P.get("spacing_power", 0.75)
    s_cap = P.get("spacing_cap", 4.5) * h_px

    def r_of(d):
        return np.minimum(s_min / np.maximum(d, 1e-3) ** s_pow, s_cap)

    es = float(P.get("eye_scale", 1.0))
    smap = None
    if es != 1.0 and m.get("eyez") is not None and m["eyez"].any():
        smap = (1.0 - (1.0 - es) * np.clip(m["eyez"], 0, 1)).astype(np.float32)
    pts = blue_noise(D, r_of, rng, max_n=int(P.get("max_figures", 9000) * dens), smap=smap)
    # light jitter so the crowd is not a lattice where strokes are dense
    pts += rng.normal(0, P.get("jitter_h", 0.06) * h_px, pts.shape)
    # Stage 26: feature lines (lids, lip lines, nose, jaw, head outline) as files of walkers, laid first
    nc = 0
    if m.get("chains"):
        crng = np.random.default_rng(seeds["layout"] + 23)
        cp, ct, cl, ck = chain_points(m["chains"], h_px, P, crng)
        cp = cp + crng.normal(0, P.get("chain_jitter_h", 0.03) * h_px, cp.shape)
        nc = len(cp)
        pts = np.vstack([cp, pts]) if nc else pts
    pts = np.clip(pts, 0, [Wa - 1e-3, Ha - 1e-3])
    # Stage 28: Craig Alan's effects (breaking away, trail in / out, drift); open side is in the drawing map
    fx_list = [m["open_side"]] if m.get("open_side") else []
    rel_idx, rel_dirs, st_dirs, n_st, an = np.zeros(0, int), np.zeros((0, 2)), np.zeros((0, 2)), 0, None
    if sa.mode == "portrait" and P.get("effects", False):
        from . import aerial_effects as FX
        erng = np.random.default_rng(seeds["layout"] + 41)
        plans, an = FX.plan(user.get("effects"), m, sa, f, P, erng)
        for e in plans:
            if e["kind"] == "disperse":
                fg = ndi.binary_dilation(m["face"], iterations=max(1, int(0.2 * m["iod_px"]))) if m["face"].any() else m["face"]
                protect = fg[pts[:, 1].astype(int), pts[:, 0].astype(int)].copy()
                protect[:nc] = True
                pts, rel_idx, rel_dirs, drop = FX.apply_disperse(pts, protect, an, e, h_px, erng)
                if len(drop):
                    keep = np.ones(len(pts), bool)
                    keep[drop] = False
                    remap = np.cumsum(keep) - 1
                    rel_idx = remap[rel_idx]
                    pts = pts[keep]
                e["n_figures"] = int(len(rel_idx))
                fx_list.append(e)
        for e in plans:
            if e["kind"] == "stream":
                sp, st_dirs = FX.stream_points(an, e, pts, h_px, erng)
                n_st = len(sp)
                if n_st:
                    pts = np.vstack([pts, sp])
                e["n_figures"] = int(n_st)
                fx_list.append(e)
        if fx_list:
            log("aerial effects: " + ", ".join(
                f"{e['kind']}" + (f" {e['dir']:.0f}°" if "dir" in e else f" {e.get('side', '')}") +
                (" (auto)" if e.get("auto") else "") for e in fx_list))
    xi, yi = pts[:, 0].astype(int), pts[:, 1].astype(int)
    n = len(pts)
    log(f"aerial: {n} drawing figures ({nc} in feature files; figure height {h_px:.1f} px of {A})")
    elev = float(P.get("elevation", 60))
    idx = AssetIndex(atlas, elev)
    headings_av = sorted(idx.headings)
    # --- headings: walkers stream along the strokes; sign from a smooth field so streams agree
    th = m["theta"][yi, xi]
    coh = m["coh"][yi, xi]
    if nc:
        th[:nc], coh[:nc] = ct, 1.0
    sign_field = ndi.gaussian_filter(rng.standard_normal((max(2, Ha // 24), max(2, Wa // 24))), 1.2)
    sgn = np.sign(sign_field[np.clip(yi // 24, 0, sign_field.shape[0] - 1), np.clip(xi // 24, 0, sign_field.shape[1] - 1)])
    sgn[sgn == 0] = 1
    dx, dy = np.cos(th) * sgn, np.sin(th) * sgn
    h_flow = _heading_from_dir(dx, dy, elev)
    h_rand = rng.uniform(0, 360, n)
    follow = rng.random(n) < np.clip(P.get("flow_follow", 0.85) * coh ** 0.5, 0, 1)
    follow[:nc] = True
    heading = np.where(follow, h_flow + rng.normal(0, 14, n), h_rand)
    # --- poses
    line = m["line"][yi, xi]
    horiz = np.abs(np.cos(th)) > 0.8
    pose = _pick(rng, *zip(*P.get("pose_mix", [["walk_a", 3], ["walk_b", 3], ["walk_c", 3], ["walk_d", 3],
                                                     ["stand_a", 2], ["stand_b", 2], ["run_a", 0.8], ["run_b", 0.8],
                                                     ["wave", 0.4], ["cheer", 0.3], ["point", 0.3]])), n)
    lie = (line > 0.45) & horiz & (rng.random(n) < P.get("lie_share_on_lines", 0.3))
    lie |= rng.random(n) < P.get("lie_share", 0.01)
    if nc:
        lie[:nc] = rng.random(nc) < cl
    # effect walkers: those breaking away and those in a trail walk (or run) along their way, never lie
    fx_idx = np.concatenate([rel_idx, np.arange(n - n_st, n)]).astype(int)
    fx_dir = np.vstack([rel_dirs.reshape(-1, 2), st_dirs.reshape(-1, 2)])
    if len(fx_idx):
        lie[fx_idx] = False
    pose = np.where(lie, np.where(rng.random(n) < 0.6, "lie_a", "lie_b"), pose)
    # lying figures lie along the stroke: body axis along the tangent (heading 90/270 = horizontal body)
    heading = np.where(lie, _heading_from_dir(dx, dy, elev) + rng.normal(0, 8, n), heading)
    if len(fx_idx):
        frng = np.random.default_rng(seeds["layout"] + 43)
        heading[fx_idx] = _heading_from_dir(fx_dir[:, 0], fx_dir[:, 1], elev) + frng.normal(0, 12, len(fx_idx))
        pose[fx_idx] = _pick(frng, ["walk_a", "walk_b", "walk_c", "walk_d", "run_a", "run_b"], [3, 3, 3, 3, 1, 1], len(fx_idx))
    if an is not None and P.get("effect_drift", True):
        # the bust's bottom dissolve walks away (down and outward) instead of in random directions
        dz = (m["dissolve"][yi, xi] < 0.97) & ~lie
        dz[:nc] = False
        dz[fx_idx] = False
        if dz.any():
            from . import aerial_effects as FX
            dv = FX.drift_dirs(pts[dz], an, m["dissolve"])
            drng = np.random.default_rng(seeds["layout"] + 47)
            take = drng.random(int(dz.sum())) < P.get("effect_drift_share", 0.7)
            hd = _heading_from_dir(dv[:, 0], dv[:, 1], elev) + drng.normal(0, 18, len(dv))
            heading[np.nonzero(dz)[0][take]] = hd[take]
    heading = _nearest_heading(heading % 360.0, headings_av)
    body = _pick(rng, idx.bodies, [1.0] * len(idx.bodies), n)
    # --- sizes: near-uniform crowd, a touch smaller on fine features
    hs = h_px / A * np.exp(rng.normal(0, P.get("size_sigma", 0.07), n))
    fine = m["line"][yi, xi] > 0.6
    hs = np.where(fine, hs * P.get("fine_scale", 0.92), hs)
    if "zone" in m:                                         # facial features drawn by slightly smaller walkers
        hs = np.where(m["zone"][yi, xi] > 0.5, hs * P.get("feature_scale", 1.0), hs)
    if smap is not None:
        hs = np.where(m["eyez"][yi, xi] > 0.5, hs * es / max(P.get("feature_scale", 1.0), 1e-3), hs)
    # --- wardrobe groups
    lip_mask, lip_col = (lip_accent(sa, f, P) if user.get("accent", True) else (None, None))
    acc_col = lip_col if lip_col is not None else (sa.features.get("accent_srgb8") if user.get("accent", True) else None)
    groups = aerial_groups(acc_col)
    gname = np.full(n, "ink", object)
    u = prng.random(n)
    shirt_share = P.get("shirt_share", 0.10)
    colour_share = float(user.get("colour", P.get("colour_share", 0.06)))
    gname[u < shirt_share] = "shirt"
    gname[(u >= shirt_share) & (u < shirt_share + colour_share)] = "colour"
    in_acc = np.zeros(n, bool)
    if acc_col is not None:
        am = lip_mask if lip_mask is not None else m["accent"]
        if am is not None and am.any():
            am = ndi.binary_dilation(am, iterations=max(1, int(0.15 * h_px)))
            in_acc = am[yi, xi]
            gname[in_acc & (prng.random(n) < P.get("accent_purity", 0.9))] = "accent"
    if nc:
        # eyes, lip lines, nostrils: dark walkers only (a yellow coat in an iris reads as a highlight)
        dark_k = set(P.get("ink_only_kinds", ["lid", "iris", "lip_line", "nostril"]))
        ink = np.array([k in dark_k for k in ck])
        g0 = gname[:nc]
        g0[ink & (g0 != "accent")] = "ink"
        gname[:nc] = g0
    pals = np.zeros((n, 5, 3), np.float32)
    for g in groups:
        sel = np.nonzero(gname == g)[0]
        if len(sel):
            pals[sel] = sample_many(groups[g], prng, len(sel), jitter=5.0)
    if "zone" in m and P.get("feature_group_suffix"):
        # figures that draw facial features get their own group label, so the preset can soften their
        # ground shadows (light.group_shadow_scale): long shadows would fill the white of the eye
        fz = m["zone"][yi, xi] > 0.5
        gname = np.where(fz, np.char.add(gname.astype(str), P["feature_group_suffix"]), gname.astype(str)).astype(object)
    objs = []
    for i in range(n):
        aid = idx.get(body[i], pose[i], heading[i])
        objs.append(_obj(len(objs) + 1, aid, pts[i] / A, hs[i], str(gname[i]), pals[i], atlas, "foreground", rng.random()))
    # --- stray walkers on the open ground (and a few small groups)
    objs += strays(m, P, atlas, idx, groups, srng, A, elev, headings_av, start=len(objs) + 1)
    ext = (Wa / A, Ha / A)
    scene = PlacementScene(scene_id=scene_id, frame_aspect=tuple(preset.canvas["aspect"]), style_id=preset.preset_id,
                           style_hash=preset.content_hash(), atlas_hash=atlas.atlas_hash, source_hash=sa.source_hash,
                           seeds=dict(seeds), objects=objs,
                           provenance=dict(initializer="aerial_drawing_v1", n_drawing=n, n_chain=nc, n_stray=len(objs) - n,
                                           figure_height=h_px / A, lip_accent=lip_col is not None, extent=ext,
                                           effects=_fx_json(fx_list)))
    return scene, m


def _fx_json(fx_list):
    """The effects applied (for the project file and the app's "what was chosen" line), JSON-safe."""
    out = []
    for e in fx_list:
        out.append({k: (round(float(v), 4) if isinstance(v, (float, np.floating)) else
                        [round(float(x), 2) for x in v] if isinstance(v, (list, tuple, np.ndarray)) else v)
                    for k, v in e.items()})
    return out


def _obj(iid, aid, p, h, gname, pal, atlas, layer, jit):
    off = atlas.mass_offset(aid)
    ax, ay = p[0] - off[0] * h, p[1] - off[1] * h
    return MotifInstance(instance_id=int(iid), asset_id=aid, anchor_xy=(float(ax), float(ay)), projected_height=float(h),
                         palette=to_dict(pal), palette_group=gname, layer=layer, depth_key=float(ay + 1e-4 * jit))


def strays(m, P, atlas, idx, groups, rng, A, elev, headings_av, start=1):
    S = P.get("strays", {})
    D, subj = m["D"], m["subject"]
    Ha, Wa = D.shape
    h_px = m["h_px"]
    n_draw = int((D > 0).sum() > 0)
    base = int(S.get("count", 70))
    # open ground away from the drawing; denser near the subject, sparse far away
    occupied = ndi.binary_dilation(D > 0.05, iterations=max(1, int(0.8 * h_px)))
    dist = ndi.distance_transform_edt(~ndi.binary_dilation(subj, iterations=2)) / max(Ha, Wa)
    w = np.exp(-dist / S.get("falloff", 0.22)) * (~occupied)
    w[: int(0.02 * Ha)] = 0
    w[-int(0.02 * Ha):] = 0
    w[:, : int(0.02 * Wa)] = 0
    w[:, -int(0.02 * Wa):] = 0
    # also the dissolve zone below the bust gets extra walkers
    w += S.get("dissolve_boost", 2.5) * (1 - m["dissolve"]) * (m["dissolve"] > 0) * subj
    if w.sum() <= 0:
        return []
    flat = w.ravel() / w.sum()
    centres = rng.choice(flat.size, size=base, p=flat)
    pts, heads = [], []
    for c in centres:
        x, y = c % Wa + rng.random(), c // Wa + rng.random()
        k = 1 if rng.random() > S.get("group_share", 0.18) else int(rng.integers(2, 4))
        hd = rng.uniform(0, 360)
        for j in range(k):
            pts.append((x + (j * 0.55 * h_px * math.cos(math.radians(hd + 90))), y + j * 0.3 * h_px * rng.normal()))
            heads.append(hd + rng.normal(0, 10))
    pts = np.array(pts)
    n = len(pts)
    heads = _nearest_heading(np.array(heads) % 360.0, headings_av)
    pose = _pick(rng, ["walk_a", "walk_b", "walk_c", "walk_d", "stand_a", "stand_b", "run_a", "run_b", "wave"],
                 [3, 3, 3, 3, 1.5, 1.5, 1, 1, 0.3], n)
    body = _pick(rng, idx.bodies, [1.0] * len(idx.bodies), n)
    gname = np.where(rng.random(n) < S.get("colour_share", 0.25), "colour", "ink")
    pals = np.zeros((n, 5, 3), np.float32)
    for g in ("ink", "colour"):
        sel = np.nonzero(gname == g)[0]
        if len(sel):
            pals[sel] = sample_many(groups[g], rng, len(sel), jitter=5.0)
    hs = h_px / A * np.exp(rng.normal(0, 0.07, n))
    out = []
    for i in range(n):
        p = np.clip(pts[i], 0, [Wa - 1, Ha - 1]) / A
        out.append(_obj(start + i, idx.get(body[i], pose[i], heads[i]), p, hs[i], str(gname[i]), pals[i], atlas,
                        "scatter", rng.random()))
    return out


# --------------------------------------------------------------- corrections ----

def correct_area(scene, preset, atlas, sa, fields, drawing, area, corr, settings, seeds, log=print):
    """Area correction for an aerial scene (Stage 23). Returns (objects, removed, added).

    darker / detail / fill: add figures in the area (denser, from the drawing map; fill = packed)
    lighter / smoother:      thin the figures in the area (smoother keeps every other one, evenly)
    redraw:                  replace the area's figures by a fresh draw with a new seed
    remove:                  clear the area (open ground)
    Amount 1-3 scales the change. Figures outside the area never move.
    """
    from copy import copy as _copy
    P = preset.placement["aerial"]
    kind, amt = corr["kind"], int(corr.get("amount", 2))
    Ha, Wa = area.shape
    A = max(Ha, Wa)
    rng = np.random.default_rng(seeds["layout"])
    prng = np.random.default_rng(seeds["wardrobe"])
    objs = list(scene.objects)
    mp = np.array([[o.anchor_xy[0] + atlas.mass_offset(o.asset_id)[0] * o.projected_height,
                    o.anchor_xy[1] + atlas.mass_offset(o.asset_id)[1] * o.projected_height] for o in objs]).reshape(-1, 2) * A
    mx = np.clip(mp[:, 0].astype(int), 0, Wa - 1)
    my = np.clip(mp[:, 1].astype(int), 0, Ha - 1)
    inside = area[my, mx]
    removed = np.zeros(len(objs), bool)
    if kind in ("remove", "redraw"):
        removed = inside.copy()
    elif kind in ("lighter", "smoother"):
        idx = np.nonzero(inside)[0]
        share = {1: 0.25, 2: 0.45, 3: 0.7}[amt] if kind == "lighter" else {1: 0.2, 2: 0.33, 3: 0.5}[amt]
        if kind == "smoother" and len(idx):
            order = idx[np.argsort(mp[idx, 1] * Wa + mp[idx, 0])]
            step = max(2, int(round(1 / share)))
            removed[order[::step]] = True
        else:
            removed[idx[rng.random(len(idx)) < share]] = True
    kept = [o for o, r in zip(objs, removed) if not r]
    new = []
    if kind in ("darker", "detail", "fill", "redraw"):
        D = drawing["D"].astype(np.float32).copy()
        if kind == "fill":
            D = np.where(area, 1.0, 0.0).astype(np.float32)
        elif kind in ("darker", "detail"):
            D = np.clip(D * (1.0 + 0.5 * amt) + 0.12 * amt, 0, 1) * area
        else:
            D = D * area
        h_px = float(P["height"]) * float(settings.get("size", 1.0)) * A
        s_min = P.get("pack_spacing", 0.42) * h_px / math.sqrt(float(settings.get("density", 1.0)))
        if kind == "detail":
            s_min *= 0.85
        r_of = lambda d: np.minimum(s_min / np.maximum(d, 1e-3) ** P.get("spacing_power", 0.75), P.get("spacing_cap", 4.5) * h_px)
        pts = blue_noise(D, r_of, rng)
        if len(pts) and kept:
            from scipy.spatial import cKDTree
            kp = np.array([[o.anchor_xy[0] + atlas.mass_offset(o.asset_id)[0] * o.projected_height,
                            o.anchor_xy[1] + atlas.mass_offset(o.asset_id)[1] * o.projected_height] for o in kept]) * A
            tree = cKDTree(kp)
            d, _ = tree.query(pts, k=1)
            pts = pts[d > 0.8 * r_of(D[pts[:, 1].astype(int), pts[:, 0].astype(int)])]
        if len(pts):
            elev = float(P.get("elevation", 60))
            idx = AssetIndex(atlas, elev)
            groups = aerial_groups(sa.features.get("accent_srgb8"))
            n = len(pts)
            heading = _nearest_heading(rng.uniform(0, 360, n), sorted(idx.headings))
            pose = _pick(rng, ["walk_a", "walk_b", "walk_c", "walk_d", "stand_a", "stand_b"], [3, 3, 3, 3, 2, 2], n)
            body = _pick(rng, idx.bodies, [1.0] * len(idx.bodies), n)
            gname = np.where(prng.random(n) < P.get("shirt_share", 0.1), "shirt", "ink")
            pals = np.zeros((n, 5, 3), np.float32)
            for g in ("ink", "shirt"):
                sel = np.nonzero(gname == g)[0]
                if len(sel):
                    pals[sel] = sample_many(groups[g], prng, len(sel), jitter=5.0)
            hs = h_px / A * np.exp(rng.normal(0, P.get("size_sigma", 0.07), n))
            new = [_obj(0, idx.get(body[i], pose[i], heading[i]), pts[i] / A, hs[i], str(gname[i]), pals[i], atlas,
                        "foreground", rng.random()) for i in range(n)]
    out = kept + new
    for i, o in enumerate(out):
        o.instance_id = i + 1
    log(f"aerial correction: {kind} x{amt}: -{int(removed.sum())} +{len(new)}")
    return out, int(removed.sum()), len(new)
