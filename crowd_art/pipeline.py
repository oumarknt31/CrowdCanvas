"""End-to-end headless pipeline and project files.

run_project(): source -> analysis -> tone target -> placement -> render-driven
optimisation -> scene. The scene (canvas units) is the reproducibility
authority; any output size renders from it without regenerating anything.
"""
from __future__ import annotations

import json
import time
import tracemalloc
from pathlib import Path

import numpy as np

from . import PROJECT_ROOT, __version__
from .analysis.source import analyze, save_analysis
from .analysis.target import make_target
from .assets.atlas import Atlas
from .io.images import save_png, save_tiff
from .optimization.optimizer import optimize_scene
from .rendering.compositor import render_scene, ids_to_color
from .sampling.placement import CoverageLUT, initialize_scene
from .schemas import PlacementScene, StylePreset, hash_json, sha256_file

DEFAULTS = dict(
    preset=str(PROJECT_ROOT / "crowd_art/style/presets/people_v7_frozen.json"),
    atlas=str(PROJECT_ROOT / "assets_runtime/people_atlas_v2"),
    lut=str(PROJECT_ROOT / "crowd_art/style/calibration/coverage_people_atlas_v2_v7.json"),
)
USER_DEFAULTS = dict(gamma=1.0, contrast=1.0, density=1.0, size=1.0, sharpness=1.0, accent=True, analysis_long=1024,
                     seed=104729, optimize=True, opt_iterations=None, preview_long=1402, segmenter="auto",
                     opt_reference=False)

_ATLAS_CACHE = {}


def load_atlas(path):
    p = str(path)
    if p not in _ATLAS_CACHE:
        _ATLAS_CACHE.clear()          # bounded: one active atlas at a time
        _ATLAS_CACHE[p] = Atlas(p)
    return _ATLAS_CACHE[p]


def seeds_from(seed):
    return dict(layout=int(seed), wardrobe=int(seed) + 1, scatter=int(seed) + 2, optimizer=int(seed) + 3)


