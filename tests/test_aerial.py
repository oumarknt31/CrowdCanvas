"""Stage 23 aerial-crowd drawing style: sampler equivalence, drawing map, determinism, corrections.

Run:  .venv/bin/python -m pytest -q tests/test_aerial.py
"""
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.sampling import aerial as ae  # noqa: E402

ATLAS = ROOT / "assets_runtime/aerial_atlas_v1"
PHOTO = ROOT / "references/fresh/frost.jpg"


def test_compiled_darts_equal_reference():
    rng = np.random.default_rng(1)
    pts = rng.random((20000, 2)) * [300, 200]
    r = 1.5 + 6 * rng.random(20000)
    a = ae._darts_py(pts, r, 1.5, 300, 200, 10 ** 6)
    b = ae._darts(pts, r, 1.5, 300, 200, 10 ** 6)
    assert np.array_equal(a, b)
    # accepted points respect the min(r_i, r_j) spacing
    q = pts[a]
    from scipy.spatial import cKDTree
    pairs = cKDTree(q).query_pairs(r.max())
    for i, j in pairs:
        assert np.hypot(*(q[i] - q[j])) >= min(r[a][i], r[a][j]) - 1e-9


def test_drawing_map_peoples_darks_not_lights():
    """A dark disc and a dark line on a light photo: the drawing is non-zero there, zero on bare light."""
    from types import SimpleNamespace
    H = W = 200
    Y = np.full((H, W), 0.7, np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    disc = (xx - 70) ** 2 + (yy - 100) ** 2 < 25 ** 2
    Y[disc] = 0.03
    Y[95:99, 120:185] = 0.05
    subj = np.ones((H, W), bool)
    f = dict(Y=Y, subject=subj, valid=np.ones((H, W), bool))
    sa = SimpleNamespace(mode="general", features={})
    P = json.loads((ROOT / "crowd_art/style/presets/aerial_v1_dev.json").read_text())["placement"]["aerial"]
    m = ae.drawing_map(sa, f, P, {}, np.random.default_rng(0))
    D = m["D"]
    assert D[disc].mean() > 0.3              # the dark disc is peopled (broken into strands, so on average)
    assert D[97, 150] > 0.2                 # on the dark line
    assert D[30, 30] == 0.0 and D[170, 160] == 0.0      # open light ground stays bare


@pytest.mark.skipif(not ATLAS.with_suffix(".npz").exists(), reason="aerial atlas not built")
def test_aerial_run_deterministic_and_correctable(tmp_path):
    from crowd_art import editing
    from crowd_art.pipeline import run_project
    preset = ROOT / "crowd_art/style/presets/aerial_v1_frozen.json"
    s = dict(seed=5, preview_long=500, segmenter="classical")
    r1 = run_project(PHOTO, tmp_path / "a", s, str(preset), str(ATLAS), None, log=lambda *a: None)
    r2 = run_project(PHOTO, tmp_path / "b", s, str(preset), str(ATLAS), None, log=lambda *a: None)
    assert r1["project"]["scene_hash"] == r2["project"]["scene_hash"]
    n0 = r1["project"]["n_figures"]
    assert 200 < n0 < 9000
    proj = tmp_path / "a/project.json"
    c = editing.apply_correction(proj, dict(kind="remove", amount=2, strokes=[[0.5, 0.4, 0.5, 0.4, 0.08, 1]]),
                                 log=lambda *a: None)
    assert c["removed"] > 0 and c["added"] == 0
    c = editing.apply_correction(proj, dict(kind="fill", amount=2, strokes=[[0.15, 0.15, 0.15, 0.15, 0.04, 1]]),
                                 log=lambda *a: None)
    assert c["added"] > 0
    assert editing.undo(proj)["step"] == 1
    assert editing.undo(proj)["step"] == 0
    assert json.loads(proj.read_text())["scene_hash"] == r1["project"]["scene_hash"]


def test_v2_leaves_bare_skin_open_and_draws_features():
    """Stage 24 (user review): cheeks and forehead stay open ground; eyes are drawn. Clyburn is the
    reference photo where v1 peopled the skin (mean D on skin 0.125 with v1, 0.015 with v2)."""
    from crowd_art.analysis.source import analyze
    from crowd_art.schemas import StylePreset
    preset = StylePreset.load(ROOT / "crowd_art/style/presets/aerial_v2_frozen.json")
    sa, f = analyze(ROOT / "references/fresh/clyburn.jpg", preset, {"analysis_long": 768, "segmenter": "classical"}, None)
    m = ae.drawing_map(sa, f, preset.placement["aerial"], {}, np.random.default_rng(0))
    a, b, face, D = f["face_a"], f["face_b"], f["face"].astype(bool), m["D"]
    skin = face & (((np.abs(a) > 0.45) & (np.abs(a) < 0.8) & (b > 0.3) & (b < 0.65)) |
                   ((np.abs(a) < 0.4) & (b > -0.75) & (b < -0.45)))
    eyes = (np.hypot(np.abs(a) - 0.5, b / 0.6) < 0.12) & face
    assert skin.sum() > 50 and eyes.sum() > 10
    assert D[skin].mean() < 0.05
    assert D[eyes].mean() > 3 * max(D[skin].mean(), 0.02)


@pytest.mark.skipif(not (ROOT / "assets_runtime/models/mediapipe_face_landmarks_detector.tflite").exists(),
                    reason="landmark model not installed")
def test_v3_landmark_face_keeps_eye_whites_open_and_draws_lids():
    """Stage 25: lids and irises are drawn, the white of the eye stays open ground, natural lips are not
    turned into a red accent."""
    from crowd_art.analysis import landmarks as LM
    from crowd_art.analysis.source import analyze
    from crowd_art.schemas import StylePreset
    preset = StylePreset.load(ROOT / "crowd_art/style/presets/aerial_v3_frozen.json")
    sa, f = analyze(PHOTO, preset, {"analysis_long": 1024, "segmenter": "auto"}, None)
    assert sa.features.get("eye_source") == "mediapipe_iris" and len(sa.features["landmarks"]) == 478
    P = preset.placement["aerial"]
    m = ae.drawing_map(sa, f, P, {}, np.random.default_rng(0))
    keep = ae._face_debug["keep"]
    lm = np.asarray(sa.features["landmarks"]) * max(f["Y"].shape)
    lid = np.zeros_like(m["D"])
    for up in (LM.EYE_L_UP, LM.EYE_R_UP):
        lid = np.maximum(lid, ae._raster(lid.shape, ae._smooth(lm[up]), 2))
    assert (keep > 0.95).sum() > 30                   # some open white/lid skin exists (full keep-out)
    assert m["D"][keep > 0.95].max() == 0.0            # and nothing is placed there
    assert m["D"][lid > 0.5].mean() > 0.5              # the upper lids are drawn
    assert ae.lip_accent(sa, f, P) == (None, None)     # frost wears no lipstick


@pytest.mark.skipif(not (ROOT / "assets_runtime/models/mediapipe_face_landmarks_detector.tflite").exists(),
                    reason="landmark model not installed")
def test_v4_feature_files_iris_clusters_and_clear_bands():
    """Stage 26: lids, lip line, nose and jaw are files of walkers; each eye has an iris cluster; the
    scattered crowd is cleared around the files; files are deterministic; dark walkers in the eyes."""
    from crowd_art.analysis.source import analyze
    from crowd_art.schemas import StylePreset
    preset = StylePreset.load(ROOT / "crowd_art/style/presets/aerial_v4_frozen.json")
    sa, f = analyze(PHOTO, preset, {"analysis_long": 1024, "segmenter": "auto"}, None)
    P = preset.placement["aerial"]
    m = ae.drawing_map(sa, f, P, {}, np.random.default_rng(0))
    kinds = [c["kind"] for c in m["chains"]]
    assert kinds.count("lid") == 2 and kinds.count("iris") == 2 and "lip_line" in kinds and "contour" in kinds
    assert "nose_base" in kinds and kinds.count("nose_side") == 2
    h = m["h_px"]
    p1, t1, l1, k1 = ae.chain_points(m["chains"], h, P, np.random.default_rng(3))
    p2, *_ = ae.chain_points(m["chains"], h, P, np.random.default_rng(3))
    assert np.array_equal(p1, p2) and len(p1) > 100
    for k in ("lid", "iris", "lip_line"):
        assert k in k1
    # no two file walkers stand on each other
    from scipy.spatial import cKDTree
    assert not cKDTree(p1).query_pairs(P.get("chain_min_dist_h", 0.2) * h * 0.999)
    # the drawing map is cleared along the files (the files carry those lines)
    lid = [c for c in m["chains"] if c["kind"] == "lid"][0]["pts"]
    assert ae._samp(m["D"], lid).max() == 0.0


def test_face_iod_is_turn_robust():
    """Stage 26: a three-quarter view (eye corners foreshortened in 2-D, depth apart) keeps its face scale."""
    from crowd_art.analysis import landmarks as LM
    pts = np.zeros((478, 3))
    pts[LM.IRIS_L[0]], pts[LM.IRIS_R[0]] = [0, 0, 0], [100, 0, 0]
    pts[33], pts[263] = [-18, 0, 0], [118, 0, 0]             # frontal: corner span 136 = 1.36 x IOD
    assert abs(LM.face_iod(pts) - 100) < 1e-6
    pts[LM.IRIS_R[0]] = [70, 0, 0]                            # turned: 2-D IOD shrinks to 70
    pts[263] = [80, 0, 92]                                    # the far corner moves back in depth
    assert LM.face_iod(pts) > 95
