"""User corrections of the tone target: "this area is wrong, fix it".

A correction is a plain JSON record kept with the project:

    {"kind": "darker", "amount": 2, "strokes": [[x0, y0, x1, y1, r, add], ...]}
    {"kind": "adjust", "adjust": {"gamma": 1.3, "density": 0.8, ...}, "strokes": [...]}

  * strokes: brush segments in canvas units (longest canvas edge = 1.0), so a
    correction does not depend on the preview size or the output size. add = 1
    paints the area, add = 0 erases it (strokes are rasterised in order).
    add = 2 / 3 is an end-of-stroke marker (coordinates unused): 2 also fills what that
    stroke closed off (a ring painted around the tie selects the whole tie; gaps up to twice
    the brush diameter count as closed), 3 only ends the stroke. Only areas the stroke
    newly encloses are filled, so a hole erased inside the selection earlier stays open.
    Records without markers rasterise exactly as before.
  * amount: 1 slight, 2 medium, 3 strong (the fixed-step kinds only).

Kinds (all act only inside the painted area, feathered inward at its edge):
  darker / lighter   shift the target tone by a fixed step in CIE L* (perceptually even
                     in highlights and shadows). Lighter also lifts ink lines there.
  detail             more local contrast in L*, smaller figures, higher importance and a
                     lower dark-line threshold: crisper features drawn with more, finer figures.
  smoother           less local contrast and no ink lines: a calmer, less busy patch.
  redraw             the target is unchanged; the area gets a fresh draw of figures.
  fill               add figures where the analysis left paper (e.g. a missed bit of hair
                     or shoulder): palette group of the nearest subject pixel, tone and density
                     of that group's subject around the area, thinning out toward the area's
                     free edge; fringe walkers inside the area are taken out.
  remove             blank paper: no figures at all (subject or fringe) in the area.
  adjust             the left panel's controls, for the area only, all 1.0 = unchanged:
                     gamma (brightness, > 1 brightens), contrast (local contrast), density
                     (more / fewer figures), size (motif size) and sharpness (> 1: more local
                     contrast, smaller figures, more fine dark lines; < 1: calmer, fewer lines).

The edits enter make_target at the points where each region's tone is formed, so
the tonal mixture, palette groups and densities follow them exactly as they follow
the photo. With no corrections nothing changes (earlier projects render as before).
"""
from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage as ndi

KINDS = {
    "darker": "Darker",
    "lighter": "Lighter",
    "detail": "More detail (sharper)",
    "smoother": "Smoother (less busy)",
    "redraw": "Redraw (new figures)",
    "fill": "Fill in (add figures)",
    "remove": "Remove figures (blank paper)",
    "adjust": "Adjust (brightness, contrast, density, size, sharpness)",
}
# kind "adjust": allowed range of each control (1.0 = unchanged); the same ranges as the left panel
ADJUST = {"gamma": (0.3, 3.0), "contrast": (0.5, 2.0), "density": (0.4, 1.8), "size": (0.6, 1.6),
          "sharpness": (0.0, 2.0)}
END_FILL, END_ONLY = 2, 3                 # end-of-stroke markers (stroke[5])
AMOUNTS = {1: "Slight", 2: "Medium", 3: "Strong"}
DL = {1: 6.0, 2: 12.0, 3: 20.0}          # L* step of darker / lighter
CONTRAST_SIGMA = 0.010                    # canvas units: scale of "local" contrast
FEATHER = 0.005                           # canvas units: inward feather of the area edge
FILL_RING = 0.03                          # canvas units: neighbourhood a fill takes its tone from


