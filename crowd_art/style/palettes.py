"""Wardrobe palettes: weighted sRGB8 swatches per part, sampled per figure.

A palette group maps each part (top, bottom, skin, hair, shoes) to a list of
[r, g, b, weight] swatches. Sampling is seeded and small per-figure jitter is
added in sRGB so identical stamps are rare. Accent groups are generated from
a hue measured in the source garment (never from skin).
"""
from __future__ import annotations

import colorsys

import numpy as np

from ..color import srgb8_to_linear

PARTS = ["top", "bottom", "skin", "hair", "shoes"]

SKIN = [[236, 196, 164, 1], [214, 166, 130, 2], [180, 128, 94, 2], [146, 98, 70, 2], [112, 74, 52, 2], [78, 52, 38, 1]]
HAIR = [[22, 18, 16, 4], [44, 32, 24, 3], [76, 54, 36, 2], [120, 88, 56, 1], [170, 150, 120, 0.4]]
# Face figures read as warm marks in the approved style; their hair (a large share of a
# tiny figure seen from above) is drawn from warmer, lighter browns.
HAIR_WARM = [[58, 38, 26, 3], [92, 62, 40, 3], [128, 88, 54, 2], [162, 120, 78, 1.5], [30, 24, 20, 1.5]]
HAIR_LIGHTWARM = [[160, 104, 60, 3], [196, 140, 86, 3], [118, 72, 42, 2], [222, 178, 120, 1.5], [76, 46, 30, 1]]
SKIN_LIGHTWARM = [[236, 196, 164, 3], [214, 166, 130, 3], [190, 136, 100, 2], [160, 110, 80, 1]]
SHOES = [[28, 28, 30, 4], [64, 58, 52, 2], [228, 226, 220, 1.5], [96, 66, 44, 1]]

DEFAULT_GROUPS = {
    "dark": {
        "top": [[34, 32, 34, 4], [20, 20, 22, 4], [32, 40, 62, 2], [62, 46, 38, 2], [70, 70, 72, 1.5],
                [58, 60, 44, 1], [112, 106, 100, 0.6], [214, 210, 202, 0.25], [124, 44, 40, 0.3], [150, 110, 70, 0.4]],
        "bottom": [[22, 22, 24, 4], [36, 36, 40, 3], [40, 50, 74, 2], [64, 52, 42, 1.5], [90, 88, 86, 0.5]],
        "skin": SKIN, "hair": HAIR, "shoes": SHOES,
    },
    "hair": {
        "top": [[18, 16, 18, 5], [30, 26, 26, 4], [46, 34, 28, 3], [26, 30, 44, 1.5], [70, 48, 34, 1.2], [96, 70, 50, 0.5]],
        "bottom": [[16, 16, 18, 5], [30, 28, 30, 3], [44, 34, 28, 2]],
        "skin": [[112, 74, 52, 2], [78, 52, 38, 2], [146, 98, 70, 1]], "hair": [[16, 14, 14, 5], [36, 26, 20, 3]],
        "shoes": [[20, 20, 22, 4], [50, 44, 40, 1]],
    },
    "hair_light": {
        "top": [[150, 108, 70, 4], [178, 140, 96, 3], [120, 84, 56, 3], [206, 176, 128, 2], [92, 64, 46, 1.5], [228, 210, 170, 1]],
        "bottom": [[130, 96, 66, 3], [170, 136, 98, 2], [96, 70, 50, 2]],
        "skin": SKIN_LIGHTWARM, "hair": [[170, 128, 80, 3], [206, 170, 116, 2], [120, 86, 54, 2], [228, 206, 160, 1]],
        "shoes": [[120, 96, 76, 2], [60, 50, 44, 1]],
    },
    "dark_warm": {
        "top": [[104, 56, 32, 4], [70, 38, 24, 3], [140, 78, 40, 3], [38, 26, 20, 2], [170, 96, 50, 1.5]],
        "bottom": [[60, 34, 22, 4], [92, 54, 32, 3], [38, 30, 28, 1.5]],
        "skin": SKIN, "hair": HAIR_WARM, "shoes": SHOES,
    },
    "warm_face": {
        "top": [[236, 190, 140, 4], [242, 214, 178, 3], [228, 160, 100, 3], [212, 134, 80, 2.2], [246, 232, 210, 1.5],
                [222, 154, 70, 1.5], [184, 104, 62, 1.2], [128, 76, 48, 0.6], [206, 72, 50, 0.4]],
        "bottom": [[222, 174, 124, 3], [238, 208, 170, 2.5], [196, 132, 86, 2], [150, 96, 62, 0.8]],
        "skin": SKIN_LIGHTWARM, "hair": HAIR_LIGHTWARM, "shoes": [[200, 180, 160, 2], [120, 96, 76, 2], [240, 236, 228, 1]],
    },
    "light_garment": {
        "top": [[240, 230, 212, 4], [246, 244, 238, 3], [226, 208, 182, 3], [214, 212, 206, 1.5], [204, 178, 146, 1.2],
                [160, 128, 98, 0.5], [70, 60, 56, 0.3]],
        "bottom": [[230, 214, 188, 3], [214, 198, 172, 2], [242, 238, 230, 2], [170, 158, 146, 0.8]],
        "skin": SKIN_LIGHTWARM, "hair": HAIR_LIGHTWARM, "shoes": [[220, 210, 196, 2], [150, 130, 110, 1.5], [60, 56, 54, 0.6]],
    },
    "fringe": {
        "top": [[188, 40, 40, 2], [222, 182, 52, 1], [72, 102, 150, 2], [34, 44, 74, 2.5], [236, 233, 226, 2],
                [26, 26, 28, 2.5], [220, 122, 50, 1], [120, 118, 116, 1.5], [122, 40, 52, 1], [60, 100, 72, 0.8],
                [150, 110, 78, 1]],
        "bottom": [[52, 70, 110, 3], [24, 24, 26, 3], [176, 160, 128, 1.5], [96, 96, 98, 1.5], [232, 230, 224, 0.7]],
        "skin": SKIN, "hair": HAIR, "shoes": SHOES,
    },
}


