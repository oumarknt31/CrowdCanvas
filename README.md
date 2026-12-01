# CrowdCanvas — Part 2: offline crowd-art engine, desktop app and phone app

Turns a portrait photo into an artwork made of thousands of tiny figures: **People**, **Aerial crowd** (seen from above,
with break-away and trail effects), **Butterflies** and **Pin nails**. Everything runs offline: no cloud, no API keys,
no generative image models.

Part 2 was designed and built by **Oumar Kante**. Part 1 (May 2026, the team prototype) is on the `main` branch.

| Part | Where |
|---|---|
| Engine (analysis, sampling, rendering, presets) | `crowd_art/` |
| Desktop app (PySide6) | `crowd_art/ui/` — run `python -m crowd_art.ui.app` |
| Command line | `python -m crowd_art.cli --help` |
| Phone app (Flutter, Android + iOS) | `mobile/crowd_art_mobile/` |
| Tests | `tests/` (pytest), `mobile/crowd_art_mobile/test/` (flutter test) |
| Design notes and progress, stage by stage | `docs/` (start with `docs/STATUS.md`) |

### Setup

```
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.lock
.venv/bin/python -m crowd_art.ui.app
```

### Not in this repository

- **Photos of other real people and third-party artworks** (celebrity test photos, the artist's works that were studied).
  Included: Oumar's own photos (calibration pairs, app samples) and public-domain portraits (`references/fresh/`,
  `benchmarks/`) used by the tests.
- **`assets_runtime/models/BiRefNet-portrait-epoch_150.onnx`** (973 MB, over GitHub's file limit). Get it from the
  link in `assets_runtime/models/manifest.json` (the app falls back to classical masks without it).
- **Blender renders** (`blender_assets/out/`), rebuilt with `blender_assets/run_build.sh`. The atlases the engine reads are in `assets_runtime/`.
- **Built apps** (APK) and the evidence images.

---

## Original build brief

This kit gives an AI coding agent a staged specification for building an offline artwork renderer that aims to reproduce the approved miniature-people portrait style.

**It is a development brief, reference pack, and agent-prompt kit. It is not a new finished renderer, and it does not establish 99% visual accuracy.**

The earlier reference images were produced with an image-generation model. The earlier browser app was a procedural approximation. Reproducing the approved look without generative inference requires a dedicated graphics engine, good assets, style calibration, and evaluation on new images.

## Start in this order

1. Give the whole extracted folder to your coding agent. Keep the reference files together with their manifest.
2. Paste `prompts/MASTER_AGENT_PROMPT.md` as the project instruction.
3. Ask it to read `BUILD_BRIEF.md`, `specs/STYLE_CONTRACT_STARTER.json`, `specs/SCENE_AND_MODULE_CONTRACT.md`, and `specs/ACCEPTANCE_PROTOCOL.md` before implementing.
4. Execute the prompts in `prompts/STAGED_AGENT_PROMPTS.md` one stage at a time. Review the stage's actual images and evidence before moving on. A successful test command alone does not establish visual quality.
5. Start with the people style. Calibrate the miniature assets and renderer before spending time on the finished interface. Add butterflies and nails through the same renderer architecture after the people pipeline is credible.
6. Use the two pairs for calibration, then freeze the shared style preset and evaluate separate new inputs. Keep the benchmark separate from the two references.

## Files

- `BUILD_BRIEF.md`: architecture, equations, asset pipeline, renderer, optimizer, UI, and quality trade-offs.
- `prompts/MASTER_AGENT_PROMPT.md`: a complete project instruction to paste into a coding agent.
- `prompts/STAGED_AGENT_PROMPTS.md`: sequential implementation prompts, deliverables, and gates.
- `prompts/ACTUAL_IMAGE_GENERATION_WORKFLOW.md`: the workflow actually used in this conversation, including the last successful prompt. Historical reference only; it is not an offline rendering algorithm.
- `specs/STYLE_CONTRACT_STARTER.json`: measured background estimates plus explicitly uncalibrated starting parameters. Do not treat it as a fitted or approved preset.
- `specs/ACCEPTANCE_PROTOCOL.md`: visual tests, mechanical tests, held-out evaluation, and the meaning of a 99% claim.
- `specs/SCENE_AND_MODULE_CONTRACT.md`: proposed coordinates, data records, interfaces, and cache/determinism rules.
- `references/pair_01/input.jpg` and `target.png`: the original portrait photo and the approved crowd-art reference with the red tie.
- `references/pair_02/input.jpg` and `target.png`: the latest selfie and the corrected crowd-art output matching the approved reference.
- `REFERENCE_MANIFEST.json`: exact pairing, file dimensions, hashes, and provenance notes.
- `tools/verify_references.py`: verifies the four files have not changed; uses Python's standard library.
- `RESEARCH_SOURCES.md`: primary sources for the main graphics ideas and implementation components.

The kit intentionally excludes the rejected orange/continuous-skin rendition. Both targets are style examples, not photographs or physically validated 3D scenes. The second target was generated as an edit of the first; the examples are related.

## Scope of the first release

Target a local desktop application with a headless rendering core. People, butterflies, and pin nails are the final three dropdown styles. The approved people style is the first calibration target. No cloud inference, API keys, generative image models, or runtime downloads.

Python, NumPy/SciPy/OpenCV, PySide6, and locally authored or properly sourced Blender assets are a practical starting stack. The build agent must verify compatible dependency versions on the actual machine and record them. The required runtime path can use manual masks and ordinary image processing without neural models.

For the competition, judge the actual output, not the UI or a high similarity number dominated by empty background. Compare the portrait at normal viewing size and inspect individual motifs at high magnification.

---

## Built software (added 2026-10-27)

The staged build lives alongside this kit. Start with `docs/STATUS.md` (stage status, evidence, failures, next steps) and `docs/QUICKSTART.md` (install and run). Per-stage reports are in `docs/STAGE_*.md`, and images and measurements are in `evidence/`. Nothing in the original kit files above was modified except this appended section.
