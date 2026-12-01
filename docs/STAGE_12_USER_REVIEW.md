# Stage 12: changes after the first user review (people v5)

Status: **v5 frozen and made the default. Tuned on the two calibration pairs only; NOT validated on untouched data.** v4 stays available as `--style people_v4` (and v3 as `people_v3`); their outputs are unchanged (v4 pair_01 artwork re-rendered byte-identical).

## What the user reported (pair_01, v4)

Rated about 70–75 %. The masks/outline were good. Compared with the approved example:

1. The facial features (eyes, brows, hairline, mouth, nose, ears) were less crisp, and lighter than in the example. The example draws them darker than the surrounding skin.
2. The figures were almost all dark. The example is mostly dark too, but keeps a small share of other colours (black vest, hair, goatee) and varied skin tones.
3. In some areas the figures read as dots rather than tiny people.

## Diagnosis (measured, not guessed)

Two new tools measure the render against the approved target inside the same annotated polygons:
- `tools/detail_stats.py`: tone, crispness, mark width, warmth, near-black and saturated mark shares.
- `tools/region_palette.py`: figure-pixel colour clusters.

| v4, pair_01 | example | v4 |
|---|---|---|
| near-black share of marks, face / eyes | 0.19 / 0.28 | 0.02 / 0.00 |
| dark (<70) share of face figure colour | 0.22 | 0.02 |
| saturated share of marks, face / jacket / tie | 0.08 / 0.07 / 0.57 | 0.00 / 0.01 / 0.29 |
| eyes, darkest 10 % (blurred Y/paper) | 0.23 | 0.33 |

**Root causes:**
- **Figure shape.** Face figures were 3.6–6.7 px tall and seen from a 55° camera. At that size a person becomes a 2-px vertical streak, which smears exactly the horizontal features that make a face (lids, brows, lip line).
  - Our tone plan contained a crisp eye. The render lost it: `exploration/eye_target_vs_toneplan_vs_render_v5a.png`.
  - The example's dense areas use compact, nearly top-down figures.
- **Palettes.** Each palette group was narrow and mid-toned, with no near-blacks in the face, no light figures in dark areas, and almost no saturated colour.

## What changed in v5 (shared style only; nothing per photo)

| change | where | opt-in key |
|---|---|---|
| 192 new figures rendered with a **75° camera** (compact, near-top-down people). Face, features and hair use them; clothing and the fringe keep the 55° figures. | `blender_assets/out/people_e75`, packed with the 55° set into `assets_runtime/people_atlas_v2` (384 assets) | `placement.group_assets` |
| Broad tonal palettes with small colour shares, full skin-tone range, warm hair for top-down marks. Light skin is drawn mostly with light figures; dark facial areas keep some light/tan figures. | `tools/make_v5_dev.py` | embedded `palettes.groups` |
| Larger marks on plain skin (0.005–0.0075), small ones on features (0.003–0.0044) | preset `regions.*.heights` | none (preset values) |
| **Local feature contrast**: features darker than the skin around them, without amplifying skin texture | `crowd_art/analysis/target.py` | `regions.face.local_contrast` |
| Mid tones (below 0.6 of paper) use the dark feature palette | preset | `regions.face.dark_feature_below` |
| Saturated garment accent (tie): saturation floor 0.75, light tints | `crowd_art/style/palettes.py` | `palettes.accent_params` |

The shared tone parameters were refitted jointly on both pairs (`tools/stage7_fit.py`). The objective went 0.739 → 0.722; the fitted feature-contrast strength is 0.36 (`fit_report_v5.json`). Every new behaviour is opt-in through preset keys, so v3 and v4 render exactly as before (tests `test_group_asset_pools`, `test_accent_rule_is_opt_in`).

## Results (`evidence/stage12_user_review/`)

Boards show the example, v4 and v5 left to right: `pair_0N_full.png`, plus 3× close-ups `_eyes`, `_nose_mouth`, `_chin`, `_cheek`, `_garment` and `_tie`. Numbers are in `pair_0N_stats.json`.

| pair_01 (example / v4 / v5) | face | eyes | mouth |
|---|---|---|---|
| darkest 10 % | 0.30 / 0.37 / 0.33 | 0.23 / 0.33 / **0.24** | 0.42 / 0.41 / 0.38 |
| median | 0.64 / 0.60 / 0.57 | 0.37 / 0.44 / **0.38** | 0.57 / 0.59 / 0.56 |
| near-black mark share | 0.19 / 0.02 / 0.08 | 0.28 / 0.00 / 0.09 | 0.18 / 0.00 / 0.07 |
| dark figure-colour share (<70) | 0.22 / 0.02 / **0.27** | 0.31 / 0.05 / **0.29** | — |
| warmth of marks (b\*) | 10.7 / 9.3 / 9.3 | 10.3 / 8.2 / 9.3 | 10.9 / 8.9 / 9.3 |

