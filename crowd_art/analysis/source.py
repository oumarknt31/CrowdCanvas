"""Source analysis: framing, masks, luminance and structure fields.

Offline CV: OpenCV Haar cascades (bundled with the wheel), colour statistics, filters.
Subject outline and part masks come from the optional local segmentation helpers in
`segment.py` (verified local weights, cached per photo) when they are installed; otherwise,
or with settings["segmenter"] = "classical", from GrabCut plus face-geometry priors.
No generative models; nothing here draws the artwork.

All output fields are rasters in *canvas space* at `analysis_long` pixels on
the canvas longest edge. They are optimisation inputs; the renderer never
receives them.

Manual overrides: an annotation sidecar JSON may supply source-pixel points
("eye_left", "eye_right") and mask PNGs (canvas- or source-space). Overrides
are recorded in masks_provenance / features as "checked:<who>" or "manual".
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage as ndi

from ..color import srgb8_to_linear, LUMA
from ..io.images import load_source
from ..schemas import SourceAnalysis
from . import landmarks, segment

DETECTORS = {"face": "haarcascade_frontalface_default.xml",
             "face_alt2": "haarcascade_frontalface_alt2.xml",
             "eye": "haarcascade_eye.xml",
             "eye_glasses": "haarcascade_eye_tree_eyeglasses.xml"}

# Face-geometry ratios along the eye-line normal, in units of interocular
# distance (IOD). Measured from the Stage 0 target annotations (mean of pairs).
NOSE_IOD = 0.52
MOUTH_IOD = 0.89
CHIN_IOD = 1.62


def _cascade(name):
    return cv2.CascadeClassifier(cv2.data.haarcascades + DETECTORS[name])


def detect_face_eyes(rgb8):
    """Robust wrapper: default cascade, then alt2, then small in-plane rotations.

    Detections found in a rotated copy are mapped back to source coordinates.
    The framing still uses no rotation (the head angle is preserved).
    """
    for cascade in ("face", "face_alt2"):
        for ang in (0, -12, 12, -24, 24):
            if ang == 0:
                rec = _detect(rgb8, cascade)
            else:
                H, W = rgb8.shape[:2]
                M = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
                rec = _detect(cv2.warpAffine(rgb8, M, (W, H), borderMode=cv2.BORDER_REPLICATE), cascade)
                if rec is not None:
                    Mi = cv2.invertAffineTransform(M)
                    back = lambda p: (Mi[:, :2] @ np.array(p, float) + Mi[:, 2]).tolist()
                    x, y, w, h = rec["face_box"]
                    cx, cy = back((x + w / 2, y + h / 2))
                    rec["face_box"] = [int(cx - w / 2), int(cy - h / 2), int(w), int(h)]
                    rec["eye_left"], rec["eye_right"] = back(rec["eye_left"]), back(rec["eye_right"])
                    if rec["eye_left"][0] > rec["eye_right"][0]:
                        rec["eye_left"], rec["eye_right"] = rec["eye_right"], rec["eye_left"]
            if rec is not None:
                rec["detector"] = f"{cascade}@rot{ang}"
                return rec
    return None


def _detect(rgb8, cascade="face"):
    """Largest frontal face + a geometrically consistent eye pair (source px)."""
    g = cv2.equalizeHist(cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY))
    mn = max(40, min(g.shape) // 12)
    faces = _cascade(cascade).detectMultiScale(g, 1.1, 5, minSize=(mn, mn))
    if len(faces) == 0:
        return None
    best = None
    for (x, y, w, h) in sorted(faces.tolist(), key=lambda r: -r[2] * r[3]):
        y0 = y + h // 6
        roi = g[y0:y + h // 2 + h // 10, x:x + w]
        cands = []
        for nm in ("eye", "eye_glasses"):
            for ex, ey, ew, eh in _cascade(nm).detectMultiScale(roi, 1.05, 3, minSize=(w // 12, w // 12)):
                cands.append((x + ex + ew / 2, y0 + ey + eh / 2, ew))
        pair = None
        bestscore = 1e9
        for i in range(len(cands)):
            for j in range(len(cands)):
                a, b = cands[i], cands[j]
                if a[0] >= b[0]:
                    continue
                dx, dy = b[0] - a[0], b[1] - a[1]
                if not (0.25 * w < dx < 0.62 * w) or abs(dy) > 0.25 * dx:
                    continue
                if not (a[0] < x + w / 2 < b[0]):
                    continue
                score = abs(dx - 0.42 * w) / w + abs(dy) / w + abs((a[0] + b[0]) / 2 - (x + w / 2)) / w
                if score < bestscore:
                    bestscore, pair = score, (a, b)
        rec = dict(face_box=[int(x), int(y), int(w), int(h)], eyes_detected=pair is not None)
        if pair:
            rec["eye_left"] = [float(pair[0][0]), float(pair[0][1])]
            rec["eye_right"] = [float(pair[1][0]), float(pair[1][1])]
        else:
            rec["eye_left"] = [x + 0.31 * w, y + 0.40 * h]
            rec["eye_right"] = [x + 0.69 * w, y + 0.40 * h]
        if best is None or (pair and not best["eyes_detected"]):
            best = rec
        if pair:
            break
    return best


def framing_transform(eye_l, eye_r, preset_framing, analysis_long, iod_src=None):
    """Similarity (scale + translation, no rotation) source px -> canvas units / analysis px.
    iod_src: face scale in source px when known better than the 2-D eye distance (head turned)."""
    el, er = np.array(eye_l, float), np.array(eye_r, float)
    iod = float(iod_src) if iod_src else float(np.linalg.norm(er - el))
    s = preset_framing["interocular_canvas"] / iod            # canvas units per source px
    mid = (el + er) / 2
    t = np.array(preset_framing["eye_mid_canvas"]) - s * mid
    M_canvas = np.array([[s, 0, t[0]], [0, s, t[1]]])
    M_px = M_canvas * analysis_long
    return dict(scale_canvas_per_src_px=s, translate_canvas=t.tolist(), iod_src_px=iod,
                eye_mid_src=mid.tolist(), M_src_to_canvas=M_canvas.tolist(), M_src_to_analysis_px=M_px.tolist(),
                rotation="none")


def manual_framing(rect, W, H, ex, analysis_long):
    """Framing chosen by the user (Reframe): rect = [x0, y0, w, h] as fractions of the source width and
    height (after EXIF orientation). The rectangle is fitted into the canvas (whole rectangle visible,
    centred); it may extend past the photo, which then leaves open ground."""
    x0, y0, w, h = (float(v) for v in rect)
    wp, hp = max(w * W, 1.0), max(h * H, 1.0)
    s = min(ex[0] / wp, ex[1] / hp)
    c = np.array([(x0 + w / 2) * W, (y0 + h / 2) * H])
    t = np.array([ex[0] / 2, ex[1] / 2]) - s * c
    M_canvas = np.array([[s, 0, t[0]], [0, s, t[1]]])
    return dict(scale_canvas_per_src_px=s, translate_canvas=t.tolist(), M_src_to_canvas=M_canvas.tolist(),
                M_src_to_analysis_px=(M_canvas * analysis_long).tolist(), rotation="none", manual_rect=[x0, y0, w, h])


def frame_rect_of(M_src_to_canvas, W, H, ex):
    """The source rectangle [x0, y0, w, h] (fractions of W, H) that a framing shows on the canvas."""
    M = np.asarray(M_src_to_canvas, float)
    s, tx, ty = M[0, 0], M[0, 2], M[1, 2]
    return [(-tx / s) / W, (-ty / s) / H, (ex[0] / s) / W, (ex[1] / s) / H]


def auto_frame_rect(source_path, preset):
    """The automatic framing analyze() would choose, as a source rectangle (for the Reframe dialog).
    Same steps: face and eyes, the face landmarks when the style uses them, the preset's framing."""
    src = load_source(source_path)
    rgb8 = src["rgb8"]
    H, W = rgb8.shape[:2]
    asp = preset.canvas["aspect"]
    ex = (asp[0] / max(asp), asp[1] / max(asp))
    det = detect_face_eyes(rgb8)
    if det is None:
        s = min(ex[0] * 0.9 / W, ex[1] * 0.9 / H)
        M = [[s, 0, (ex[0] - s * W) / 2], [0, s, (ex[1] - s * H) / 2]]
        return frame_rect_of(M, W, H, ex), "general"
    el, er = det["eye_left"], det["eye_right"]
    iod_lm = None
    if (preset.placement or {}).get("aerial", {}).get("landmarks") and landmarks.available():
        pts, sc = landmarks.detect(rgb8, el, er)
        if sc > 0.5:
            el, er = pts[landmarks.IRIS_L[0], :2].tolist(), pts[landmarks.IRIS_R[0], :2].tolist()
            iod_lm = landmarks.face_iod(pts)
    fr = framing_transform(el, er, preset.framing, 1, iod_lm)
    return frame_rect_of(fr["M_src_to_canvas"], W, H, ex), "portrait"


