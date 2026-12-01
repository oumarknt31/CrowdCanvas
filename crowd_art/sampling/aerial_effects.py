"""Stage 28: Craig Alan's compositional effects for the aerial-crowd style.

Studied on 12 Populus portraits (the user's 9 in references/craig_alan_user/ plus Jesus, Marilyn and the
Beatles from gallery listings, docs/STAGE_28_EFFECTS.md):

  disperse   "breaking away": one part of the crowd's edge (usually the hair on one side, sometimes the
             shoulders) loosens and its people drift outward into the open ground, spacing growing with
             the distance (Marilyn left, Audrey top right, Warhol top left, Mandela top left, Prince all
             round)
  stream     "exit / entry": a thin file of walkers leaves the portrait (or arrives) and walks off the
             canvas edge, sparser as it goes (Marilyn to the lower-left corner, Audrey's neck down through
             the bottom edge, Warhol's arc to the top-left, Jesus at the bottom)
  open_side  "lost edge": on a strongly lit face the lit side's outline is left out entirely (Audrey's right
             half, Jesus, Mandela, the Joker)
  drift      the bust's bottom dissolve walks downward and outward instead of in random directions

Each effect has an automatic spot chosen by analysing the drawing (open ground beyond the edge, a mass to
break away from, distance from the eyes and mouth, balance between effects) and can be set manually.

settings["effects"] = {
    "mode": "auto" | "off" | "custom",
    "disperse":  {"on": bool, "dir": "auto" | degrees (screen, 0 = right, 90 = down), "amount": 0..1},
    "stream":    {"on": bool, "dir": "auto" | degrees, "kind": "exit" | "entry", "amount": 0..1},
    "open_side": {"on": bool, "side": "auto" | "left" | "right", "amount": 0..1},
}
"""
from __future__ import annotations

import math

import numpy as np
from scipy import ndimage as ndi

DIRS = np.arange(16) * 22.5                     # candidate directions (screen degrees, y down)
COMPASS = {"right": 0, "bottom_right": 45, "bottom": 90, "bottom_left": 135, "left": 180, "top_left": 225,
           "top": 270, "top_right": 315}
DEFAULTS = dict(disperse=dict(on=True, dir="auto", amount=0.7),
                stream=dict(on=True, dir="auto", kind="exit", amount=0.7),
                open_side=dict(on=True, side="auto", amount=1.0))


def _unit(deg):
    r = math.radians(deg)
    return np.array([math.cos(r), math.sin(r)])


def _dir_value(v):
    if v in (None, "auto"):
        return "auto"
    if isinstance(v, str):
        return float(COMPASS[v])
    return float(v) % 360.0


def resolve_settings(eff):
    """Full effect settings from the user's (possibly partial) dict. None -> automatic."""
    eff = dict(eff or {})
    mode = eff.get("mode", "auto")
    out = dict(mode=mode)
    for k, d in DEFAULTS.items():
        e = {**d, **(eff.get(k) or {})}
        if "dir" in e:
            e["dir"] = _dir_value(e["dir"])
        out[k] = e
    return out


def _head_centre(sa, A):
    f = sa.features
    if "landmarks" in f:
        lm = np.asarray(f["landmarks"], float) * A
        return lm.mean(0)
    if "eye_left" in f:
        e = (np.asarray(f["eye_left"]) + np.asarray(f["eye_right"])) / 2 * A
        return e + np.array([0, 0.45 * f.get("iod_canvas", 0.15) * A])
    return None


def _ray_to_edge(c, u, W, H, margin):
    """Distance from c along u to the canvas border inset by margin."""
    ts = []
    for k, lim in ((0, (margin, W - margin)), (1, (margin, H - margin))):
        if abs(u[k]) > 1e-9:
            for b in lim:
                t = (b - c[k]) / u[k]
                if t > 0:
                    ts.append(t)
    return min(ts) if ts else 0.0


