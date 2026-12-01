# Stage 9 (desktop application) and Stage 10 (butterflies, pin nails)

## Stage 9: PySide6 application. Status: PASSED (offscreen smoke test, automated)

```bash
.venv/bin/python -m crowd_art.ui.app [image]                              # interactive
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/stage9_ui_smoke.py --out evidence/stage9
```

**Features** (`crowd_art/ui/app.py`, a thin adapter over `crowd_art.pipeline`; there is no second renderer):

- image import with EXIF orientation
- Original, Analysis/masks, and Artwork tabs with zoom and pan. Scroll or pinch zooms, proportional to the gesture and clamped between half of fit-to-window and 40×. Double-click or ⌘0 fits to the window; ⌘1 shows actual size; ⌘= and ⌘- zoom in and out (View menu).
- gamma slider (0.30–3.00) with numeric readout and **Reset**
- style dropdown: people, butterflies, pin nails. Styles without built assets show as disabled.
- density, motif size, and contrast controls
- accent on/off
- render-optimise toggle
- seed and **Shuffle**
- mask editor: add or erase on the subject and accent masks, with a brush size. Edits are saved as `manual:` overrides in a sidecar, and derived regions follow the subject edit.
- progress and Cancel
- project save and open; open verifies the scene hash
- PNG and TIFF export with long edge and DPI settings

**Job model**

- Each request snapshots the source, settings, and mask edits into a `job_snapshot.json` with a generation id.
- A single worker thread runs one job at a time.
- Results whose generation is not the latest are **discarded**.
- A failed or cancelled job leaves the previous artwork in place and says so.
- Export always re-renders the *completed* project's saved scene (tiled), never a regenerated one.

**Smoke test results** (`evidence/stage9/ui_smoke_report.json`)

- Two rapid requests were made: generation 1, then a gamma change and generation 2. Both workers finished, and **only gen 2 was displayed** (`stale_dropped: true`, displayed γ = 1.3).
- PNG and TIFF exports at 2400×3000 took 5.5 s and 4.6 s and carry the same scene hash as the display.
- The project reopened correctly.
- Window screenshots: `ui_window_artwork_tab.png`, `ui_window_analysis_tab.png`.

**Not done**

- Movable lighting is deliberately absent. Correct relighting needs a re-rendered atlas per light, so the approved light stays fixed.
- There is no print-size field beyond DPI.
- There is no installer bundle. The app runs from the venv.

## Stage 10: other motif families. Status: IMPLEMENTED; quality is unreviewed beyond the agent's own inspection

**Models** (`blender_assets/motif_models.py`). Both families use the same atlas pipeline and the same five material slots.

- **Butterflies.** 3 wing shapes (swallowtail with tails, round, narrow) × 3 poses (wing dihedral 4°, 12°, 32°) × 8 world headings = 72 assets. Each has fore and hind wings, a dark margin band, spot patterns, a body, and antennae.
- **Pin nails.** 3 heads (round dome, flat, small) × 3 protrusions (tall, mid, short, with 0–5° tilt) × 4 headings = 36 assets. The shade pass uses a **metallic** material (metallic 1, roughness 0.32) to get specular heads.

**Palettes, sizes, and spacing.** Each family has its own palettes (`crowd_art/style/palettes.py: BUTTERFLY_GROUPS, NAIL_GROUPS`, embedded in the presets), motif sizes, footprint spacing (nails 0.38·h, since they cannot overlap; butterflies 0.22·h), and scatter budget.

**Shared with people.** Tone curves are shared with `people_v3_frozen` (`crowd_art/style/presets/{butterflies,pin_nails}_v1.json`).

**Coverage lookups.** Each family has its **own measured** lookup (`crowd_art/style/calibration/coverage_{butterflies,pin_nails}_atlas_v1.json`, curves in `evidence/stage10/coverage_*/`). The people lookup is not reused.

| group floor (darkest T/paper) | people | butterflies | pin nails |
|---|---|---|---|
| hair/dark | 0.17 / 0.20 | 0.02 / 0.09 | 0.15 / 0.16 |
| warm face | 0.43 | 0.54 | 0.35 |
| light garment | 0.49 | 0.88 | 0.54 |

**Results** (`evidence/stage10/{butterflies,pin_nails}/pair_01/artwork.png`):

- **Butterflies:** 4,435 motifs, 51 s. Warm wings build the face, dark wings the hair and jacket, white wings the shirt, red wings the tie. The first render's fringe butterflies were too big and dense; the butterfly scatter budget and size were reduced afterwards (not yet re-rendered for this document).
- **Pin nails:** domed metallic heads with dark shanks and one shared light. Eyes, brows, and beard are legible.

Style switching invalidates caches: the active atlas is cached per path (one at a time); scenes and projects record the atlas hash; export refuses a mismatched preset or atlas.

**Limits**

- No reference artwork exists for butterflies or nails, so their quality is unvalidated.
- The butterfly wings are flat-shaded procedural shapes.
- Nail heads at under 4 px read as dots.
