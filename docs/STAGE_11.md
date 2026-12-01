# Stage 11: final evidence and packaging

Status: **PASSED** for the technical gates. The visual style gate has been judged only by the agent, not by an independent reviewer.

## Offline release workflow, with the network blocked

```bash
tools/offline_check.sh evidence/stage11/offline      # log: evidence/stage11/offline_log.txt
```

Every step runs under `sandbox-exec '(deny network*)'`. The script first proves the network is really blocked: `curl` fails inside the sandbox.

| step | result |
|---|---|
| import → analysis → placement → optimisation → render (people, frozen preset) | 28,731 figures, 24.7 s, Python heap peak 391 MB |
| reopen the project → tiled export at **5120×6400** PNG from the saved scene | **9.0 s**, same scene hash |
| TIFF export, 1600×2000 | 1.2 s |
| butterflies style | 8,165 motifs, 6.3 s (no optimisation) |
| determinism: same input, settings and seed run twice | **identical canonical scene hash** (`bc90b075…`); the two 6400 px PNGs are **byte-identical** (`cmp`) |
| test suite (17 gates) | 17 passed |

## Integrity checks

- **No source-photo underpainting.**
  - `render_scene` has no source or target parameter, and a test enforces this.
  - With motifs off, the output equals the paper exactly.
  - Every changed pixel is explained by an object's alpha or its shadow: 0 unexplained.
- **No reference-specific code.** Searching the runtime package (`crowd_art/`, excluding the evaluation tools) for `pair_0`, the original filenames, `target.png`, and `references/` finds **nothing**.
- **No network or API code.** Searching the runtime package for `urllib`, `requests`, `http(s):`, `socket`, and `api_key` finds **nothing**. Network access exists only in the build-time `tools/fetch_benchmark.py`.
- **No generative models anywhere.** Detection uses OpenCV Haar cascades shipped inside the wheel. Masks originally used GrabCut and colour statistics only. Since Stage 13 they come by default from two local, non-generative segmentation models with verified weights (`docs/STAGE_13_SEGMENTATION.md`), and GrabCut remains the automatic fallback.
- **Seam-free tiling.**
  - Small scenes: tiled and monolithic renders agree to 3·10⁻⁸ (0 sRGB8 levels), per the test.
  - The 6400 px export: 80-px strips around the 1024-px tile boundaries were re-rendered untiled and compared byte for byte, with a maximum difference of **0**.
  - The larger pixel-to-pixel differences seen at two boundaries are therefore image content, not seams (`seam_crop_x4_col2048.png`).
- **Reference integrity.** `tools/verify_references.py` returns OK for all 4 files, and is also covered by a test.

## Package contents

| | |
|---|---|
| Source | `crowd_art/` (about 3,000 lines), `blender_assets/` (asset build code), `tools/` (stage tools), `tests/` |
| Runtime assets | `assets_runtime/` (people 192, butterflies 72, pin nails 36 assets; 7.7 MB compressed; people atlas 101 MB decoded) |
| Presets | `people_v4_frozen.json` (default), `people_v3_frozen.json` (the version evaluated on held-out data), `butterflies_v1.json`, `pin_nails_v1.json`, plus history (`v0`, `v1_dev`, `v2`, `v3_dev`, `v3_candidate`, `v4_candidate`) |
| Calibration | `crowd_art/style/calibration/coverage_*.json` |
| Environment | `requirements.lock` (Python 3.11.9, numpy 2.4.6, scipy 1.17.1, opencv-python-headless 4.14.0.94, pillow 13.0.0, PySide6 6.12.0); Blender 5.2.3 needed only to rebuild assets |
| Machine | Apple M4, 10 cores, 32 GB, macOS (Darwin 25.2) |

**Not done in packaging:**

- There is no signed `.app` bundle or installer. The application runs from the venv (`docs/QUICKSTART.md`).
- Cross-platform raster identity was not tested; only same-machine identity was shown.