def _grabcut_subject(rgb8, face_box, eyes, valid_alpha=None, work_long=640):
    H, W = rgb8.shape[:2]
    k = work_long / max(H, W)
    small = cv2.resize(rgb8, (int(W * k), int(H * k)), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    fx, fy, fw, fh = [v * k for v in face_box]
    m = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
    yy, xx = np.mgrid[0:h, 0:w]
    cx, cy = fx + fw / 2, fy + fh / 2
    # probable foreground: head ellipse and a shoulder/torso trapezoid below the chin
    head = ((xx - cx) / (0.75 * fw)) ** 2 + ((yy - (cy - 0.05 * fh)) / (0.85 * fh)) ** 2 < 1
    chin_y = fy + 1.05 * fh
    torso = (yy > chin_y) & (np.abs(xx - cx) < (0.55 * fw + (yy - chin_y) * 1.1))
    m[head | torso] = cv2.GC_PR_FGD
    core = ((xx - cx) / (0.33 * fw)) ** 2 + ((yy - cy) / (0.42 * fh)) ** 2 < 1
    neck = (yy > fy + 1.0 * fh) & (yy < fy + 1.35 * fh) & (np.abs(xx - cx) < 0.18 * fw)
    chest = (yy > fy + 1.5 * fh) & (np.abs(xx - cx) < 0.45 * fw)
    m[core | neck | chest] = cv2.GC_FGD
    # definite background: top strip above the head, and side strips above the shoulders
    top = yy < max(0, fy - 0.45 * fh)
    sides = (yy < chin_y) & (np.abs(xx - cx) > 1.25 * fw)
    m[top | sides] = cv2.GC_BGD
    if valid_alpha is not None:
        a = cv2.resize(valid_alpha, (w, h))
        m[a < 0.5] = cv2.GC_BGD
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    cv2.setRNGSeed(0)
    cv2.grabCut(small, m, None, bgd, fgd, 6, cv2.GC_INIT_WITH_MASK)
    fg = (m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)
    fg = ndi.binary_opening(fg, iterations=2)
    lab, n = ndi.label(fg)
    if n > 1:
        seed_lab = lab[int(min(h - 1, cy)), int(min(w - 1, cx))]
        if seed_lab == 0:
            sizes = ndi.sum(fg, lab, range(1, n + 1))
            seed_lab = int(np.argmax(sizes)) + 1
        fg = lab == seed_lab
    fg = ndi.binary_fill_holes(fg)
    fg = cv2.resize(fg.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(fg, (0, 0), max(1.0, 1.5 / k)) > 0.5


def _subject_from_matte(matte, face_box, valid_alpha=None):
    """Binary subject from the person matte: components touching the face (or large), small holes filled."""
    m = matte > 0.5
    if valid_alpha is not None:
        m &= valid_alpha > 0.5
    H, W = m.shape
    lab, n = ndi.label(m)
    if n > 1:
        x, y, w, h = face_box
        face_ids = np.unique(lab[max(0, y):min(H, y + h), max(0, x):min(W, x + w)])
        sizes = ndi.sum(m, lab, range(1, n + 1))
        keep = [i + 1 for i, sz in enumerate(sizes) if (i + 1) in face_ids or sz > 0.01 * H * W]
        m = np.isin(lab, keep)
    holes = ndi.binary_fill_holes(m) & ~m
    hl, nh = ndi.label(holes)
    if nh:
        hs = ndi.sum(holes, hl, range(1, nh + 1))
        m |= np.isin(hl, 1 + np.nonzero(hs < 0.0005 * H * W)[0])
    return m


def _lab(rgb8):
    return cv2.cvtColor(rgb8, cv2.COLOR_RGB2LAB).astype(np.float32)


def analyze(source_path, preset, settings=None, annotations=None):
    """Analyse a source image. Returns (SourceAnalysis, fields: dict of canvas rasters)."""
    settings = dict(settings or {})
    A = int(settings.get("analysis_long", 1024))
    src = load_source(source_path)
    rgb8 = src["rgb8"]
    H, W = rgb8.shape[:2]
    ann = {}
    if annotations:
        ann = json.loads(Path(annotations).read_text()) if not isinstance(annotations, dict) else annotations
    features = {}
    prov = {}
    det = detect_face_eyes(rgb8)
    mode = "portrait"
    if "eye_left" in ann.get("points", {}) and "eye_right" in ann.get("points", {}):
        el, er = ann["points"]["eye_left"], ann["points"]["eye_right"]
        features["eye_source"] = ann.get("provenance", "manual")
        if det is None:
            iod = np.hypot(er[0] - el[0], er[1] - el[1])
            mx, my = (el[0] + er[0]) / 2, (el[1] + er[1]) / 2
            det = dict(face_box=[int(mx - 1.2 * iod), int(my - 0.9 * iod), int(2.4 * iod), int(2.4 * iod)],
                       eyes_detected=False)
    elif det is not None:
        el, er = det["eye_left"], det["eye_right"]
        features["eye_source"] = "haar_detected" if det["eyes_detected"] else "haar_face_box_ratio_estimate"
    else:
        mode = "general"
    lms_src = None
    iod_lm = None
    if mode == "portrait" and (preset.placement or {}).get("aerial", {}).get("landmarks") and landmarks.available():
        # Stage 25 (aerial style only): the face's own landmarks; the iris centres replace the eye estimate
        pts, sc = landmarks.detect(rgb8, el, er)
        if sc > 0.5:
            lms_src = pts[:, :2]
            el, er = pts[landmarks.IRIS_L[0], :2].tolist(), pts[landmarks.IRIS_R[0], :2].tolist()
            iod_lm = landmarks.face_iod(pts)               # Stage 26: turn-robust (three-quarter views)
            features.update(eye_source="mediapipe_iris", landmark_model=landmarks.model_id(), landmark_score=round(sc, 4),
                            iod_turn_ratio=round(iod_lm / max(float(np.linalg.norm(np.subtract(er, el))), 1e-6), 4))
    ex = (preset.canvas["aspect"][0] / max(preset.canvas["aspect"]), preset.canvas["aspect"][1] / max(preset.canvas["aspect"]))
    Wa, Ha = int(round(ex[0] * A)), int(round(ex[1] * A))
    lin = srgb8_to_linear(rgb8)
    seg = None
    if mode == "portrait":
        fr = framing_transform(el, er, preset.framing, A, iod_lm)
        if settings.get("segmenter", "auto") != "classical" and segment.available():
            seg = segment.segment(rgb8, src["sha256"])
            subj_src = _subject_from_matte(seg["matte"], det["face_box"], src["alpha"])
            prov["subject"] = "estimated:birefnet_portrait_matte_v1"
            features["segmenter"] = dict(models=segment.model_ids(), cached=seg["cached"])
        else:
            subj_src = _grabcut_subject(rgb8, det["face_box"], (el, er), src["alpha"])
            prov["subject"] = "estimated:grabcut_v1"
            features["segmenter"] = dict(models=None, reason=("forced classical" if settings.get("segmenter") == "classical"
                                                              else segment.unavailable_reason()))
    else:
        # general mode: centre and fit the whole image (no facial assumptions)
        s = min(ex[0] * 0.9 / W, ex[1] * 0.9 / H)
        t = [(ex[0] - s * W) / 2, (ex[1] - s * H) / 2]
        M = np.array([[s, 0, t[0]], [0, s, t[1]]])
        fr = dict(scale_canvas_per_src_px=s, translate_canvas=t, M_src_to_canvas=M.tolist(),
                  M_src_to_analysis_px=(M * A).tolist(), rotation="none", iod_src_px=None)
        g = cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY).astype(np.float32)
        border = np.median(np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]]))
        subj_src = np.abs(g - border) > 18
        subj_src = ndi.binary_fill_holes(ndi.binary_closing(subj_src, iterations=3))
        if src["alpha"] is not None:
            subj_src = src["alpha"] > 0.5
        prov["subject"] = "estimated:border_contrast_v1"
    if settings.get("frame") and settings["frame"].get("rect"):
        # Stage 27: the user's own framing replaces the automatic one (face detection still runs, so the
        # portrait analysis keeps its eyes, landmarks and masks; they are simply placed where the user framed)
        fr = manual_framing(settings["frame"]["rect"], W, H, ex, A)
        features["framing_source"] = "manual"
    Mpx = np.array(fr["M_src_to_analysis_px"])
    warp = lambda img, interp=cv2.INTER_AREA: cv2.warpAffine(img, Mpx, (Wa, Ha), flags=interp,
                                                             borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    interp = cv2.INTER_AREA if fr["scale_canvas_per_src_px"] * A < 1 else cv2.INTER_LINEAR
    lin_c = warp(lin, interp)
    valid = warp(np.ones((H, W), np.float32), cv2.INTER_LINEAR) > 0.5
    subject = (warp(subj_src.astype(np.float32), cv2.INTER_LINEAR) > 0.5) & valid
    rgb8_c = warp(rgb8, interp)
    Y = lin_c @ LUMA
    fields = dict(Y=Y.astype(np.float32), valid=valid, subject=subject)

    if mode == "portrait":
        # face geometry in analysis px
        P = lambda p: Mpx[:, :2] @ np.array(p, float) + Mpx[:, 2]
        elc, erc = P(el), P(er)
        iod = float(np.linalg.norm(erc - elc))
        mid = (elc + erc) / 2
        u = (erc - elc) / iod                       # eye-line direction
        if iod_lm is not None:
            iod = iod_lm * fr["scale_canvas_per_src_px"] * A      # face scale, not the foreshortened eye gap
        nrm = np.array([-u[1], u[0]])               # points down the face
        if nrm[1] < 0:
            nrm = -nrm
        nose, mouth, chin = mid + NOSE_IOD * iod * nrm, mid + MOUTH_IOD * iod * nrm, mid + CHIN_IOD * iod * nrm
        if lms_src is not None:
            lpx = (Mpx[:, :2] @ np.asarray(lms_src, float).T).T + Mpx[:, 2]
            nose, chin = lpx[landmarks.NOSE_TIP], lpx[landmarks.CHIN]
            mouth = 0.5 * (lpx[13] + lpx[14])
            features["landmarks"] = np.round(lpx / A, 5).tolist()
        yy, xx = np.mgrid[0:Ha, 0:Wa].astype(np.float32)
        # local face frame coordinates (a along eye line, b down the face) in IOD units
        a = ((xx - mid[0]) * u[0] + (yy - mid[1]) * u[1]) / iod
        b = ((xx - mid[0]) * nrm[0] + (yy - mid[1]) * nrm[1]) / iod
        face_ell = (a / 1.12) ** 2 + ((b - 0.45) / 1.30) ** 2 < 1.0
        head_ell = (a / 1.32) ** 2 + ((b + 0.05) / 1.85) ** 2 < 1.0
        # skin model from cheeks / nose bridge (excludes eyes, brows, mouth)
        lab = _lab(rgb8_c)
        samp = (((np.abs(a) > 0.25) & (np.abs(a) < 0.75) & (b > 0.3) & (b < 0.75)) |
                ((np.abs(a) < 0.18) & (b > 0.1) & (b < 0.45))) & subject
        px = lab[samp]
        mu = px.mean(0)
        cov = np.cov(px.T) + np.eye(3) * 4.0
        d = lab - mu
        maha = np.sqrt(np.einsum("...i,ij,...j->...", d, np.linalg.inv(cov), d))
        skin = (maha < 3.2) & subject
        if seg is not None:
            # part labels from the local multiclass model (edge-refined), inside the precise subject
            parts_c = np.stack([warp(np.ascontiguousarray(seg["parts"][..., k]), cv2.INTER_LINEAR)
                                for k in range(len(segment.PARTS))], -1)
            plab = parts_c.argmax(-1)
            face = subject & (plab == segment.P["face_skin"])
            lab_f, n_f = ndi.label(face)
            if n_f > 1:   # the face is the face-skin region at the eyes (other skin-coloured bits are not)
                mi = (int(np.clip(mid[1], 0, Ha - 1)), int(np.clip(mid[0], 0, Wa - 1)))
                fid = lab_f[mi] or int(np.argmax(ndi.sum(face, lab_f, range(1, n_f + 1)))) + 1
                face = lab_f == fid
            face = ndi.binary_fill_holes(face)          # eyes, brows, nostrils, lips enclosed by the face
            body = subject & (plab == segment.P["body_skin"])
            neck = body & (b > CHIN_IOD - 0.6) & (b < CHIN_IOD + 1.1) & (np.abs(a) < 1.0)
            face_neck = face | neck
            hair = subject & (plab == segment.P["hair"]) & ~face_neck
            skin = face | body
            clothing = subject & ~face_neck & ~hair
        else:
            # very dark, low-chroma pixels above the brows are hair even if the skin model accepts them
            Lm, Ls = px[:, 0].mean(), px[:, 0].std()
            dark_hair = (lab[..., 0] < Lm - 1.3 * Ls) & (b < -0.35) & head_ell & subject
            dark_hair = ndi.binary_opening(dark_hair, iterations=1)
            skin &= ~dark_hair
            # face/neck: skin connected to the face plus enclosed features (eyes, brows, lips, beard)
            face = ndi.binary_closing(skin & head_ell, iterations=4) | (face_ell & subject & (b > -0.55))
            face = ndi.binary_fill_holes(face) & head_ell & subject
            # remove dark-hair blobs connected to the top of the head (not enclosed features)
            face &= ~(dark_hair & (b < -0.45))
            neck = skin & (b > CHIN_IOD - 0.25) & (b < CHIN_IOD + 1.1) & (np.abs(a) < 0.9)
            neck = ndi.binary_opening(neck, iterations=2)
            face_neck = face | neck
            # hair: subject above the face in the head region, not skin
            hair = subject & head_ell & ~face_neck & (b < 0.9) & ~skin
            hair = ndi.binary_opening(hair, iterations=1)
            # clothing lies below the shoulder line; anything beside the head above the chin
            # is background that GrabCut leaked into the subject
            # shoulder prior: below a line descending outward from the neck (IOD units)
            shoulder_line = CHIN_IOD - 0.25 + 0.27 * np.maximum(0.0, np.abs(a) - 0.9)
            beside_head = ~head_ell & (b < shoulder_line)
            subject &= ~beside_head
            fields["subject"] = subject
            hair &= subject
            clothing = subject & ~face_neck & ~hair & (b > 0.6)
        # garment accent: saturated, not skin-like, inside clothing
        chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
        acc = clothing & (chroma > settings.get("accent_min_chroma", 38)) & (maha > 6.0)
        acc = ndi.binary_opening(acc, iterations=2)
        lab_a, n_a = ndi.label(acc)
        accent = np.zeros_like(acc)
        accent_rgb = None
        if n_a:
            sizes = ndi.sum(acc, lab_a, range(1, n_a + 1))
            keep = []
            for i, sz in enumerate(sizes):
                comp = lab_a == i + 1
                # a garment accent is a sizeable, saturated region (lamp glints are small)
                if sz > 0.02 * max(clothing.sum(), 1) and np.median(chroma[comp]) > 42:
                    keep.append(i + 1)
            accent = np.isin(lab_a, keep)
            accent = ndi.binary_closing(accent, iterations=3) & clothing
            if accent.sum() > 0:
                accent_rgb = np.median(rgb8_c[accent], 0).tolist()
        if "accent" in ann.get("masks_canvas", {}):
            pass  # handled by load_mask_overrides below
        # illumination-normalised face luminance
        sig = float(preset.regions.get("face", {}).get("illum_sigma_iod", 0.35)) * iod
        wsum = cv2.GaussianBlur(face_neck.astype(np.float32), (0, 0), sig)
        ysum = cv2.GaussianBlur(Y * face_neck, (0, 0), sig)
        illum = np.where(wsum > 1e-3, ysum / np.maximum(wsum, 1e-3), Y.mean())
        r_face = np.clip(Y / np.maximum(illum, 1e-4), 0, 4)
        # structure: gradient of log luminance at feature scale
        logY = np.log(np.maximum(Y, 1e-4))
        gs = max(0.6, 0.035 * iod)
        gx = ndi.gaussian_filter(logY, gs, order=(0, 1))
        gy = ndi.gaussian_filter(logY, gs, order=(1, 0))
        grad = np.hypot(gx, gy) * gs
        feat = np.zeros((Ha, Wa), np.float32)
        for c, rad in [(elc, 0.33), (erc, 0.33), (mouth, 0.45), (nose, 0.30)]:
            feat = np.maximum(feat, np.exp(-(((xx - c[0]) ** 2 + (yy - c[1]) ** 2) / (rad * iod) ** 2)))
        brows = np.exp(-((a / 0.75) ** 2 + ((b + 0.30) / 0.17) ** 2))
        feat = np.maximum(feat, brows)
        importance = 1.0 + 3.0 * np.clip(grad / (np.percentile(grad[subject], 95) + 1e-6), 0, 1.5) * subject + 3.0 * feat * face_neck
        fields.update(face=face_neck, hair=hair, clothing=clothing, accent=accent, skin=skin,
                      r_face=r_face.astype(np.float32), illum=illum.astype(np.float32),
                      importance=importance.astype(np.float32), features=feat.astype(np.float32),
                      face_a=a, face_b=b)
        if seg is not None:
            prov.update(face="estimated:mediapipe_multiclass_face_skin_v1", hair="estimated:mediapipe_multiclass_hair_v1",
                        clothing="estimated:subject_minus_face_hair_v1", accent="estimated:chroma_not_skin_v1")
        else:
            prov.update(face="estimated:skin_model+face_ellipse_v1", hair="estimated:head_region_minus_skin_v1",
                        clothing="estimated:subject_minus_head_v1", accent="estimated:chroma_not_skin_v1")
        to_canvas = lambda p: (np.array(p) / A).tolist()
        features.update(eye_left=to_canvas(elc), eye_right=to_canvas(erc), nose_est=to_canvas(nose),
                        mouth_est=to_canvas(mouth), chin_est=to_canvas(chin), iod_canvas=iod / A,
                        face_box_src=det["face_box"], accent_srgb8=accent_rgb,
                        geometry_ratio_source="Stage 0 target annotations (NOSE/MOUTH/CHIN in IOD units)")
    else:
        grad = np.hypot(*np.gradient(np.log(np.maximum(Y, 1e-4))))
        importance = 1.0 + 3.0 * np.clip(grad / (np.percentile(grad[subject], 95) + 1e-6), 0, 1.5) * subject
        lab = _lab(rgb8_c)
        chroma = np.hypot(lab[..., 1] - 128, lab[..., 2] - 128)
        accent = subject & (chroma > settings.get("accent_min_chroma", 38))
        accent = ndi.binary_opening(accent, iterations=2)
        fields.update(face=np.zeros_like(subject), hair=np.zeros_like(subject), clothing=subject.copy(),
                      accent=accent, importance=importance.astype(np.float32))
        prov.update(face="unavailable:general_mode", hair="unavailable:general_mode",
                    clothing="estimated:subject_v1", accent="estimated:chroma_v1")
        features.update(accent_srgb8=np.median(rgb8_c[accent], 0).tolist() if accent.sum() > 50 else None)
    # The full-resolution color is retained ONLY for garment palette decisions.
    fields["rgb_lin"] = lin_c.astype(np.float32)
    load_mask_overrides(fields, ann, Mpx, (Wa, Ha), prov)
    sa = SourceAnalysis(
        source_path=str(source_path), source_hash=src["sha256"], source_size=src["size"],
        exif_orientation=src["orientation"], mode=mode, framing=fr, analysis_size=(Wa, Ha),
        masks_provenance=prov, features=features,
        detector_versions=dict(opencv=cv2.__version__, cascades=DETECTORS, grabcut="grabcut_v1"),
        fields=sorted(fields), settings=settings)
    return sa, fields


def load_mask_overrides(fields, ann, Mpx, size, prov):
    """Apply manual mask overrides from an annotation sidecar.

    ann["masks_source"] = {region: png path in SOURCE pixels}
    ann["masks_canvas"] = {region: png path in ANALYSIS canvas pixels}
    """
    base = Path(ann.get("_base_dir", "."))
    for key, space in (("masks_source", "source"), ("masks_canvas", "canvas")):
        for region, p in ann.get(key, {}).items():
            m = cv2.imread(str(base / p), cv2.IMREAD_GRAYSCALE)
            if m is None:
                raise FileNotFoundError(p)
            m = m.astype(np.float32) / 255.0
            if space == "source":
                m = cv2.warpAffine(m, Mpx, size, flags=cv2.INTER_LINEAR)
            else:
                m = cv2.resize(m, size, interpolation=cv2.INTER_LINEAR)
            fields[region] = m > 0.5
            prov[region] = "manual:" + ann.get("provenance", "user")
    if any(r == "subject" for k in ("masks_source", "masks_canvas") for r in ann.get(k, {})):
        # keep derived regions consistent with an edited subject
        sub = fields["subject"]
        for k in ("face", "hair", "accent"):
            if k in fields:
                fields[k] = fields[k] & sub
        below = fields["face_b"] > 0.6 if "face_b" in fields else np.ones_like(sub)
        if "clothing" in fields:
            fields["clothing"] = sub & ~fields.get("face", np.zeros_like(sub)) & ~fields.get("hair", np.zeros_like(sub)) & below


def save_analysis(sa, fields, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_dir / "analysis_fields.npz", **{k: np.asarray(v) for k, v in fields.items()})
    (out_dir / "analysis.json").write_text(json.dumps(sa.__dict__, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))


def load_analysis(out_dir):
    """Inverse of save_analysis: (SourceAnalysis, fields dict) of a saved project's analysis."""
    from ..schemas import SourceAnalysis
    out_dir = Path(out_dir)
    d = json.loads((out_dir / "analysis.json").read_text())
    known = set(SourceAnalysis.__dataclass_fields__)
    sa = SourceAnalysis(**{k: v for k, v in d.items() if k in known})
    with np.load(out_dir / "analysis_fields.npz") as z:
        fields = {k: z[k] for k in z.files}
    return sa, fields
