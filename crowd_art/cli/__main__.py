"""Command line interface (offline).

  python -m crowd_art.cli verify-references
  python -m crowd_art.cli pack-atlas RENDER_DIR OUT_BASENAME --atlas-id ID [--elevation 55]
  python -m crowd_art.cli run SOURCE OUT_DIR [--gamma 1.0 --density 1.0 --size 1.0 --contrast 1.0 --sharpness 1.0
                                             --seed N --no-accent --no-optimize --annotations JSON
                                             --preset P --atlas A --lut L --style people
                                             --segmenter auto|classical]
  python -m crowd_art.cli export PROJECT_JSON OUT_FILE --long 6400 [--format png|tiff --tile 1024]
  python -m crowd_art.cli animate PROJECT_JSON OUT.mp4 [--long 1350 --fps 30 --gather 5 --order random
                                                       --hold-start 0.6 --hold-end 1.6 --swirl 0.35 --seed 7]
  python -m crowd_art.cli correct PROJECT_JSON --kind darker|lighter|detail|smoother|redraw|fill|remove
                                             [--amount 1|2|3] --circle X Y R [--circle ...] [--line X0 Y0 X1 Y1 R]
                                             (canvas units: longest canvas edge = 1.0)
  python -m crowd_art.cli correct PROJECT_JSON --undo | --redo | --history
  python -m crowd_art.cli render-scene SCENE_JSON PRESET ATLAS OUT_PNG --long 1402 [--ids]
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from .. import PROJECT_ROOT

STYLES = {
    "people_v3": dict(preset="crowd_art/style/presets/people_v3_frozen.json", atlas="assets_runtime/people_atlas_v1",
                      lut="crowd_art/style/calibration/coverage_people_atlas_v1.json"),
    "people_v4": dict(preset="crowd_art/style/presets/people_v4_frozen.json", atlas="assets_runtime/people_atlas_v1",
                      lut="crowd_art/style/calibration/coverage_people_atlas_v1_v4.json"),
    "people_v5": dict(preset="crowd_art/style/presets/people_v5_frozen.json", atlas="assets_runtime/people_atlas_v2",
                      lut="crowd_art/style/calibration/coverage_people_atlas_v2_v5.json"),
    "people_v5_1": dict(preset="crowd_art/style/presets/people_v5_1_frozen.json", atlas="assets_runtime/people_atlas_v2",
                        lut="crowd_art/style/calibration/coverage_people_atlas_v2_v5.json"),
    "people_v6": dict(preset="crowd_art/style/presets/people_v6_frozen.json", atlas="assets_runtime/people_atlas_v2",
                      lut="crowd_art/style/calibration/coverage_people_atlas_v2_v6.json"),
    "people_v7": dict(preset="crowd_art/style/presets/people_v7_frozen.json", atlas="assets_runtime/people_atlas_v2",
                      lut="crowd_art/style/calibration/coverage_people_atlas_v2_v7.json"),
    "people": dict(preset="crowd_art/style/presets/people_v8_frozen.json", atlas="assets_runtime/people_atlas_v2",
                   lut="crowd_art/style/calibration/coverage_people_atlas_v2_v7.json"),
    "butterflies_v1": dict(preset="crowd_art/style/presets/butterflies_v1.json", atlas="assets_runtime/butterflies_atlas_v1",
                           lut="crowd_art/style/calibration/coverage_butterflies_atlas_v1.json"),
    "pin_nails_v1": dict(preset="crowd_art/style/presets/pin_nails_v1.json", atlas="assets_runtime/pin_nails_atlas_v1",
                         lut="crowd_art/style/calibration/coverage_pin_nails_atlas_v1.json"),
    "butterflies": dict(preset="crowd_art/style/presets/butterflies_v2_frozen.json", atlas="assets_runtime/butterflies_atlas_v2",
                        lut="crowd_art/style/calibration/coverage_butterflies_atlas_v2.json"),
    "pin_nails": dict(preset="crowd_art/style/presets/pin_nails_v2_frozen.json", atlas="assets_runtime/pin_nails_atlas_v2",
                      lut="crowd_art/style/calibration/coverage_pin_nails_atlas_v2.json"),
    # Stage 23 aerial crowd drawing: no tone target, so no coverage LUT (the path is never read)
    "aerial": dict(preset="crowd_art/style/presets/aerial_v5_frozen.json", atlas="assets_runtime/aerial_atlas_v1",
                   lut="crowd_art/style/calibration/coverage_people_atlas_v2_v7.json"),
}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="crowd_art")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify-references")
    p = sub.add_parser("pack-atlas")
    p.add_argument("render_dir")
    p.add_argument("out")
    p.add_argument("--atlas-id", required=True)
    p.add_argument("--elevation", type=float, default=None)
    p = sub.add_parser("run")
    p.add_argument("source")
    p.add_argument("out_dir")
    for k, d in (("gamma", 1.0), ("density", 1.0), ("size", 1.0), ("contrast", 1.0), ("sharpness", 1.0)):
        p.add_argument(f"--{k}", type=float, default=d)
    p.add_argument("--seed", type=int, default=104729)
    p.add_argument("--no-accent", action="store_true")
    p.add_argument("--no-optimize", action="store_true")
    p.add_argument("--opt-iterations", type=int, default=None)
    p.add_argument("--opt-reference", action="store_true",
                   help="original (slower) optimiser loss evaluation; reproduces scenes made before Stage 15")
    p.add_argument("--annotations", default=None)
    p.add_argument("--style", default="people", choices=sorted(STYLES))
    p.add_argument("--preset", default=None)
    p.add_argument("--atlas", default=None)
    p.add_argument("--lut", default=None)
    p.add_argument("--preview-long", type=int, default=1402)
    p.add_argument("--caption", default=None, help="a name or date written with the motifs (paper band)")
    p.add_argument("--caption-position", default="bottom", choices=["top", "bottom"])
    p.add_argument("--caption-size", type=float, default=0.05, help="letter height, fraction of the canvas")
    p.add_argument("--frame", default=None, metavar="X0,Y0,W,H",
                   help="your own framing instead of the automatic one: the photo rectangle to show, as fractions "
                        "of the photo's width and height (may reach past the photo), e.g. 0.1,0.05,0.8,0.8")
    p.add_argument("--segmenter", default="auto", choices=["auto", "classical"],
                   help="auto: local segmentation models when installed; classical: GrabCut masks")
    p = sub.add_parser("export")
    p.add_argument("project")
    p.add_argument("out")
    p.add_argument("--long", type=int, required=True)
    p.add_argument("--format", default="png", choices=["png", "tiff"])
    p.add_argument("--tile", type=int, default=1024)
    p.add_argument("--dpi", type=int, default=300)
    p = sub.add_parser("mockup", help="the artwork in a matted frame on a wall (for showing / selling)")
    p.add_argument("project")
    p.add_argument("out")
    p.add_argument("--frame", default="black", choices=["black", "oak", "walnut", "white"])
    p.add_argument("--wall", default="warm", choices=["warm", "grey", "sage", "night"])
    p.add_argument("--size", type=int, nargs=2, default=[2400, 1800], metavar=("W", "H"))
    p = sub.add_parser("animate", help="video of the figures walking in from scattered positions")
    p.add_argument("project")
    p.add_argument("out")
    p.add_argument("--long", type=int, default=1350)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--gather", type=float, default=5.0, help="seconds from first departure to last arrival")
    p.add_argument("--hold-start", type=float, default=0.6)
    p.add_argument("--hold-end", type=float, default=1.6)
    p.add_argument("--order", default="random", choices=["random", "center_out", "outside_in", "top_down"])
    p.add_argument("--motion", default="auto", choices=["auto", "walk", "flutter", "drop", "glide"],
                   help="auto: people walk in, butterflies flutter in, nails drop in")
    p.add_argument("--film", default="gather", choices=["gather", "reveal"],
                   help="gather: motifs travel in and form the portrait; reveal: the camera pulls back from the eyes")
    p.add_argument("--vertical", action="store_true", help="9:16 video for social media (paper margins)")
    p.add_argument("--swirl", type=float, default=0.35)
    p.add_argument("--seed", type=int, default=7)
    p = sub.add_parser("correct", help="fix an area of a saved artwork in place (with undo/redo)")
    p.add_argument("project")
    p.add_argument("--kind", choices=["darker", "lighter", "detail", "smoother", "redraw", "fill", "remove"])
    p.add_argument("--amount", type=int, default=2, choices=[1, 2, 3])
    p.add_argument("--circle", type=float, nargs=3, action="append", default=[], metavar=("X", "Y", "R"))
    p.add_argument("--line", type=float, nargs=5, action="append", default=[], metavar=("X0", "Y0", "X1", "Y1", "R"))
    p.add_argument("--undo", action="store_true")
    p.add_argument("--redo", action="store_true")
    p.add_argument("--history", action="store_true")
    p = sub.add_parser("render-scene")
    p.add_argument("scene")
    p.add_argument("preset")
    p.add_argument("atlas")
    p.add_argument("out")
    p.add_argument("--long", type=int, default=1402)
    p.add_argument("--ids", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "verify-references":
        return subprocess.call([sys.executable, str(PROJECT_ROOT / "tools/verify_references.py")])
    if a.cmd == "pack-atlas":
        from ..assets.atlas import pack_atlas
        h = pack_atlas(a.render_dir, a.out, a.atlas_id, elevation=a.elevation)
        print("atlas hash", h)
        return 0
    if a.cmd == "run":
        from ..pipeline import run_project
        st = STYLES[a.style]
        settings = dict(gamma=a.gamma, density=a.density, size=a.size, contrast=a.contrast, sharpness=a.sharpness, seed=a.seed,
                        accent=not a.no_accent, optimize=not a.no_optimize, opt_iterations=a.opt_iterations,
                        preview_long=a.preview_long, style=a.style, segmenter=a.segmenter, opt_reference=a.opt_reference)
        if a.caption:
            settings["caption"] = dict(text=a.caption, position=a.caption_position, size=a.caption_size)
        if a.frame:
            r = [float(v) for v in a.frame.split(",")]
            if len(r) != 4 or r[2] <= 0 or r[3] <= 0:
                raise SystemExit("--frame needs X0,Y0,W,H with W and H above 0")
            settings["frame"] = dict(rect=r)
        run_project(a.source, a.out_dir, settings, a.preset or str(PROJECT_ROOT / st["preset"]),
                    a.atlas or str(PROJECT_ROOT / st["atlas"]), a.lut or str(PROJECT_ROOT / st["lut"]), a.annotations)
        return 0
    if a.cmd == "export":
        from ..pipeline import export_project
        r = export_project(a.project, a.out, a.long, a.format, a.tile, a.dpi)
        print(json.dumps(r))
        return 0
    if a.cmd == "mockup":
        from ..pipeline import _checked_project
        from ..rendering.compositor import render_scene
        from ..rendering.mockup import mockup
        from PIL import Image
        proj, scene, preset, atlas = _checked_project(a.project)
        art = render_scene(scene, preset, atlas, int(0.62 * a.size[1] * 1.6))["srgb8"]
        Image.fromarray(mockup(art, a.frame, a.wall, tuple(a.size))).save(a.out)
        print(json.dumps(dict(path=a.out, frame=a.frame, wall=a.wall, size=a.size)))
        return 0
    if a.cmd == "animate":
        from ..pipeline import animate_project
        params = dict(fps=a.fps, gather=a.gather, hold_start=a.hold_start, hold_end=a.hold_end, order=a.order,
                      swirl=a.swirl, seed=a.seed, motion=a.motion, film=a.film, vertical=a.vertical)

        def progress(k, n):
            if k == n or k % 30 == 0:
                print(f"frame {k}/{n}", flush=True)
        r = animate_project(a.project, a.out, a.long, params, progress=progress, log=print)
        print(json.dumps(r))
        return 0
    if a.cmd == "correct":
        from .. import editing
        if a.undo or a.redo:
            r = editing.undo(a.project) if a.undo else editing.redo(a.project)
            print(json.dumps(r if r is not None else {"result": f"nothing to {'undo' if a.undo else 'redo'}"}))
            return 0
        if a.history:
            print(json.dumps(editing.history(a.project), indent=1))
            return 0
        if not a.kind or not (a.circle or a.line):
            ap.error("correct needs --kind and at least one --circle or --line (or --undo / --redo / --history)")
        strokes = [[x, y, x, y, r, 1] for x, y, r in a.circle] + [[*ln, 1] for ln in a.line]
        print(json.dumps(editing.apply_correction(a.project, dict(kind=a.kind, amount=a.amount, strokes=strokes))))
        return 0
    if a.cmd == "render-scene":
        from ..assets.atlas import Atlas
        from ..io.images import save_png
        from ..rendering.compositor import render_scene, ids_to_color
        from ..schemas import PlacementScene, StylePreset
        sc = PlacementScene.load(a.scene)
        r = render_scene(sc, StylePreset.load(a.preset), Atlas(a.atlas), a.long, want_ids=a.ids)
        save_png(r["srgb8"], a.out)
        if a.ids:
            save_png(ids_to_color(r["ids"]), str(Path(a.out).with_suffix("")) + "_ids.png")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