def analyse(m, sa, P, A):
    """Score every direction for each effect. Returns a dict of per-direction scores and geometry, used both
    by the automatic choice and to place a manually chosen effect."""
    D = m["D"]
    H, W = D.shape
    h = m["h_px"]
    iod = m["iod_px"]
    c = _head_centre(sa, A)
    if c is None:
        c = np.array([W / 2, H / 2])
    mass = ndi.binary_closing(D > 0.05, iterations=max(1, int(1.2 * h)))
    mass = ndi.binary_fill_holes(mass)
    face = m["face"].astype(bool)
    face_keep = ndi.binary_dilation(face, iterations=max(1, int(0.15 * iod))) if face.any() else face
    hair = m["hair"].astype(bool)
    out = []
    for th in DIRS:
        u = _unit(th)
        L = _ray_to_edge(c, u, W, H, 2)
        ts = np.arange(0, L, max(1.0, 0.5 * h))
        if len(ts) < 4:
            out.append(None)
            continue
        q = c + ts[:, None] * u
        xi = np.clip(q[:, 0].astype(int), 0, W - 1)
        yi = np.clip(q[:, 1].astype(int), 0, H - 1)
        inside = mass[yi, xi]
        if not inside.any():
            out.append(None)
            continue
        k_edge = int(np.nonzero(inside)[0].max())               # the last crowd along the ray
        edge = q[k_edge]
        open_len = (L - ts[k_edge]) / A                         # open ground from the edge to the border
        beyond = ~inside[k_edge + 1:]
        free = float(beyond.mean()) if len(beyond) else 0.0
        # the band just inside the edge, across a 40 degree sector: what would break away
        band_r = 1.2 * iod
        yy0, yy1 = int(max(0, edge[1] - band_r)), int(min(H, edge[1] + band_r))
        xx0, xx1 = int(max(0, edge[0] - band_r)), int(min(W, edge[0] + band_r))
        sub_D = D[yy0:yy1, xx0:xx1]
        sub_hair = hair[yy0:yy1, xx0:xx1]
        sub_face = face_keep[yy0:yy1, xx0:xx1]
        massiness = float(sub_D.mean()) if sub_D.size else 0.0
        hair_frac = float((sub_hair & (sub_D > 0.05)).sum() / max((sub_D > 0.05).sum(), 1))
        face_frac = float(sub_face.mean()) if sub_face.size else 1.0
        # distance from the eyes / mouth (likeness must not be broken)
        feat_d = float(np.linalg.norm(edge - c)) / max(iod, 1)
        out.append(dict(dir=float(th), edge=edge, open=open_len, free=free, massiness=massiness,
                        hair=hair_frac, face=face_frac, feat_d=feat_d, ray_len=L))
    return dict(c=c, cands=out, mass=mass, A=A, W=W, H=H, h=h, iod=iod)


def _score_disperse(cd):
    if cd is None:
        return 0.0
    s = (np.clip(cd["open"] / 0.18, 0, 1) * cd["free"] * np.clip(cd["massiness"] / 0.25, 0, 1) *
         (0.45 + 0.55 * cd["hair"]) * (1 - cd["face"]) * np.clip((cd["feat_d"] - 1.0) / 0.8, 0, 1))
    # the references break away mostly from the hair, upward or sideways; the bust usually meets the canvas
    # edge, where walkers have nowhere to go
    up = -math.sin(math.radians(cd["dir"]))
    side = abs(math.cos(math.radians(cd["dir"])))
    w = 0.2 + 0.8 * max(up, 0) + (0.35 * side if up > -0.3 else 0.0)
    return float(s * min(w, 1.0))


def _score_stream(cd):
    if cd is None:
        return 0.0
    s = (np.clip((cd["open"] - 0.1) / 0.15, 0, 1) * cd["free"] * np.clip(cd["massiness"] / 0.12, 0, 1) *
         (1 - cd["face"]) * np.clip((cd["feat_d"] - 1.0) / 0.8, 0, 1))
    down = math.sin(math.radians(cd["dir"]))                      # trails leave mostly from the bust, downward
    return float(s * (0.7 + 0.3 * max(down, 0)))


