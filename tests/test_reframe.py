"""Stage 27: manual reframe. The user's frame replaces the automatic framing; the automatic frame fed back as
a manual one reproduces it exactly; a wider frame makes the face smaller; the dialog keeps the aspect.

Run:  .venv/bin/python -m pytest -q tests/test_reframe.py
"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.analysis.source import analyze, auto_frame_rect, frame_rect_of, manual_framing  # noqa: E402
from crowd_art.schemas import StylePreset  # noqa: E402

PHOTO = ROOT / "references/fresh/frost.jpg"


def test_manual_framing_maps_rect_to_canvas():
    fr = manual_framing([0.1, 0.2, 0.5, 0.5], 1000, 800, (1.0, 1.0), 1024)
    M = np.array(fr["M_src_to_canvas"])
    # the rectangle's corners land on the canvas: 500 x 400 px fitted into a square, centred
    tl = M[:, :2] @ [100, 160] + M[:, 2]
    br = M[:, :2] @ [600, 560] + M[:, 2]
    assert np.allclose(tl, [0.0, 0.1]) and np.allclose(br, [1.0, 0.9])
    assert np.allclose(frame_rect_of(M, 1000, 800, (1.0, 1.0)), [0.1, 0.1375, 0.5, 0.625])


@pytest.mark.parametrize("preset_name", ["aerial_v4_frozen", "people_v8_frozen"])
def test_auto_frame_round_trips_and_wider_frame_shrinks_face(preset_name):
    preset = StylePreset.load(ROOT / f"crowd_art/style/presets/{preset_name}.json")
    rect, mode = auto_frame_rect(PHOTO, preset)
    assert mode == "portrait"
    s = {"analysis_long": 384, "segmenter": "classical"}
    a, _ = analyze(PHOTO, preset, s, None)
    b, _ = analyze(PHOTO, preset, dict(s, frame={"rect": rect}), None)
    assert np.allclose(a.framing["M_src_to_canvas"], b.framing["M_src_to_canvas"], atol=1e-9)
    assert b.features.get("framing_source") == "manual" and "framing_source" not in a.features
    wide = [rect[0] - 0.25 * rect[2], rect[1] - 0.25 * rect[3], 1.5 * rect[2], 1.5 * rect[3]]
    c, _ = analyze(PHOTO, preset, dict(s, frame={"rect": wide}), None)
    assert abs(c.features["iod_canvas"] / a.features["iod_canvas"] - 1 / 1.5) < 0.01


def test_reframe_dialog_keeps_aspect_and_returns_rect():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from crowd_art.io.images import load_source
    from crowd_art.ui.reframe import ReframeDialog, fit_aspect
    from crowd_art.ui.views import to_qimage
    app = QApplication.instance() or QApplication([])  # noqa: F841
    src = load_source(PHOTO)
    W, H = src["size"]
    auto = fit_aspect([0.2, 0.1, 0.6, 0.6], 0.8, W, H)
    d = ReframeDialog(to_qimage(src["rgb8"]), auto, auto, 0.8, None)
    d.canvas.resize(600, 500)
    d.canvas.zoom(1.3)
    r = d.canvas.rect_fraction()
    assert abs(r[2] * W / (r[3] * H) - 0.8) < 1e-6          # canvas aspect kept
    d._use_manual()
    assert d.result_rect is not None and abs(d.result_rect[2] - r[2]) < 1e-4
    d2 = ReframeDialog(to_qimage(src["rgb8"]), auto, auto, 0.8, None)
    d2._use_manual()                                          # unchanged frame = automatic framing
    assert d2.result_rect is None
