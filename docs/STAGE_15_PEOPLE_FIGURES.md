# Stage 15: faster rendering, people-shaped subject figures (v6), sharp zoom

Status: **done; v6 is the default `people` style.** v5.1 stays available as `people_v5_1`. v6 is NOT validated on untouched data.

## What the user reported (2026-11-05)

1. "The rendering time is a bit too long."
2. "The people looks pixelated and not really people with different sizes on the subject, the ones that are not on the canvas fine. It's like different sizes pixels rather than people."

## 1. Rendering time

### Before and after

Same machine (M4); outline model already cached.

| | before | after |
|---|---|---|
| pair_01, whole run | 83 s (optimiser 60 s, preview 8 s) | 34–40 s (optimiser 20–27 s, preview 1.5–2.3 s) |
| Harry Kane / selfie / pair_02 | 95–195 s in earlier runs | 31–32 s |
| app export 3000 px PNG | about 9 s | 2.2 s |
| animation playback | 26 fps | 32 fps |

### What changed, and whether results changed

- **Scene saving.** Scene serialisation is built directly instead of through `dataclasses.asdict`. Scene files and hashes are **byte-identical**.
- **Compiled renderer.** A shared compiled compositor (`crowd_art/rendering/fastkernel.py`) now serves still renders, exports, the optimiser's windows and the animation.
  - It uses the same image model and order of operations as `render_region`.
  - Preview renders are **identical** to before.
  - At 6400 px, 6 of 32.8 million pixels differ by one sRGB8 level, from last-bit float rounding.
- **Paper texture.** It is evaluated as separable cubic B-splines instead of per-pixel `map_coordinates`, about 3× faster and **bit-identical** (`test_paper_matches_map_coordinates`).
- **Optimiser evaluation.**
  - The loss is priced against cached full-image blurs: a proposal blurs only its change, and the blur is linear, with OpenCV's kernel and reflect-101 borders reproduced exactly.
  - Footprint separation uses a grid instead of a KD-tree rebuilt after every accepted insert or move.
  - Windows are rendered by the compiled kernel from cached sprites.
  - **This changes accept/reject decisions slightly.** The old code blurred a cropped window, whose reflected borders leaked into the score. The new evaluation measures the true full-image loss and is more faithful.
  - Final loss is equal or better: pair_01 0.05763 against 0.05773.
  - `--opt-reference` (setting `opt_reference`) runs the original evaluation and reproduces earlier scenes exactly (pair_01, v5.1: all 19,511 figures identical).
  - Test: `test_incremental_loss_equals_full_recompute`.
- **Thread safety.** Parallel compiled calls are serialised with a lock, because numba's default thread pool must not run parallel regions from two threads at once (the app renders from three).
- **New figure renderer** (Stage 15 core): `ViewRenderer` prepares per-figure data once and renders any region at any size.

### Not improved

- **First analysis of a new photo.** The outline model (BiRefNet) takes about 27 s on the CPU, with or without changing the thread count. ONNX Runtime's Core ML provider could run only 3,811 of 5,271 operations, in 83 pieces, and was still compiling after 10 minutes, so it is not used. Repeat runs of the same photo use the cache.
- **6400 px exports** take about 12.5 s, against 13.6 s for the reference path. Sprite resampling at that size overflows the 512 MB sprite cache.

### A bug found and NOT changed