def plan(settings_eff, m, sa, f, P, rng):
    """Resolve the effects to apply: automatic analysis or the user's choices. Returns a list of effect dicts
    (kind, dir, amount, ...) plus the analysis, recorded in the scene provenance."""
    eff = resolve_settings(settings_eff)
    if eff["mode"] == "off" or sa.mode != "portrait":
        return [], None
    A = max(m["D"].shape)
    an = analyse(m, sa, P, A)
    cands = an["cands"]
    chosen = []
    auto = eff["mode"] == "auto"
    sd = np.array([_score_disperse(cd) for cd in cands])
    ss = np.array([_score_stream(cd) for cd in cands])
    min_d, min_s = P.get("effect_min_score_disperse", 0.18), P.get("effect_min_score_stream", 0.18)

    def pick(scores, avoid=None, thresh=0.0):
        s = scores.copy()
        if avoid is not None:                                     # keep effects apart (balance), >= 90 degrees
            for k, th in enumerate(DIRS):
                d = abs((th - avoid + 180) % 360 - 180)
                if d < 90:
                    s[k] *= 0.0 if d < 45 else 0.4
        order = np.argsort(-s)
        top = [k for k in order[:3] if s[k] >= max(thresh, 0.5 * s[order[0]])]
        if not top or s[order[0]] < thresh:
            return None
        w = s[top] ** 2
        return int(rng.choice(top, p=w / w.sum()))               # the seed (New variation) picks among the best

    def nearest(deg):
        return int(np.argmin([abs((th - deg + 180) % 360 - 180) for th in DIRS]))

    d_dir = None
    e = eff["disperse"]
    if e["on"] and (auto or eff["mode"] == "custom"):
        k = pick(sd, thresh=min_d if auto else 0.0) if e["dir"] == "auto" else nearest(e["dir"])
        if k is not None and cands[k] is not None:
            d_dir = DIRS[k]
            chosen.append(dict(kind="disperse", dir=float(d_dir), amount=float(e["amount"]), score=float(sd[k]),
                               edge=cands[k]["edge"].tolist(), auto=e["dir"] == "auto"))
    e = eff["stream"]
    if e["on"] and (auto or eff["mode"] == "custom"):
        k = pick(ss, avoid=d_dir, thresh=min_s if auto else 0.0) if e["dir"] == "auto" else nearest(e["dir"])
        if k is not None and cands[k] is not None:
            chosen.append(dict(kind="stream", dir=float(DIRS[k]), amount=float(e["amount"]), score=float(ss[k]),
                               edge=cands[k]["edge"].tolist(), stream_kind=e.get("kind", "exit"),
                               auto=e["dir"] == "auto"))
    e = eff["open_side"]
    if e["on"]:
        side, contrast = light_side(f, sa)
        if e["side"] != "auto":
            side = e["side"]
            contrast = 1.0
        if side and (contrast >= P.get("effect_open_side_contrast", 0.12) or not auto):
            chosen.append(dict(kind="open_side", side=side, amount=float(e["amount"]), contrast=float(contrast),
                               auto=e["side"] == "auto"))
    return chosen, an


def light_side(f, sa):
    """Which side of the face is lit ('left' / 'right' in the image) and how strongly (cheek lightness
    difference, 0..1). None when the face is evenly lit."""
    if "face_a" not in f or "face" not in f:
        return None, 0.0
    a, b = f["face_a"], f["face_b"]
    face = f["face"].astype(bool)
    L = np.cbrt(np.clip(f["Y"], 1e-5, 1))
    cheek = face & (b > 0.15) & (b < 0.9)
    lft, rgt = cheek & (a < -0.35) & (a > -1.0), cheek & (a > 0.35) & (a < 1.0)
    if lft.sum() < 30 or rgt.sum() < 30:
        return None, 0.0
    lo, hi = np.percentile(L[face], [5, 95])
    d = (float(np.median(L[rgt])) - float(np.median(L[lft]))) / max(hi - lo, 1e-3)
    return ("right" if d > 0 else "left"), abs(d)


