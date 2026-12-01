# Project status: offline crowd-art renderer

Updated 2026-11-20 (Stages 23–26 aerial-crowd style, Stage 27 reframe, Stage 28 effects, Stage 29 phone app 1.1.0; Stages 18–19 on 2026-11-17; earlier text from 2026-10-27). **No 99 % accuracy claim is made, and the evidence below would not support one.**

## One-paragraph summary

A working, fully offline renderer turns a new photo into the approved pale-ground, miniature-people portrait style.

- **Content.** The output is built only from paper, shared-light shadows, and 192 Blender-rendered miniature humans (4 bodies × 6 poses × 8 world headings).
- **Pipeline.** Classical-CV analysis feeds a fitted regional tone target. Placement is calibrated against measured coverage, then a render-driven optimiser refines it. The scene is deterministic and resolution-independent, and exports are tiled, seam-free, and up to 6400 px or more.
- **Interfaces.** A CLI and a PySide6 desktop app.
- **Other styles.** Butterflies and pin nails.

**Calibration pairs.** The result is clearly in the approved family: framing, paper, fringe, light, bare-paper highlights, the red-figure tie, and the light-figure shirt. It is weaker than the AI-made targets in facial crispness, warmth and density of the face, and hair volume.

**User review (Stage 12).** The user rated the v4 pair_01 result at about 70–75 %: features not crisp or dark enough, figures too uniformly dark, face marks reading as dots. v5 (now the default) addresses these with compact 75° figures, broad palettes and local feature contrast. Remaining gaps are listed in `docs/STAGE_12_USER_REVIEW.md`.

**Masks (Stage 13).** The user asked for a precise subject outline. Subject, face, hair and clothing masks now come from two local segmentation models used as analysis helpers. The models have documented weights, verified hashes and an automatic classical fallback, and never draw the artwork.

**New inputs.** The frozen v3 style passed the automatic checks on 7 of 8 untouched held-out NASA portraits. The agent's own visual review accepted only 3 of 8. The main gap was hair colour (brown or blond rendered black), which is fixed in v4. v4, and now v5 (the default), are not validated on untouched data.

## Stage table

