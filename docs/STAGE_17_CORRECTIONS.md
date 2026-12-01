# Stage 17: correct an area of the artwork

Status: **done (app + CLI).** The user asked (2026-11-11): "add a feature where the user can point out a part to correct if there is a mistake somewhere on the art style … choose the best approach for correcting."

## Approach

A mistake in this style is almost always local: an eye too soft, a cheek too pale, a false dark line, a missed bit of hair, or a stray walker. Re-rendering the whole portrait to fix one spot is slow (about 45 s) and reshuffles every figure. So the user **paints the area** and picks **what is wrong with it**. Only the figures in that area are taken out and placed again, from a tone target edited the same way the photo would have been.

- **Kept fixed:** every figure outside the area.
- **Optimised:** the new figures, scored only inside the area. The blurred loss sees the neighbours, so the patch blends into its surroundings.

| Fix | What changes inside the area (feathered inward at its edge) |
|---|---|
| Darker / Lighter | Target tone shifted by 6 / 12 / 20 L\* for slight / medium / strong, so steps are even in highlights and shadows. The tonal mixture, palette groups and densities follow. Lighter also lifts ink lines. |
| More detail (sharper) | Local contrast in L\* ×1.35 / 1.7 / 2.05, figures 10 / 20 / 30 % smaller, higher importance, and a lower dark-line threshold (more ink lines). |
| Smoother (less busy) | Local contrast ×0.75 / 0.5 / 0.25 and no ink lines. |
| Redraw (new figures) | Target unchanged; a fresh seeded arrangement. Applying it again draws another one. |
| Fill in (add figures) | Paper becomes subject. The palette group comes from the nearest subject pixel; tone and density come from that group's subject around the area. Thins out toward the free edge; fringe walkers inside are taken out. |
| Remove figures | Blank paper: every figure in the area goes, fringe walkers included. |

## Where the code is

- **`crowd_art/analysis/corrections.py`**
  - The correction record: `{kind, amount, strokes}`. Strokes are brush segments in canvas units, so a correction is resolution independent.
  - `rasterize` / `draw_strokes`: the app's selection preview uses the same function, so what you see selected is exactly what is edited.
  - The inward feather, and `Edits`, which feeds `make_target`.
- **`make_target` hooks:** tone edits enter where each region's tone is formed (face before tone bands / ink / mixture; hair; clothing; accent). Fill/remove act on `active`, and size and importance are scaled.
  - With no corrections, the target is **bit-identical** to before (checked on pair_01 and in tests).
- **`crowd_art/editing.py`:** `apply_correction`, `undo`, `redo`, `history`.
  - The target is rebuilt from the project's saved analysis (`analysis.source.load_analysis`, exact).
  - Placement is restricted to the area (`initialize_scene(..., scatter=False)`), kept clear of the figures that stay.
  - The optimiser takes `budget["editable"]`: other figures are fixed and moved figures must stay in the area.
- **History:** `edits/history.json` plus `edits/scene_00k.json` per step.
  - `project.json` names the current scene and its hash, and lists the corrections in effect in `settings["corrections"]`. It is replaced atomically.
  - The original `scene.json` is never modified.
  - A full **Render** applies `settings["corrections"]` to the whole new layout. A redraw is not carried over, because it only reshuffles one layout.
- **App** (`crowd_art/ui/app.py`), "Correct an area" panel:
  - **Select area** (S): drag paints, Option-drag erases, right-drag pans, wheel or pinch zooms. The brush radius is in screen pixels, so zooming in paints finer.
  - **Fix** and **Amount** controls; **Apply correction** (Ctrl+Return); **Undo / Redo** (⌘Z / ⇧⌘Z, also in the Edit menu); **Clear** (Esc).
  - Corrections run on their own thread. The zoom stays where it is and the sharp-zoom detail and animation re-prepare for the new scene.
  - An opened project is corrected in a working copy in the app's job folder; File > Save project… keeps it.
- **CLI:** `crowd_art.cli correct PROJECT --kind K [--amount N] --circle X Y R | --line X0 Y0 X1 Y1 R`, or `--undo` / `--redo` / `--history`.

## Measured (v7 pair_01, M4)

Evidence: `kinds_before_after.png` (blue outline = selected area) and `kinds_summary.json`.

| fix | figures out / in | time |
|---|---|---|
| darker (strong) | 483 / 1056 | 7.3 s |
| more detail | 1005 / 1524 | 6.6 s |
| lighter | 488 / 355 | 6.7 s |
| smoother | 664 / 673 | 7.4 s |
| redraw | 886 / 875 | 7.0 s |
| remove | 2 / 0 | 5.7 s |
| fill in | 1 / 114 | 7.6 s |

- **Locality:** no pixel more than 20 px (preview scale) beyond the area changes. Only figures and shadows straddling the edge change within about 10–20 px.
- **Undo:** undoing all seven steps restores the original render exactly; redo restores the corrected one exactly.
- **App test** (`tools/correct_ui_smoke.py`, real mouse events):

  | check | result |
  |---|---|
  | selection equals the edited area | yes |
  | apply time | 9.1 s |
  | changed pixels beyond area + 20 px | 0 |
  | undo / redo exact | yes |
  | re-render keeps the correction | yes |
  | opened project untouched | yes |

  Screenshots: `ui_correct_1_selected.png`, `ui_correct_2_after_detail.png`, `ui_correct_eye_before_after_3x.png`.
- **Full re-render with six corrections in its settings:** 43 s, and the corrections are visible in the new layout.
- **Other checks:** zoom and animation app tests still pass. Tests: 33 pass, 3 of them new (strokes and erase; edits only inside their area and inert when empty; apply is local and undo exact on a real project).

## A bug found and fixed on the way

`run_project` rendered `artwork.png` from the in-memory scene *before* the quantisation applied when saving. A 1e-7 rounding can move a figure by one pixel, so the saved artwork differed from a render of `scene.json`. For v7 pair_01 that was 1,138 pixels, up to 87 levels.

The pipeline (and corrections) now render the saved, canonical scene, so `artwork.png` is exactly what `scene.json` renders to, as `project.json` claims. Earlier projects' `artwork.png` files are as they were made; their scenes are unchanged.

## Limits

- Corrections are judged against nothing but the user's eye. The amounts are fixed steps, not fitted to the goal images.
- **Fill in** copies a typical tone of the neighbouring subject. It cannot know what the missing part should look like: a fill far from any subject becomes a flat patch of hair-like figures.
- A correction is redone by the same seeded placement and optimiser as a full run, so very small areas (a few pixels) get only a handful of figures and may change little. Use a stronger amount, or **More detail**, for fine features.
- A full **Render** with corrections draws a new layout everywhere (as any re-render does). The corrected areas follow their edits but are not the same figures as the local fix.
