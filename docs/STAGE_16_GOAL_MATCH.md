# Stage 16: matching the approved goal's detail (people v7)

Status: **v7 frozen and made the default `people` style.** Tuned on the two calibration pairs only, so it is NOT validated on untouched data. v6 (`people_v6`) and v5.1 (`people_v5_1`) remain selectable.

## What the user asked (2026-11-10)

> "Improve the quality and details of the output so it gives the same output as the references/goal … every detail should be like the reference image."

The user supplied screenshots of the pair_01 goal (face, tie, jacket) and of our render at the same zoom.

## Measuring "like the goal"

`tools/goal_score.py` (new) compares a render with the approved goal inside every annotated region (hair, face, eyes, mouth, neck, tie, jacket/shirt) on both pairs. It measures:
- figure coverage;
- shares of light and dark figure pixels;
- tone percentiles;
- fine contrast;
- warmth;
- near-black and coloured mark shares;
- band-passed correlation.

It combines these into a weighted distance (lower is better). It is a development heuristic, not a perceptual or accuracy score.

| version | pair_01 | pair_02 | total |
|---|---|---|---|
| v5.1 | 21.3 | 26.3 | **47.6** |
| v6 | 22.1 | 27.2 | **49.3** |
| **v7** | 18.5 | 18.7 | **37.1** |

The band-pass correlation is about 0 for every version. The goal's features are a few pixels away from the photo's (it was generated from the photo), so that term is a constant.

## What the measurements showed

Tone bands inside the face (`goal_score`-style analysis; goal / v6):

| face tone | goal coverage | goal light-figure share | v6 coverage |
|---|---|---|---|
| > 0.9 | 0.25 / 0.65 (pair_01 / pair_02) | 0.9 | 0.1 |
| 0.5–0.65 | 0.74–0.85 | 0.35–0.42 | 0.35 |
| < 0.35 | 0.91–0.93 | 0.03 | 0.67 |

- **How tone is made.** The goal draws a face with figures whose density rises with darkness and whose colour shifts from light (creams, white shirts) through warm tans and rust to near-black. Even mid-tones mix light, tan and near-black figures. Ours drew tone almost only with the density of mid-dark figures on bare paper.
- **Lines.** The goal draws lids, the lip line and nostrils as thin near-black strokes.
- **Warmth.** The goal's marks are warm: b\* 10–15 against v6's 8.

## v7 (`people_v7_frozen.json`, recipe `tools/make_v7_dev.py`, record `evidence/stage7/FROZEN_v7.json`)

All new behaviour is behind opt-in preset keys, so v1–v6 render as before (reference reproduction rechecked).

- **Tonal mixture** (`regions.face.mixture`):
  - Face density follows the goal's coverage-by-tone curve.
  - Each pixel's palette level (light skin / tan / dark brown / near-black) is drawn with tone-dependent probabilities, seeded so the result is deterministic.
  - The probabilities are **solved from measurements**: `tools/mixture_calib.py --solve` renders each level alone at each density and picks the mix that gives the target tone and the goal's light/dark shares.
  - Placement uses these explicit densities (`nu_fix`); the optimiser still corrects the tone.
- **New palette groups:** `skin_light` (creams, light shirts) and `ink` (warm near-blacks). They are appended to `GROUPS`, so older indices are unchanged.
- **Ink lines** (`regions.face.ink`):
  - A Hessian dark-ridge detector on the photo's face finds lids, lash lines, the lip line, nostrils and brows.
  - Those pixels get dense small near-black figures and extra importance.
  - Ink is kept 3 line-widths away from the face mask's edge, so no false outline appears.
- **Light figures as bright as sunlit paper:** palette `gain` 1.3 for light skin, and faint shadows for light figures (`light.group_shadow_scale`). They are applied identically in the compositor, the zoom view, the optimiser and the animation.
- **Compact 75° figures** for face, lines and hair. In the goal's dense areas figures read as heads and shoulders from above. Clothing and the fringe stay oblique (55°).
- **Palettes** re-derived from the goal's figure-colour clusters per region (`tools/region_palette.py`), lightened for the figures' own shading.
- **Hair:** denser (`regions.hair.nu`) and fuller (`regions.hair.volume`, grown 0.02 canvas outward above eye level).
- **Tie:** smaller, denser, more saturated figures (`regions.accent.nu/heights`, accent palette weights).
- **Visitors:** a few full-size fringe figures walk across open light areas of the face, as in the goal. They are kept 0.012 canvas away from any feature (`scatter.inside_*`).
- **Coverage lookup** measured to 13.5 figures/h² (`stage4_coverage.py --extra-nus`); darkest attainable hair is now 0.10 instead of 0.20.