| pair_02 (example / v4 / v5) | face | eyes | mouth |
|---|---|---|---|
| darkest 10 % | 0.36 / 0.31 / 0.30 | 0.25 / 0.41 / 0.37 | 0.41 / 0.45 / 0.40 |
| median | 0.65 / 0.62 / 0.60 | 0.37 / 0.54 / 0.50 | 0.53 / 0.62 / 0.59 |
| near-black mark share | 0.19 / 0.13 / 0.14 | 0.30 / 0.00 / 0.07 | 0.17 / 0.00 / 0.06 |

**Improved:**
- Features are darker relative to the skin. Pair_01's eyes now match the example's tone.
- Marks read as small people, not streaks.
- Near-black and coloured figures now appear in the face, hair and vest.
- Marks are warmer.
- The tie is more saturated: 0.33 saturated share against v4's 0.29.

## Still short of the example (honest list)

1. **Eye crispness at 3× zoom.** The example traces lids and brows with rows of figures that follow the contour, and leaves the eye white as bare paper. v5 has the right tone but not that line structure.
   - Fine-detail agreement between the render and our own tone plan fell: pair_01 eyes 0.59 → 0.46. v5's per-figure light/dark/colour texture counts as disagreement in that metric.
   - Smaller skin figures did not fix it (tested).
2. **Colour.** Saturated marks are still rare: face 0.02–0.03 against the example's 0.08–0.19. Pair_02's face is cooler than its example (b\* 8.3 against 14.8).
3. **Pair_02 eyes** stay lighter than the example (0.50 against 0.37). The example draws them darker than the photo supports, and one shared preset cannot fix that for one photo.
4. **Hair volume** (pair_01 hair median 0.49 against 0.22) is unchanged; this is a known item from v3.
5. **Runtime.** A 6400 px export takes 16–22 s, up from 9 s, because there are more figures and a larger atlas. One in-app TIFF export took 124 s once and 3.5 s on rerun, likely other machine load.

## Tried and rejected

- **Beard detection to draw facial hair like hair.** Both a darkness/chroma rule and a darkness/texture rule fired on jaw shading, smile lines and lip edges of clean-shaven men and women. Women's faces scored higher than the bearded pair_01 (`exploration/rejected_beard_detector_*.png`). The code was removed; shipping it would paint false beards.
- **More optimizer proposals on high-importance tiles.** Loss fell 12 %, fine detail did not improve, and runtime rose 5×. Removed.
- **85° camera.** Figures shrink to small crosses (`exploration/camera_55_75_85_face_patches.png`).

## Next step that would help most

**Contour-following placement:** extract the dark ridge lines of the tone plan (lid lines, brows, lip line, nostrils) and place chains of small dark figures along them before the area fill, keeping eye whites bare. This is how the example gets its crisp features.

## Reproduce

```bash
# 75-degree figures (build time, ~25 min on M4) and the combined atlas
blender_assets/run_build.sh blender_assets/out/people_e75 --elevations 75 --res 320 --shadow_angle 48 --shadow_len 0.82
mkdir -p blender_assets/out/people_atlas_v2 && for d in blender_assets/out/people_atlas_v1/e55_* blender_assets/out/people_e75/e75_*; do ln -sfn "$PWD/$d" blender_assets/out/people_atlas_v2/; done
.venv/bin/python -m crowd_art.cli pack-atlas blender_assets/out/people_atlas_v2 assets_runtime/people_atlas_v2 --atlas-id people_atlas_v2
# preset recipe -> joint tone fit -> coverage lookup -> freeze
.venv/bin/python tools/make_v5_dev.py
.venv/bin/python tools/stage7_fit.py --preset crowd_art/style/presets/people_v5_dev.json \
    --out-preset crowd_art/style/presets/people_v5_candidate.json --report evidence/stage12_user_review/fit_report_v5.json
.venv/bin/python tools/stage4_coverage.py --atlas assets_runtime/people_atlas_v2 --preset crowd_art/style/presets/people_v5_candidate.json \
    --out evidence/stage12_user_review/coverage --lut_out crowd_art/style/calibration/coverage_people_atlas_v2_v5.json
.venv/bin/python tools/freeze_preset.py --candidate crowd_art/style/presets/people_v5_candidate.json \
    --out crowd_art/style/presets/people_v5_frozen.json --record evidence/stage7/FROZEN_v5.json \
    --atlas assets_runtime/people_atlas_v2 --lut crowd_art/style/calibration/coverage_people_atlas_v2_v5.json --keep-palettes
# renders, boards and statistics
.venv/bin/python -m crowd_art.cli run references/pair_01/input.jpg evidence/stage12_user_review/v5_pair_01
.venv/bin/python tools/compare_versions.py --a evidence/stage12_user_review/v4_pair_01 \
    --b evidence/stage12_user_review/v5_pair_01 --pair pair_01 --out evidence/stage12_user_review/pair_01
```
