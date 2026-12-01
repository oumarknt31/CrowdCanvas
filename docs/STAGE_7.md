# Stage 7: joint style fit and freeze

Status: **v3 frozen candidate** (`crowd_art/style/presets/people_v3_frozen.json`). It is calibrated only, fitted on two **related** pairs, and **not validated**. No accuracy claim is made.

## Reproduce

```bash
.venv/bin/python tools/stage7_fit.py --preset crowd_art/style/presets/people_v3_dev.json \
    --out-preset crowd_art/style/presets/people_v3_candidate.json --report evidence/stage7/fit_report_v3.json
.venv/bin/python tools/freeze_preset.py --candidate crowd_art/style/presets/people_v3_candidate.json \
    --out crowd_art/style/presets/people_v3_frozen.json --record evidence/stage7/FROZEN.json
.venv/bin/python tools/stage5_6_portraits.py --preset crowd_art/style/presets/people_v3_frozen.json \
    --out evidence/stage7/frozen_v3_verification
```

## What is shared style and what is per photo

**Shared and frozen in the preset:**

- paper color and texture
- the atlas (camera 55°, sun v3) through its hash
- regional tone curves
- palette groups (embedded in the preset JSON)
- motif size ranges
- spacing
- dispersal
- scatter budget
- shadow strengths
- optimiser weights

**Per photo:** EXIF orientation, eye detection, the framing transform, masks, luminance and structure fields, and the accent hue. These are recorded in each `project.json`.

Nothing is keyed to file names, hashes, or the reference faces. The face geometry ratios (nose, mouth, and chin in IOD units) come from the target annotations, but they only position importance zones and crop windows. They never warp a face.

## How the fit was done

**Tone curves** (`tools/stage7_fit.py`). A bounded Powell search with a ridge prior fits 9 shared scalars:

- face: `x_mid`, `slope`, `alpha_local`, `fmin`
- hair: `f0`, `k`
- clothing: `fmin`, `power`
- accent: level

The data are p10/p50/p90 of blurred relative luminance (σ = 0.007 canvas) inside the **same** canvas-space polygons, computed on (a) the approved targets and (b) our predicted tone target T, jointly for both pairs. Regions are weighted face 3, eyes 2, mouth 1.5, hair 1.5, and so on.

| version | curve | objective start → end | notes |
|---|---|---|---|
| v2 | linear clip | 0.843 → 0.762 | posterised the eye/brow band; see Stage 8 development iteration 1 |
| **v3** | logistic | 0.849 → **0.733** | x_mid 0.923, slope 5.41, α_local 0.717, fmin 0.145; hair f0 0.177; clothing fmin 0.239, p 0.719; accent 0.374 |

v3 fitted percentiles vs the target (p10/p50/p90 of blurred Y/paper):

| region | pair_01 target → ours | pair_02 target → ours |
|---|---|---|
| face | .30/.64/.96 → .31/.57/.93 | .36/.65/.93 → .29/.59/.87 |
| eyes | .23/.37/.52 → **.22/.35/.53** | .25/.37/.55 → .34/.47/.64 |
| mouth | .42/.57/.80 → .34/.55/.81 | .41/.53/.81 → .39/.58/.83 |
| hair | .15/.22/.74 → .20/.50/1.0 | .12/.17/.54 → .20/.22/.96 |

**Remaining shared choices.** Palettes, foreground shadow scale (0.55), scatter budget, and motif sizes were set during Stages 5–7 by comparing same-method region statistics between our renders and the approved targets. They were not set by eye alone.

| statistic (render vs target) | before the changes | after the changes |
|---|---|---|
| fringe figure fraction | 0.024 vs 0.037–0.043 | 0.03 |
| isolated fringe height | 0.016–0.017 vs 0.018–0.019 | 0.018–0.019 ✓ |
| face chroma | 7.7 vs 12.2 | warmer palettes; see the verification boards |
| pair_02 ivory shirt | rendered dark | fixed by region-scale garment palette selection |

## Known deviations from the approved style (reported, not hidden)

1. **Shadow direction.** Our renders measure about 40° and the targets 34–36°, both by the Stage 0 method. This is a 5° style deviation. The evaluation threshold checks consistency against the *preset*, as the protocol prescribes. The deviation is listed here separately.
2. **Hair.** The approved targets exaggerate hair volume. Ours follows the photo's silhouette, so hair-polygon statistics stay lighter.
3. **Face coverage.** The target fills faces with dense, warm, light figures (figure fraction 0.64–0.80). Ours keeps more bare paper (figure fraction about 0.4).
4. **Motif character.** Our figures are crisp CG people. The target's facial marks are painterly dots with light rims.
5. **Face optimisation.** The optimiser barely improves the face (see Stage 5–6).

## Freeze record (`evidence/stage7/FROZEN.json`)

Written **before** any held-out image was processed:

- preset file SHA-256 `9d80ffe8…`
- atlas hash `7c1a23e1…`
- lookup file SHA-256 `7896b24e…`
- seed 104729
- automatic workflow
- thresholds:
  - foreground tone MAE at σ=0.007 ≤ 0.05
  - face ≤ 0.06
  - paper within 4 sRGB8 levels
  - fringe height 0.0185 ± 15 %
  - shadow angle 40.2° ± 5° (the preset's direction)

The v2 record is kept as `FROZEN_v2.json`. `tools/stage8_evaluate.py` refuses to run if any hash differs.

**Future preset versioning:** create `people_vN_candidate.json` (a fit or a documented manual change), then run `tools/freeze_preset.py` to get a new `people_vN_frozen.json` and a new record. Never edit a frozen file in place. Any image that influenced a change becomes development data.