def run_project(source, out_dir, settings=None, preset_path=None, atlas_path=None, lut_path=None,
                annotations=None, log=print, cancel=None):
    t_all = time.time()
    tracemalloc.start()
    settings = {**USER_DEFAULTS, **(settings or {})}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    preset_path = preset_path or DEFAULTS["preset"]
    atlas_path = atlas_path or DEFAULTS["atlas"]
    lut_path = lut_path or DEFAULTS["lut"]
    preset = StylePreset.load(preset_path)
    atlas = load_atlas(atlas_path)
    if (preset.placement or {}).get("engine") == "aerial":
        return _run_aerial(source, out, settings, preset, preset_path, atlas, atlas_path, annotations, log, t_all)
    lut = CoverageLUT(json.loads(Path(lut_path).read_text()))
    timing = {}
    t = time.time()
    sa, fields = analyze(source, preset, {"analysis_long": settings["analysis_long"], "segmenter": settings["segmenter"],
                                       "frame": settings.get("frame")},
                         annotations)
    save_analysis(sa, fields, out / "analysis")
    timing["analysis_s"] = time.time() - t
    t = time.time()
    target = make_target(sa, fields, preset, settings)
    np.savez_compressed(out / "analysis/target.npz", **{k: v for k, v in target.items() if isinstance(v, np.ndarray)})
    timing["target_s"] = time.time() - t
    seeds = seeds_from(settings["seed"])
    t = time.time()
    scene = initialize_scene(target, preset, atlas, lut, seeds, ext=_extent(preset), scene_id=f"{Path(source).stem}",
                             source_hash=sa.source_hash, style_hash=preset.content_hash())
    scene.save(out / "scene_init.json")
    timing["placement_s"] = time.time() - t
    log(f"placement: {len(scene.objects)} figures in {timing['placement_s']:.1f}s")
    hist = None
    if settings["optimize"]:
        t = time.time()
        budget = {"iterations": settings["opt_iterations"]} if settings.get("opt_iterations") else {}
        # opt_reference: the original windowed loss evaluation (reproduces scenes made before Stage 15)
        budget["reference"] = bool(settings.get("opt_reference"))
        res = optimize_scene(scene, target, preset, atlas, budget=budget, cancel=cancel, seed=seeds["optimizer"], log=log)
        if res["termination"] == "cancelled":
            raise InterruptedError("optimisation cancelled; no completed scene was produced")
        scene = res["scene"]
        hist = res["history"]
        fp = (preset.optimization or {}).get("face_pass")
        if fp:                                   # opt-in (v8.2+): a finer, longer second pass on the face only
            scene, fres = face_pass(scene, target, preset, atlas, fp, seeds, cancel, log)
            hist = dict(main=hist, face=fres["history"]) if fres else hist
        timing["optimization_s"] = time.time() - t
        (out / "optimization_trace.json").write_text(json.dumps(res["history"], indent=1))
    scene.provenance.update(settings=settings, preset_path=str(preset_path), preset_hash=preset.content_hash(),
                            atlas_id=atlas.atlas_id, lut_id=lut.data.get("lut_id"), engine_version=__version__)
    scene.save(out / "scene.json")
    # render the saved (canonical, quantised) scene, so artwork.png is exactly what scene.json renders to
    scene = PlacementScene.from_dict(scene.to_dict())
    t = time.time()
    r = render_scene(scene, preset, atlas, settings["preview_long"], want_ids=True)
    timing["render_preview_s"] = time.time() - t
    save_png(r["srgb8"], out / "artwork.png")
    save_png(ids_to_color(r["ids"]), out / "debug_object_ids.png")
    bg = render_scene(scene, preset, atlas, 400, motifs=False)
    save_png(bg["srgb8"], out / "debug_background_only.png")
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    timing["total_s"] = time.time() - t_all
    project = dict(
        schema_version=1, engine_version=__version__, source=str(source), source_sha256=sa.source_hash,
        annotations=str(annotations) if annotations else None, preset=str(preset_path), preset_id=preset.preset_id,
        preset_hash=preset.content_hash(), atlas=str(atlas_path), atlas_hash=atlas.atlas_hash, lut=str(lut_path),
        settings=settings, seeds=seeds, scene="scene.json", scene_hash=scene.canonical_hash(),
        framing=sa.framing, masks_provenance=sa.masks_provenance, features=sa.features,
        n_figures=len(scene.objects), timing=timing, peak_python_heap_mb=peak / 2 ** 20,
        color="internal linear sRGB primaries, premultiplied; output sRGB8 PNG/TIFF",
        raster_tolerance="scene is canonical; rasters reproduce bit-exactly on this machine, cross-platform <=1 sRGB8 level expected (unverified)")
    (out / "project.json").write_text(json.dumps(project, indent=1, default=str))
    log(f"done: {len(scene.objects)} figures, total {timing['total_s']:.1f}s, peak py heap {peak / 2 ** 20:.0f} MB")
    return dict(project=project, scene=scene, target=target, analysis=sa, fields=fields, render=r, history=hist)