`Loss.terms` (the optimiser's edge term) compares the render's horizontal gradient with the target's vertical gradient, and vice versa. `np.gradient` returns (d/dy, d/dx), and the target's pair is unpacked as `Tgx, Tgy`. The incremental evaluation reproduces the same pairing, so behaviour is unchanged.

Fixing it changes the look and needs its own evaluation, so it awaits the user's decision.

## 2. Subject figures that read as people (v6)

### Diagnosis

Measured against the approved example (`.tmp` boards; `v51_vs_v6_*` in evidence):

- **The example draws its subject with small but readable people.** In the hair they are about 9–11 px tall at 1402 px, about 0.0065–0.008 of the canvas, at the same angled view as the fringe, packed but each with a head, body and legs.
- **v5.1 used 4–7 px figures from the 75° camera** (features 0.003–0.0044, hair 0.006–0.0085). At that size a near-top-down figure is a cross or blob, and dense overlap turns hair and clothing into texture: "different-sized pixels".
- **The fringe looks right** because it is 3–6× bigger and seen from 55°.

### v6 (`people_v6_frozen.json`, record `evidence/stage7/FROZEN_v6.json`)

- **Camera.** All figures come from the 55° camera (`placement.group_assets = {"*": "e55_"}`).
- **Subject sizes:**

  | region | v5.1 | v6 |
  |---|---|---|
  | feature | 0.003–0.0044 | 0.0045–0.0062 |
  | face | 0.005–0.0075 | 0.0065–0.009 |
  | hair | 0.006–0.0085 | 0.008–0.011 |
  | clothing | 0.012–0.017 | 0.011–0.015 |

- **Palettes rebalanced for side-on figures,** whose clothes rather than hair and skin carry the colour: more near-black in the feature and hair groups, warmer tops on skin, small shares of saturated colour.
- **Coverage lookup re-measured** (`coverage_people_atlas_v2_v6.json`).
- **Tone target parameters unchanged.** The Stage 7 fit is on the tone target, which does not depend on figure shape.

### Measured trade-off (pair_01; example / v5.1 / v6)

| | example | v5.1 | v6 |
|---|---|---|---|
| eyes, darkest 10 % | 0.23 | 0.26 | 0.30 |
| eyes, median | 0.37 | 0.37 | 0.41 |
| eyes near-black share | 0.28 | 0.08 | 0.11 |
| fine-structure agreement, eyes / nose-mouth | — | 0.44 / 0.45 | 0.40 / 0.43 |
| warmth of marks (b\*) | 10.7 | 9.3 | 7.8 |
| optimiser loss, pair_01 / pair_02 | — | 0.0576 / 0.0517 | 0.0588 / 0.0531 |

- **Gained:** figures in the face, hair and clothing are recognisable people at any zoom, like the example's.
- **Lost:** a little darkness in the darkest features, and some warmth. At full view the v6 face is slightly paler and lower in contrast (`v51_vs_v6_IMG_2807_full.png`).
- **Why:** 55° figures are taller and thinner, so they cover less area at a given density.
- **Mitigations:** the Contrast slider, or `people_v5_1`.

## 3. Sharp zoom in the app

The Artwork tab shows a 1402 px preview. Zooming in used to magnify its pixels, so even 20-px-tall figures turned into blurry blobs (`ui_zoom4x_preview_only.png`).

Now, when zoomed in, the view asks a detail thread to render just the visible area from the saved scene at screen resolution:
- first at 1×, then at the display's pixel ratio (Retina);
- capped at a 16,000 px equivalent;
- laid over the preview.

Figures stay crisp people at every zoom (`ui_zoom4x_sharp.png`).

| | |
|---|---|
| Response after zooming or panning pauses | 1.8–2.3 s at a new zoom level (sprites resampled), about 0.6–0.8 s once warm |
| Overlay against a direct render of the region | within 1 level (`ui_zoom_smoke_report.json`) |
| Zoomed out to fit or below | overlay removed |

Test: `tools/zoom_ui_smoke.py`. The Animation tab still magnifies its frames; zoom-sharp animation is not implemented.

## Evidence (`evidence/stage15_people_figures/`)

- **v6 renders:** `v6_pair_01/`, `v6_pair_02/`, `v6_Harry_Kane/`, `v6_IMG_2807/`.
- **Comparisons:** `v51_vs_v6_*_full.png` and `v51_vs_v6_*_eyes_4x_sharp.png`, with v5.1 on the left.
- **App test:** `ui_zoom4x_preview_only.png`, `ui_zoom4x_sharp.png`, `ui_zoom_smoke_report.json`.
- **Coverage curves:** `coverage/`.
- **Tests:** 27 pass. New: compiled renderer against the reference, paper against `map_coordinates`, region renders against the full render, and incremental loss against a full recompute.

## Reproduce

```bash
.venv/bin/python tools/stage4_coverage.py --atlas assets_runtime/people_atlas_v2 --preset crowd_art/style/presets/people_v6_candidate.json \
    --out evidence/stage15_people_figures/coverage --lut_out crowd_art/style/calibration/coverage_people_atlas_v2_v6.json
.venv/bin/python tools/freeze_preset.py --candidate crowd_art/style/presets/people_v6_candidate.json \
    --out crowd_art/style/presets/people_v6_frozen.json --record evidence/stage7/FROZEN_v6.json \
    --atlas assets_runtime/people_atlas_v2 --lut crowd_art/style/calibration/coverage_people_atlas_v2_v6.json --keep-palettes
.venv/bin/python -m crowd_art.cli run references/pair_01/input.jpg evidence/stage15_people_figures/v6_pair_01
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/zoom_ui_smoke.py evidence/stage15_people_figures/v6_pair_01/project.json
.venv/bin/python -m crowd_art.cli run photo.jpg out/dir --style people_v5_1 --opt-reference   # earlier scenes, exactly
```