def accent_group(hue_rgb8, base="dark", rule=None):
    """Palette for a garment accent region from a measured source garment color.

    `rule` (opt-in, from the preset's palettes.accent_params) can raise the swatch
    saturation to a floor, add a share of light tints and of near-black figures, and
    supply the base group; absent, the original v1-v4 behaviour is unchanged.
    """
    rule = rule or {}
    r, g, b = [c / 255.0 for c in hue_rgb8]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    s = max(s, rule.get("min_saturation", 0.0))
    l = max(l, rule.get("min_lightness", 0.0))      # opt-in (v8.4+): a vivid accent even from a shadowed tie
    tops = []
    for dl, ds, w in [(0.0, 0.0, 4), (-0.12, 0.0, 3), (0.08, -0.1, 2), (-0.22, -0.1, 1.5), (0.18, -0.25, 1)]:
        rr, gg, bb = colorsys.hls_to_rgb(h, min(0.9, max(0.08, l + dl)), min(1, max(0, s + ds)))
        tops.append([rr * 255, gg * 255, bb * 255, w])
    base_grp = rule.get("base_group") or DEFAULT_GROUPS[base]
    grp = {k: list(v) for k, v in base_grp.items()}
    grp["top"] = tops + [[30, 28, 30, rule.get("dark_weight", 0.8)], [236, 232, 224, rule.get("light_weight", 0.5)]]
    if rule.get("tint_weight"):
        rr, gg, bb = colorsys.hls_to_rgb(h, 0.78, min(1, s * 0.6))
        grp["top"].append([rr * 255, gg * 255, bb * 255, rule["tint_weight"]])
    if rule.get("gain"):                           # opt-in (v8.5+): lit accent figures as bright as the source colour
        grp["gain"] = float(rule["gain"])
    bd = rule.get("bottom_dark_weight", 1.0)       # opt-in (v8.1+): < 1 dresses tie figures in the accent colour
    grp["bottom"] = tops[:3] + [[28, 26, 28, 2 * bd], [70, 50, 44, 1 * bd]]
    return grp


_COMPILED = {}


def _compiled(group):
    key = id(group)
    c = _COMPILED.get(key)
    if c is None or c[0] is not group:
        parts = []
        for p in PARTS:
            sw = np.array(group[p], np.float64)
            parts.append((sw[:, :3], np.cumsum(sw[:, 3]) / sw[:, 3].sum()))
        c = (group, parts)
        _COMPILED[key] = c
    return c[1]


PAPER_Y = 0.80                                   # linear luminance of the paper (sRGB 239, 231, 221)