| Stage | Status | Evidence | Notes |
|---|---|---|---|
| 0 Reference analysis & contracts | ✅ complete | `docs/STAGE_0.md`, `evidence/stage0/` | hashes verified; measured paper, figure height 0.018, shadow 35°/0.72 h; schemas in `crowd_art/schemas.py` |
| 1 Miniature-human asset pilot | ✅ with stated limits | `docs/STAGE_1_2.md`, `evidence/stage1/` | procedural Blender humans (no third-party meshes); camera 55° chosen by measured aspect; sun v3 matches the targets' shadow length and darkness; close-up realism is limited (no faces or cloth folds) |
| 2 Atlas & compositor | ✅ | `evidence/stage2/stage2_report.json` | premultiplied linear; 0 unexplained pixels; background-only equals paper; tiled equals monolithic |
| 3 Input analysis & tone target | ✅ (masks estimated) | `docs/STAGE_3_4.md`, `evidence/stage3/` | EXIF, eye-based similarity framing (no rotation), GrabCut and skin masks, accent isolation (tie yes, selfie shirt no) |
| 4 Measured coverage response | ✅ | `evidence/stage4/` | monotone lookups per palette group; darkest attainable about 0.17–0.20 × paper (reported limit) |
| 5 Feature-preserving placement | ✅ | `docs/STAGE_5_6.md`, `evidence/stage5_6/` | seeded, partial-Lloyd, footprint spacing, centroid-corrected anchors, fringe layer |
| 6 Render-driven optimisation | ✅ with weakness | `evidence/stage7/render_verification/*/report.json` | foreground tone error −38 %; **face only −5 %** |
| 7 Joint fit & freeze | ✅ v3 frozen | `docs/STAGE_7.md`, `evidence/stage7/FROZEN.json` | bounded Powell fit of 9 shared scalars on both pairs; known 5° shadow-direction deviation |
| 8 New-input evaluation | ⚠️ done; failures found | `docs/STAGE_8.md`, `evidence/stage8/` | held-out v3: 7/8 automatic, **3/8 agent-visual**; failure log F1–F7; v4 hair fix is development-only |
| 9 Desktop app | ✅ (offscreen-tested) | `docs/STAGE_9_10.md`, `evidence/stage9/` | stale jobs dropped; export from the saved scene; mask editor; project reopen |
| 10 Butterflies & pin nails | ✅ implemented, unvalidated | `evidence/stage10/` | own Blender assets, palettes, lookups; no reference exists |
| 13 Precise outline (local segmentation helpers) → v5.1 | ✅ default; classical fallback | `docs/STAGE_13_SEGMENTATION.md`, `evidence/stage13_segmentation/` | BiRefNet portrait matte + MediaPipe part labels, verified local weights, cached per photo; tight crops fade at the photo edge |
| 12 User review → v5 | ✅ frozen, default; not validated | `docs/STAGE_12_USER_REVIEW.md`, `evidence/stage12_user_review/` | 75° compact figures in face/hair (atlas v2), broad palettes with colour shares, local feature contrast; eyes still less crisp than the example |
| 14 Assembly animation | ✅ app + CLI | `docs/STAGE_14_ANIMATION.md`, `evidence/stage14_animation/` | figures start scattered and walk in (walk cycle, 8 headings) to form the artwork; last frame equals the still; 16–28 ms/frame (numba), live playback, MP4 export |
| 15 Speed + people-shaped figures (v6) + sharp zoom | ✅ v6 default; not validated | `docs/STAGE_15_PEOPLE_FIGURES.md`, `evidence/stage15_people_figures/` | runs 83→34–40 s (compiled renderer, incremental optimiser loss, exact paper); subject figures from the 55° camera at example-like sizes; app re-renders the zoomed view at screen resolution; eyes slightly lighter than v5.1 |
| 16 Goal match → v7 | ✅ v7 default; not validated | `docs/STAGE_16_GOAL_MATCH.md`, `evidence/stage16_goal_match/` | goal distance 47.6 (v5.1) / 49.3 (v6) → 37.1: dense tonal mixture of light/tan/dark/ink figures solved from measurements, ink lines, compact face figures, warm goal-derived palettes, fuller hair, denser tie; eyes, skin wash and lighting still short |
| 17 Correct an area | ✅ app + CLI | `docs/STAGE_17_CORRECTIONS.md`, `evidence/stage17_corrections/` | paint over a wrong part, choose darker / lighter / more detail / smoother / redraw / fill in / remove; only that area is re-placed and re-optimised (6–10 s, nothing beyond ~20 px of it changes), undo/redo exact, corrections saved with the project and kept on re-render |
| 18 Readable motifs → people v8, sharp zoom to 16× | ✅ v8 default; not validated on untouched data | `docs/STAGE_18_READABLE_MOTIFS.md`, `evidence/stage18_v8/` | user: zoomed motifs "look pixelated". Standing people in the skin, compact figures in feature detail zones, log-uniform sizes with large tail, dense light garments, eye lift; goal distance v7 37.1 → v8 35.95 before the eye lift, 37.75 with it (the lift was chosen by eye: crisp almond eyes on light skin as in the goals; the score's eye region prefers the goal's darker lids); zoom detail to 48,000 px, max zoom 16×; 10 fresh public-domain portraits all recognisable (agent visual check) |
| 19 Butterflies & pin nails v2, films, caption, mockup | ✅ defaults; fitted on one goal image each | `docs/STAGE_19_MOTIFS_V2_AND_FILMS.md`, `evidence/stage19_motifs_v2/` | new Blender models (veined/spotted butterflies at 75°, glossy painted nails at 60°), goal-derived palettes, tone-matched colours; films: butterflies flutter in, nails drop in, camera "reveal" pull-back from the eyes, 9:16 vertical; caption (a name/date written with motifs); gallery mockup export |
| 20 Gallery-grade desktop UI | ✅ offscreen-tested only | `docs/STAGE_20_UI.md`, `evidence/stage20_ui/` | redesigned app: header view switcher (Photo · Masks · Artwork · Film · Mockup), style cards, light/dark theme, drag-and-drop, staged render overlay with live preview, before/after split, caption, film choices (gather/reveal, motions), gallery mockup, shortcuts sheet; all four UI smoke tests pass; not yet used on a real screen |
| 21 Flutter mobile app (iOS; Android code untested) | ✅ iOS simulator (debug) | `mobile/README.md`, `mobile/evidence/` | fully offline Dart engine (BlazeFace eyes + selfie-multiclass masks on device, tone target, seeded placement), GPU drawAtlas rendering, all three styles (v8 / v2 assets), walk / flutter / drop films with MP4 export, zoom to 40× redrawn sharp, 4096 px PNG share; compose 0.6–4.4 s in a debug simulator build; faces ~7 levels darker than desktop and no optimiser; Android build blocked by disk space; no physical device or release build tested |
| 22 Mobile studio: desktop features on the phone | ✅ iOS simulator (Maestro) + iPhone release build | `docs/STAGE_22_MOBILE_STUDIO.md`, `mobile/evidence/studio_2026-11-18/` | new home (filters, latest, share/delete) and studio with 7 tools: Style, Tone (whole picture or painted area: brightness, contrast, density, motif size, sharpness), Refine (redraw / fill in / remove with fill-closed-shapes brush), Caption, Animate (gather order + duration, reveal; MP4 for both), Frame (mockup), Export (2048/4096/6144); undo/redo; Dart port of area corrections, sharpness and caption; 18 Flutter tests pass |
| 23 Aerial-crowd drawing style (new 4th style) | ✅ app + CLI; tuned by eye, not independently reviewed | `docs/STAGE_23_AERIAL_CROWD.md`, `evidence/stage23_aerial/` | study of about 20 Craig Alan *Populus* works → own Blender figure set (4 bodies × 13 poses incl. run/wave/lying × 8 headings, 60° camera, long soft lower-left shadows) + new engine: sparse crowd draws only darks and contours, flow-following streams, strands in masses, face-relative exposure, red-lip accent, stray walkers; 12/12 test portraits recognisable (agent check), 5–10 s each; film, zoom and area corrections work |
| 24 Aerial v2 after user review | ✅ app + CLI default for `aerial`; tuned by eye | `docs/STAGE_23_AERIAL_CROWD.md` §6, `evidence/stage24_aerial_v2/` | the user found v1 faces hard to recognise (skin crowded). Now bare skin and broad shadows are left open; only features (eyes, brows, nose, mouth, ears), beards (hair grain) and narrow marks (scars, glasses) are drawn; figures are finer. Skin density on Clyburn 0.125 → 0.015. Still weak: nose, moustache and lips merge on some faces |
| 25 Aerial v3: per-face landmarks | ✅ app + CLI default for `aerial`; tuned by eye | `docs/STAGE_23_AERIAL_CROWD.md` §7, `evidence/stage25_aerial_v3/` | MediaPipe face mesh (478 pts, offline via LiteRT, Apache-2.0) gives each face's own lids, irises, brows, nose, lips and jaw. Eye whites kept open, open lid band, nose sides and nostrils, lip line apart from the moustache, beards by hair grain (grey goatee kept, no false beards on women), face contour, ears, glasses; red lips only for real lipstick |
| 26 Aerial v4: files of walkers | ✅ app + CLI default for `aerial`; tuned by eye | `docs/STAGE_23_AERIAL_CROWD.md` §8, `evidence/stage26_aerial_v4/` | after the user's third review and 9 Craig Alan references: lids, lip lines, nose sides/base and jaw laid as files of walkers along each face's landmarks; iris and nostrils as small dark clusters; crease above the eye only; teeth open per pixel; v2 hair restored; bald scalp and ear outline; three-quarter faces framed by a turn-robust face size |
| 27 Manual reframe | ✅ desktop app + CLI (`--frame`) | `docs/STAGE_20_UI.md` (Update 2026-11-20), `evidence/stage27_reframe/` | Reframe… on the photo card (⌘⇧F): move/resize a crop frame at the style's aspect when the automatic framing is wrong; "Automatic framing" goes back; saved in the project. Phone app not yet |
| 28 Craig Alan effects (Aerial v5) | ✅ app + CLI default for `aerial`; tuned by eye | `docs/STAGE_28_EFFECTS.md`, `evidence/stage28_effects/` | studied on 12 Craig Alan portraits: crowd breaking away, trail of walkers leaving/arriving, open lit side, bottom drift. Automatic by default (best spot from open ground, crowd mass, distance from the features, balance); Effects section in the app for My choice / Off |
| 29 Phone app 1.1.0: Aerial crowd, Reframe, Effects | ✅ Android APK + iOS build; tested on simulator/emulator | `docs/STAGE_22_MOBILE_STUDIO.md` (Update 2026-11-20), `mobile/evidence/stage29_aerial_mobile/`, `mobile/dist/CrowdArt-1.1.0-android.apk` | Dart port of the aerial v5 engine (face mesh on device, feature files, effects), Reframe for all styles, Effects tab; 22/22 Flutter tests; no area edits / captions for aerial on the phone yet |
| 11 Final evidence & packaging | ✅ technical | `docs/STAGE_11.md`, `evidence/stage11/` | full workflow passes with the network blocked; determinism byte-identical; no reference special cases |

