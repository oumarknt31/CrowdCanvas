"""Correct an area of a finished artwork, with undo / redo (see analysis/corrections.py).

apply_correction(project.json, correction):
  1. rebuild the tone target from the project's saved analysis with all corrections so far
     plus the new one (bit-identical to the original target when there are none);
  2. take out the subject figures whose visual mass lies in the painted area (for "remove"
     and "fill": every figure there, fringe walkers included);
  3. place new figures in the area only (same seeded placement as a full run, restricted to
     the area), kept clear of the figures that stay;
  4. render-optimise only the new figures, scored only inside the area; every other figure
     is fixed, so nothing outside the area changes. The blurred loss sees the neighbours,
     so the patch blends into its surroundings;
  5. save the new scene as an edit step and make it the project's scene.

History (in the project folder):
  edits/history.json  {"pointer": k, "steps": [correction, ...], "scenes": [file, ...], "hashes": [...]}
  scenes[0] is the scene before any correction ("scene.json", never modified); step k's
  result is edits/scene_00k.json. project.json names the current scene, its hash and, in
  settings["corrections"], the corrections in effect, so a full re-render with any settings
  keeps them (except "redraw", which is a new random draw and has no meaning in a new layout).
Undo / redo move the pointer; a new correction after an undo drops the steps after it.
"""
from __future__ import annotations

import json
import os
import time
from copy import copy
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from .analysis.corrections import KINDS, normalize, rasterize
from .analysis.source import load_analysis
from .analysis.target import make_target
from .io.images import save_png
from .optimization.optimizer import optimize_scene
from .pipeline import _checked_project, seeds_from
from .rendering.compositor import ids_to_color, render_scene
from .sampling.placement import CoverageLUT, initialize_scene
from .schemas import PlacementScene

STEP_SEED = 7919                       # seed offset per edit step (a repeated redraw draws anew)


def _write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    os.replace(tmp, path)              # atomic: project.json always names a complete scene


def history(project_path):
    """The project's edit history (a fresh one, not yet saved, when there is none)."""
    d = Path(project_path).parent
    p = d / "edits/history.json"
    if p.exists():
        return json.loads(p.read_text())
    proj = json.loads(Path(project_path).read_text())
    return dict(pointer=0, steps=[], scenes=[proj["scene"]], hashes=[proj["scene_hash"]])


def _mass_points(scene, atlas):
    xy, h = scene.arrays()
    off = np.array([atlas.mass_offset(o.asset_id) for o in scene.objects], np.float64).reshape(-1, 2)
    return xy + off * h[:, None]


def _render_preview(d, scene, preset, atlas, preview_long):
    r = render_scene(scene, preset, atlas, preview_long, want_ids=True)
    save_png(r["srgb8"], d / "artwork.png")
    save_png(ids_to_color(r["ids"]), d / "debug_object_ids.png")
    return r


def _switch(project_path, proj, hist, scene, preset, atlas, timing=None):
    """Make hist's pointer scene the project's scene: preview, history and project.json."""
    d = Path(project_path).parent
    k = hist["pointer"]
    t = time.time()
    _render_preview(d, scene, preset, atlas, proj["settings"].get("preview_long", 1402))
    (d / "edits").mkdir(exist_ok=True)
    _write_json(d / "edits/history.json", hist)
    proj = dict(proj, scene=hist["scenes"][k], scene_hash=hist["hashes"][k], n_figures=len(scene.objects))
    proj["settings"] = dict(proj["settings"], corrections=hist["steps"][:k])
    proj["edits"] = dict(applied=k, available=len(hist["steps"]), history="edits/history.json")
    if timing is not None:
        proj["last_correction_timing"] = dict(timing, render_preview_s=time.time() - t)
    _write_json(project_path, proj)
    return proj


