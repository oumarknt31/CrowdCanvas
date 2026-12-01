"""Technical gates: colour/gamma, schema determinism, compositor integrity,
tiling, resolution independence, accent isolation, reference integrity.

Run:  .venv/bin/python -m pytest -q tests
"""
import inspect
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.color import apply_gamma, srgb_to_linear, linear_to_srgb  # noqa: E402
from crowd_art.schemas import MotifInstance, PlacementScene, StylePreset  # noqa: E402

PRESET = ROOT / "crowd_art/style/presets/people_v1_dev.json"
ATLAS = ROOT / "assets_runtime/people_atlas_v1"
LUT = ROOT / "crowd_art/style/calibration/coverage_people_atlas_v1.json"
# the two private calibration photos are not in the public repository; tests that need them skip there
needs_pairs = pytest.mark.skipif(not (ROOT / "references/pair_01/input.jpg").exists(),
                                 reason="private reference photos (references/pair_0*) not present")


@pytest.fixture(scope="module")
def preset():
    return StylePreset.load(PRESET)


@pytest.fixture(scope="module")
def atlas():
    from crowd_art.assets.atlas import Atlas
    return Atlas(ATLAS)


def small_scene(preset, atlas, n=120, seed=0):
    from crowd_art.style.palettes import DEFAULT_GROUPS, sample_palette
    rng = np.random.default_rng(seed)
    objs = []
    for i in range(n):
        p = (0.05 + 0.7 * rng.random(), 0.05 + 0.9 * rng.random())
        objs.append(MotifInstance(i + 1, atlas.ids[rng.integers(len(atlas.ids))], p, 0.01 + 0.01 * rng.random(),
                                  sample_palette(DEFAULT_GROUPS["fringe"], rng), "fringe", "foreground", p[1]))
    return PlacementScene("t", (4, 5), preset.preset_id, preset.content_hash(), atlas.atlas_hash, "", {}, objs)


# ---------------------------------------------------------------- colour

def test_gamma_identity_endpoints_direction():
    y = np.linspace(0, 1, 101, dtype=np.float32)
    assert np.allclose(apply_gamma(y, 1.0), y)
    for g in (0.5, 1.7, 3.0):
        out = apply_gamma(y, g)
        assert out[0] == 0 and abs(out[-1] - 1) < 1e-6
    mid = y[1:-1]
    assert np.all(apply_gamma(mid, 1.5) > mid)       # >1 brightens
    assert np.all(apply_gamma(mid, 0.7) < mid)       # <1 darkens
    with pytest.raises(ValueError):
        apply_gamma(y, 0)


def test_srgb_roundtrip():
    x = np.linspace(0, 1, 256, dtype=np.float32)
    assert np.abs(linear_to_srgb(srgb_to_linear(x)) - x).max() < 1e-5


# ---------------------------------------------------------------- schema

def test_scene_roundtrip_and_canonical_hash(tmp_path, preset, atlas):
    sc = small_scene(preset, atlas)
    p = tmp_path / "s.json"
    sc.save(p)
    sc2 = PlacementScene.load(p)
    assert sc.canonical_hash() == sc2.canonical_hash()


def test_evaluation_report_has_no_accuracy_number():
    from crowd_art.schemas import EvaluationReport
    assert EvaluationReport.__dataclass_fields__["accuracy_percentage"].default is None


# ---------------------------------------------------------------- compositor

def test_renderer_cannot_receive_a_source_photo():
    from crowd_art.rendering import compositor
    params = set(inspect.signature(compositor.render_scene).parameters)
    assert params == {"scene", "preset", "atlas", "out_long", "tile", "want_ids", "motifs", "shadows", "cancel", "figures",
                      "fast"}
    from crowd_art.rendering import fastkernel
    for mod in (compositor, fastkernel):
        src = Path(mod.__file__).read_text()
        for forbidden in ("from ..analysis", "from ..io", "load_source", "rgb_lin", "references/"):
            assert forbidden not in src


def test_background_only_is_paper(preset, atlas):
    from crowd_art.rendering.compositor import render_scene, paper
    sc = small_scene(preset, atlas)
    r = render_scene(sc, preset, atlas, 300, motifs=False)
    pap = paper(preset.background, sc.extent, 300, (0, 0, r["size"][0], r["size"][1]))
    assert np.abs(r["rgb"] - pap).max() == 0.0


def test_compiled_renderer_matches_reference(preset, atlas):
    from crowd_art.rendering.compositor import render_scene
    from crowd_art.rendering.fastkernel import HAVE_NUMBA
    if not HAVE_NUMBA:
        pytest.skip("numba not installed")
    sc = small_scene(preset, atlas)
    a = render_scene(sc, preset, atlas, 600, want_ids=True, fast=False)
    b = render_scene(sc, preset, atlas, 600, want_ids=True)
    assert np.array_equal(a["srgb8"], b["srgb8"])
    assert np.abs(a["rgb"] - b["rgb"]).max() < 1e-6
    assert np.array_equal(a["ids"], b["ids"]) and np.array_equal(a["shadow"], b["shadow"])
    assert np.abs(a["coverage"] - b["coverage"]).max() < 1e-6


