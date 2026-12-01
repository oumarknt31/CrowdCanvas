"""Host-test fixtures for the Dart engine (the on-device models run through tflite on phones;
on the development host the same .tflite files are run here once and their outputs saved).

  .venv/bin/python mobile/tools/make_fixtures.py

For each test portrait writes mobile/crowd_art_mobile/test/fixtures/<name>/
  photo.jpg          upright RGB copy (long edge <= 1600)
  seg_raw.f32        selfie multiclass raw scores, 256 x 256 x 6 (photo squashed to 256 x 256)
  face.json          two-pass BlazeFace eyes refined to the iris (same algorithm as lib/engine/face.dart)
  blaze1_{in,reg,cls}.f32   first-pass BlazeFace tensors (decode unit test)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "mobile/crowd_art_mobile/test/fixtures"
MODELS = ROOT / "mobile/crowd_art_mobile/assets/models"

PHOTOS = {
    "pair_01": ROOT / "references/People Motif Style/pair_01/input.jpg",
    "pair_02": ROOT / "references/People Motif Style/pair_02/input.jpg",
    "butterfly_ref": ROOT / "references/Butterfly Style/input.jpg",
    "harry_kane": Path.home() / "Downloads/Harry Kane.webp",
    "dev_00": ROOT / "benchmarks/development/dev_00.jpg",
    "dev_03": ROOT / "benchmarks/development/dev_03.jpg",
    # Stage 29 (aerial style): the user's photo and the user's app test photos
    "img_2807": Path.home() / "Downloads/IMG_2807.JPG",
    "mbappe": ROOT / "references/user_tests/mbappe.webp",
    "zuckerberg": ROOT / "references/user_tests/zuckerberg.jpg",
    "bezos": ROOT / "references/user_tests/bezos.webp",
}


def add_landmarks(name):
    """face.json += MediaPipe face-mesh landmarks (478 x 3, source px of photo.jpg) refined from the fixture's
    BlazeFace eyes with the desktop code (crowd_art/analysis/landmarks.py), as the app does on the phone."""
    sys.path.insert(0, str(ROOT))
    from crowd_art.analysis import landmarks as LM
    d = OUT / name
    face = json.loads((d / "face.json").read_text())
    rgb = np.asarray(Image.open(d / "photo.jpg").convert("RGB"))
    pts, sc = LM.detect(rgb, face["eye_left"], face["eye_right"])
    if sc >= 0.5:
        face["lm"] = [round(float(v), 3) for v in pts.ravel()]
        face["lm_score"] = round(float(sc), 4)
    else:
        face.pop("lm", None)
    (d / "face.json").write_text(json.dumps(face))
    print(name, "landmarks", round(float(sc), 3))


def interp(path):
    from ai_edge_litert.interpreter import Interpreter
    it = Interpreter(model_path=str(path))
    it.allocate_tensors()
    return it


def anchors():
    a = []
    for stride, n in [(8, 2), (16, 6)]:
        fm = 128 // stride
        for y in range(fm):
            for x in range(fm):
                for _ in range(n):
                    a.append(((x + 0.5) / fm, (y + 0.5) / fm))
    return np.array(a)


A = anchors()


def blaze(it, im, box):
    x0, y0, s = box
    crop = im.crop((int(x0), int(y0), int(x0 + s), int(y0 + s))).resize((128, 128), Image.BILINEAR)
    x = np.asarray(crop, np.float32) / 127.5 - 1
    it.set_tensor(it.get_input_details()[0]["index"], x[None])
    it.invoke()
    outs = {d["name"]: it.get_tensor(d["index"]) for d in it.get_output_details()}
    reg, cls = outs["regressors"][0], outs["classificators"][0, :, 0]
    i = cls.argmax()
    sc = 1 / (1 + np.exp(-np.clip(cls[i], -80, 80)))
    f = lambda p: (x0 + p[0] * s, y0 + p[1] * s)
    c = f(reg[i, :2] / 128 + A[i])
    wh = reg[i, 2:4] / 128 * s
    kp = [f(k) for k in (reg[i, 4:16].reshape(6, 2) / 128 + A[i])]
    return dict(score=float(sc), c=c, wh=wh, kp=kp, x=x, reg=reg, cls=cls)


def refine(g, p, iod):
    r = max(3, int(round(0.25 * iod)))
    x, y = int(round(p[0])), int(round(p[1]))
    x0, y0 = max(0, x - r), max(0, y - r)
    win = g[y0:min(g.shape[0], y + r), x0:min(g.shape[1], x + r)]
    b = ndi.gaussian_filter(win, max(1.0, 0.045 * iod))
    yy, xx = np.mgrid[0:b.shape[0], 0:b.shape[1]]
    s = b + 40 * ((xx + x0 - p[0]) ** 2 + (yy + y0 - p[1]) ** 2) / (r * r)
    j = np.unravel_index(s.argmin(), b.shape)
    return [float(x0 + j[1]), float(y0 + j[0])]


def main(names):
    bf = interp(MODELS / "blaze_face_short_range.tflite")
    seg = interp(MODELS / "selfie_multiclass_256x256.tflite")
    for name in names:
        src = PHOTOS[name]
        if not src.exists():
            print("skip", name)
            continue
        im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        im.thumbnail((1600, 1600), Image.LANCZOS)
        d = OUT / name
        d.mkdir(parents=True, exist_ok=True)
        im.save(d / "photo.jpg", quality=95)
        im = Image.open(d / "photo.jpg").convert("RGB")       # exactly what the Dart test decodes
        W, H = im.size
        s = max(W, H)
        r1 = blaze(bf, im, ((W - s) / 2, (H - s) / 2, s))
        S = 2.2 * max(r1["wh"])
        r2 = blaze(bf, im, (r1["c"][0] - S / 2, r1["c"][1] - S / 2, S))
        r = r2 if r2["score"] > 0.5 else r1
        e = sorted(r["kp"][:2])
        iod = float(np.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1]))
        g = np.asarray(im.convert("L"), np.float32)
        el, er = refine(g, e[0], iod), refine(g, e[1], iod)
        face = dict(eye_left=el, eye_right=er, box=[float(r["c"][0] - r["wh"][0] / 2), float(r["c"][1] - r["wh"][1] / 2),
                                                    float(r["wh"][0]), float(r["wh"][1])], score=r["score"],
                    pass1_kp=[list(map(float, k)) for k in r1["kp"]], pass1_score=r1["score"])
        (d / "face.json").write_text(json.dumps(face, indent=1))
        r1["x"].astype(np.float32).tofile(d / "blaze1_in.f32")
        r1["reg"].astype(np.float32).tofile(d / "blaze1_reg.f32")
        r1["cls"].astype(np.float32).tofile(d / "blaze1_cls.f32")
        x = np.asarray(im.resize((256, 256), Image.BOX), np.float32) / 255.0
        seg.set_tensor(seg.get_input_details()[0]["index"], x[None])
        seg.invoke()
        out = seg.get_tensor(seg.get_output_details()[0]["index"])[0].astype(np.float32)
        out.tofile(d / "seg_raw.f32")
        print(name, im.size, "eyes", el, er, "score", round(r["score"], 3))


if __name__ == "__main__":
    names = sys.argv[1:] or list(PHOTOS)
    main([n for n in names if not (OUT / n / "face.json").exists() or "--redo" in sys.argv])
    for n in names:
        if n != "--redo" and (OUT / n / "face.json").exists():
            add_landmarks(n)