def apply_correction(project_path, corr, log=print, cancel=None):
    """Apply one correction to a saved project in place. Returns a summary dict."""
    t0 = time.time()
    project_path = Path(project_path)
    d = project_path.parent
    corr = normalize(corr)
    proj, scene, preset, atlas = _checked_project(project_path)
    hist = history(project_path)
    if hist["hashes"][hist["pointer"]] != proj["scene_hash"]:
        raise ValueError("the edit history does not match the project's scene")
    k = hist["pointer"] + 1
    steps = hist["steps"][:k - 1] + [corr]
    settings = dict(proj["settings"], corrections=steps)
    sa, fields = load_analysis(d / "analysis")
    if (preset.placement or {}).get("engine") == "aerial":
        return _aerial_correction(project_path, proj, scene, preset, atlas, hist, k, steps, corr, settings, sa, fields,
                                  log, t0)
    target = make_target(sa, fields, preset, settings)
    Ww, Hh = target["raster_size"]
    A = max(Ww, Hh)
    area = rasterize(corr["strokes"], Ww, Hh)
    if not area.any():
        raise ValueError("the selected area is empty")
    # 2. figures whose visual mass lies in the area
    mp = _mass_points(scene, atlas) * A
    mx, my = np.floor(mp[:, 0]).astype(int), np.floor(mp[:, 1]).astype(int)
    ok = (mx >= 0) & (mx < Ww) & (my >= 0) & (my < Hh)
    inside = np.zeros(len(scene.objects), bool)
    inside[ok] = area[my[ok], mx[ok]]
    fg = np.array([o.layer == "foreground" for o in scene.objects], bool)
    drop = inside & (fg | (corr["kind"] in ("remove", "fill")))
    kept = [o for o, dd in zip(scene.objects, drop) if not dd]
    log(f"correction {k}: {KINDS[corr['kind']]}, {int(drop.sum())} figures taken out")
    # 3. new figures in the area only
    new = []
    t = time.time()
    loc = dict(target, active=target["active"] & area)
    seeds = seeds_from(int(proj["seeds"]["layout"]) + STEP_SEED * k)
    if corr["kind"] != "remove" and loc["active"].any():
        lut = CoverageLUT(json.loads(Path(proj["lut"]).read_text()))
        new = initialize_scene(loc, preset, atlas, lut, seeds, ext=scene.extent, scatter=False).objects
        stay = [o for o in kept if o.layer == "foreground"]
        if new and stay:
            tree = cKDTree(np.array([o.anchor_xy for o in stay]))
            min_sep = preset.placement.get("min_sep", 0.18)
            new = [o for o in new if not tree.query_ball_point(o.anchor_xy, min_sep * o.projected_height)]
    placement_s = time.time() - t
    objs = kept + new
    for i, o in enumerate(objs):
        o.instance_id = i + 1
    out = copy(scene)
    out.objects = objs
    # 4. optimise the new figures only, scored only inside the area
    term, opt_s = "not_optimised", 0.0
    if new and settings.get("optimize", True):
        t = time.time()
        editable = np.r_[np.zeros(len(kept), bool), np.ones(len(new), bool)]
        res = optimize_scene(out, loc, preset, atlas, budget=dict(editable=editable, seconds=90),
                             cancel=cancel, seed=int(seeds["optimizer"]), log=log)
        if res["termination"] == "cancelled":
            raise InterruptedError("correction cancelled; the artwork is unchanged")
        out, term, opt_s = res["scene"], res["termination"], time.time() - t
    n_new = len(out.objects) - len(kept)
    out.provenance = dict(scene.provenance, corrections=k,
                          last_correction=dict(kind=corr["kind"], amount=corr["amount"], removed=int(drop.sum()),
                                               added=int(n_new), optimiser=term))
    # 5. save as edit step k
    (d / "edits").mkdir(exist_ok=True)
    name = f"edits/scene_{k:03d}.json"
    out.save(d / name)
    out = PlacementScene.from_dict(out.to_dict())     # render exactly what was saved
    hist = dict(pointer=k, steps=steps, scenes=hist["scenes"][:k] + [name],
                hashes=hist["hashes"][:k] + [out.canonical_hash()])
    timing = dict(placement_s=placement_s, optimization_s=opt_s, before_render_s=time.time() - t0)
    _switch(project_path, proj, hist, out, preset, atlas, timing)
    s = dict(step=k, kind=corr["kind"], removed=int(drop.sum()), added=int(n_new), n_figures=len(out.objects),
             seconds=time.time() - t0, optimiser=term, area_bbox=_bbox(area, A))
    log(f"correction {k} done: -{s['removed']} +{s['added']} figures in {s['seconds']:.1f}s")
    return s


