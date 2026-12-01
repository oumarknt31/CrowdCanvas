"""Face landmarks (Stage 25): MediaPipe Face Mesh (478 points incl. irises) through LiteRT, fully offline.

Used by the aerial style to draw each face's own features (lids, irises, brows, nose, lips, jaw line)
instead of generic zones. Optional: if the model or runtime is missing, `available()` is False and the
caller falls back to the zone method.

    pts, score = detect(rgb8, eye_left_src, eye_right_src)   # (478, 3) source px + depth, presence prob
    iod = face_iod(pts)                                       # turn-robust face scale

Index groups follow the canonical MediaPipe face-mesh topology (image-left/right = viewer's left/right).
"""
from __future__ import annotations

import hashlib
import json
import math

import cv2
import numpy as np

from .. import PROJECT_ROOT

MODEL_DIR = PROJECT_ROOT / "assets_runtime/models"
_STATE = {}

# ---- canonical face-mesh index groups (viewer's left = subject's right) ----
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152,
             148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109]
# eyes: viewer-left eye (subject's right) and viewer-right eye; upper lid and lower lid, corner to corner
EYE_L_UP = [33, 246, 161, 160, 159, 158, 157, 173, 133]
EYE_L_LO = [33, 7, 163, 144, 145, 153, 154, 155, 133]
EYE_R_UP = [263, 466, 388, 387, 386, 385, 384, 398, 362]
EYE_R_LO = [263, 249, 390, 373, 374, 380, 381, 382, 362]
IRIS_L = [468, 469, 470, 471, 472]          # centre + 4 ring points (viewer-left eye)
IRIS_R = [473, 474, 475, 476, 477]
BROW_L_UP = [70, 63, 105, 66, 107]
BROW_L_LO = [46, 53, 52, 65, 55]
BROW_R_UP = [300, 293, 334, 296, 336]
BROW_R_LO = [276, 283, 282, 295, 285]
LIP_UP_OUT = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291]
LIP_LO_OUT = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291]
LIP_UP_IN = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308]
LIP_LO_IN = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308]
NOSE_BRIDGE = [168, 6, 197, 195, 5, 4, 1]
NOSE_TIP = 1
SUBNASALE = 2
ALA_L, ALA_R = 98, 327                      # nose wings (viewer-left / viewer-right)
NOSE_BASE = [98, 97, 2, 326, 327]           # ala - columella - ala along the bottom of the nose
NOSE_SIDE_L = [193, 245, 188, 174, 236, 198, 209, 49, 48, 64, 98]
NOSE_SIDE_R = [417, 465, 412, 399, 456, 420, 429, 279, 278, 294, 327]
CHIN = 152


def _manifest():
    if "man" not in _STATE:
        man, reason = None, None
        try:
            m = json.loads((MODEL_DIR / "landmarks_manifest.json").read_text())["face_landmarks"]
            f = MODEL_DIR / m["file"]
            if not f.exists():
                reason = f"{m['file']} missing"
            elif f.stat().st_size != m["bytes"] or hashlib.sha256(f.read_bytes()).hexdigest() != m["sha256"]:
                reason = f"{m['file']} does not match its recorded sha256"
            else:
                from ai_edge_litert.interpreter import Interpreter  # noqa: F401
                man = m
        except FileNotFoundError:
            reason = "landmarks_manifest.json missing"
        except ImportError as e:
            reason = f"runtime not installed: {e.name}"
        _STATE["man"] = (man, reason)
    return _STATE["man"]


def available():
    return _manifest()[0] is not None


def unavailable_reason():
    return _manifest()[1]


def model_id():
    m = _manifest()[0]
    return f"{m['file']}@{m['sha256'][:12]}" if m else None


def _interp():
    if "it" not in _STATE:
        from ai_edge_litert.interpreter import Interpreter
        it = Interpreter(model_path=str(MODEL_DIR / _manifest()[0]["file"]))
        it.allocate_tensors()
        _STATE["it"] = it
    return _STATE["it"]


def _run(rgb8, c, side, ang):
    """Landmarks for a square crop of `side` px centred at c, rotated by ang (eye line made horizontal)."""
    ca, sa = math.cos(ang), math.sin(ang)
    k = side / 256.0
    # crop px -> source px:  src = c + R(ang) @ ((p - 128) * k)
    M = np.array([[ca * k, -sa * k, c[0] - 128 * k * ca + 128 * k * sa],
                  [sa * k, ca * k, c[1] - 128 * k * sa - 128 * k * ca]], np.float64)
    Minv = cv2.invertAffineTransform(M)
    crop = cv2.warpAffine(rgb8, Minv, (256, 256), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    it = _interp()
    it.set_tensor(it.get_input_details()[0]["index"], (crop.astype(np.float32) / 255.0)[None])
    it.invoke()
    outs = {d["name"]: it.get_tensor(d["index"]) for d in it.get_output_details()}
    lm = outs["Identity"].reshape(478, 3).astype(np.float64)
    score = float(1 / (1 + math.exp(-float(outs["Identity_1"].ravel()[0]))))
    pts = (M[:, :2] @ lm[:, :2].T).T + M[:, 2]
    z = lm[:, 2] * k                                    # relative depth, in source px (same scale as x, y)
    return np.column_stack([pts, z]), score


EYE_CORNER_PER_IOD = 1.36       # outer-corner distance / iris distance on frontal faces (measured, 12 portraits)


def face_iod(pts3):
    """Interocular distance robust to head turn: the 3-D outer eye-corner span (the iris landmarks carry no
    depth) converted to an iris distance, never smaller than the 2-D iris distance. On a frontal face it
    equals the iris distance; on a three-quarter view the 2-D distance shrinks and this one does not."""
    p = np.asarray(pts3, float)
    d2 = float(np.linalg.norm(p[IRIS_L[0], :2] - p[IRIS_R[0], :2]))
    if p.shape[1] < 3:
        return d2
    d3 = float(np.linalg.norm(p[33] - p[263])) / EYE_CORNER_PER_IOD
    return max(d2, d3)


def detect(rgb8, eye_left, eye_right):
    """Two passes: a crop from the eye estimate, then a crop refitted to the first pass's landmarks
    (as the MediaPipe tracker does). Returns ((478, 3) source px (x, y, relative depth z), presence
    probability)."""
    el, er = np.asarray(eye_left, float), np.asarray(eye_right, float)
    iod = float(np.linalg.norm(er - el))
    ang = math.atan2(er[1] - el[1], er[0] - el[0])
    nrm = np.array([-math.sin(ang), math.cos(ang)])
    c = (el + er) / 2 + 0.45 * iod * nrm
    pts, score = _run(rgb8, c, 4.0 * iod, ang)
    for _ in range(2):
        e1, e2 = pts[IRIS_L[0]], pts[IRIS_R[0]]
        ang = math.atan2(e2[1] - e1[1], e2[0] - e1[0])
        ca, sa = math.cos(-ang), math.sin(-ang)
        p2 = pts[:, :2]
        q = (p2 - p2.mean(0)) @ np.array([[ca, sa], [-sa, ca]])
        lo, hi = q.min(0), q.max(0)
        ctr_r = (lo + hi) / 2
        c = p2.mean(0) + np.array([math.cos(ang) * ctr_r[0] - math.sin(ang) * ctr_r[1],
                                    math.sin(ang) * ctr_r[0] + math.cos(ang) * ctr_r[1]])
        side = 1.5 * float(max(hi - lo))
        pts, score = _run(rgb8, c, side, ang)
    return pts, score
