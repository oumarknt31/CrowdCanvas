"""Stylized tone target T (linear luminance), palette-group map, size field.

T is what the rendered crowd should look like after blurring at motif scale.
It is an optimisation input only, never composited.

Shared (preset) parameters: regional monotone tone curves, palette rules,
size ranges, dispersal profile. Per-photo inputs: masks and luminance fields
from SourceAnalysis. User controls: gamma (>1 brightens), contrast, density, size, sharpness.
"""
from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi

from ..color import srgb8_to_linear, LUMA, apply_gamma

# appended groups keep the indices of the older ones (v7+: skin_light, ink)
GROUPS = ["none", "warm_face", "dark_warm", "dark", "light_garment", "accent", "fringe", "hair", "hair_light",
          "skin_light", "ink"]
G = {g: i for i, g in enumerate(GROUPS)}


def paper_Y(preset):
    return float(srgb8_to_linear(np.array(preset.background["paper_srgb8"], np.float32)) @ LUMA)


def _smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def _extend_below_source(field, valid, mode="replicate"):
    """Continue fields straight down below the bottom of the source photo."""
    out = field.copy()
    H, W = valid.shape
    last = np.where(valid.any(0), H - 1 - np.argmax(valid[::-1], 0), -1)
    for x in np.nonzero(last >= 0)[0]:
        y = last[x]
        if y < H - 1:
            out[y + 1:, x] = field[max(0, y - 2), x]
    return out


def _photo_edge_fade(valid, width_px, margin_px):
    """1 inside the photo, falling smoothly to 0 at a left/right photo edge that lies more than
    margin_px inside the canvas (a photo edge right at the canvas edge is not a visible cut).

    Rows below the photo (where garments are continued downward) reuse the last photo row.
    """
    Hh, Ww = valid.shape
    cols = np.arange(Ww, dtype=np.float32)
    fade = np.ones((Hh, Ww), np.float32)
    rows = np.nonzero(valid.any(1))[0]
    for y in rows:
        xs = np.nonzero(valid[y])[0]
        dl = cols - xs[0] if xs[0] > margin_px else np.full(Ww, np.inf, np.float32)
        dr = xs[-1] - cols if xs[-1] < Ww - 1 - margin_px else np.full(Ww, np.inf, np.float32)
        fade[y] = _smoothstep(0.0, width_px, np.minimum(dl, dr))
    fade[rows[-1] + 1:] = fade[rows[-1]]
    return fade


def dark_ridges(L, sigma):
    """Scale-normalised dark-line strength of a log-luminance field L at scale sigma (px).

    Largest Hessian eigenvalue (positive across a valley: a dark line on lighter
    surroundings) times sigma^2. Lids, lash lines, the closed-lip line, nostrils and
    brow edges respond; flat skin and bright edges do not.
    """
    Lxx = ndi.gaussian_filter(L, sigma, order=(0, 2))
    Lyy = ndi.gaussian_filter(L, sigma, order=(2, 0))
    Lxy = ndi.gaussian_filter(L, sigma, order=(1, 1))
    lam = 0.5 * (Lxx + Lyy + np.sqrt((Lxx - Lyy) ** 2 + 4 * Lxy ** 2))
    return np.maximum(lam, 0) * sigma ** 2