## Key numbers

| | |
|---|---|
| Typical run (M4) | 41–49 s per portrait with v7 (31–40 s with v6) (Stage 15–16; +~27 s the first time a photo is analysed); 5120×6400 export ≈12 s |
| Figures per portrait | 28k–48k |
| Python heap peak | 230–410 MB |
| Decoded people atlas | 101 MB; sprite cache bounded at 512 MB |
| Tests | 58/58 (`.venv/bin/python -m pytest -q tests`) |
| Held-out (v3, untouched, n=8) | automatic 7/8; agent visual 3/8; no confidence bound computed (not all passed, sample tiny and correlated) |

## Failures and limits (most important first)

1. **Hair colour (F3).** v3 renders all hair dark. v4 fixes clearly light hair. Brown hair photographed dark still renders black.
2. **Face crispness and density.** The targets fill faces with dense warm marks and crisp lids. Ours uses more bare paper, and the eyes are softer. The optimiser barely improves faces (F7).
3. **Detection.** The Haar eye cascade fails on tilted or monochrome faces (hel_05, dev_07), and framing then falls back to a face-box estimate.
4. **Masks** are estimated, not human-checked. With the classical fallback there are occasional leaks (hel_04 hair clump). The model masks are much tighter, but include things the person holds or hugs (Stage 13).
5. **Style deviations.** Shadow direction is about 40° against the targets' 35°. Hair volume is not exaggerated as in the targets. Saturated blue suits turn charcoal.
6. **Assets.** Clean CG mannequins with 6 poses. Fine at output scale, simple at ×4 inspection.
7. **Evidence quality.** The calibration pairs are related. The benchmark is small and correlated (NASA studio portraits). There was no independent human review.

## Recommended next steps (highest value first)

1. **Human review:** blind A/B ratings of the held-out boards using the protocol's 1–5 rubric.
2. **A fresh held-out set** with glasses, beards, grey and blond hair, low light, and casual photos, to validate v4 honestly.
3. **Optimiser scheduling.** Importance-proportional proposals with smaller tiles on faces, to close the face-crispness gap.
4. **Better hair segmentation and colour estimation.** This needs a non-neural matting/colour model or an optional documented local model with a fallback.
5. **A richer human asset library** (licensed scans or sculpted figures), dropped into `blender_assets/build_atlas.py`. This would most improve close-up realism.

## How to run

See `docs/QUICKSTART.md`. In short: `.venv/bin/python -m crowd_art.ui.app photo.jpg` or `.venv/bin/python -m crowd_art.cli run photo.jpg out/dir`.
