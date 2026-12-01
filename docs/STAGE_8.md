# Stage 8: new-input evaluation of the frozen preset

Status: **v3 evaluated once on an untouched held-out set.** A general failure was then found (hair colour) and fixed as **v4**. **No untouched data remain for v4.** That is stated plainly here and is not hidden.

## Reproduce

```bash
python3 tools/fetch_benchmark.py                          # build-time only; public-domain NASA portraits
.venv/bin/python tools/stage8_evaluate.py --split development --out evidence/stage8
.venv/bin/python tools/stage8_evaluate.py --split heldout --out evidence/stage8
```

The evaluator refuses to run unless the preset, atlas, and lookup hashes equal `evidence/stage7/FROZEN.json`.

## Data

`benchmarks/{development,heldout}/manifest.json` lists URL, licence (all *Public domain*: NASA works) and SHA-256 for each image.

- **Development, 8 images:** Mae Jemison, Jonny Kim, Jasmin Moghbeli, Frank Rubio, Kalpana Chawla, Linda Godwin, Michael Baker, and Leland Melvin with two dogs.
- **Held-out, 8 images, disjoint from development:** Nicole Mann, Ilan Ramon, Laurel Clark, Kenneth Cockrell, Pamela Melroy, Jessica Meir (black-and-white EVA suit), Curtis Brown, and Jerry Linenger.

**Sample limits.** The images are correlated (formal NASA portraits: studio lighting, flags, blue suits, frontal heads). The set covers several skin tones, both sexes, black, brown and blond hair, smiles, a tilted head, and a monochrome photo. It contains **no** glasses, beards, profiles, groups, low light, or text. Eight images cannot support any general success-rate claim.

## Results: automatic checks (thresholds frozen beforehand)

| split / version | n | automatic pass | failures |
|---|---|---|---|
| development, v2 (iteration 1) | 8 | 7 | dev_07: no face found, general mode |
| development, v3 | 8 | 7 | dev_07: face found (rotated detector) but eyes not found |
| **held-out, v3 (the only untouched evaluation)** | 8 | **7** | hel_05: eyes not found; face tone MAE 0.061 > 0.06 |

**Per-image numbers** (`results.json`): foreground tone MAE at σ=0.007 is 0.029–0.035 for all passing images and 0.046 for hel_05. Fringe height is 0.0178–0.0185, and shadow medians are 38.5–43.0°.

**Runtime and memory** (from each `project.json`, on an M4 shared with other jobs): 56–166 s per image (optimisation 31–102 s), with a Python-heap peak of 234–306 MB. The `peak_python_heap_MB` = 0 values in `results.json` are a measurement bug: the evaluator's tracemalloc is reset by the pipeline's own. Use `project.json`.

The one-sided 95 % lower bound is not computed, because not all cases passed. Even had all 8 passed, the bound would be 0.05^(1/8) = 0.69. **No 99 % claim of any kind is supported.**

## Agent visual review (NOT independent; no human review was available)

The automatic checks measure tone against our *own* target. They cannot see likeness or hair colour. My per-image notes for the held-out v3 set (`evidence/stage8/heldout/contact_sheet.png`, plus per-image `closeups.png`):

| image | likeness / expression | hair | other | agent verdict |
|---|---|---|---|---|
| hel_00 | good; smile kept | **brown hair → near-black hood** | blue suit → charcoal | fail (hair) |
| hel_01 | good | dark, fine | orange suit → partial accent | pass |
| hel_02 | good; curls read | dark brown → dark, acceptable | | pass |
| hel_03 | good | **blond → black** | | fail (hair) |
| hel_04 | fair | **light brown → black, spiky clump on top** (mask leak) | | fail |
| hel_05 | poor: dark blocks across the face | | B&W, tilted, eyes not found | fail |
| hel_06 | good; smile kept | dark brown, fine | | pass |
| hel_07 | good | **light brown → black** | | fail (hair) |

**Agent verdict on held-out v3: 3 of 8 acceptable.** The automatic checks passed 7 of 8. The gap between the two numbers is the most important finding of Stage 8.

### Failure log

| # | Failure | Cases | Subsystem | Influenced later tuning? |
|---|---|---|---|---|
| F1 | Posterised eye/brow band | calibration + dev (v2) | tone curve (linear clip) | yes → v3 logistic curve |
| F2 | No face detected (tilted head, dogs) | dev_07 (v2) | Haar detection | yes → multi-cascade + rotations (engine 0.2.0) |
| F3 | Hair colour lost: brown/blond → black | hel_00, hel_03, hel_04, hel_07, dev_05 | hair tone curve normalised by hair median | **yes → v4 hair-lightness rule (held-out images became development data)** |
| F4 | Eyes not detected; framing from a face-box estimate | dev_07, hel_05 | eye cascade | no |
| F5 | Hair-mask leak (spiky clump) | hel_04 | GrabCut / head-region mask | no |
| F6 | Saturated blue suits become charcoal | most | garment palette rule (accent needs ≥2 % area and chroma > 42) | no; a style decision, needs a reviewer |
| F7 | Face optimisation weak | all | optimiser scheduling | no |

## v4: hair-lightness fix (development only)

`crowd_art/style/presets/people_v4_candidate.json` adds an opt-in rule: hair whose median CIE L\* exceeds 24 is rendered lighter and with a light-hair palette group (`hair_light`). It uses its own measured lookup: `coverage_people_atlas_v1_v4.json`, in which all other groups are byte-identical to v3.

- Black hair, including both calibration pairs (L\* 13.7 and 21.6), is unaffected.
- Before/after board: `evidence/stage8/v4_hair_fix/before_v3_after_v4.png`.
- **Known limit:** brown hair photographed dark (hel_00 L\* 18.4, dev_05 14.5) stays dark. Exposure makes this cue ambiguous, so better hair segmentation and colour estimation are needed.
- v4 is frozen as `people_v4_frozen.json` with record `evidence/stage7/FROZEN_v4.json`, marked `validation_status: NOT VALIDATED ON UNTOUCHED DATA`. It is the CLI/app default. The evaluated v3 remains available as `--style people_v3`. Validating v4 honestly needs a fresh held-out set.