def make_target(sa, f, preset, user):
    """Build the ToneTarget dict from analysis fields and the shared preset."""
    R = preset.regions
    gamma = float(user.get("gamma", 1.0))
    contrast = float(user.get("contrast", 1.0))
    density = float(user.get("density", 1.0))
    PY = paper_Y(preset)
    Hh, Ww = f["Y"].shape
    Y = apply_gamma(f["Y"], gamma)
    T_rel = np.ones((Hh, Ww), np.float32)        # T / paper_Y
    group = np.zeros((Hh, Ww), np.int8)
    nu_fix = np.full((Hh, Ww), np.nan, np.float32)   # explicit density (figures per h^2) where set (v7+)
    valid = f["valid"]
    # user corrections of areas of the artwork (crowd_art/analysis/corrections.py); none: unchanged
    E = None
    if user.get("corrections"):
        from .corrections import Edits
        E = Edits(user["corrections"], Ww, Hh)
    sharpness = float(user.get("sharpness", 1.0))  # whole-portrait sharpness (1.0 = unchanged)
    if sharpness != 1.0:
        from .corrections import Edits
        if E is None:
            E = Edits([], Ww, Hh)
        E.add_adjust({"sharpness": sharpness}, np.ones((Hh, Ww), np.float32))

    def curve(x, c):
        """Shared monotone curve: relative target luminance from normalised source tone x.

        "linear": clip(f0 + k (x - 1)) - simple but posterises when k is large.
        "logistic": fmin + (1 - fmin) / (1 + exp(-slope (x - x_mid))) - smooth,
        bounded, keeps graded feature detail (lids, irises) without clipping plateaus.
        """
        x = np.power(np.clip(x, 0, 8), c.get("power", 1.0))
        if c.get("type") == "logistic":
            z = np.clip(c["slope"] * contrast * (x - c["x_mid"]), -30, 30)
            return c["fmin"] + (1.0 - c["fmin"]) / (1.0 + np.exp(-z))
        v = c["f0"] + c["k"] * (x - 1.0) * contrast
        return np.clip(v, c["fmin"], 1.0)

    if sa.mode == "portrait":
        face = f["face"].astype(bool)
        hair = f["hair"].astype(bool)
        cloth = f["clothing"].astype(bool) & ~f["accent"].astype(bool)
        accent = f["accent"].astype(bool) & bool(user.get("accent", True))
        cloth |= f["accent"].astype(bool) & ~accent
        mf = preset.framing.get("mask_fix")      # opt-in (v8.3+): no garment above the chin
        if mf and "chin_est" in sa.features and (hair.any() or face.any()):
            A_ = max(Hh, Ww)
            yy_ = np.arange(Hh)[:, None] / A_
            iodp = sa.features["iod_canvas"] * A_
            eyl = float(np.mean([sa.features["eye_left"][1], sa.features["eye_right"][1]]))
            lim = sa.features["chin_est"][1] - mf.get("above_chin_iod", 0.15) * sa.features["iod_canvas"]
            dh = ndi.distance_transform_edt(~hair) if hair.any() else np.full((Hh, Ww), 1e9)
            dfc = ndi.distance_transform_edt(~face) if face.any() else np.full((Hh, Ww), 1e9)
            # garment labels around the head: anything above eye level, and thin slivers hugging the
            # face or hair down to the chin (shoulders and collars stay garments)
            hug = np.minimum(dh, dfc) < mf.get("sliver_iod", 0.06) * iodp
            stray = cloth & ((yy_ < eyl + mf.get("below_eye_iod", 0.3) * sa.features["iod_canvas"]) | ((yy_ < lim) & hug))
            if stray.any():
                to_hair = stray & (dh <= dfc)
                hair = hair | to_hair
                face = face | (stray & ~to_hair)
                cloth = cloth & ~stray
        # face: mix of local-illumination-normalised and face-median-normalised tone
        cf = R["face"]["curve"]
        r_face = f["r_face"]
        im_ = R["face"].get("illum_masked")       # opt-in (v8.4+): lighting estimated from skin only
        if im_ and face.any():
            # the analysis blurs luminance over everything, so next to dark hair / beard the skin looks
            # brightly lit (a white trail under the hairline); estimate the lighting from face pixels only
            import cv2
            s_i = im_["sigma_iod"] * sa.features["iod_canvas"] * max(Hh, Ww)
            fm = face.astype(np.float32)
            Yf = np.where(face, Y, 0).astype(np.float32)
            ill = cv2.GaussianBlur(Yf, (0, 0), s_i) / np.maximum(cv2.GaussianBlur(fm, (0, 0), s_i), 1e-3)
            r_face = np.where(face, Y / np.maximum(ill, 1e-4), r_face).astype(np.float32)
        illum_r = apply_gamma(np.clip(r_face, 0, 4) / 4, gamma) * 4 if gamma != 1 else r_face
        med = np.median(Y[face]) if face.any() else 1.0
        a_loc = cf["alpha_local"]
        nk = R["face"].get("neck")               # opt-in (v8.5+): the neck keeps its real shadow (no lighting lift)
        if nk and "chin_est" in sa.features:
            A_ = max(Hh, Ww); io_ = sa.features["iod_canvas"] * A_
            cy_ = sa.features["chin_est"][1] * A_
            yy_ = np.arange(Hh, dtype=np.float32)[:, None]
            sn = _smoothstep(cy_ + nk.get("start_iod", -0.1) * io_, cy_ + (nk.get("start_iod", -0.1) + nk.get("ramp_iod", 0.2)) * io_, yy_)
            a_loc = (cf["alpha_local"] * (1 - sn) + nk.get("alpha", 0.0) * sn).astype(np.float32)
        x = np.power(np.maximum(illum_r, 1e-4), a_loc) * np.power(np.maximum(Y / med, 1e-4), 1 - a_loc)
        lc = R["face"].get("local_contrast")      # opt-in (v5+): features darker than the skin around them
        if lc and face.any():
            import cv2
            s_lc = lc["sigma_iod"] * sa.features["iod_canvas"] * max(Hh, Ww)
            fm = face.astype(np.float32)
            xs = cv2.GaussianBlur(x * fm, (0, 0), s_lc) / np.maximum(cv2.GaussianBlur(fm, (0, 0), s_lc), 1e-3)
            # the boost follows feature-scale structure, not pores/noise finer than detail_sigma
            s_d = lc.get("detail_sigma_iod", 0.0) * sa.features["iod_canvas"] * max(Hh, Ww)
            xd = cv2.GaussianBlur(x, (0, 0), s_d) if s_d > 0.3 else x
            x = x * np.power(np.clip(xd / np.maximum(xs, 1e-4), 0.05, 20), lc["beta"])
        T_rel[face] = curve(x, cf)[face]
        el = R["face"].get("eye_lift")            # opt-in (v8.1+): light skin around the eyes, as in the goals
        if el and face.any():
            _eye_lift(T_rel, face, sa.features, el, Hh, Ww)
        hs = R["hair"].get("hairline_shade")     # opt-in (v8.4+): skin darkens gradually into the hair
        hl_band = None
        if hs and hair.any() and face.any():
            A_ = max(Hh, Ww)
            ey3 = float(np.mean([sa.features["eye_left"][1], sa.features["eye_right"][1]])) * A_
            dh_ = ndi.distance_transform_edt(~hair)
            w_ = np.clip(1.0 - dh_ / max(1.0, hs["band"] * A_), 0, 1) ** hs.get("power", 1.5)
            m_ = face & (w_ > 0) & (np.arange(Hh)[:, None] < ey3)
            tgt = hs.get("level", 0.45)
            T_rel[m_] = np.minimum(T_rel[m_], T_rel[m_] * (1 - w_[m_]) + tgt * w_[m_])
            hl_band = m_ if hs.get("no_light", True) else None
        else:
            hl_band = None
        if E is not None:
            E.tone(T_rel, face)
        fd = R["face"]["dark_feature_below"]
        group[face] = np.where(T_rel[face] < fd, G["dark_warm"], G["warm_face"])
        tb = R["face"].get("tone_bands")          # opt-in (v7+): light skin drawn with dense light figures
        if tb:
            light = face & (T_rel >= tb["light_above"])
            group[light] = G["skin_light"]
            if "highlight_level" in tb:
                # highlights are drawn with light figures, not left as bare paper
                T_rel[light] = np.minimum(T_rel[light], tb["highlight_level"])
        ik = R["face"].get("ink")                 # opt-in (v7+): thin dark lines drawn with near-black figures
        ink_mask = np.zeros_like(face)
        if ik and face.any():
            s_r = ik["sigma_iod"] * sa.features["iod_canvas"] * max(Hh, Ww)
            r = dark_ridges(np.log(np.maximum(Y, 1e-4)).astype(np.float32), max(s_r, 0.6))
            # not along the face mask's own edge, where darker hair/background beside the skin
            # would draw a false outline
            inner = ndi.binary_erosion(face, iterations=max(1, int(round(ik.get("edge_margin_sigma", 2.5) * s_r))))
            ink_mask = inner & (r > (E.ink_threshold(ik["threshold"]) if E is not None else ik["threshold"]))
            if E is not None:
                ink_mask &= ~E.ink_block
            T_rel[ink_mask] = np.minimum(T_rel[ink_mask], ik["level"])
            group[ink_mask] = G["ink"]
        ear = R["face"].get("ears")              # opt-in (v8.3+): ears outlined as in the approved style
        if ear and face.any() and ik:
            A_ = max(Hh, Ww)
            iod = sa.features["iod_canvas"] * A_
            el_, er_ = np.array(sa.features["eye_left"]) * A_, np.array(sa.features["eye_right"]) * A_
            cxf, ey_ = 0.5 * (el_[0] + er_[0]), 0.5 * (el_[1] + er_[1])
            my_ = sa.features["mouth_est"][1] * A_
            yy_, xx_ = np.mgrid[0:Hh, 0:Ww].astype(np.float32)
            zone = (np.abs(xx_ - cxf) > ear.get("x_iod", 0.95) * iod) & (yy_ > ey_ - ear.get("above_iod", 0.25) * iod) & \
                   (yy_ < my_ + ear.get("below_iod", 0.05) * iod)
            # ears = parts of the face mask that stick out of its smoothed oval (an opening removes them)
            rr = max(2, int(round(ear.get("open_iod", 0.22) * iod)))
            disk = np.hypot(*np.mgrid[-rr:rr + 1, -rr:rr + 1]) <= rr
            oval = ndi.binary_opening(face, structure=disk)
            ears = face & ~oval & zone
            ears = ndi.binary_opening(ears, iterations=2)
            lab, nl = ndi.label(ears)
            if nl:
                sizes = ndi.sum(ears, lab, range(1, nl + 1))
                ears = np.isin(lab, 1 + np.nonzero(sizes >= ear.get("min_area_iod2", 0.004) * iod * iod)[0])
            zone = zone & ndi.binary_dilation(ears, iterations=max(1, int(round(0.04 * iod))))
            band = face & ~ndi.binary_erosion(face, iterations=max(1, int(round(ear.get("band_iod", 0.03) * iod))))
            out_l = band & zone
            # inner ear structure: dark ridges inside the ear zone without the edge margin
            inner_r = r > (E.ink_threshold(ik["threshold"]) if E is not None else ik["threshold"]) * ear.get("ridge_gain", 0.8)
            out_l |= face & zone & inner_r
            if E is not None:
                out_l &= ~E.ink_block
            T_rel[out_l] = np.minimum(T_rel[out_l], ear.get("level", 0.2))
            group[out_l] = G["ink"]
            ink_mask |= out_l
        sc_ = R["face"].get("sclera")            # opt-in (v8.4+): open, light eye whites as in the goals
        if sc_ and face.any() and "eye_left" in sa.features:
            we = _feature_ellipse(sa.features, ["eye_left", "eye_right"], sc_["rx"], sc_["ry"], 0.0, Hh, Ww) > 0.5
            # brighter than the eye's own surroundings = sclera (and catchlights)
            import cv2
            s_e = 0.08 * sa.features["iod_canvas"] * max(Hh, Ww)
            loc = cv2.GaussianBlur(Y.astype(np.float32), (0, 0), s_e)
            white = we & face & (Y > loc * sc_.get("above_local", 1.05))
            white = ndi.binary_opening(white, iterations=1)
            T_rel[white] = np.maximum(T_rel[white], sc_.get("level", 0.9))
            group[white] = G["skin_light"]
            ink_mask &= ~white
            ir = sc_.get("iris")
            if ir:
                # iris: the dark disc inside the opening is drawn mid-tone with a dark pupil at its centre
                # (not one black mass); lid lines stay; under the eye only strong lines are drawn
                op = _feature_ellipse(sa.features, ["eye_left", "eye_right"], ir["rx"], ir["ry"], 0.0, Hh, Ww) > 0.5
                iris = op & face & ~white & (T_rel < ir.get("level", 0.35))
                if iris.any():
                    dpx = ndi.distance_transform_edt(iris)
                    lab, nl = ndi.label(iris)
                    pupil = np.zeros_like(iris)
                    for i in range(1, nl + 1):
                        mi = lab == i
                        rmax = dpx[mi].max()
                        pupil |= mi & (dpx >= ir.get("pupil", 0.55) * rmax)
                    lift = iris & ~pupil
                    T_rel[lift] = np.maximum(T_rel[lift], ir.get("level", 0.35))
                    group[lift] = G["dark_warm"]
                    ink_mask &= ~lift
                    T_rel[pupil] = np.minimum(T_rel[pupil], 0.08)
                    group[pupil] = G["ink"]
                    ink_mask |= pupil
                ue = _feature_ellipse(sa.features, ["eye_left", "eye_right"], ir.get("under_rx", 0.45), ir.get("under_ry", 0.18),
                                      ir.get("under_dy", 0.2), Hh, Ww) > 0.5
                weak = ue & ink_mask & ~op & (r < (ik["threshold"] * ir.get("under_gain", 1.8)))
                ink_mask &= ~weak
                T_rel[weak] = np.maximum(T_rel[weak], 0.45)
                group[weak] = G["warm_face"]
        mx = R["face"].get("mixture")            # opt-in (v7+): the approved style's dense tonal mix
        mouth_w = None
        if mx and face.any():
            # density rises with darkness and each figure's palette level (light / tan / dark /
            # near-black) is drawn with tone-dependent probabilities, as measured in the approved
            # targets (tools/goal_score.py). Seeded, so the target is deterministic.
            fm = face & ~ink_mask
            tq = T_rel[fm]
            nu_fix[fm] = np.interp(tq, mx["T"], mx["nu"])
            P = np.stack([np.interp(tq, mx["T"], mx["p"][g]) for g in mx["groups"]], 1)
            P /= np.maximum(P.sum(1, keepdims=True), 1e-9)
            u = np.random.default_rng(mx.get("seed", 7)).random(len(tq))
            k = (u[:, None] > np.cumsum(P, 1)).sum(1)
            group[fm] = np.array([G[g] for g in mx["groups"]], np.int8)[np.minimum(k, len(mx["groups"]) - 1)]
            if hl_band is not None:              # no near-white figures along the hairline (they read as a white trail)
                group[hl_band & (group == G["skin_light"])] = G["warm_face"]
            if ink_mask.any() and "ink_nu" in mx:
                nu_fix[ink_mask] = mx["ink_nu"]
        mz = R["face"].get("mouth_zone")         # opt-in (v8.4+): lips and moustache drawn with spaced figures
        if mz and face.any() and "mouth_est" in sa.features:
            wm = _feature_ellipse(sa.features, "mouth_est", mz["rx"], mz["ry"], mz.get("dy", -0.12), Hh, Ww) * face
            dk = np.isin(group, [G["ink"], G["dark_warm"]]) & np.isfinite(nu_fix)
            nu_fix[dk] = nu_fix[dk] * (1.0 - (1.0 - mz["density"]) * wm[dk])
            mouth_w = wm
        else:
            mouth_w = None
        # hair
        ch = dict(R["hair"]["curve"])
        hmed = np.median(Y[hair]) if hair.any() else 1.0
        # absolute hair lightness from the hair region's median CIE L* (sRGB/D65). Black hair
        # keeps the fitted level; clearly light (blond / light-brown / grey) hair is rendered
        # lighter with lighter figures. Limitation: brown hair photographed dark stays dark.
        import cv2
        la = R["hair"].get("lightness")          # opt-in (v4+); absent in v3 => unchanged behaviour
        if la and hair.any():
            from ..color import linear_to_srgb
            lab = cv2.cvtColor((linear_to_srgb(f["rgb_lin"]) * 255).astype(np.uint8), cv2.COLOR_RGB2LAB)
            Lh = float(np.median(lab[..., 0][hair])) / 2.55
        else:
            Lh = 0.0
        hl = float(np.clip((Lh - la["L_black"]) / la["L_span"], 0, 1)) if la else 0.0
        if la:
            ch["f0"] = min(0.85, ch["f0"] + la["gain"] * hl)
        T_rel[hair] = curve(Y / max(hmed, 1e-4), ch)[hair]
        group[hair] = G["hair_light"] if (la and hl > la["light_above"]) else G["hair"]
        hv = R["hair"].get("volume")             # opt-in (v7+): fuller hair, as drawn in the approved style
        if hv and hair.any():
            r_px = max(1, int(round(hv["grow"] * max(Hh, Ww))))
            yy = np.arange(Hh)[:, None]
            ey = float(np.mean([sa.features["eye_left"][1], sa.features["eye_right"][1]])) * max(Hh, Ww)
            # grow outward into the background above eye level (never over face, ears or clothing)
            grown = ndi.binary_dilation(hair, structure=np.ones((3, 3), bool), iterations=r_px)
            add = grown & ~hair & ~face & ~f["clothing"].astype(bool) & (yy < ey)
            dist = ndi.distance_transform_edt(~hair)
            fade = 1.0 - _smoothstep(0.6 * r_px, r_px, dist)       # denser near the real hair, feathered outside
            T_rel[add] = (1.0 - (1.0 - np.median(T_rel[hair])) * fade)[add]
            group[add] = group[hair][0]
            halo = hv.get("halo")                # opt-in (v8.3+): motifs spread out around the hair, thinning
            if halo:
                rh = max(r_px + 1, int(round(halo["r"] * max(Hh, Ww))))
                g2 = ndi.binary_dilation(hair | add, structure=np.ones((3, 3), bool), iterations=rh - r_px)
                ring = g2 & ~hair & ~face & ~f["clothing"].astype(bool) & (yy < ey + halo.get("below_eye_iod", -0.3) * sa.features["iod_canvas"] * max(Hh, Ww))
                # continuous from the dense volume edge outward: the motifs thin out, no gap
                d0 = halo.get("start", 0.5) * r_px
                u = np.clip((dist - d0) / max(rh - d0, 1), 0, 1)
                tone = 1.0 - (1.0 - np.median(T_rel[hair])) * halo.get("t0", 0.45) * (1.0 - u) ** halo.get("power", 1.6)
                T_rel[ring] = np.minimum(np.where(add, T_rel, 1.0), tone)[ring]
                group[ring] = group[hair][0]
                add = add | ring
            hair = hair | add
        hl = R["hair"].get("hairline")           # opt-in (v8.3+): a crisp inner hairline
        if hl and hair.any() and face.any():
            A_ = max(Hh, Ww)
            ey2 = float(np.mean([sa.features["eye_left"][1], sa.features["eye_right"][1]])) * A_
            yy2 = np.arange(Hh)[:, None]
            near = ndi.binary_dilation(face, iterations=max(1, int(round(hl["band"] * A_)))) & hair & (yy2 < ey2) & \
                (group == G["hair"]) & (T_rel < hl.get("below", 0.4))      # dark hair only (grey / light hair stays soft)
            T_rel[near] = np.minimum(T_rel[near], hl.get("level", 0.12))
            group[near] = G["ink"]
            nu_fix[near] = hl.get("nu", 12.0)
        if E is not None:
            E.tone(T_rel, hair)
        # clothing: tone relative to a scene white reference
        cc = R["clothing"]["curve"]
        subj = f["subject"].astype(bool)
        ref = np.percentile(Y[subj & valid], 98) if (subj & valid).any() else 1.0
        yc = np.clip(Y / max(ref, 1e-4), 0, 1)
        Tc = cc["fmin"] + (1 - cc["fmin"]) * np.power(yc, cc["power"])
        T_rel[cloth] = Tc[cloth]
        if E is not None:
            E.tone(T_rel, cloth)
        # garment palette from region-scale lightness (normalised convolution inside the
        # clothing mask), so uneven lighting does not split a light shirt into dark figures
        import cv2
        sg = R["clothing"].get("palette_sigma", 0.03) * max(Hh, Ww)
        cm = cloth.astype(np.float32)
        ys = cv2.GaussianBlur(yc * cm, (0, 0), sg) / np.maximum(cv2.GaussianBlur(cm, (0, 0), sg), 1e-3)
        group[cloth] = np.where(ys[cloth] < R["clothing"]["light_above"], G["dark"], G["light_garment"])
        cl = R["clothing"].get("lines")          # opt-in (v8.3+): collar and lapel lines drawn dark
        if cl:
            A_ = max(Hh, Ww)
            light_c = cloth & (group == G["light_garment"])
            if light_c.any():
                rc = dark_ridges(np.log(np.maximum(Y, 1e-4)).astype(np.float32), max(cl["sigma"] * A_, 0.6))
                # not alongside the jacket's own edge (that boundary already reads; a line there is an outline)
                edge = light_c & ~ndi.binary_dilation(cloth & (group == G["dark"]) | accent,
                                                      iterations=max(2, int(round(cl.get("clear", 0.014) * A_))))
                thr_ = np.full((Hh, Ww), cl["threshold"], np.float32)
                if "neck_threshold" in cl and "chin_est" in sa.features:    # softer collar edges near the neck
                    io2 = sa.features["iod_canvas"] * A_
                    yyc, xxc = np.mgrid[0:Hh, 0:Ww].astype(np.float32)
                    nn = np.hypot((xxc - sa.features["chin_est"][0] * A_) / 1.3, yyc - sa.features["chin_est"][1] * A_) < 0.9 * io2
                    # only on plain fabric: a textured or patterned garment (local ridge energy high)
                    # keeps the normal threshold, or the pattern becomes a scribble
                    import cv2
                    tex = cv2.GaussianBlur((rc > cl["neck_threshold"]).astype(np.float32), (0, 0), 0.02 * A_)
                    plain = tex < cl.get("plain_max", 0.12)
                    thr_[nn & plain] = cl["neck_threshold"]
                lines = edge & (rc > thr_)
                if "near_neck_iod" in cl and "chin_est" in sa.features:   # collars sit around the neck, not on the hem
                    io_ = sa.features["iod_canvas"] * A_
                    cxn, cyn = sa.features["chin_est"][0] * A_, sa.features["chin_est"][1] * A_
                    yyn, xxn = np.mgrid[0:Hh, 0:Ww].astype(np.float32)
                    lines &= np.hypot((xxn - cxn) / 1.3, yyn - cyn) < cl["near_neck_iod"] * io_
                lines = ndi.binary_opening(lines, iterations=1) if cl.get("open", True) else lines
                lab, nl = ndi.label(lines, structure=np.ones((3, 3), bool))
                if nl:                               # long lines only (collar, lapel), not fabric texture
                    objs = ndi.find_objects(lab)
                    keep = [i + 1 for i, sl in enumerate(objs)
                            if max(sl[0].stop - sl[0].start, sl[1].stop - sl[1].start) >= cl.get("min_len", 0.03) * A_]
                    lines = np.isin(lab, keep)
                T_rel[lines] = cl.get("level", 0.25)
                group[lines] = G["ink"]
                nu_fix[lines] = cl.get("nu", 10.0)
        ca = R["accent"]
        T_rel[accent] = np.clip(ca["f_rel"] + 0.3 * (yc[accent] - 0.5), ca["fmin"], 0.9)
        group[accent] = G["accent"]
        if E is not None:
            E.tone(T_rel, accent)
        active = face | hair | cloth | accent
        anu = R["accent"].get("nu")
        if anu:                                  # opt-in (v7+): dense garment accent (approved tie coverage 0.82)
            nu_fix[accent] = anu
        lnu = R["clothing"].get("light_nu")
        if lnu:                                  # opt-in (v7+): light garments drawn with more light figures
            nu_fix[cloth & (group == G["light_garment"])] = lnu
        hnu = R["hair"].get("nu")
        if hnu:                                  # opt-in (v7+): dense hair (approved hair coverage 0.81-0.89)
            core = hair & ~face & (T_rel <= hnu["below"])
            nu_fix[core] = hnu["nu"]
        # continue the garment below the bottom of the photo (portraits end at the chest)
        if not valid[-1].all():
            T_ext = _extend_below_source(np.where(active, T_rel, 1.0), valid)
            g_ext = _extend_below_source(np.where(active, group, 0), valid)
            act_ext = _extend_below_source(active.astype(np.float32), valid) > 0.5
            fill = ~valid & act_ext
            T_rel[fill], group[fill], active = T_ext[fill], g_ext[fill], active | fill
            tt = R["accent"].get("tip")              # opt-in (v8.3+): a tie running out of the photo ends in a point
            if tt and (fill & (group == G["light_garment"])).any() and (group == G["accent"]).any():
                # below the photo the jacket closes under the tie: no shirt strip continued down
                dk = (group == G["dark"]) & active
                sh = fill & (group == G["light_garment"])
                group[sh] = G["dark"]
                T_rel[sh] = float(np.median(T_rel[dk])) if dk.any() else 0.3
                nu_fix[sh] = np.nan
            if tt and (fill & (group == G["accent"])).any():
                last = np.where(valid.any(0), Hh - 1 - np.argmax(valid[::-1], 0), -1)
                xa = np.nonzero((group == G["accent"]) & fill)[1]
                x0a, x1a = xa.min(), xa.max()
                cxa, hw0 = 0.5 * (x0a + x1a), max(1.0, 0.5 * (x1a - x0a))
                Ltip = tt.get("length", 1.3) * 2 * hw0
                yy_, xx_ = np.mgrid[0:Hh, 0:Ww]
                depth = yy_ - last[None, :]
                keep = np.abs(xx_ - cxa) <= hw0 * np.clip(1.0 - depth / Ltip, 0, 1)
                drop = fill & (group == G["accent"]) & ~keep
                if drop.any():
                    dk = (group == G["dark"]) & active
                    group[drop] = G["dark"]
                    T_rel[drop] = float(np.median(T_rel[dk])) if dk.any() else 0.3
                    nu_fix[drop] = np.nan
        # bust dispersal toward the canvas bottom and outer shoulders
        D = preset.framing.get("dispersal", {})
        yy, xx = np.mgrid[0:Hh, 0:Ww].astype(np.float32) / max(Hh, Ww)
        cx = float(np.mean([sa.features["eye_left"][0], sa.features["eye_right"][0]]))
        disp = (1 - _smoothstep(D.get("y0", 0.80), D.get("y1", 0.97), yy)) * \
               (1 - _smoothstep(D.get("x0", 0.27), D.get("x1", 0.40), np.abs(xx - cx)))
        V = D.get("v")                           # opt-in (v8.3+): the bust narrows to a V and breaks up
        if V:
            yb = (yy - V["y_top"]) / max(V["y_apex"] - V["y_top"], 1e-6)
            hw = np.where(yy > V["y_top"], V["hw_top"] * np.clip(1.0 - yb, 0.0, 1.0) ** V.get("gamma", 1.0), 9.0)
            dV = np.abs(xx - cx) - hw
            disp = disp * (1.0 - _smoothstep(-0.25 * V["band"], V["band"], dV))
        eb = D.get("edge_break")                 # opt-in (v8.5+): garments thin out toward their outer edge
        if eb:
            gar = active & ~face & ~hair
            bg_ = ~active
            d_bg = ndi.distance_transform_edt(~bg_) / max(Hh, Ww)
            w_e = _smoothstep(0.0, eb["width"], d_bg)
            disp = np.where(gar, disp * (eb.get("floor", 0.15) + (1 - eb.get("floor", 0.15)) * w_e), disp)
        disp[face | hair] = 1.0
        # opt-in (v5.1+): where the garment runs into a side edge of the photo inside the canvas,
        # thin it out toward that edge instead of cutting it straight (tight crops); the face and
        # hair are never faded
        pef = preset.framing.get("photo_edge_fade")
        if pef and valid.any():
            fade = _photo_edge_fade(valid, pef * max(Hh, Ww), 0.05 * max(Hh, Ww))
            fade[face | hair] = 1.0
            disp *= fade
    else:
        subj = f["subject"].astype(bool)
        cc = R["clothing"]["curve"]
        ref = np.percentile(Y[subj], 98) if subj.any() else 1.0
        yc = np.clip(Y / max(ref, 1e-4), 0, 1)
        T_rel[subj] = (cc["fmin"] + (1 - cc["fmin"]) * np.power(yc, cc["power"]))[subj]
        if E is not None:
            E.tone(T_rel, subj)
        group[subj] = np.where(T_rel[subj] < R["clothing"]["light_above"], G["dark"], G["light_garment"])
        acc = f["accent"].astype(bool) & bool(user.get("accent", True))
        group[acc] = G["accent"]
        active = subj
        disp = np.ones((Hh, Ww), np.float32)
    if sa.mode == "portrait" and preset.framing.get("dispersal", {}).get("v"):
        ok = np.isfinite(nu_fix) & ~np.isin(group, [G["warm_face"], G["dark_warm"], G["skin_light"], G["ink"],
                                                   G["hair"], G["hair_light"]])
        nu_fix[ok] = nu_fix[ok] * disp[ok]       # explicit garment densities thin out with the bust too
    if E is not None:
        active = E.fill_remove(active, T_rel, group, nu_fix, disp)
    # density control scales ink (1 - T_rel) uniformly; dispersal thins the edges
    ink = np.clip((1 - T_rel) * density, 0, 1) * disp
    if E is not None:
        ink = E.density(ink, nu_fix, active)     # area density adjustments (corrections "adjust")
    T_rel = 1 - ink
    T_rel[~active] = 1.0
    cap = user.get("caption")                    # opt-in: a name / date written with the motifs
    cap_block = None
    if cap and str(cap.get("text", "")).strip():
        cm = caption_mask(cap, Ww, Hh)
        if cm.any() and (cm & active).any():
            # the portrait fills that band (busts reach the bottom edge): clear a paper label behind
            # the letters (their padded bounding box) so the caption reads, instead of dropping it
            ys, xs = np.nonzero(cm)
            m = max(3, int(0.018 * max(Ww, Hh)))
            label = np.zeros_like(cm)
            label[max(0, ys.min() - m):ys.max() + m + 1, max(0, xs.min() - 2 * m):xs.max() + 2 * m + 1] = True
            active = active & ~label
            T_rel[label] = 1.0
        if cm.any():
            T_rel[cm] = float(cap.get("tone", 0.12))
            group[cm] = G["ink"]
            nu_fix[cm] = float(cap.get("nu", 11.0))
            disp[cm] = 1.0
            active = active | cm
            cap_block = ndi.binary_dilation(cm, iterations=max(2, int(0.012 * max(Ww, Hh))))
    # size field (canvas units): region ranges, enlarged toward scatter size where dispersed
    lo = np.zeros((Hh, Ww), np.float32)
    hi = np.zeros((Hh, Ww), np.float32)
    size_key = {G["warm_face"]: "face", G["dark_warm"]: "feature", G["dark"]: "clothing",
                G["light_garment"]: "clothing", G["accent"]: "accent" if "heights" in R["accent"] else "clothing",
                G["hair"]: "hair",
                G["hair_light"]: "hair", G["skin_light"]: "skin_light" if "skin_light" in R else "face",
                G["ink"]: "ink" if "ink" in R else "feature"}
    for g, key in size_key.items():
        m = group == g
        lo[m], hi[m] = R[key]["heights"]
    if sa.mode == "portrait":
        sc = preset.scatter["heights"]
        t = (1 - disp) * np.isin(group, [G["dark"], G["light_garment"], G["accent"]])
        lo = lo * (1 - t) + sc[0] * t * 0.85
        hi = hi * (1 - t) + sc[1] * t * 0.85
    size_mult = float(user.get("size", 1.0))
    W = f.get("importance", np.ones_like(T_rel))
    if E is not None:
        lo, hi = lo * E.size, hi * E.size
        W = W * E.imp
    if sa.mode == "portrait" and R["face"].get("ink") and R["face"]["ink"].get("importance"):
        W = np.where(ink_mask, np.maximum(W, R["face"]["ink"]["importance"]), W)
    mic = R["face"].get("micro") if sa.mode == "portrait" else None
    if mic:                                      # opt-in (v8.2+): micro-motifs in the core of the features
        # where the importance map is highest (eyes, lips, nostrils, brows) the figures shrink smoothly to
        # `scale` of their size; the density lookup then places proportionally more of them, so the
        # features are drawn with many fine motifs (crisp at print size, still people when zoomed in)
        fz = (group != G["none"]) & np.isin(group, [G[g] for g in mic.get("groups", ["warm_face", "dark_warm", "skin_light", "ink"])])
        k = 1.0 - (1.0 - float(mic["scale"])) * _smoothstep(float(mic["W0"]), float(mic["W1"]), W)
        k = np.where(fz, k, 1.0).astype(np.float32)
        mz = R["face"].get("mouth_zone")
        if mz and "micro_scale" in mz and mouth_w is not None:
            # in the mouth zone figures shrink no further than micro_scale (fine figures packed into a solid mass)
            k = np.where(mouth_w > 0.5, np.maximum(k, float(mz["micro_scale"])), k).astype(np.float32)
        ez = R["face"].get("eye_zone")           # opt-in (v8.4+): the finest figures in the eyes (whites stay open)
        if ez and "eye_left" in sa.features:
            we = _feature_ellipse(sa.features, ["eye_left", "eye_right"], ez["rx"], ez["ry"], 0.0, Hh, Ww)
            k = np.where((we > 0.5) & fz, np.minimum(k, float(ez["scale"])), k).astype(np.float32)
        lo, hi = lo * k, hi * k
    return dict(T_rel=T_rel.astype(np.float32), T=(T_rel * PY).astype(np.float32), paper_Y=PY,
                group=group, groups=GROUPS, h_lo=lo * size_mult, h_hi=hi * size_mult,
                active=active, dispersal=disp.astype(np.float32), W=W.astype(np.float32), nu_fix=nu_fix,
                accent_srgb8=sa.features.get("accent_srgb8"), raster_size=(Ww, Hh),
                settings=dict(gamma=gamma, contrast=contrast, density=density, size=size_mult, sharpness=sharpness,
                              accent=bool(user.get("accent", True))),
                silhouette=active.copy(), blocked=_blocked(E, cap_block))


