"""Stage 28: Craig Alan effects in the aerial style (breaking away, trail in / out, open side, drift).

Run:  .venv/bin/python -m pytest -q tests/test_effects.py
"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.sampling import aerial_effects as FX  # noqa: E402

ATLAS = ROOT / "assets_runtime/aerial_atlas_v1"
PRESET = ROOT / "crowd_art/style/presets/aerial_v5_frozen.json"
PHOTO = ROOT / "references/fresh/barragan.jpg"
pytestmark = pytest.mark.skipif(not ATLAS.with_suffix(".npz").exists(), reason="aerial atlas not built")


def _run(tmp, name, effects=None, seed=5):
    from crowd_art.pipeline import run_project
    s = dict(seed=seed, preview_long=500, segmenter="classical")
    if effects is not None:
        s["effects"] = effects
    r = run_project(PHOTO, tmp / name, s, str(PRESET), str(ATLAS), None, log=lambda *a: None)
    import json
    scene = json.loads((tmp / name / "scene.json").read_text())
    return r, scene


def test_resolve_settings_defaults_and_compass():
    e = FX.resolve_settings(None)
    assert e["mode"] == "auto" and e["disperse"]["dir"] == "auto" and e["stream"]["kind"] == "exit"
    e = FX.resolve_settings(dict(mode="custom", disperse=dict(dir="top_left"), stream=dict(dir=90)))
    assert e["disperse"]["dir"] == 225.0 and e["stream"]["dir"] == 90.0 and e["open_side"]["on"]


def test_auto_effects_deterministic_and_recorded(tmp_path):
    r1, s1 = _run(tmp_path, "a")
    r2, s2 = _run(tmp_path, "b")
    assert r1["project"]["scene_hash"] == r2["project"]["scene_hash"]
    fx = s1["provenance"]["effects"]
    kinds = {e["kind"] for e in fx}
    assert kinds, "the automatic analysis found no spot on a portrait with long hair and open ground"
    for e in fx:
        if e["kind"] in ("disperse", "stream"):
            assert e["n_figures"] > 5 and e["auto"]


def test_off_removes_effects(tmp_path):
    _, s_off = _run(tmp_path, "off", dict(mode="off"))
    assert s_off["provenance"]["effects"] == []


def test_custom_direction_is_respected(tmp_path):
    eff = dict(mode="custom", disperse=dict(on=True, dir=225, amount=0.8), stream=dict(on=True, dir=315, amount=0.8),
               open_side=dict(on=False))
    _, s = _run(tmp_path, "c", eff)
    fx = {e["kind"]: e for e in s["provenance"]["effects"]}
    assert fx["disperse"]["dir"] == 225 and not fx["disperse"]["auto"]
    assert fx["stream"]["dir"] == 315 and fx["stream"]["n_figures"] > 5
    _, s0 = _run(tmp_path, "c0", dict(mode="off"))
    # breaking away to the top left: more walkers in the top-left open ground than without the effect
    def count_tl(scene):
        return sum(1 for o in scene["objects"] if o["anchor_xy"][0] < 0.3 and o["anchor_xy"][1] < 0.3)
    assert count_tl(s) > count_tl(s0) + 5


def test_entry_trail_heads_inward():
    an = dict(W=400, H=400, c=np.array([200.0, 200.0]))
    eff = dict(dir=0.0, amount=0.7, edge=[260.0, 200.0], stream_kind="exit")
    rng = np.random.default_rng(0)
    p_out, d_out = FX.stream_points(an, eff, np.zeros((0, 2)), 8.0, rng)
    p_in, d_in = FX.stream_points(an, dict(eff, stream_kind="entry"), np.zeros((0, 2)), 8.0, np.random.default_rng(0))
    assert len(p_out) > 8 and (p_out[:, 0] > 240).all()
    assert d_out[:, 0].mean() > 0.8 and d_in[:, 0].mean() < -0.8      # leaving to the right / arriving from it
    gaps = np.diff(np.sort(p_out[:, 0]))
    assert gaps[-5:].mean() > gaps[:5].mean()                        # sparser towards the border