def _lstar(Yrel):
    Yrel = np.clip(Yrel, 1e-4, 2.0)
    return np.where(Yrel > 0.008856, 116.0 * np.cbrt(Yrel) - 16.0, 903.3 * Yrel)


def _tone_choice(sw, w, tone, tm, u, gain):
    """Swatch index per figure, weights biased toward the colour that makes the local tone.

    A figure covering a share c of its patch, shaded by s, gives tone T = (1 - c) + c s Y_fig
    (relative to paper), so the wanted figure luminance is (T - (1 - c)) / (c s). Swatches are
    weighted by a Gaussian in L* around it: neighbouring figures get neighbouring colours and
    the face shades smoothly instead of mixing random light and near-black figures.
    """
    c, s = float(tm.get("cov", 0.75)), float(tm.get("shade", 0.8))
    want = np.clip((np.asarray(tone, np.float64) - (1.0 - c)) / (c * s), 0.01, 1.3)
    Ls = _lstar(srgb8_to_linear(sw) @ np.array([0.2126, 0.7152, 0.0722]) * gain / PAPER_Y)
    Lw = _lstar(want)
    W = w[None, :] * np.exp(-0.5 * ((Ls[None, :] - Lw[:, None]) / float(tm.get("sigma_L", 16.0))) ** 2) + 1e-12
    cdf = np.cumsum(W, 1) / W.sum(1, keepdims=True)
    return np.minimum((u[:, None] > cdf).sum(1), len(sw) - 1)


def sample_many(group, rng, n, jitter=6.0, tone=None):
    """Vectorised: (n, 5, 3) linear RGB palettes. Draw order: per part, choice then jitter.

    tone (relative tone wanted at each figure) is used only by groups with an opt-in
    "tone_match" entry (v8+); otherwise draws are exactly as before.
    """
    out = np.zeros((n, len(PARTS), 3), np.float32)
    tm = group.get("tone_match") if tone is not None else None
    for k, (sw, cdf) in enumerate(_compiled(group)):
        if tm and PARTS[k] in tm.get("parts", ("top", "bottom")):
            w = np.diff(np.r_[0.0, cdf])
            idx = _tone_choice(sw, w, tone, tm, rng.random(n), float(group.get("gain", 1.0)))
            c = sw[idx] + rng.normal(0, jitter, (n, 3))
            out[:, k] = srgb8_to_linear(np.clip(c, 0, 255))
            continue
        idx = np.minimum(np.searchsorted(cdf, rng.random(n), side="right"), len(cdf) - 1)
        c = sw[idx] + rng.normal(0, jitter, (n, 3))
        out[:, k] = srgb8_to_linear(np.clip(c, 0, 255))
    if "gain" in group:      # opt-in (v7+): lit light clothing as bright as the sunlit paper
        out *= np.float32(group["gain"])
    return out


def to_dict(pal):
    return {p: [float(v) for v in pal[k]] for k, p in enumerate(PARTS)}


def sample_palette(group, rng, jitter=6.0, tone=None):
    """Return dict part -> linear RGB list for one figure."""
    return to_dict(sample_many(group, rng, 1, jitter, None if tone is None else [tone])[0])


def group_mean_linear(group):
    """Weight-averaged linear color per part (used by coverage models)."""
    out = {}
    for p in PARTS:
        sw = np.array(group[p], np.float64)
        w = sw[:, 3] / sw[:, 3].sum()
        out[p] = (srgb8_to_linear(sw[:, :3]) * w[:, None]).sum(0)
    return out


