"""Build time only: fetch the optional local segmentation models and verify them.

Usage:
  python3 tools/fetch_models.py            # downloads into assets_runtime/models/ (about 1 GB)

The runtime never downloads anything. These models are ANALYSIS HELPERS (BUILD_BRIEF:
"optional local segmentation/landmark models ... with explicitly supplied weights,
provenance, and an offline fallback"). They decide which pixels belong to the person
and which part (hair / face skin / body skin / clothes) each pixel is; they never draw
the artwork. Without them the classical GrabCut path is used automatically.

Each file is checked against the SHA-256 recorded below; the manifest the runtime
reads is written next to the files. Uses curl (python.org Python here lacks CA certs).
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets_runtime/models"

MODELS = {
    "person_matte": dict(
        file="BiRefNet-portrait-epoch_150.onnx",
        url="https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-portrait-epoch_150.onnx",
        sha256="1ba1c8ff5a7bbfadc8d8d13fb11d7be793f91f23d9d466549e37a854f6668f99",
        bytes=972666916,
        model="BiRefNet (Zheng et al., 2024), portrait-matting weights, epoch 150; ONNX export distributed by rembg",
        license="MIT (BiRefNet code and weights: github.com/ZhengPeng7/BiRefNet; ONNX export: github.com/danielgatis/rembg, MIT)",
        input="1x3x1024x1024 RGB, ImageNet mean/std", output="1x1x1024x1024 logits -> sigmoid alpha",
        role="person/background boundary (subject outline)"),
    "parts": dict(
        file="selfie_multiclass_256x256.tflite",
        url="https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_multiclass_256x256/float32/latest/"
            "selfie_multiclass_256x256.tflite",
        sha256="c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0",
        bytes=16371837,
        model="MediaPipe Selfie Multiclass Segmentation 256x256 (Google)",
        license="Apache-2.0 (MediaPipe model card: Selfie Multiclass Segmentation)",
        input="1x256x256x3 RGB float in [0,1]",
        output="1x256x256x6 class scores: background, hair, body-skin, face-skin, clothes, others",
        role="part labels inside the subject (hair, face, clothing)"),
}


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, m in MODELS.items():
        p = OUT / m["file"]
        if not (p.exists() and sha(p) == m["sha256"]):
            print("fetching", m["file"], flush=True)
            subprocess.run(["curl", "-sSL", "--retry", "5", "-o", str(p), m["url"]], check=True)
        got = sha(p)
        if got != m["sha256"]:
            p.unlink(missing_ok=True)
            sys.exit(f"{m['file']}: sha256 {got} != expected {m['sha256']}")
        print("ok", m["file"], got[:16])
    (OUT / "manifest.json").write_text(json.dumps(dict(
        note="Optional analysis helpers; runtime verifies sha256 and falls back to classical masks if absent.",
        models=MODELS), indent=2))
    print("manifest written", OUT / "manifest.json")


if __name__ == "__main__":
    main()