def test_tiled_equals_monolithic(preset, atlas):
    from crowd_art.rendering.compositor import render_scene
    sc = small_scene(preset, atlas)
    a = render_scene(sc, preset, atlas, 700)
    b = render_scene(sc, preset, atlas, 700, tile=97)
    assert np.abs(a["rgb"] - b["rgb"]).max() < 1e-6
    assert np.array_equal(a["srgb8"], b["srgb8"])


def test_every_changed_pixel_is_explained(preset, atlas):
    from crowd_art.rendering.compositor import render_scene
    sc = small_scene(preset, atlas)
    r = render_scene(sc, preset, atlas, 600, want_ids=True)
    bg = render_scene(sc, preset, atlas, 600, motifs=False)
    changed = np.abs(r["rgb"] - bg["rgb"]).max(-1) > 0.5 / 255
    explained = (r["coverage"] > 1e-3) | (r["shadow"] > 1e-4)
    assert (changed & ~explained).sum() == 0


def test_premultiplied_sprites(atlas):
    for aid in atlas.ids[:40]:
        sp = atlas.sprite(aid, 23.0)
        assert np.all(sp["Q"][sp["alpha"] == 0] == 0)
        assert sp["alpha"].max() <= 1.0 and sp["shadow"].max() <= 1.0


def test_shared_light_shadow_direction(atlas):
    """All headings share one light: the shadow lies to the lower right of the feet."""
    for aid in atlas.ids:
        a = atlas.assets[aid]
        m = a["meta"]
        s = a["shadow"] * (1 - a["alpha"])
        ys, xs = np.mgrid[0:s.shape[0], 0:s.shape[1]]
        ang = np.degrees(np.arctan2((ys * s).sum() / s.sum() - m["anchor_px"][1], (xs * s).sum() / s.sum() - m["anchor_px"][0]))
        assert 15 < ang < 65, (aid, ang)


def test_resolution_independent_geometry(preset, atlas):
    import cv2
    from crowd_art.rendering.compositor import render_scene
    sc = small_scene(preset, atlas)
    h0 = sc.canonical_hash()
    a = render_scene(sc, preset, atlas, 700)
    b = render_scene(sc, preset, atlas, 1400)
    assert sc.canonical_hash() == h0                 # rendering never mutates the scene
    bd = cv2.resize(b["rgb"], a["size"], interpolation=cv2.INTER_AREA)
    assert np.abs(bd - a["rgb"]).mean() < 0.01


# ---------------------------------------------------------------- placement

def synthetic_target(R=200):
    from crowd_art.analysis.target import G, GROUPS
    yy, xx = np.mgrid[0:int(R * 1.25), 0:R]
    T = (0.3 + 0.7 * xx / R).astype(np.float32)
    act = np.ones(T.shape, bool)
    return dict(T_rel=T, T=T * 0.8, paper_Y=0.8, group=np.full(T.shape, G["dark"], np.int8), active=act,
                h_lo=np.full(T.shape, 0.009, np.float32), h_hi=np.full(T.shape, 0.012, np.float32),
                W=np.ones(T.shape, np.float32), dispersal=np.ones(T.shape, np.float32), silhouette=act,
                raster_size=(R, int(R * 1.25)), accent_srgb8=None, groups=GROUPS)


@pytest.mark.skipif(not LUT.exists(), reason="Stage 4 lookup not built")
def test_seed_determinism_and_tone_ordering(preset, atlas):
    from crowd_art.sampling.placement import CoverageLUT, initialize_scene
    lut = CoverageLUT(json.loads(LUT.read_text()))
    t = synthetic_target()
    s1 = initialize_scene(t, preset, atlas, lut, dict(layout=1, wardrobe=2, scatter=3))
    s2 = initialize_scene(t, preset, atlas, lut, dict(layout=1, wardrobe=2, scatter=3))
    s3 = initialize_scene(t, preset, atlas, lut, dict(layout=9, wardrobe=2, scatter=3))
    assert s1.canonical_hash() == s2.canonical_hash()
    assert s1.canonical_hash() != s3.canonical_hash()
    xy, _ = s1.arrays()
    fg = np.array([o.layer == "foreground" for o in s1.objects])
    x = xy[fg, 0]
    # darker (left) third must hold more figures than the lighter (right) third
    assert (x < 0.8 / 3).sum() > 1.5 * (x > 0.8 * 2 / 3).sum()