# ----------------------------------------------------------------- application ----

def apply_open_side(chains, D, f, eff, h_px):
    """Lost edge: the lit side's face outline and head outline are left out; its faint face marks thin out."""
    if "face_a" not in f:
        return chains, D
    a = f["face_a"]
    sgn = 1.0 if eff["side"] == "right" else -1.0
    amt = float(np.clip(eff["amount"], 0, 1))
    out = []
    for ch in chains:
        if ch["kind"] in ("contour", "head") and len(ch["pts"]):
            q = ch["pts"]
            xi = np.clip(q[:, 0].astype(int), 0, a.shape[1] - 1)
            yi = np.clip(q[:, 1].astype(int), 0, a.shape[0] - 1)
            side = np.clip(sgn * a[yi, xi] / 0.35, 0, 1)                 # soft across the face's middle
            ch = dict(ch, w=ch["w"] * (1 - amt * side))
        out.append(ch)
    lit = np.clip(sgn * a / 0.35, 0, 1) * f["face"].astype(np.float32)
    lit = ndi.gaussian_filter(lit, 2 * h_px)
    D = D * (1 - 0.6 * amt * lit * (D < 0.5))                          # strong features stay
    return out, D


def apply_disperse(pts, protect, an, eff, h_px, rng):
    """Break away: figures in a sector of the crowd's edge leave their places and drift outward, spacing
    growing with distance. protect: bool per figure (face features never leave). Returns (new pts, released
    indices, their outward unit vectors, indices of figures that found no free place and are dropped)."""
    c = an["c"]
    u0 = _unit(eff["dir"])
    amt = float(np.clip(eff["amount"], 0, 1))
    iod = an["iod"]
    W, H = an["W"], an["H"]
    edge = np.asarray(eff["edge"])
    v = pts - c
    r = np.linalg.norm(v, axis=1) + 1e-9
    ang = np.degrees(np.arccos(np.clip((v @ u0) / r, -1, 1)))
    half = 26 + 30 * amt                                                # sector half-width, degrees
    w_ang = np.clip(1 - ang / half, 0, 1) ** 0.7
    r_edge = float(np.linalg.norm(edge - c))
    depth = (0.6 + 1.6 * amt) * iod                                     # how deep into the crowd it reaches
    d_in = r_edge - r                                                   # >0 inside the edge
    w_dep = np.clip(1 - d_in / depth, 0, 1) * (d_in > -0.5 * iod)
    p = np.clip(0.35 + 0.75 * amt, 0, 1) * w_ang * w_dep ** 0.9
    p = p * ~protect                                                    # never the face's features
    rel = np.nonzero(rng.random(len(pts)) < p)[0]
    none = (pts, np.zeros(0, int), np.zeros((0, 2)), np.zeros(0, int))
    if not len(rel):
        return none
    out = pts.copy()
    dirs = v[rel] / r[rel, None]
    # mix of the radial direction and the sector axis: a coherent flow, slightly fanned
    dirs = 0.55 * dirs + 0.45 * u0
    dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    reach = (1.0 + 2.4 * amt) * iod
    s = reach * (-np.log(1 - 0.93 * rng.random(len(rel)))) / 2.2 * (1 - 0.5 * np.clip(d_in[rel] / depth, 0, 1))
    s += 0.4 * h_px
    lat = rng.normal(0, 0.25, len(rel)) * (0.3 * h_px + 0.35 * s)
    nrm = np.stack([-dirs[:, 1], dirs[:, 0]], 1)
    cand = pts[rel] + dirs * s[:, None] + nrm * lat[:, None]
    # spacing: released walkers do not stand on each other or on the crowd that stays
    from scipy.spatial import cKDTree
    stay = np.ones(len(pts), bool)
    stay[rel] = False
    tree = cKDTree(pts[stay]) if stay.any() else None
    placed = []
    keep_rel, keep_dir = [], []
    dmin = 0.55 * h_px
    for i, q in enumerate(cand):
        ok = 3 <= q[0] <= W - 3 and 3 <= q[1] <= H - 3
        if ok and tree is not None and tree.query(q)[0] < dmin:
            ok = False
        if ok and placed and np.min(np.hypot(*(np.array(placed) - q).T)) < dmin:
            ok = False
        if ok:
            placed.append(q)
            keep_rel.append(rel[i])
            keep_dir.append(dirs[i])
    if not keep_rel:
        return pts, np.zeros(0, int), np.zeros((0, 2)), rel
    keep_rel = np.array(keep_rel)
    out[keep_rel] = np.array(placed)
    # figures that could not find a free place leave the picture (they are dropped)
    drop = np.setdiff1d(rel, keep_rel)
    return out, keep_rel, np.array(keep_dir), drop


