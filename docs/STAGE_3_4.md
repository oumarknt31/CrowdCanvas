# Stages 3–4: source analysis, tone target, and measured coverage response

Status: **Stage 3 PASSED, with the masks clearly labelled as estimated.** **Stage 4 PASSED.**

## Reproduce

```bash
.venv/bin/python tools/stage3_diagnostics.py --out evidence/stage3 --preset crowd_art/style/presets/people_v1_dev.json
.venv/bin/python tools/stage4_coverage.py --atlas assets_runtime/people_atlas_v1 --out evidence/stage4
.venv/bin/python -m pytest -q tests        # gamma, accent isolation, determinism, etc.
```

## Stage 3: analysis (`crowd_art/analysis/source.py`, `target.py`)

**Import**

- EXIF orientation is applied (pair_02's orientation tag is recorded).
- Alpha is honored: transparent pixels count as background.
- The source is hashed.

**Color pipeline**

- sRGB8 is converted to linear exactly once.
- Luminance is Rec.709 Y.
- Gamma follows `Y ** (1/γ)`, so γ>1 brightens. This is tested in `test_gamma_identity_endpoints_direction` and `test_gamma_brightens_target`.

**Framing**

- A similarity transform (scale + translation, **no rotation**) maps the source eye midpoint and interocular distance onto the preset's canvas targets. Those targets were measured from the approved targets in Stage 0.
- Head tilt is kept: pair_02's tilted selfie stays tilted.
- pair_02's ceiling is cropped away by the transform itself, with no stretching.
- Below the bottom of a photo, garment fields continue straight down. pair_01's photo ends at about 0.89 of canvas height, while the target's bust continues to about 0.95.

**Masks** (classical CV only, all recorded as `estimated:*`)

- **Detection.** OpenCV Haar face plus eye cascades, with a geometric eye-pair check.
- **Subject.** GrabCut seeded from the face box, a head ellipse, and a torso trapezoid, with a shoulder-line prior.
- **Face/neck.** A Lab Mahalanobis skin model sampled from the cheeks and nose bridge, unioned with a face ellipse in IOD coordinates. Dark-hair exclusion is applied above the brows.
- **Hair.** Head region minus skin.
- **Clothing.** Subject below the face.
- **Accent.** A sizeable (≥2 % of clothing), saturated (median chroma > 42), non-skin region.
- **Manual override.** A sidecar can override masks (`masks_source` / `masks_canvas`). Overrides are recorded as `manual:*`, and derived regions follow an edited subject.

**Defects found and fixed during this stage**, with the evidence in `evidence/stage3/*_diagnostics.png`:

1. GrabCut leaked a dark window region next to pair_01's dark sweater. Fixed with the shoulder-line prior.
2. Very dark hair passed pair_02's skin model. Fixed with the L*-based dark-hair exclusion.
3. Lamp glints on pair_02's ivory shirt became false "accents". Fixed with the area and chroma thresholds.

Final estimated areas, as a fraction of the canvas:

| | subject | face/neck | hair | clothing | accent | accent color (sRGB8) |
|---|---|---|---|---|---|---|
| pair_01 | 0.407 | 0.146 | 0.035 | 0.225 | 0.021 (the tie) | (208, 72, 57) |
| pair_02 | 0.495 | 0.120 | 0.059 | 0.316 | **0** (correctly none) | — |

Accent isolation is tested: pair_01's accent never overlaps the face, and pair_02 gets no accent (`test_accent_isolation`).

**Known weak regions**

- pair_01's hair mask misses some hair at the right temple.
- The neck/collar boundary in pair_02 is ragged.
- Masks are not human-checked.
- Face geometry ratios (nose, mouth, chin positions in IOD units) come from the target annotations. They are used only for importance zones and crop windows, never to warp the face.

**Tone target T** (`make_target`). Each region uses a bounded, monotone, shared curve:

- **Face:** relative tone `x = (Y/local_illum)^α · (Y/face_median)^(1−α)`, then `T/paper = clip(f0 + k(x−1), fmin, 1)`. Highlights therefore become **bare paper**, and features become dense.
- **Hair:** curve relative to the hair median.
- **Clothing:** `fmin + (1−fmin)·(Y/Y_ref98)^p`.
- **Accent:** fixed-ish level with a luminance term.

Palette group per pixel:

- `warm_face`, or `dark_warm` below the feature threshold.
- `dark` for hair.
- `dark` or `light_garment` by garment tone.
- `accent`, built from the measured garment hue and never from skin.

The size field holds per-region motif-height ranges. Bust **dispersal** thins density toward the canvas bottom and the outer shoulders, and grows the motifs toward fringe size there.

## Stage 4: measured coverage response (`evidence/stage4/`)

**Method**

- Uniform patches (0.12 canvas units square) are filled by the **production sampler**: weighted sampling, 3 partial Lloyd steps, and footprint thinning.
- They are rendered by the **production compositor** with real sprites and shadows at the reference preview scale (1402 px).
- The setup is crossed with 6 palette groups × 2 motif heights (0.005 and 0.0105) × 13 densities ν (figures per h², from 0 to 7.5) × relaxation off/on × 2 seeds.
- Mean interior luminance relative to paper gives the lookup `ν → T/paper`. It averages the two sizes and is forced monotone (`np.minimum.accumulate`).

The lookup is saved as `crowd_art/style/calibration/coverage_people_atlas_v1.json`. It is labelled with the atlas hash, the compositor version, the relaxation iterations, and the shadow strength.

| group | darkest attainable T/paper (ν=7.5) | max size dependence of T/paper |
|---|---|---|
| dark | **0.187** | 0.043 |
| dark_warm | 0.190 | 0.042 |
| accent (red) | 0.219 | 0.040 |
| fringe | 0.240 | 0.038 |
| warm_face | 0.306 | 0.037 |
| light_garment | **0.403** | 0.030 |

**Findings**

- **Monotone.** The response is monotone in every group (`coverage_curves.png`).
- **Not "1 − luminance".** The response is strongly nonlinear: T/paper ≈ 0.78 at ν=1, ≈ 0.4 at ν=4, then slow saturation. That is exactly why the brief warns against assuming `density = 1 − luminance`.
- **Unattainable levels.** No people configuration can produce a light-garment region darker than ≈0.40 × paper, or any region darker than ≈0.19 × paper. The placement clamps to ν=7.5. The approved targets' darkest hair percentiles (p10 ≈ 0.12–0.15) are **below** what our figures can reach at the measured spacing. This is a reported limit, not a hidden one. More overlap (smaller `min_sep`) or darker palettes would trade it against figure legibility.
- **Relaxation darkens.** Relaxation makes the same ν darker, because there is less wasted overlap (curves "relax0" vs "relax3" in `coverage_measurements.json`). The lookup uses the production setting (3 iterations).
- **Sampler density.** Achieved vs requested ν, for the dark group at h=0.0105: (0.5→0.53), (1.0→1.21), (2.0→1.79), (4.0→4.32), (7.5→7.02). The sampler realizes the requested density within about 20 % in patch interiors. Residual differences are absorbed by the lookup, which is measured with the same sampler.
- **Synthetic tests.** Tone ordering on a ramp and seed determinism are covered by `test_seed_determinism_and_tone_ordering`.
- **Not run.** A dedicated synthetic sheet of strokes, circles, and red-on-neutral patches was not produced in this session.

Performance: a 0.12-unit patch with up to ~2,000 figures renders in 0.14–0.19 s.
