# Stage 13: precise subject outline and part masks (local segmentation helpers)

Status: **done; default.** People style v5.1 is the new default. The classical masks remain as an automatic offline fallback (`--segmenter classical`).

## Why

The user found that the subject outline from the Analysis/masks tab missed on new photos and asked for a "surgically precise" outline. Their two photos showed the problems (`masks_classical.png`, top row of `masks_classical_top_models_bottom.png`).

- **Selfie (`IMG_2807`):** the hair mask spilled onto the forehead, and the chin and neck were labelled as clothing.
- **Harry Kane:** the outline followed a fixed head oval and stopped at the neck. It cut off the ears, missed the shoulders and the dark jacket, and labelled the beard as clothing.

GrabCut plus hand-tuned face-geometry priors cannot separate a dark jacket from a dark background or a hairline from shadow. It also forces every head into an ellipse.

## What is used now

The BUILD_BRIEF allows "optional local segmentation/landmark models ... only as analysis helpers, with explicitly supplied weights, provenance, and an offline fallback; they must not synthesize the final artwork". Two such models were chosen after testing:

| role | model | licence | size | time on M4 CPU |
|---|---|---|---|---|
| subject outline | BiRefNet portrait matting (ONNX, 1024 px) | MIT | 973 MB | about 22–30 s per new photo, then cached |
| part labels (background, hair, body skin, face skin, clothes, others) | MediaPipe selfie multiclass (TFLite, 256 px) | Apache-2.0 | 16 MB | < 0.1 s |

- **Provenance.** URLs, licences and SHA-256 hashes are in `tools/fetch_models.py` and `assets_runtime/models/manifest.json`. The runtime verifies each hash before use. A missing or altered file, or a missing runtime (`onnxruntime`, `ai-edge-litert`), switches analysis to the classical masks automatically. Which path ran is recorded in `project.json` under `masks_provenance` and `features.segmenter`.
- **Part edges.** The 256 px part scores are upsampled with an edge-aware guided filter steered by the photo, so the hairline, jaw and collar follow real image edges (`test_guided_filter_follows_edges`).
- **Mask construction.**
  - Subject: the matte above 0.5, restricted to components touching the face (or large ones), with small holes filled. The arm–body gaps are kept as background.
  - Face: the face-skin region at the eyes, with enclosed features filled in.
  - Neck: body skin below the chin.
  - Hair: the hair label.
  - Clothing: the rest of the subject.
  - The head-ellipse and shoulder-line priors are not used on this path.
- **Caching.** Results are cached per photo in `.cache/segmentation/`, keyed by the source file hash and the model hashes. Slider changes in the app never rerun the networks. The cached values are bit-identical to the first run, so a fresh and a cached render match (verified by the offline determinism check).
- **No model ever draws the artwork.** The renderer still receives only the scene. Network access exists only in `tools/fetch_models.py` at build time.

### Candidates tested and not chosen

- **ISNet general** (179 MB, 4 s): precise edges, but it also cut out props, such as the shuttle models beside dev_04 to dev_06.
- **BiRefNet general-lite** (224 MB, 14 s): the same prop problem.
- **MediaPipe alone**: it labels most of a dark jacket on a dark background as background (Harry Kane).
- **Core ML acceleration of BiRefNet**: still compiling after 10 minutes, so impractical.

## Results (`evidence/stage13_segmentation/`)

- **`masks_classical_top_models_bottom.png`**: classical masks on top, model masks below, for the user's two photos, pair_01 and the 8 development portraits. Outline in magenta; tints are face (yellow), hair (blue), clothing (green) and garment accent (red).
- **User's selfie:** the hairline sits at the hair, the forehead is face, and the outline follows the shoulders and collar.
- **Harry Kane:** the full head with ears; the beard is part of the face; shoulders and jacket are captured.
- **Pair_01:** the head shape and ears are correct, and the stray marks beside the head are gone (`before_after_pair_01.png`).
- **Rendered before/after:** `before_after_*.png` and `edge_fade_Harry_Kane.png`.

### v5.1: tightly cropped photos

With a precise outline, a subject that runs into the side of a small photo (Harry Kane is 300×390 px) produced straight vertical cuts. v5.1 adds `framing.photo_edge_fade` = 0.15. Clothing is thinned toward a photo side edge that lies more than 5 % of the canvas inside the frame; face and hair are never faded. Neither calibration pair is affected (0 pixels faded). The only change from v5 is that key; the record is `evidence/stage7/FROZEN_v5_1.json`.

## Known limits

- **Things the person holds or hugs belong to the subject.** The two dogs in dev_07 and the shuttle model touching the astronaut in dev_05 are included. The mask editor can remove them.
- **Saturated garments become accents.** With a precise clothing mask, a saturated garment that fills the clothing area can pass the accent test (dev_03's blue suit) and then renders in its own colour, not charcoal.
- **First-run cost.** The first analysis of a new photo takes about 22–50 s longer (outline model) and uses about 2–3 GB of memory while running. Repeat runs of the same photo take about 1 s for this step.
- **Disk and dependencies.** The models add 943 MB in `assets_runtime/models/` and two Python packages (`requirements.txt`).
- **Older styles change too.** v3, v4 and v5 also use the new masks by default, because analysis is shared. Their earlier outputs reproduce exactly with `--segmenter classical`.
- **Facial features.** Precision of the eyes, mouth and so on inside the face is a rendering question (Stage 12), not a mask question.

## Reproduce

```bash
python3 tools/fetch_models.py                                   # build time: models + manifest (verifies SHA-256)
.venv/bin/python tools/mask_review.py --out evidence/stage13_segmentation/masks_models.png \
    references/pair_01/input.jpg benchmarks/development/dev_0{0,1,2,3,4,5,6,7}.jpg
.venv/bin/python tools/mask_review.py --segmenter classical --out evidence/stage13_segmentation/masks_classical.png \
    references/pair_01/input.jpg benchmarks/development/dev_0{0,1,2,3,4,5,6,7}.jpg
.venv/bin/python -m crowd_art.cli run photo.jpg out/dir                      # models (default)
.venv/bin/python -m crowd_art.cli run photo.jpg out/dir --segmenter classical
tools/offline_check.sh .tmp/offline                                          # whole workflow, network blocked
```