def _run_aerial(source, out, settings, preset, preset_path, atlas, atlas_path, annotations, log, t_all):
    """Aerial-crowd drawing (Stage 23): no tone target, no optimiser; the scene comes from the drawing map."""
    from .sampling.aerial import build_scene
    timing = {}
    t = time.time()
    sa, fields = analyze(source, preset, {"analysis_long": settings["analysis_long"], "segmenter": settings["segmenter"],
                                       "frame": settings.get("frame")},
                         annotations)
    save_analysis(sa, fields, out / "analysis")
    timing["analysis_s"] = time.time() - t
    seeds = seeds_from(settings["seed"])
    t = time.time()
    scene, maps = build_scene(sa, fields, preset, atlas, settings, seeds, scene_id=Path(source).stem, log=log)
    np.savez_compressed(out / "analysis/drawing.npz", D=maps["D"], coh=maps["coh"], line=maps["line"])
    timing["placement_s"] = time.time() - t
    scene.save(out / "scene_init.json")
    log(f"placement: {len(scene.objects)} figures in {timing['placement_s']:.1f}s")
    # area corrections saved with the project are re-applied in order (same seeds as when they were made)
    if settings.get("corrections"):
        from copy import copy as _copy
        from .analysis.corrections import normalize, rasterize
        from .sampling.aerial import correct_area
        Hh, Ww = maps["D"].shape
        for k, c in enumerate(settings["corrections"], start=1):
            c = normalize(c)
            area = rasterize(c["strokes"], Ww, Hh)
            if area.any():
                objs, _, _ = correct_area(scene, preset, atlas, sa, fields, maps, area, c, settings,
                                          seeds_from(int(seeds["layout"]) + 7919 * k), log=log)
                scene = _copy(scene)
                scene.objects = objs
    scene.provenance.update(settings=settings, preset_path=str(preset_path), preset_hash=preset.content_hash(),
                            atlas_id=atlas.atlas_id, lut_id=None, engine_version=__version__)
    scene.save(out / "scene.json")
    scene = PlacementScene.from_dict(scene.to_dict())
    t = time.time()
    r = render_scene(scene, preset, atlas, settings["preview_long"], want_ids=True)
    timing["render_preview_s"] = time.time() - t
    save_png(r["srgb8"], out / "artwork.png")
    save_png(ids_to_color(r["ids"]), out / "debug_object_ids.png")
    timing["total_s"] = time.time() - t_all
    project = dict(
        schema_version=1, engine_version=__version__, source=str(source), source_sha256=sa.source_hash,
        annotations=str(annotations) if annotations else None, preset=str(preset_path), preset_id=preset.preset_id,
        preset_hash=preset.content_hash(), atlas=str(atlas_path), atlas_hash=atlas.atlas_hash, lut=None,
        settings=settings, seeds=seeds, scene="scene.json", scene_hash=scene.canonical_hash(),
        framing=sa.framing, masks_provenance=sa.masks_provenance, features=sa.features,
        n_figures=len(scene.objects), timing=timing, engine="aerial",
        color="internal linear sRGB primaries, premultiplied; output sRGB8 PNG/TIFF")
    (out / "project.json").write_text(json.dumps(project, indent=1, default=str))
    tracemalloc.stop()
    log(f"done: {len(scene.objects)} figures, total {timing['total_s']:.1f}s")
    return dict(project=project, scene=scene, target=None, analysis=sa, fields=fields, render=r, history=None, maps=maps)


def _extent(preset):
    a = preset.canvas["aspect"]
    m = max(a)
    return a[0] / m, a[1] / m


def load_project(path):
    path = Path(path)
    proj = json.loads(path.read_text())
    scene = PlacementScene.load(path.parent / proj["scene"])
    if scene.canonical_hash() != proj["scene_hash"]:
        raise ValueError("scene file does not match the project's recorded scene hash")
    return proj, scene


def export_project(project_path, out_path, long_px, fmt="png", tile=1024, dpi=300, cancel=None):
    """Render the SAVED scene at any size (tiled). Never regenerates the scene."""
    proj, scene, preset, atlas = _checked_project(project_path)
    r = render_scene(scene, preset, atlas, long_px, tile=tile, cancel=cancel)
    (save_tiff if fmt == "tiff" else save_png)(r["srgb8"], out_path, dpi=dpi)
    return dict(size=r["size"], seconds=r["seconds"], scene_hash=proj["scene_hash"])


def _checked_project(project_path):
    proj, scene = load_project(project_path)
    preset = StylePreset.load(proj["preset"])
    if preset.content_hash() != proj["preset_hash"]:
        raise ValueError("preset changed since the project was saved; refusing to mix versions")
    atlas = load_atlas(proj["atlas"])
    if atlas.atlas_hash != proj["atlas_hash"]:
        raise ValueError("atlas changed since the project was saved")
    return proj, scene, preset, atlas