def _aerial_correction(project_path, proj, scene, preset, atlas, hist, k, steps, corr, settings, sa, fields, log, t0):
    """Aerial-crowd style (Stage 23): edit the drawing crowd inside the area; no tone target, no optimiser."""
    from .sampling.aerial import correct_area
    d = project_path.parent
    drawing = dict(np.load(d / "analysis/drawing.npz"))
    Hh, Ww = drawing["D"].shape
    A = max(Ww, Hh)
    area = rasterize(corr["strokes"], Ww, Hh)
    if not area.any():
        raise ValueError("the selected area is empty")
    seeds = seeds_from(int(proj["seeds"]["layout"]) + STEP_SEED * k)
    objs, n_rm, n_add = correct_area(scene, preset, atlas, sa, fields, drawing, area, corr, settings, seeds, log=log)
    out = copy(scene)
    out.objects = objs
    out.provenance = dict(scene.provenance, corrections=k,
                          last_correction=dict(kind=corr["kind"], amount=corr["amount"], removed=n_rm, added=n_add,
                                               optimiser="not_used_aerial"))
    (d / "edits").mkdir(exist_ok=True)
    name = f"edits/scene_{k:03d}.json"
    out.save(d / name)
    out = PlacementScene.from_dict(out.to_dict())
    hist = dict(pointer=k, steps=steps, scenes=hist["scenes"][:k] + [name],
                hashes=hist["hashes"][:k] + [out.canonical_hash()])
    timing = dict(placement_s=time.time() - t0, optimization_s=0.0, before_render_s=time.time() - t0)
    _switch(project_path, proj, hist, out, preset, atlas, timing)
    s = dict(step=k, kind=corr["kind"], removed=n_rm, added=n_add, n_figures=len(out.objects),
             seconds=time.time() - t0, optimiser="not_used_aerial", area_bbox=_bbox(area, A))
    log(f"correction {k} done: -{n_rm} +{n_add} figures in {s['seconds']:.1f}s")
    return s


def _bbox(area, A):
    ys, xs = np.nonzero(area)
    return [float(xs.min()) / A, float(ys.min()) / A, float(xs.max() + 1) / A, float(ys.max() + 1) / A]


def _step(project_path, delta):
    project_path = Path(project_path)
    proj, scene, preset, atlas = _checked_project(project_path)
    hist = history(project_path)
    k = hist["pointer"] + delta
    if not 0 <= k <= len(hist["steps"]):
        return None
    sc = PlacementScene.load(project_path.parent / hist["scenes"][k])
    if sc.canonical_hash() != hist["hashes"][k]:
        raise ValueError(f"edit step {k} scene file does not match its recorded hash")
    hist = dict(hist, pointer=k)
    _switch(project_path, proj, hist, sc, preset, atlas)
    return dict(step=k, available=len(hist["steps"]), n_figures=len(sc.objects))


def undo(project_path):
    """Go back one correction. None when there is nothing to undo."""
    return _step(project_path, -1)


def redo(project_path):
    """Re-apply the next undone correction. None when there is nothing to redo."""
    return _step(project_path, +1)


def circle_stroke(x, y, r):
    """A single dab of the brush (canvas units)."""
    return [x, y, x, y, r, 1]