def test_gamma_brightens_target(preset):
    from crowd_art.analysis.target import make_target
    from crowd_art.schemas import SourceAnalysis
    R = 64
    Y = np.tile(np.linspace(0.02, 0.9, R, dtype=np.float32), (80, 1))
    act = np.zeros_like(Y, bool)
    act[10:70, 5:60] = True
    f = dict(Y=Y, valid=np.ones_like(act), subject=act, accent=np.zeros_like(act), importance=np.ones_like(Y))
    sa = SourceAnalysis("x", "h", (R, 80), 1, "general", {}, (R, 80), {}, {}, {}, [], {})
    t1 = make_target(sa, f, preset, {"gamma": 1.0})
    t2 = make_target(sa, f, preset, {"gamma": 1.6})
    m = act
    assert np.all(t2["T_rel"][m] >= t1["T_rel"][m] - 1e-6) and t2["T_rel"][m].mean() > t1["T_rel"][m].mean()


# ---------------------------------------------------------------- analysis

@needs_pairs
@pytest.mark.parametrize("pair,expect_accent", [("pair_01", True), ("pair_02", False)])
def test_accent_isolation(pair, expect_accent, preset):
    from crowd_art.analysis.source import analyze
    sa, f = analyze(ROOT / f"references/{pair}/input.jpg", preset, {"analysis_long": 512})
    acc = f["accent"]
    if expect_accent:
        assert acc.sum() > 0.005 * acc.size
        assert not (acc & f["face"]).any()           # warm skin never becomes garment accent
    else:
        assert acc.sum() == 0