def stream_points(an, eff, existing, h_px, rng):
    """Exit / entry: a thin file of walkers from the crowd's edge to the canvas border along a gentle curve,
    in pairs near the crowd and alone further out. Returns (pts, heading unit vectors)."""
    W, H = an["W"], an["H"]
    u = _unit(eff["dir"])
    amt = float(np.clip(eff["amount"], 0, 1))
    p0 = np.asarray(eff["edge"]) - u * 1.2 * h_px                     # starts in the crowd's edge (its tail)
    L = _ray_to_edge(p0, u, W, H, 1.0)
    p2 = p0 + u * L
    n = np.array([-u[1], u[0]])
    bend = rng.choice([-1, 1]) * rng.uniform(0.08, 0.2) * L
    p1 = 0.5 * (p0 + p2) + n * bend
    from scipy.spatial import cKDTree
    tree = cKDTree(existing) if len(existing) else None
    pts, dirs = [], []
    t = 0.0
    k = 0
    while t < 1.0:
        q = (1 - t) ** 2 * p0 + 2 * (1 - t) * t * p1 + t ** 2 * p2
        dq = 2 * (1 - t) * (p1 - p0) + 2 * t * (p2 - p1)
        dq /= max(np.linalg.norm(dq), 1e-9)
        nq = np.array([-dq[1], dq[0]])
        pair = t < 0.5 and rng.random() < 0.75 * (0.6 + 0.4 * amt)
        offs = [-0.32, 0.32] if pair else [rng.normal(0, 0.18)]
        for o in offs:
            pt = q + nq * (o * h_px + rng.normal(0, 0.12 + 0.5 * t) * h_px)
            if not (1 <= pt[0] <= W - 1 and 1 <= pt[1] <= H - 1):
                continue
            if tree is not None and tree.query(pt)[0] < 0.5 * h_px:
                continue
            pts.append(pt)
            dirs.append(dq)
        # spacing grows along the trail: a queue at the crowd, a few stragglers at the border
        step = h_px * (0.6 + 1.5 * t ** 1.5) / (0.5 + 0.7 * amt)
        t += step / max(L, 1.0)
        k += 1
        if k > 400:
            break
    pts, dirs = np.array(pts).reshape(-1, 2), np.array(dirs).reshape(-1, 2)
    if eff.get("stream_kind", "exit") == "entry":
        dirs = -dirs
    return pts, dirs


def drift_dirs(pts, an, dissolve):
    """Walkers in the bust's bottom dissolve head down and outward (they are leaving), not at random."""
    c = an["c"]
    v = pts - c
    v[:, 1] = np.abs(v[:, 1]) + 0.5 * np.linalg.norm(v, axis=1)        # mostly downward
    v /= np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)
    return v