def project_assembly(project_path, long_px, params=None, log=None):
    """Assembly animation (figures walk in from scattered positions) of a SAVED scene."""
    from .rendering.animation import Assembly
    _, scene, preset, atlas = _checked_project(project_path)
    return Assembly(scene, preset, atlas, long_px, params, log=log)


def animate_project(project_path, out_path, long_px, params=None, progress=None, cancel=None, log=None):
    """Encode the assembly animation of a saved scene to a video file. Never regenerates the scene."""
    from .rendering.animation import Assembly, Reveal, export_video
    proj, scene, preset, atlas = _checked_project(project_path)
    params = dict(params or {})
    if params.pop("film", "gather") == "reveal":
        asm = Reveal(scene, preset, atlas, long_px, focus=project_focus(project_path),
                     params={k: params[k] for k in ("fps",) if k in params}, log=log)
    else:
        asm = Assembly(scene, preset, atlas, long_px, {k: v for k, v in params.items() if k != "vertical"}, log=log)
    if params.get("vertical"):
        from .rendering.animation import Letterbox
        asm = Letterbox(asm, (9, 16), tuple(preset.background["paper_srgb8"]))
    r = export_video(asm, out_path, progress=progress, cancel=cancel)
    return dict(r, scene_hash=proj["scene_hash"], params=asm.p)


def project_focus(project_path):
    """Canvas point between the eyes (the reveal film opens there); the canvas centre if unknown."""
    try:
        f = json.loads((Path(project_path).parent / "analysis/analysis.json").read_text())["features"]
        return [(f["eye_left"][0] + f["eye_right"][0]) / 2, (f["eye_left"][1] + f["eye_right"][1]) / 2]
    except Exception:
        return None


def face_pass(scene, target, preset, atlas, fp, seeds, cancel=None, log=print):
    """Second optimisation pass on the face only, with smaller tiles and a lower residual threshold.

    Figures whose visual mass lies on the face (face groups, slightly dilated) may change; every
    other figure is fixed, and inserted / moved figures stay on the face (as in area corrections).
    """
    from copy import copy
    from scipy import ndimage as ndi
    from .analysis.target import G
    from .optimization.optimizer import optimize_scene
    groups = [G[g] for g in fp.get("groups", ["skin_light", "warm_face", "dark_warm", "ink"])]
    face = np.isin(target["group"], groups) & target["active"]
    if not face.any():
        return scene, None
    face = ndi.binary_dilation(face, iterations=2) & target["active"]
    Ww, Hh = target["raster_size"]
    A = max(Ww, Hh)
    xy, h = scene.arrays()
    off = np.array([atlas.mass_offset(o.asset_id) for o in scene.objects], np.float64).reshape(-1, 2)
    mp = (xy + off * h[:, None]) * A
    mx, my = np.clip(mp[:, 0].astype(int), 0, Ww - 1), np.clip(mp[:, 1].astype(int), 0, Hh - 1)
    editable = face[my, mx] & np.array([o.layer == "foreground" for o in scene.objects], bool)
    pr = copy(preset)
    pr.optimization = {**preset.optimization, **{k: v for k, v in fp.items() if k in ("tile", "residual_threshold", "scales", "scale_weights")}}
    loc = dict(target, active=face)
    res = optimize_scene(scene, loc, pr, atlas, budget=dict(editable=editable, iterations=int(fp.get("iterations", 12)),
                                                              seconds=float(fp.get("seconds", 120))),
                         cancel=cancel, seed=int(seeds["optimizer"]) + 1, log=log)
    if res["termination"] == "cancelled":
        raise InterruptedError("optimisation cancelled; no completed scene was produced")
    log(f"face pass: {res['termination']}, {len(res['scene'].objects)} figures")
    return res["scene"], res