@needs_pairs
def test_reference_hashes():
    r = subprocess.run([sys.executable, str(ROOT / "tools/verify_references.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_optimizer_renderer_matches_compositor(preset, atlas):
    """The optimiser must score the same image the compositor ships."""
    from crowd_art.color import LUMA
    from crowd_art.optimization.optimizer import FastScene, render_Y_window
    from crowd_art.rendering.compositor import paper, render_scene
    sc = small_scene(preset, atlas)
    for o in sc.objects[::3]:
        o.layer = "scatter"
    A = 500
    r = render_scene(sc, preset, atlas, A)
    W, H = r["size"]
    fs = FastScene(sc, atlas)
    pY = paper(preset.background, sc.extent, A, (0, 0, W, H)) @ LUMA
    Y = render_Y_window(fs, np.arange(len(sc.objects)), (0, 0, W, H), A, pY, preset.light["shadow_strength"],
                        preset.light.get("foreground_shadow_scale", 1.0))
    assert np.abs(Y - r["rgb"] @ LUMA).max() < 1e-5


def test_group_asset_pools():
    """v5 draws face/hair figures from the 75-degree set and the rest from the 55-degree set;
    presets without a group map may use every asset (v1-v4 behaviour)."""
    from crowd_art.assets.atlas import Atlas
    from crowd_art.sampling.placement import asset_pool
    a2 = Atlas(ROOT / "assets_runtime/people_atlas_v2")
    v5 = StylePreset.load(ROOT / "crowd_art/style/presets/people_v5_frozen.json")
    v4 = StylePreset.load(ROOT / "crowd_art/style/presets/people_v4_frozen.json")
    for g in ("warm_face", "dark_warm", "hair", "hair_light"):
        assert all(a.startswith("e75_") for a in asset_pool(a2, v5, g))
    for g in ("dark", "light_garment", "accent", "fringe"):
        assert all(a.startswith("e55_") for a in asset_pool(a2, v5, g))
    assert asset_pool(a2, v4, "warm_face") is a2.ids


def test_accent_rule_is_opt_in():
    from crowd_art.sampling.placement import palette_groups
    from crowd_art.style.palettes import accent_group
    v4 = StylePreset.load(ROOT / "crowd_art/style/presets/people_v4_frozen.json")
    assert palette_groups({"accent_srgb8": [150, 40, 40]}, "people", v4)["accent"] == accent_group([150, 40, 40])


@needs_pairs
def test_segmenter_fallback_and_provenance():
    """Classical masks are always available; the local models are used only when installed and verified."""
    from crowd_art.analysis import segment
    from crowd_art.analysis.source import analyze
    v5 = StylePreset.load(ROOT / "crowd_art/style/presets/people_v5_frozen.json")
    sa, f = analyze(ROOT / "references/pair_01/input.jpg", v5, {"analysis_long": 480, "segmenter": "classical"})
    assert sa.masks_provenance["subject"] == "estimated:grabcut_v1"
    if not segment.available():
        pytest.skip("segmentation models not installed: " + str(segment.unavailable_reason()))
    sa2, f2 = analyze(ROOT / "references/pair_01/input.jpg", v5, {"analysis_long": 480})
    assert sa2.masks_provenance["subject"].startswith("estimated:birefnet")
    sa3, f3 = analyze(ROOT / "references/pair_01/input.jpg", v5, {"analysis_long": 480})
    assert np.array_equal(f2["subject"], f3["subject"]) and np.array_equal(f2["hair"], f3["hair"])
    for k in ("face", "hair", "clothing"):
        assert not (f2[k] & ~f2["subject"]).any()
    assert not (f2["face"] & f2["hair"]).any()


def test_guided_filter_follows_edges():
    from crowd_art.analysis.segment import guided_filter
    I = np.zeros((40, 40), np.float32)
    I[:, 20:] = 1.0
    p = np.zeros_like(I)
    p[:, 17:] = 1.0                       # coarse label 3 px off the true edge
    q = guided_filter(I, p, 4, 1e-3)
    assert q[:, 25:].min() > 0.9 and q[:, :12].max() < 0.1


# ------------------------------------------------------------- animation

def test_animation_starts_scattered_and_ends_on_the_scene(preset, atlas):
    from crowd_art.rendering.animation import Assembly, _composite_np
    from crowd_art.rendering.compositor import render_scene
    sc = small_scene(preset, atlas)
    A = Assembly(sc, preset, atlas, 500, dict(gather=2.0, hold_start=0.3, hold_end=0.4))
    assert A.walking                                   # people atlas: walk cycle available
    still = render_scene(sc, preset, atlas, 500)["srgb8"]
    last = A.frame(A.duration)
    assert np.abs(last.astype(int) - still.astype(int)).max() <= 1
    xy0, spr0, _ = A.state(0.0)
    assert np.allclose(xy0, A.start) and not np.allclose(xy0, A.final)
    assert np.isin(spr0, A.stand).all()                # standing before they set off
    mid = 0.5 * (A.depart + A.arrive)
    _, sprm, _ = A.state(float(np.median(mid)))
    assert np.isin(sprm, A.walk).mean() > 0.3          # walk poses while moving
    # determinism, and the numpy fallback gives the same frame as the numba kernel
    t = float(np.median(mid))
    B = Assembly(sc, preset, atlas, 500, dict(gather=2.0, hold_start=0.3, hold_end=0.4))
    f1, f2 = A.frame(t), B.frame(t)
    assert np.array_equal(f1, f2)
    xy, spr, key = A.state(t)
    order = np.lexsort((np.arange(A.n), key))
    spr = spr.astype(np.int64)
    px = np.round(xy[:, 0] * A.out_long - A.bank.ax[spr]).astype(np.int64)
    py = np.round(xy[:, 1] * A.out_long - A.bank.ay[spr]).astype(np.int64)
    f3 = np.empty_like(f1)
    _composite_np(A.paper, A.k_sh, order, spr, px, py, A.fg, A.C, *A.bank.args(), A.lut, f3)
    assert np.abs(f3.astype(int) - f1.astype(int)).max() <= 1


def test_walk_heading_follows_screen_direction(preset, atlas):
    """Heading 0 faces the camera (down the screen), 90 faces screen right (blender_assets/human_model.py)."""
    from crowd_art.rendering.animation import Assembly
    sc = small_scene(preset, atlas, n=4)
    A = Assembly(sc, preset, atlas, 400, dict(swirl=0.0, gather=2.0, hold_start=0.0))
    ex = sc.extent
    A.final = np.array([[0.4, 0.9], [0.7, 0.5], [0.4, 0.1], [0.1, 0.5]]) * [ex[0] / 0.8, 1]
    A.start = np.array([[0.4, 0.1], [0.1, 0.5], [0.4, 0.9], [0.7, 0.5]]) * [ex[0] / 0.8, 1]
    A.ctrl = 0.5 * (A.start + A.final)
    A.depart[:] = 0.0
    A.arrive[:] = 2.0
    _, spr, _ = A.state(1.0)
    headings = []
    for i in range(4):
        k = [kk for kk in range(8) if spr[i] in A.walk[i, :, kk]]
        headings.append(45 * k[0])
    assert headings == [0, 90, 180, 270]               # down, right, up, left


# ------------------------------------------------------------- speed paths

def test_paper_matches_map_coordinates(preset):
    import math
    from scipy import ndimage as ndi
    from crowd_art.rendering import compositor as C
    bg = preset.background
    reg, L, ext = (37, 50, 337, 290), 1402, (0.8, 1.0)
    ys = (np.arange(reg[1], reg[3], dtype=np.float32) + 0.5) / L
    xs = (np.arange(reg[0], reg[2], dtype=np.float32) + 0.5) / L
    t = np.zeros((len(ys), len(xs)), np.float32)
    for i, o in enumerate(bg["texture_octaves"]):
        cell = o["cell"]
        lat = C._lattice(bg["texture_seed"] + 1000 * i, int(math.ceil(ext[1] / cell)) + 4, int(math.ceil(ext[0] / cell)) + 4,
                         o.get("blur", 1.0))
        gy, gx = np.meshgrid(ys / cell + 1.5, xs / cell + 1.5, indexing="ij")
        t += o["std"] * ndi.map_coordinates(lat, [gy, gx], order=3, mode="nearest")
    base = np.array(bg["paper_srgb8"], np.float32)
    ref = C.srgb_to_linear(np.clip((base + t[..., None] * np.array(bg.get("texture_tint", [1, 1, 1]), np.float32)) / 255, 0, 1))
    assert np.array_equal(C.paper(bg, ext, L, reg), ref)


def test_view_region_equals_full_render(preset, atlas):
    from crowd_art.rendering.compositor import ViewRenderer, render_scene
    from crowd_art.rendering.fastkernel import HAVE_NUMBA
    if not HAVE_NUMBA:
        pytest.skip("numba not installed")
    sc = small_scene(preset, atlas)
    full = render_scene(sc, preset, atlas, 900)["srgb8"]
    reg = (123, 211, 517, 640)
    part = ViewRenderer(sc, preset, atlas).render_srgb8(900, reg)
    assert np.array_equal(part, full[reg[1]:reg[3], reg[0]:reg[2]])


def test_incremental_loss_equals_full_recompute(preset):
    import cv2
    from crowd_art.optimization.optimizer import IncrementalLoss, Loss
    from crowd_art.rendering.fastkernel import HAVE_NUMBA
    if not HAVE_NUMBA:
        pytest.skip("numba not installed")
    rng = np.random.default_rng(3)
    H, W = 240, 200
    T = cv2.GaussianBlur(rng.random((H, W)).astype(np.float32), (0, 0), 3)
    Wt = (1 + rng.random((H, W))).astype(np.float32)
    target = dict(paper_Y=0.8, active=np.ones((H, W), bool), W=Wt, T=T)
    loss = Loss(target, preset, max(H, W))
    Y = (0.8 * rng.random((H, W))).astype(np.float32)
    inc = IncrementalLoss(loss, Y)
    for (x0, y0, h, w) in ((90, 100, 14, 9), (0, 0, 12, 12), (W - 10, H - 7, 7, 10)):     # interior and both corners
        D = (0.2 * rng.normal(size=(h, w))).astype(np.float32)
        Y2 = Y.copy()
        Y2[y0:y0 + h, x0:x0 + w] += D
        dE, upd = inc.delta(D, x0, y0)
        assert abs(dE - (loss.terms(Y2)["total"] - loss.terms(Y)["total"])) < 1e-5
        inc.apply(upd)
        Y = Y2
    fresh = IncrementalLoss(loss, Y)
    for a, b in zip(inc.B, fresh.B):
        assert np.abs(a - b).max() < 1e-5


# ------------------------------------------------------------- v7 options

def test_dark_ridges_find_thin_dark_lines():
    from crowd_art.analysis.target import dark_ridges
    L = np.zeros((80, 80), np.float32)
    L[40, 10:70] = -1.0                                # a thin dark line on flat skin
    L[10:30, 10:30] = -1.0                             # a broad dark area (not a line)
    r = dark_ridges(L, 1.5)
    assert r[40, 40] > 5 * r[20, 20] and r[40, 40] > 0.05
    assert r[60, 60] < 1e-6


def test_v7_palette_gain_and_group_shadow_are_opt_in(preset):
    from crowd_art.rendering.compositor import shadow_scale
    from crowd_art.style.palettes import DEFAULT_GROUPS, sample_many
    g = DEFAULT_GROUPS["warm_face"]
    a = sample_many(g, np.random.default_rng(1), 5)
    b = sample_many(dict(g, gain=1.3), np.random.default_rng(1), 5)
    assert np.allclose(b, 1.3 * a)
    o = MotifInstance(1, "x", (0.1, 0.1), 0.01, {}, "skin_light", "foreground", 0.1)
    assert shadow_scale(o, preset) == preset.light.get("foreground_shadow_scale", 1.0)   # no key: unchanged
    p2 = StylePreset(**{**preset.to_dict(), "light": dict(preset.light, group_shadow_scale={"skin_light": 0.1})})
    assert abs(shadow_scale(o, p2) - 0.1 * preset.light.get("foreground_shadow_scale", 1.0)) < 1e-12
    o.layer = "scatter"
    assert shadow_scale(o, p2) == 1.0


def test_explicit_density_overrides_lookup(preset):
    from crowd_art.sampling.placement import CoverageLUT, density_field
    lut = CoverageLUT(json.loads(LUT.read_text()))
    t = synthetic_target()
    p0, nu0, _ = density_field(t, lut, 200)
    fix = np.full(t["T_rel"].shape, np.nan, np.float32)
    fix[50:60, 50:60] = 7.0
    t2 = dict(t, nu_fix=fix)
    _, nu1, _ = density_field(t2, lut, 200)
    m = np.isfinite(fix) & t["active"]
    assert np.allclose(nu1[m], 7.0) and np.array_equal(nu1[~m], nu0[~m])


# ---------------------------------------------------------------- area corrections (Stage 17)

def _general_target(preset, corrections=None):
    from crowd_art.analysis.target import make_target
    from crowd_art.schemas import SourceAnalysis
    R = 64
    Y = np.tile(np.linspace(0.05, 0.9, R, dtype=np.float32), (80, 1))
    act = np.zeros_like(Y, bool)
    act[10:70, 5:40] = True
    f = dict(Y=Y, valid=np.ones_like(act), subject=act, accent=np.zeros_like(act), importance=np.ones_like(Y))
    sa = SourceAnalysis("x", "h", (R, 80), 1, "general", {}, (R, 80), {}, {}, {}, [], {})
    u = {"corrections": corrections} if corrections is not None else {}
    return make_target(sa, f, preset, u), act


def test_correction_strokes_rasterise_and_erase():
    from crowd_art.analysis.corrections import rasterize
    m = rasterize([[0.5, 0.5, 0.5, 0.5, 0.1, 1]], 200, 200)
    assert abs(m.sum() / (np.pi * 20 ** 2) - 1) < 0.08
    m2 = rasterize([[0.5, 0.5, 0.5, 0.5, 0.1, 1], [0.5, 0.5, 0.5, 0.5, 0.05, 0]], 200, 200)
    assert not m2[100, 100] and m2[100, 115] and m2.sum() < m.sum()


def test_corrections_act_only_inside_their_area(preset):
    t0, act = _general_target(preset)
    t_empty, _ = _general_target(preset, [])
    for k in ("T_rel", "group", "active", "h_lo", "W"):
        assert np.array_equal(t0[k], t_empty[k])            # no corrections: target unchanged
    from crowd_art.analysis.corrections import rasterize
    st = [[0.3, 0.5, 0.3, 0.5, 0.08, 1]]                    # inside the subject
    area = rasterize(st, 64, 80)
    for kind, sign in (("darker", -1), ("lighter", 1)):
        t, _ = _general_target(preset, [dict(kind=kind, amount=2, strokes=st)])
        assert np.array_equal(t["T_rel"][~area], t0["T_rel"][~area])
        assert sign * (t["T_rel"][area & act].mean() - t0["T_rel"][area & act].mean()) > 0.02
    t, _ = _general_target(preset, [dict(kind="detail", amount=2, strokes=st)])
    assert t["h_hi"][area & act].mean() < t0["h_hi"][area & act].mean() and t["W"][area].max() > 1
    t, _ = _general_target(preset, [dict(kind="remove", amount=2, strokes=st)])
    assert not t["active"][area].any() and t["blocked"][area].all()
    assert np.array_equal(t["active"][~area], t0["active"][~area])
    sf = [[0.75, 0.5, 0.75, 0.5, 0.08, 1]]                  # outside the subject: fill adds figures there
    fa = rasterize(sf, 64, 80) & ~act
    t, _ = _general_target(preset, [dict(kind="fill", amount=2, strokes=sf)])
    assert t["active"][fa].all() and (t["T_rel"][fa] < 0.999).mean() > 0.5


V7_PROJECT = ROOT / "evidence/stage16_goal_match/v7_pair_01/project.json"


@pytest.mark.skipif(not V7_PROJECT.exists(), reason="Stage 16 v7 project not present")
def test_apply_correction_is_local_and_undo_is_exact(tmp_path):
    import shutil
    from PIL import Image
    from scipy import ndimage as ndi
    from crowd_art import editing
    from crowd_art.analysis.corrections import rasterize
    from crowd_art.pipeline import _checked_project, load_project
    from crowd_art.rendering.compositor import render_scene
    d = tmp_path / "p"
    shutil.copytree(V7_PROJECT.parent, d)
    P = d / "project.json"
    proj, scene, preset, atlas = _checked_project(P)
    base = render_scene(scene, preset, atlas, 1402)["srgb8"]
    st = [[0.30, 0.45, 0.34, 0.45, 0.02, 1]]
    s = editing.apply_correction(P, dict(kind="darker", amount=2, strokes=st), log=lambda m: None)
    assert s["step"] == 1 and s["added"] > 0
    after = np.asarray(Image.open(d / "artwork.png").convert("RGB"))
    area = rasterize(st, after.shape[1], after.shape[0])
    diff = np.abs(after.astype(int) - base.astype(int)).max(-1) > 0
    assert diff[area].mean() > 0.3                          # the area is redone
    assert not diff[~ndi.binary_dilation(area, iterations=20)].any()   # nothing else changes
    assert after[area].mean() < base[area].mean()           # and it is darker
    p2, sc2 = load_project(P)                               # project names the corrected scene, hash checked
    assert p2["settings"]["corrections"][0]["kind"] == "darker" and len(sc2.objects) == s["n_figures"]
    assert editing.undo(P)["step"] == 0
    assert np.array_equal(np.asarray(Image.open(d / "artwork.png").convert("RGB")), base)
    assert editing.undo(P) is None
    assert editing.redo(P)["step"] == 1
    assert np.array_equal(np.asarray(Image.open(d / "artwork.png").convert("RGB")), after)
    assert (V7_PROJECT.parent / "scene.json").exists() and json.loads(V7_PROJECT.read_text())["scene"] == "scene.json"


# ---------------------------------------------------------------- stage 18-19 (2026-11-17)
def test_size_law_is_opt_in_and_spreads_sizes():
    from crowd_art.sampling.placement import _draw_heights
    lo, hi = np.full(20000, 0.004), np.full(20000, 0.008)
    a = _draw_heights(lo, hi, np.random.default_rng(3))
    b = lo + (hi - lo) * np.random.default_rng(3).random(20000)
    assert np.array_equal(a, b)                       # no law: the uniform draw of every earlier preset
    law = dict(kind="loguniform", tail_p=0.1, tail_scale=[1.5, 2.0])
    h = _draw_heights(lo, hi, np.random.default_rng(3), law)
    assert 0.07 < (h > 0.008 * 1.0001).mean() < 0.13  # the large tail
    assert np.median(h) < 0.006                       # log-uniform: as many small as large
    no = _draw_heights(lo, hi, np.random.default_rng(3), law, no_tail=np.ones(20000, bool))
    assert no.max() <= 0.008 + 1e-12                  # never enlarged where the tail is blocked (detail zones)


def test_tone_matched_palette_follows_tone_and_is_opt_in():
    from crowd_art.color import LUMA
    from crowd_art.style.palettes import sample_many
    g = {"top": [[245, 240, 230, 1], [150, 110, 80, 1], [30, 22, 18, 1]], "bottom": [[100, 100, 100, 1]],
         "skin": [[200, 160, 130, 1]], "hair": [[20, 20, 20, 1]], "shoes": [[40, 40, 40, 1]]}
    plain = sample_many(g, np.random.default_rng(1), 500)
    same = sample_many(g, np.random.default_rng(1), 500, tone=np.full(500, 0.2))
    assert np.array_equal(plain, same)                # without "tone_match" the tone is ignored
    gm = dict(g, tone_match={"sigma_L": 10.0, "cov": 0.8, "shade": 0.8, "parts": ["top"]})
    dark = sample_many(gm, np.random.default_rng(1), 500, tone=np.full(500, 0.25))[:, 0] @ LUMA
    light = sample_many(gm, np.random.default_rng(1), 500, tone=np.full(500, 0.95))[:, 0] @ LUMA
    assert np.median(light) > 3 * np.median(dark)


def test_v8_detail_zones_use_compact_figures():
    import json as _json
    from crowd_art.assets.atlas import Atlas
    from crowd_art.sampling.placement import asset_pool, detail_rule
    pr = StylePreset.load(ROOT / "crowd_art/style/presets/people_v8_frozen.json")
    at = Atlas(ROOT / "assets_runtime/people_atlas_v2")
    assert detail_rule(pr, "skin_light") and not detail_rule(pr, "dark")
    assert all(a.startswith("e55_") for a in asset_pool(at, pr, "skin_light"))
    assert all(a.startswith("e75_") for a in asset_pool(at, pr, "skin_light", detail=True))
    assert all(a.startswith("e55_") for a in asset_pool(at, pr, "dark", detail=True))
    old = StylePreset.load(ROOT / "crowd_art/style/presets/people_v7_frozen.json")
    assert detail_rule(old, "skin_light") is None and "size_law" not in old.placement


def test_reveal_film_ends_on_the_still(preset, atlas):
    from crowd_art.rendering.animation import Reveal
    from crowd_art.rendering.compositor import render_scene
    sc = small_scene(preset, atlas)
    R = Reveal(sc, preset, atlas, 400, focus=(0.4, 0.4), params=dict(fps=10, hold_start=0.2, pull=0.6, hold_end=0.2))
    assert abs(R.zoom_at(0.0) - R.p["zoom0"]) < 1e-9 and abs(R.zoom_at(R.duration) - 1.0) < 1e-9
    still = render_scene(sc, preset, atlas, 400)["srgb8"]
    assert np.abs(R.frame(R.duration).astype(int) - still.astype(int)).max() <= 1
    assert R.frame(0.0).shape == still.shape


def test_drop_motion_falls_from_above_and_lands(preset, atlas):
    from crowd_art.rendering.animation import Assembly
    sc = small_scene(preset, atlas)
    A = Assembly(sc, preset, atlas, 300, dict(gather=1.5, hold_start=0.2, hold_end=0.2, motion="drop"))
    assert A.motion == "drop" and not A.walking
    assert np.allclose(A.start[:, 0], A.final[:, 0]) and (A.start[:, 1] < A.final[:, 1]).all()
    xy, _, _ = A.state(A.duration)
    assert np.allclose(xy, A.final)


def test_caption_is_drawn_in_the_paper_band_only():
    from crowd_art.analysis.target import caption_mask
    m = caption_mask({"text": "ADA 2026", "position": "bottom", "size": 0.05}, 410, 512)
    ys, xs = np.nonzero(m)
    assert m.any() and ys.min() > 0.9 * 512 and abs((xs.min() + xs.max()) / 2 - 205) < 15
    top = caption_mask({"text": "ADA", "position": "top"}, 410, 512)
    assert np.nonzero(top)[0].max() < 0.12 * 512
    long = caption_mask({"text": "W" * 60, "size": 0.08}, 410, 512)
    assert np.nonzero(long)[1].min() >= 0 and np.nonzero(long)[1].max() < 410   # fitted to the width
    assert not caption_mask({"text": "   "}, 410, 512).any()


def test_mockup_frames_the_artwork():
    from crowd_art.rendering.mockup import FRAMES, WALLS, mockup
    art = np.full((250, 200, 3), 30, np.uint8)
    for fr in FRAMES:
        out = mockup(art, fr, "warm", (480, 360))
        assert out.shape == (360, 480, 3) and out.dtype == np.uint8
        c = out[170, 240].astype(int)                  # centre of the framed artwork
        assert c.max() < 60                            # the artwork itself is inside
    assert set(WALLS) >= {"warm", "night"}


def test_selection_fills_closed_shapes_only():
    """A ring painted around a part selects its inside on release (END_FILL); open strokes,
    strokes ending with END_ONLY and holes erased on purpose earlier stay as painted."""
    from crowd_art.analysis.corrections import END_FILL, END_ONLY, draw_strokes

    def ring(cx, cy, R, r, gap=0.0, n=40):
        a = np.linspace(0, 2 * np.pi * (1 - gap), n)
        p = [(cx + R * np.cos(t), cy + R * np.sin(t)) for t in a]
        return [[*p[i], *p[i + 1], r, 1] for i in range(n - 1)]

    def sel(strokes, A=300):
        m = np.zeros((A, A), np.uint8)
        draw_strokes(m, strokes, A)
        return m.astype(bool)

    end_fill, end_only = [[0, 0, 0, 0, 0, END_FILL]], [[0, 0, 0, 0, 0, END_ONLY]]
    r = ring(0.5, 0.5, 0.2, 0.01)
    assert not sel(r + end_only)[150, 150]
    assert sel(r + end_fill)[150, 150]
    assert sel(ring(0.5, 0.5, 0.2, 0.01, gap=0.03) + end_fill)[150, 150]      # small gap bridged
    assert not sel(ring(0.5, 0.5, 0.2, 0.01, gap=0.3) + end_fill)[150, 150]   # open shape
    erased = r + end_fill + [[0.5, 0.5, 0.5, 0.5, 0.05, 0]] + end_only
    later = erased + ring(0.15, 0.15, 0.05, 0.01) + end_fill
    assert not sel(later)[150, 150] and sel(later)[45, 45]
    line = [[0.2, 0.2, 0.6, 0.6, 0.01, 1]]
    assert np.array_equal(sel(line), sel(line + end_fill))


def test_adjust_correction_and_global_sharpness():
    from crowd_art.analysis.corrections import Edits, normalize
    st = [[0.5, 0.5, 0.5, 0.5, 0.2, 1]]
    c = normalize(dict(kind="adjust", adjust=dict(gamma=1.5, density=0.6, size=1.2, sharpness=1.0, contrast=9),
                       strokes=st))
    assert c["adjust"] == dict(gamma=1.5, density=0.6, size=1.2, contrast=2.0)   # 1.0 dropped, clipped
    with pytest.raises(ValueError):
        normalize(dict(kind="adjust", adjust=dict(gamma=1.0), strokes=st))
    E = Edits([c], 200, 200)
    assert E.dens[100, 100] == pytest.approx(0.6) and E.dens[5, 5] == 1.0
    assert E.size[100, 100] == pytest.approx(1.2) and E.size[5, 5] == 1.0
    T = np.full((200, 200), 0.4, np.float32)
    E.tone(T, np.ones((200, 200), bool))
    assert T[100, 100] > 0.45 and T[5, 5] == pytest.approx(0.4)
    G = Edits([], 50, 50)
    G.add_adjust({"sharpness": 1.6}, np.ones((50, 50), np.float32))
    assert G.size.max() < 1.0 and G.ink_threshold(0.1).max() < 0.1 and G.cgain.min() > 0
