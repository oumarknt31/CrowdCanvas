"""Optional local segmentation helpers (analysis only; they never draw the artwork).

Two locally stored models, fetched at build time by tools/fetch_models.py and verified
here by SHA-256 against assets_runtime/models/manifest.json:

  person_matte  BiRefNet portrait matting (ONNX, 1024 px): which pixels are the person
  parts         MediaPipe selfie multiclass (TFLite, 256 px): background, hair, body
                skin, face skin, clothes, others

The 256 px part scores are upsampled with an edge-aware guided filter steered by the
photo itself, so part boundaries (hairline, jaw, collar) follow real image edges.
Results are cached on disk per source file hash, so slider changes in the app never
rerun the networks. If a model, its runtime, or a matching hash is missing, `available()`
is False and analysis falls back to the classical GrabCut masks.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from .. import PROJECT_ROOT

MODEL_DIR = PROJECT_ROOT / "assets_runtime/models"
CACHE_DIR = PROJECT_ROOT / ".cache/segmentation"
PARTS = ["background", "hair", "body_skin", "face_skin", "clothes", "others"]
P = {k: i for i, k in enumerate(PARTS)}

_STATE = {}


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest():
    if "manifest" not in _STATE:
        reason, man = None, None
        mp = MODEL_DIR / "manifest.json"
        if not mp.exists():
            reason = "no model manifest (run tools/fetch_models.py)"
        else:
            man = json.loads(mp.read_text())["models"]
            for m in man.values():
                f = MODEL_DIR / m["file"]
                if not f.exists():
                    reason = f"missing {m['file']}"
                elif f.stat().st_size != m["bytes"] or _sha(f) != m["sha256"]:
                    reason = f"{m['file']} does not match its recorded sha256"
                if reason:
                    break
        if reason is None:
            try:
                import onnxruntime  # noqa: F401
                from ai_edge_litert.interpreter import Interpreter  # noqa: F401
            except ImportError as e:
                reason = f"runtime not installed: {e.name}"
        _STATE["manifest"] = (man if reason is None else None, reason)
    return _STATE["manifest"]


def available():
    return _manifest()[0] is not None


def unavailable_reason():
    return _manifest()[1]


def model_ids():
    man = _manifest()[0] or {}
    return {k: f"{m['file']}@{m['sha256'][:12]}" for k, m in man.items()}


def _matte_session():
    if "matte" not in _STATE:
        import onnxruntime as ort
        man = _manifest()[0]
        _STATE["matte"] = ort.InferenceSession(str(MODEL_DIR / man["person_matte"]["file"]),
                                               providers=["CPUExecutionProvider"])
    return _STATE["matte"]


def _parts_interpreter():
    if "parts" not in _STATE:
        from ai_edge_litert.interpreter import Interpreter
        man = _manifest()[0]
        it = Interpreter(model_path=str(MODEL_DIR / man["parts"]["file"]))
        it.allocate_tensors()
        _STATE["parts"] = it
    return _STATE["parts"]


def person_matte(rgb8):
    """Soft person matte in [0,1] at source resolution."""
    sess = _matte_session()
    H, W = rgb8.shape[:2]
    x = cv2.resize(rgb8, (1024, 1024), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
    out = sess.run(None, {sess.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
    a = 1.0 / (1.0 + np.exp(-out))
    return np.clip(cv2.resize(a, (W, H), interpolation=cv2.INTER_CUBIC), 0, 1).astype(np.float32)


def _box(x, r):
    return cv2.boxFilter(x, -1, (2 * r + 1, 2 * r + 1), normalize=True, borderType=cv2.BORDER_REFLECT)


def guided_filter(I, p, r, eps):
    """He et al. guided filter: smooths p while following the edges of the guide I (both float32)."""
    mI, mp = _box(I, r), _box(p, r)
    cov = _box(I * p, r) - mI * mp
    var = _box(I * I, r) - mI * mI
    a = cov / (var + eps)
    b = mp - a * mI
    return _box(a, r) * I + _box(b, r)


def part_probs(rgb8):
    """Per-pixel class probabilities (H, W, 6) at source resolution, edge-refined."""
    it = _parts_interpreter()
    H, W = rgb8.shape[:2]
    x = cv2.resize(rgb8, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    it.set_tensor(it.get_input_details()[0]["index"], x[None])
    it.invoke()
    s = it.get_tensor(it.get_output_details()[0]["index"])[0].astype(np.float32)
    s = np.exp(s - s.max(-1, keepdims=True))
    s /= s.sum(-1, keepdims=True)
    guide = cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
    r = max(2, int(round(1.2 * max(H, W) / 256)))
    out = np.empty((H, W, len(PARTS)), np.float32)
    for k in range(len(PARTS)):
        up = cv2.resize(s[..., k], (W, H), interpolation=cv2.INTER_LINEAR)
        out[..., k] = guided_filter(guide, up, r, 1e-3)
    out = np.clip(out, 0, None)
    out /= np.maximum(out.sum(-1, keepdims=True), 1e-6)
    return out


def segment(rgb8, source_sha256):
    """dict(matte, parts) for a source image; cached on disk per source file + model hashes."""
    key = hashlib.sha256((source_sha256 + json.dumps(model_ids(), sort_keys=True)).encode()).hexdigest()[:32]
    path = CACHE_DIR / f"{key}.npz"
    if path.exists():
        try:
            z = np.load(path)
            if z["matte"].shape == rgb8.shape[:2]:
                return dict(matte=z["matte"].astype(np.float32), parts=z["parts"].astype(np.float32), cached=True)
        except Exception:
            pass
    # stored as float16; return the same rounded values on the first run so that a fresh
    # and a cached analysis of the same photo are identical
    matte = person_matte(rgb8).astype(np.float16).astype(np.float32)
    parts = part_probs(rgb8).astype(np.float16).astype(np.float32)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, matte=matte.astype(np.float16), parts=parts.astype(np.float16))
    except OSError:
        pass
    return dict(matte=matte, parts=parts, cached=False)