def normalize(corr):
    """Validated copy of a correction record (raises ValueError on bad input)."""
    kind = corr.get("kind")
    if kind not in KINDS:
        raise ValueError(f"unknown correction kind {kind!r}; expected one of {sorted(KINDS)}")
    amount = int(corr.get("amount", 2))
    if amount not in AMOUNTS:
        raise ValueError("amount must be 1, 2 or 3")
    strokes = []
    for s in corr.get("strokes", []):
        if len(s) not in (5, 6):
            raise ValueError("a stroke is [x0, y0, x1, y1, r] or [x0, y0, x1, y1, r, add]")
        if len(s) == 6 and int(s[5]) in (END_FILL, END_ONLY):
            strokes.append([0.0, 0.0, 0.0, 0.0, 0.0, int(s[5])])
            continue
        v = [float(t) for t in s[:5]]
        if not all(np.isfinite(v)) or v[4] <= 0:
            raise ValueError("stroke coordinates must be finite and the radius positive")
        strokes.append([round(t, 6) for t in v] + [int(bool(s[5])) if len(s) == 6 else 1])
    if not any(s[5] == 1 for s in strokes):
        raise ValueError("a correction needs a painted area")
    out = dict(kind=kind, amount=amount, strokes=strokes)
    if kind == "adjust":
        adj = {}
        for k, v in (corr.get("adjust") or {}).items():
            if k not in ADJUST:
                raise ValueError(f"unknown adjustment {k!r}; expected one of {sorted(ADJUST)}")
            v = float(v)
            if not np.isfinite(v):
                raise ValueError(f"adjustment {k} must be finite")
            lo, hi = ADJUST[k]
            v = round(float(np.clip(v, lo, hi)), 4)
            if v != 1.0:
                adj[k] = v
        if not adj:
            raise ValueError("an adjustment needs at least one control away from 1.0")
        out["adjust"] = adj
    if "label" in corr:
        out["label"] = str(corr["label"])
    return out


def rasterize(strokes, Ww, Hh):
    """Painted area (bool, Hh x Ww raster) of brush strokes in canvas units."""
    m = np.zeros((Hh, Ww), np.uint8)
    draw_strokes(m, strokes, max(Ww, Hh))
    return m.astype(bool)


def draw_strokes(m, strokes, A):
    """Paint strokes (canvas units) in order into a uint8 raster m whose longest edge is A px.

    The app draws its selection preview with this same code (StrokeRaster), so what the user
    sees selected is what a correction edits.
    """
    R = StrokeRaster(m, A)
    for s in strokes:
        R.add(s)
    return m


class StrokeRaster:
    """Incremental rasteriser of brush strokes into a uint8 raster m (modified in place).

    Segments between two end markers form one stroke (one press-drag-release of the brush).
    An END_FILL marker fills what that stroke newly closed off: the regions enclosed by the
    selection after the stroke but not before it, with gaps of up to twice the brush diameter
    bridged. Holes that existed before the stroke (e.g. one erased on purpose) stay open.
    """

    def __init__(self, m, A):
        self.m, self.A = m, float(A)
        self._snap = self._group = None
        self._r = 0.0

    def add(self, s):
        m, A = self.m, self.A
        if len(s) == 6 and int(s[5]) in (END_FILL, END_ONLY):
            if int(s[5]) == END_FILL and self._snap is not None and self._group.any():
                self._fill()
            self._snap = self._group = None
            self._r = 0.0
            return
        if self._snap is None:
            self._snap = m.astype(bool)
            self._group = np.zeros(m.shape, np.uint8)
        x0, y0, x1, y1, r = s[:5]
        v = 1 if (len(s) < 6 or s[5]) else 0
        S = 16                                   # 4 fractional bits for sub-pixel stroke ends
        p0 = (int(round(x0 * A * S)), int(round(y0 * A * S)))
        p1 = (int(round(x1 * A * S)), int(round(y1 * A * S)))
        rr = max(1, int(round(r * A * S)))
        targets = (m, self._group) if v else (m,)
        for t in targets:
            cv2.circle(t, p0, rr, v, -1, cv2.LINE_8, 4)
            cv2.circle(t, p1, rr, v, -1, cv2.LINE_8, 4)
            if p0 != p1:
                cv2.line(t, p0, p1, v, max(1, int(round(2 * r * A))), cv2.LINE_8, 4)
        if v:
            self._r = max(self._r, r * A)

    def _fill(self):
        m = self.m
        cur = m.astype(bool)
        k = max(1, int(round(2.0 * self._r)))       # bridges gaps up to twice the brush diameter
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
        closed = cur | cv2.morphologyEx(self._group, cv2.MORPH_CLOSE, ker).astype(bool)
        # everything the stroke (with its gaps bridged) encloses that was neither selected nor a hole before
        new = ndi.binary_fill_holes(closed) & ~cur & ~ndi.binary_fill_holes(self._snap)
        if not new.any():
            return
        # keep enclosed regions, not the slivers the gap bridging adds in the bends of an open stroke
        lab, n = ndi.label(new)
        size = np.bincount(lab.ravel(), minlength=n + 1)
        keep = size > np.pi * max(self._r, 1.0) ** 2
        keep[0] = False
        if keep.any():
            m[keep[lab]] = 1


