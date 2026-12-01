# Crowd Art offline renderer: quickstart

Everything runs locally. The runtime uses no network, API key, cloud service, or generative or neural model (verified in `docs/STAGE_11.md`).

## Install (once, online)

```bash
cd Crowd_Art_Offline_Build_Kit
uv venv --python 3.11 .venv            # or: python3.11 -m venv .venv
uv pip install --python .venv/bin/python -r requirements.lock   # exact versions used here
```

Runtime assets ship in `assets_runtime/` (about 14 MB). Blender is needed **only** to rebuild assets (`docs/STAGE_1_2.md`).

Optional, for precise subject outlines (recommended): `python3 tools/fetch_models.py` downloads two local segmentation models (943 MB; MIT and Apache-2.0) once at install time. Without them, analysis uses the classical GrabCut masks automatically (`docs/STAGE_13_SEGMENTATION.md`).

## Use

```bash
# Desktop app
.venv/bin/python -m crowd_art.ui.app path/to/photo.jpg

# Command line: photo -> project folder (artwork.png, scene.json, project.json, debug passes)
.venv/bin/python -m crowd_art.cli run path/to/photo.jpg out/my_portrait \
    [--style people|people_v6|people_v5_1|people_v5|people_v4|people_v3|butterflies|pin_nails] [--segmenter auto|classical] [--gamma 1.0] [--density 1.0] [--size 1.0] \
    [--contrast 1.0] [--seed 104729] [--no-accent] [--no-optimize] [--annotations sidecar.json]

# Large export from the SAVED scene (tiled; never regenerates the scene)
.venv/bin/python -m crowd_art.cli export out/my_portrait/project.json out/big.png --long 6400
.venv/bin/python -m crowd_art.cli export out/my_portrait/project.json out/big.tif --long 6400 --format tiff --dpi 300

# Animation: the figures start scattered and walk in to form the artwork (MP4, from the SAVED scene)
.venv/bin/python -m crowd_art.cli animate out/my_portrait/project.json out/assembly.mp4 \
    [--long 1350] [--fps 30] [--gather 5] [--order random|center_out|outside_in] [--seed 7]

# Correct an area of a saved artwork in place (canvas units: longest edge = 1.0), with undo / redo
.venv/bin/python -m crowd_art.cli correct out/my_portrait/project.json --kind darker --amount 2 --circle 0.32 0.45 0.02
.venv/bin/python -m crowd_art.cli correct out/my_portrait/project.json --undo     # or --redo, --history
```

**The desktop app (Stage 20, `docs/STAGE_20_UI.md`).**
- Drop a photo (or a saved `project.json`) on the window, or press ⌘O. The left panel makes the portrait: pick a **Style** card (People, Butterflies, Pin nails; older versions under *Earlier versions*), adjust **Tone** (Brightness = gamma, Contrast, Density, Motif size), **Finish** (*Fine finish* = render-optimise; *Keep the colour accent*; *Variation* = seed, the die shuffles it), an optional **Caption** (a name or date written with the motifs, top or bottom), and **Masks**. Then press **Create portrait** (⌘R).
- The header switches between **Photo · Masks · Artwork · Film · Mockup** (⌥⌘1–5). On the Artwork view, **Compare** (C) lays the photo under a draggable divider.
- The right panel works with the result: **Refine an area**, **Film**, **Export** (PNG/TIFF, project, gallery mockup).
- Light and dark themes follow macOS; ⌥⌘T or **View → Appearance** overrides. ⌘/ shows every shortcut.

**Fixing a part that looks wrong (app, Stage 17).**
1. In the Artwork view, press **Select area** (or S) and paint over the part. Option-drag erases, right-drag pans, and scrolling zooms. Zoom in for small features.
2. Pick a **Fix**: Darker, Lighter, Sharper (more detail), Smoother (less busy), Redraw (new figures), Fill in (add figures) or Remove (blank paper). Hover a fix for its full description.
3. Pick an **Amount** (Slight, Medium or Strong) and press **Apply correction** (⌘↩).

Only that area is redone, in about 6–10 s. Nothing outside it changes. Undo and redo are ⌘Z and ⇧⌘Z.

Corrections stay with the project, and **Create portrait** keeps them when you change settings. A redraw is not kept, because it is a reshuffle of one layout. An opened project is corrected in a working copy, so use **Save project…** (⌘S) to keep the changes. See `docs/STAGE_17_CORRECTIONS.md`.

Zooming in on the Artwork view re-renders the visible area from the scene at screen resolution, so the figures stay sharp (Stage 15). `--opt-reference` reproduces scenes made before Stage 15 exactly.

**Film.** In the right panel choose **Gather** (the motifs travel in; *Motion*: natural for the style, walk, flutter, drop or glide; *Order*: random, centre first, edges first, top to bottom) or **Reveal** (the camera pulls back from the eyes), then **Play film** (Space). **Export video…** (⌥⌘E) writes an MP4. See `docs/STAGE_14_ANIMATION.md`.

**Gallery mockup.** Export panel → *Gallery mockup*: choose a frame and a wall, **Preview** opens the Mockup view, **Save mockup…** writes a 2400 × 1800 PNG.

Gamma: values above 1 brighten, values below 1 darken, and 1 is neutral.

Each run takes about 1–3 minutes on an M4 with optimisation, or about 30 s with `--no-optimize`.

## Optional manual overrides (sidecar JSON)

```json
{"provenance": "manual:your-name",
 "points": {"eye_left": [x, y], "eye_right": [x, y]},
 "masks_source": {"subject": "subject_mask.png", "accent": "tie_mask.png"}}
```

- Points are in source pixels.
- Masks are white-on-black PNGs in source pixels. Use `masks_canvas` for canvas-raster masks.
- Overrides are recorded as `manual:*` in `project.json`.

## Checks

```bash
python3 tools/verify_references.py         # reference hashes
.venv/bin/python -m pytest -q tests         # technical gates (33)
tools/offline_check.sh                      # whole workflow with the network blocked by the macOS sandbox
```

## Where things are

| Path | Contents |
|---|---|
| `crowd_art/` | headless core: `analysis/`, `sampling/`, `optimization/`, `rendering/`, `assets/`, `style/`, `evaluation/`, `cli/`, `ui/`, `pipeline.py`, `schemas.py` |
| `crowd_art/style/presets/people_v5_1_frozen.json` | default people style (v5.1 = v5 + photo-edge fade; `docs/STAGE_12_USER_REVIEW.md`, `docs/STAGE_13_SEGMENTATION.md`); v5 = `--style people_v5`; v4 = `--style people_v4`; v3 = the held-out-evaluated version, `--style people_v3`; also the butterflies and pin-nails presets |
| `blender_assets/` | procedural model code and atlas build scripts (build time only) |
| `tools/` | stage tools: measurement, calibration, fit, freeze, evaluation, offline check |
| `evidence/stageN/` | images, close-ups, JSON measurements for each stage |
| `docs/STATUS.md` | stage status table, results, failures, next steps |
| `benchmarks/` | calibration, development, and held-out manifests (public-domain NASA portraits) |