# ------------------------------------------------------------------ other motif families
# Same 5 slots. Butterflies: top = wing, bottom = wing spots, hair = wing margin,
# skin = body, shoes = antennae. Pin nails: top = head, bottom = shank.
_BODY = [[30, 24, 20, 4], [52, 40, 30, 2]]
_ANT = [[24, 22, 22, 4]]
BUTTERFLY_GROUPS = {
    "warm_face": {"top": [[222, 136, 48, 3], [212, 172, 112, 3], [238, 222, 192, 2.5], [176, 96, 52, 2], [196, 150, 96, 2]],
                  "bottom": [[244, 236, 216, 3], [236, 206, 120, 2], [60, 40, 30, 1]],
                  "hair": [[40, 28, 22, 4], [96, 62, 38, 2], [230, 214, 186, 1]], "skin": _BODY, "shoes": _ANT},
    "dark_warm": {"top": [[74, 46, 34, 4], [52, 36, 30, 3], [108, 64, 40, 2.5], [140, 82, 44, 1]],
                  "bottom": [[60, 90, 160, 1.5], [228, 206, 150, 2], [180, 110, 50, 1.5]],
                  "hair": [[226, 206, 150, 2], [30, 24, 22, 3]], "skin": _BODY, "shoes": _ANT},
    "dark": {"top": [[28, 28, 36, 4], [40, 44, 64, 3], [22, 22, 24, 3], [64, 56, 52, 1.5]],
             "bottom": [[44, 90, 170, 2], [236, 232, 220, 2], [200, 60, 40, 0.8]],
             "hair": [[18, 18, 20, 4], [60, 60, 70, 1]], "skin": _BODY, "shoes": _ANT},
    "hair": {"top": [[18, 18, 22, 5], [32, 30, 38, 3], [48, 36, 30, 2]],
             "bottom": [[40, 70, 140, 1.5], [70, 50, 36, 2]], "hair": [[14, 14, 16, 5]], "skin": _BODY, "shoes": _ANT},
    "light_garment": {"top": [[242, 240, 232, 4], [238, 228, 190, 3], [222, 226, 206, 2], [210, 196, 170, 1.5]],
                      "bottom": [[120, 120, 118, 2], [236, 210, 120, 1.5]], "hair": [[130, 128, 124, 3], [70, 66, 62, 1]],
                      "skin": _BODY, "shoes": _ANT},
    "fringe": {"top": [[52, 112, 204, 2], [226, 132, 44, 2], [240, 208, 80, 1.5], [240, 238, 230, 1.5], [196, 52, 42, 1.2],
                       [120, 60, 150, 0.6], [30, 30, 34, 1]],
               "bottom": [[244, 240, 230, 2], [30, 30, 30, 2], [240, 200, 70, 1]],
               "hair": [[22, 22, 24, 4], [244, 240, 230, 0.6]], "skin": _BODY, "shoes": _ANT},
}
_SHANK = [[150, 152, 156, 3], [110, 112, 116, 2], [70, 70, 74, 1]]
NAIL_GROUPS = {
    "warm_face": {"top": [[196, 156, 82, 4], [184, 112, 70, 3], [210, 190, 150, 2], [170, 172, 176, 1.5]], "bottom": _SHANK,
                  "skin": SKIN, "hair": HAIR, "shoes": SHOES},
    "dark_warm": {"top": [[96, 64, 40, 4], [120, 80, 50, 2], [52, 44, 40, 3]], "bottom": _SHANK, "skin": SKIN, "hair": HAIR, "shoes": SHOES},
    "dark": {"top": [[40, 40, 44, 4], [70, 72, 76, 3], [28, 28, 30, 3]], "bottom": [[60, 60, 64, 3], [100, 100, 104, 1]],
             "skin": SKIN, "hair": HAIR, "shoes": SHOES},
    "hair": {"top": [[26, 26, 28, 5], [44, 44, 48, 3]], "bottom": [[50, 50, 54, 3]], "skin": SKIN, "hair": HAIR, "shoes": SHOES},
    "light_garment": {"top": [[226, 226, 228, 4], [204, 204, 208, 3], [236, 230, 210, 2]], "bottom": _SHANK,
                      "skin": SKIN, "hair": HAIR, "shoes": SHOES},
    "fringe": {"top": [[176, 178, 182, 3], [196, 156, 82, 2], [184, 112, 70, 1.5], [60, 60, 64, 1.5]], "bottom": _SHANK,
               "skin": SKIN, "hair": HAIR, "shoes": SHOES},
}
FAMILY_GROUPS = {"people": DEFAULT_GROUPS, "butterflies": BUTTERFLY_GROUPS, "pin_nails": NAIL_GROUPS}


def accent_group_for(family, hue_rgb8, rule=None):
    """Accent palette in the family's own slot convention (garment hue drives the main colour)."""
    if family == "people":
        return accent_group(hue_rgb8, rule=rule)
    base = FAMILY_GROUPS[family]["dark"]
    g = accent_group(hue_rgb8)
    out = {k: list(v) for k, v in base.items()}
    out["top"] = g["top"]
    return out