### Results (pair_01 / pair_02, goal / v7)

| region | coverage | light figures | warmth b\* | near-black | median tone |
|---|---|---|---|---|---|
| face | 0.64 / 0.68, 0.80 / 0.63 | 0.33 / 0.29, 0.48 / 0.36 | 10.7 / 12.9, 14.8 / 12.4 | 0.19 / 0.12, 0.19 / 0.10 | 0.64 / 0.55, 0.65 / 0.65 |
| eyes | 0.86 / 0.86, 0.90 / 0.79 | 0.11 / 0.09, 0.20 / 0.20 | 10.3 / 11.3, 13.0 / 10.6 | 0.28 / 0.24, 0.30 / 0.19 | 0.37 / 0.31, 0.37 / 0.42 |
| hair | 0.81 / 0.80, 0.89 / 0.85 | — | — | 0.41 / 0.36, 0.47 / 0.34 | 0.22 / 0.17, 0.17 / 0.16 |
| tie | 0.82 / 0.60 | — | — | — | 0.37 / 0.39 |

In v6 the face had 0.36 / 0.30 coverage, 0.02 light figures and b\* 8; the tie had a median tone of 0.51.

**Runtime:** 41–49 s per portrait. Figures: 32k–51k.

**App checks** on a v7 project: sharp zoom works (2.8 s, within 1 level of a direct render) and the animation plays at 26 fps.

## Still short of the goal (honest list)

1. **Eyes.** The goal draws clean white eyeballs, dark irises and crisp lid lines. v7's eyes have the right darkness and an almond shape, but the whites and irises are rough. The goal is itself an AI image with painted-quality eyes.
2. **Skin wash.** The goal has a soft warm beige wash *under* its figures in skin areas. Part of its high coverage and light-figure share is that wash, not figures. Copying it would mean a photo-like tint under the motif layer, which the brief forbids, so v7 approximates it with light figures. Up close the highlights can look busier ("popcorn") than the goal's.
3. **Lighting.** Our face keeps more of the photo's side lighting (pair_02's bright left cheek). Stronger local normalisation (`alpha_local` 0.85 or 1.0) scored worse (38.0 / 38.7), so the fitted 0.66 stays. A better lighting estimate is the next step.
4. **Light shirt** (pair_02): coverage 0.21 against 0.40, light figures 0.17 against 0.58. A denser light-garment setting made the shirt grey and was removed.
5. **Neck under the chin** is lighter than the goal's shading.
6. **Speed:** about 45 s per run, up from 31–40 s, because there are up to 51k figures.

## Reproduce

```bash
.venv/bin/python tools/make_v7_dev.py                     # -> crowd_art/style/presets/people_v7_candidate.json
.venv/bin/python tools/mixture_calib.py --preset crowd_art/style/presets/people_v7_candidate.json --solve --write \
    --json evidence/stage16_goal_match/mixture_solved.json
.venv/bin/python tools/stage4_coverage.py --atlas assets_runtime/people_atlas_v2 --preset crowd_art/style/presets/people_v7_candidate.json \
    --out evidence/stage16_goal_match/coverage --lut_out crowd_art/style/calibration/coverage_people_atlas_v2_v7.json --extra-nus 10 13.5
.venv/bin/python tools/freeze_preset.py --candidate crowd_art/style/presets/people_v7_candidate.json --out crowd_art/style/presets/people_v7_frozen.json \
    --record evidence/stage7/FROZEN_v7.json --atlas assets_runtime/people_atlas_v2 --lut crowd_art/style/calibration/coverage_people_atlas_v2_v7.json --keep-palettes
.venv/bin/python -m crowd_art.cli run references/pair_01/input.jpg evidence/stage16_goal_match/v7_pair_01
.venv/bin/python tools/goal_score.py evidence/stage16_goal_match/v7_pair_01 evidence/stage16_goal_match/v7_pair_02
```

## Evidence (`evidence/stage16_goal_match/`)

- **Full-view boards:** `pair_0N_goal_v7_v6_v51_full.png` (goal | v7 | v6 | v5.1).
- **2× close-ups:** `pair_0N_{eyes,nose_mouth,hair,tie_collar}_2x.png` (goal | v7 | v6).
- **Your photos:** `Harry_Kane_v7_vs_v6_full.png`, `IMG_2807_v7_vs_v6_full.png`.
- **Scores:** `goal_score_v7.json`, `goal_score_v6.json`, `goal_score_v5_1.json`.
- **Calibration:** `mixture_solved.json`, `coverage/`.
- **App test:** `ui_zoom4x_*.png`.
- **Tests:** 30 pass. New: ridge detector, palette gain and group shadows opt-in, explicit densities.