def weights(hard, A):
    """Edit strength in [0, 1]: 1 inside the area, falling to 0 at its edge (inward feather).

    The edit never reaches outside the painted area, so the figures outside it (which a
    local correction keeps fixed) stay consistent with the edited target.
    """
    if not hard.any():
        return np.zeros(hard.shape, np.float32)
    dist = ndi.distance_transform_edt(hard)
    f = float(np.clip(0.5 * dist.max(), 1.0, FEATHER * A))
    return np.clip(dist / f, 0.0, 1.0).astype(np.float32)


def lstar(T):
    T = np.clip(T, 0.0, 1.5)
    f = np.where(T > 0.008856, np.cbrt(T), (903.3 * T + 16.0) / 116.0)
    return 116.0 * f - 16.0


def from_lstar(L):
    f = (L + 16.0) / 116.0
    return np.where(f > 0.2069, f ** 3, (116.0 * f - 16.0) / 903.3)


class Edits:
    """All corrections of a project rasterised once for a target raster."""

    def __init__(self, corrections, Ww, Hh):
        A = max(Ww, Hh)
        self.A = A
        z = np.zeros((Hh, Ww), np.float32)
        self.dL = z.copy()                       # L* shift
        self.cgain = z.copy()                    # local contrast factor - 1
        self.size = np.ones((Hh, Ww), np.float32)
        self.imp = np.ones((Hh, Ww), np.float32)
        self.ink_gain = z.copy()                 # relative lowering of the dark-line threshold
        self.ink_block = np.zeros((Hh, Ww), bool)
        self.fill = np.zeros((Hh, Ww), bool)
        self.remove = np.zeros((Hh, Ww), bool)
        self.gexp = np.ones((Hh, Ww), np.float32)     # "adjust" brightness: T_rel ** gexp
        self.dens = np.ones((Hh, Ww), np.float32)     # "adjust" density multiplier
        self.ink_adj = z.copy()                       # "adjust": relative lowering (< 0: raising) of the line threshold
        for c in corrections:
            kind, a = c["kind"], int(c.get("amount", 2))
            hard = rasterize(c["strokes"], Ww, Hh)
            if not hard.any() or kind == "redraw":
                continue
            w = weights(hard, A)
            if kind == "darker":
                self.dL -= DL[a] * w
            elif kind == "lighter":
                self.dL += DL[a] * w
                self.ink_block |= w > 0.5
            elif kind == "detail":
                self.cgain += 0.35 * a * w
                self.size *= 1.0 - 0.1 * a * w
                self.imp *= 1.0 + a * w
                self.ink_gain = np.maximum(self.ink_gain, 0.25 * a * w)
            elif kind == "smoother":
                self.cgain -= 0.25 * a * w
                self.ink_block |= w > 0.5
            elif kind == "fill":
                self.fill |= hard
                self.remove &= ~hard
            elif kind == "remove":
                self.remove |= hard
                self.fill &= ~hard
            elif kind == "adjust":
                self.add_adjust(c.get("adjust", {}), w)
        self._update_flags()

    def _update_flags(self):
        self.tone_any = bool(self.dL.any() or self.cgain.any() or (self.gexp != 1).any())
        self.dens_any = bool((self.dens != 1).any())

    def add_adjust(self, adj, w):
        """The left panel's controls for one area (w: edit strength 0..1; ones for the whole canvas)."""
        g = float(adj.get("gamma", 1.0))
        if g != 1.0:
            self.gexp *= np.power(1.0 / g, w).astype(np.float32)
            if g > 1.0:                               # a brighter area also keeps fewer dark lines
                self.ink_adj -= 0.5 * min(g - 1.0, 1.0) * w
        c = float(adj.get("contrast", 1.0))
        if c != 1.0:
            self.cgain += (c - 1.0) * w
        d = float(adj.get("density", 1.0))
        if d != 1.0:
            self.dens *= np.power(d, w).astype(np.float32)
        z = float(adj.get("size", 1.0))
        if z != 1.0:
            self.size *= np.power(z, w).astype(np.float32)
        k = float(adj.get("sharpness", 1.0)) - 1.0
        if k > 0:                                     # crisper: as "detail", continuous and gentler
            # (importance drives the presets' fine-motif zones, so it rises only a little: at 2.4x the
            # whole face turned into the finest motifs and tripled the figure count)
            self.cgain += 0.5 * k * w
            self.size *= (1.0 - 0.12 * k * w)
            self.imp *= (1.0 + 0.25 * k * w)
            self.ink_adj += 0.25 * k * w
        elif k < 0:                                   # calmer: as "smoother", continuous
            self.cgain += 0.5 * k * w
            self.ink_adj += 0.8 * k * w
            self.size *= (1.0 - 0.1 * k * w)
        self._update_flags()

    def tone(self, T_rel, m):
        """Apply the tone edits in place to T_rel (relative luminance) on the pixels of mask m."""
        if not self.tone_any:
            return
        sel = m & ((self.dL != 0) | (self.cgain != 0) | (self.gexp != 1))
        if not sel.any():
            return
        L = lstar(T_rel)
        if self.cgain[sel].any():
            s = CONTRAST_SIGMA * self.A
            mf = m.astype(np.float32)
            Lb = cv2.GaussianBlur((L * mf).astype(np.float32), (0, 0), s) / np.maximum(
                cv2.GaussianBlur(mf, (0, 0), s), 1e-3)
            L = Lb + (L - Lb) * np.maximum(1.0 + self.cgain, 0.0)
        L = L + self.dL
        T = np.clip(from_lstar(L[sel]), 0.02, 1.0)
        T_rel[sel] = np.clip(np.power(T, self.gexp[sel]), 0.02, 1.0)

    def ink_threshold(self, thr):
        t = thr * (1.0 - self.ink_gain)
        if self.ink_adj.any():
            t = t * (1.0 - np.clip(self.ink_adj, -1.0, 0.8))
        return t

    def density(self, ink, nu_fix, active):
        """Apply the area density multipliers to the ink fraction and to the explicit densities."""
        if not self.dens_any:
            return ink
        ok = np.isfinite(nu_fix) & active
        nu_fix[ok] = nu_fix[ok] * self.dens[ok]
        return np.clip(ink * self.dens, 0.0, 1.0)

    def fill_remove(self, active, T_rel, group, nu_fix, disp):
        """Activate the fill areas (from the nearest subject pixel) and blank the remove areas."""
        add = self.fill & ~active
        if add.any():
            if active.any():
                # palette group of the nearest subject pixel; tone and density from the subject of that
                # group around the area (the nearest pixel itself is often a feathered, near-paper edge)
                _, (iy, ix) = ndi.distance_transform_edt(~active, return_indices=True)
                g_near = group[iy, ix]
                ring = ndi.binary_dilation(add, iterations=max(2, int(round(FILL_RING * self.A)))) & active
                for g in np.unique(g_near[add]):
                    m = add & (g_near == g)
                    src = ring & (group == g) & (T_rel < 0.97)
                    if not src.any():
                        src = active & (group == g) & (T_rel < 0.97)
                    if not src.any():
                        src = (iy[m], ix[m])
                    group[m] = g
                    T_rel[m] = float(np.median(T_rel[src]))
                    nf = nu_fix[src]
                    nu_fix[m] = float(np.median(nf[np.isfinite(nf)])) if np.isfinite(nf).any() else np.nan
                # thin out toward the area's free edge (not where it joins the existing subject)
                dist = ndi.distance_transform_edt(add | active)
                w = np.clip(dist / max(1.0, FEATHER * self.A), 0.0, 1.0)[add]
                T_rel[add] = 1.0 - (1.0 - T_rel[add]) * w
                nu_fix[add] = nu_fix[add] * w
            else:
                from .target import G
                T_rel[add], group[add] = 0.5, G["dark"]
            disp[add] = 1.0
            active = active | add
        if self.remove.any():
            active = active & ~self.remove
        return active