def target_panels(tgt):
    from PIL import Image, ImageDraw  # noqa: F401
    T = tgt["T_rel"]
    gcol = np.array([[255, 255, 255], [214, 170, 130], [110, 60, 40], [40, 40, 50], [200, 200, 160],
                     [220, 40, 40], [80, 120, 200], [10, 10, 10], [150, 110, 70]], np.uint8)
    g = gcol[tgt["group"]]
    h = tgt["h_hi"] / max(tgt["h_hi"].max(), 1e-6)
    return [(np.stack([T] * 3, -1) * 255).astype(np.uint8), g,
            (np.stack([h] * 3, -1) * 255).astype(np.uint8)]


def _eye_lift(T_rel, face, feats, el, Hh, Ww):
    """Lift the skin of the eye sockets toward paper, leaving the eye opening itself alone.

    The approved goals draw the eyes as crisp dark lids, iris and lashes on light skin; a photo's
    shadowed sockets otherwise turn the whole eye into one dark mass of figures. Inside an
    ellipse around each eye (rx, ry in interocular distances) but outside the eye opening
    (inner_rx, inner_ry), tone moves toward paper: T = 1 - (1 - T)(1 - strength w), w feathered.
    Ink lines are applied afterwards and stay dark.
    """
    A = max(Hh, Ww)
    iod = max(float(feats.get("iod_canvas", 0.14)) * A, 1.0)
    w = np.zeros((Hh, Ww), np.float32)
    for k in ("eye_left", "eye_right"):
        if k not in feats:
            continue
        cx, cy = feats[k][0] * A, feats[k][1] * A
        x0, x1 = int(max(0, cx - el["rx"] * iod - 2)), int(min(Ww, cx + el["rx"] * iod + 3))
        y0, y1 = int(max(0, cy - el["ry"] * iod - 2)), int(min(Hh, cy + el["ry"] * iod + 3))
        if x1 <= x0 or y1 <= y0:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        dx, dy = (xx - cx) / iod, (yy - cy) / iod
        r_out = np.sqrt((dx / el["rx"]) ** 2 + (dy / el["ry"]) ** 2)
        r_in = np.sqrt((dx / el["inner_rx"]) ** 2 + (dy / el["inner_ry"]) ** 2)
        wk = (1.0 - _smoothstep(0.55, 1.0, r_out)) * _smoothstep(0.9, 1.5, r_in)
        w[y0:y1, x0:x1] = np.maximum(w[y0:y1, x0:x1], wk.astype(np.float32))
    m = face & (w > 0)
    T_rel[m] = 1.0 - (1.0 - T_rel[m]) * (1.0 - float(el["strength"]) * w[m])


def _blocked(E, cap_block):
    """Where the fringe scatter must not go: removed areas and the caption (with a margin)."""
    b = E.remove.copy() if E is not None and E.remove.any() else None
    if cap_block is not None:
        b = cap_block if b is None else (b | cap_block)
    return b


CAPTION_FONTS = ["/System/Library/Fonts/Supplemental/Georgia Bold.ttf", "/System/Library/Fonts/Supplemental/Didot.ttc",
                 "/System/Library/Fonts/Avenir Next.ttc", "/System/Library/Fonts/Helvetica.ttc",
                 "/Library/Fonts/Arial Bold.ttf", "C:/Windows/Fonts/georgiab.ttf", "C:/Windows/Fonts/arialbd.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"]


def caption_mask(cap, Ww, Hh):
    """Raster mask (Hh x Ww) of a caption: {"text", "position": "top"|"bottom", "size": letter height
    in canvas units (default 0.05), "font": optional path}. Centred horizontally in the free paper band
    above or below the portrait; text wider than 86 % of the canvas is scaled down to fit."""
    from PIL import Image, ImageDraw, ImageFont
    A = max(Ww, Hh)
    text = str(cap.get("text", "")).strip()[:60]
    size = float(cap.get("size", 0.05)) * A
    font = None
    for fp in ([cap["font"]] if cap.get("font") else []) + CAPTION_FONTS:
        try:
            font = ImageFont.truetype(fp, max(8, int(round(size * 1.35))))
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()
    img = Image.new("L", (Ww, Hh), 0)
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=font)
    tw, th = x1 - x0, y1 - y0
    if tw > 0.86 * Ww and tw > 0:                 # fit the width
        try:
            font = font.font_variant(size=max(8, int(font.size * 0.86 * Ww / tw)))
        except Exception:
            pass
        x0, y0, x1, y1 = d.textbbox((0, 0), text, font=font)
        tw, th = x1 - x0, y1 - y0
    cy = (0.055 if cap.get("position", "bottom") == "top" else 0.955) * Hh
    d.text(((Ww - tw) / 2 - x0, cy - th / 2 - y0), text, fill=255, font=font)
    return np.asarray(img) > 127


def _feature_ellipse(feats, key, rx, ry, dy, Hh, Ww):
    """Soft ellipse weight around a feature point (radii and vertical offset in interocular units)."""
    A = max(Hh, Ww)
    iod = max(float(feats.get("iod_canvas", 0.14)) * A, 1.0)
    pts = [feats[k] for k in (key if isinstance(key, (list, tuple)) else [key]) if k in feats]
    w = np.zeros((Hh, Ww), np.float32)
    yy, xx = np.mgrid[0:Hh, 0:Ww].astype(np.float32)
    for pt in pts:
        cx, cy = pt[0] * A, pt[1] * A + dy * iod
        r = np.sqrt(((xx - cx) / (rx * iod)) ** 2 + ((yy - cy) / (ry * iod)) ** 2)
        w = np.maximum(w, 1.0 - _smoothstep(0.7, 1.0, r))
    return w
