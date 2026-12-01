# Stage 18: readable motifs at every zoom (people v8) and sharp zoom to 16×

Status: **done; v8 is the default `people` style (v7 kept as `people_v7`). Not validated on untouched photos.**

The user (2026-11-17): "when zoomed the details/motifs look pixelated instead of looking like motifs of different sizes like in the reference."

## What was wrong

**1. The motifs themselves.** Side by side with the approved goal at the same scale, v7's face was a carpet of compact figures seen from above (75°).
- Each figure reads as a round blob, and all were nearly the same size (0.0042–0.006 of the canvas).
- Light figures and near-black figures were mixed at random pixel by pixel (the tonal mixture), so the skin read as salt-and-pepper noise, like pixels.
- The goal's face figures are standing people: body, legs, dark head and a shadow, in clearly different sizes. Only the dark lines are packed tight.

**2. The app's zoom.**
- The sharp-zoom renderer stopped at 16,000 px. That is 11.4× the preview, and on a Retina screen only 5.7× logical zoom.
- Zoom went up to 40×, so most deep zoom showed a magnified, smoothed picture instead of re-drawn figures.

## v8 (tools/make_v8_dev.py → `people_v8_frozen.json`)

**Placement and sizes.**
- **Light and mid skin are drawn with standing 55° people.** Dark features, ink lines and hair keep the compact figures that make dense darks.
- **Detail zones** (`placement.detail`, new and opt-in): where the importance map is high (eyes, brows, nose, mouth; W ≥ 2.6), skin figures are compact and 20 % smaller, so the features stay crisp. The optimiser's inserts and asset swaps follow the same rule.
- **Size law** (`placement.size_law`, new and opt-in): heights are log-uniform in each region's range, and 9 % of figures are 1.4–2.1× larger (never in detail zones). The result is motifs of clearly different sizes.

**Tone and colour.**
- **Denser, brighter light skin.** e55 figures cover less per figure, so the mixture densities are raised and re-solved (`tools/mixture_calib.py --solve`). Light-skin figures are as bright as the paper (gain 1.55, light skin and hair), which fills the face densely as in the goal (coverage 0.70–0.74, goal 0.64–0.80).
- **Warmer, more coloured skin palettes.** The goal has 8–19 % coloured figure pixels in the face.

**New engine options, available to any preset.**
- **`palettes.groups.<g>.tone_match`:** each figure's colour is drawn with weights favouring the colour that makes the local tone (Gaussian in L\*).
  - v8 does not use it for people, because it scored worse: smooth, but without the goal's light/dark mix.
  - The butterfly and pin-nail v2 styles use it.

Every option is opt-in: v1–v7 render exactly as before, and all 33 tests pass.

### Measured (tools/goal_score.py, both calibration pairs, lower is better)

| step | distance | what changed |
|---|---|---|
| v7 | 37.1 | |
| a | n/a (not scored) | e55 skin + size law: readable people, speckled skin |
| b | 44.4 | + tone-matched colours: smooth, but loses the goal's light/dark mix |
| f | 40.0 | v7 mixture re-solved, denser: readable, features soft |
| g | 38.6 | + detail zones: eyes, nose and mouth crisp again |
| i | 38.1 | + warmer, more coloured palettes |
| j | 37.8 | + denser light/mid skin |
| k | 35.8 | + light-skin figures as bright as paper |
| v8 (+ light garments) | 35.95 | dense paper-bright figures on white/cream clothing (a fresh photo's cream jacket had vanished) |
| **v8.1 (+ eye lift, default)** | **37.75** | socket skin lifted toward paper: eyes read as crisp lids and iris on light skin, as in the goals; chosen by eye (the score's eye region prefers the goal's darker lids) |

Evidence:
- `evidence/stage18_v8/v8_pair_01`, `v8_pair_02`: full projects.
- `.tmp/zoom/c*.png`: development crops, goal on top.

## Sharp zoom (crowd_art/ui/app.py)

- **Detail renders up to 48,000 px on the long edge.** Only the visible area is drawn, so cost is bounded by the screen size.
- **Zoom capped at 16 screen px per image px.** Figures then stay within about 2× of their sprite resolution (cubic up-sampling), so they never turn into magnified pixels.
- **Checked:** `tools/zoom_ui_smoke.py --zoom 14` shows people at 14× in the app, and the overlay equals a direct render (max 1 level difference).

## Limits

- The figures are clean CG mannequins with no faces or cloth folds. At 10× and more they read as people but are simple. A richer human library (sculpted or scanned figures) would most improve close-ups.
- The goal's eyes are drawn almost photographically by its AI generator. Ours are drawn by figures and are less detailed.
- Development used the two calibration pairs only.

## v8.2 (2026-11-17, later): micro-motifs, face pass, smooth skin

The user asked for quality at least equal to the AI-made references, with the rules kept strict: motifs and paper only.

| change | key |
|---|---|
| Figures shrink smoothly to 40 % in the core of the features (importance 2.5 → 4.5), so eyes, lips and nostrils are drawn with many fine figures. | `regions.face.micro` |
| A second optimisation pass on the face only, with half-size tiles and a lower residual threshold. | `optimization.face_pass`, `pipeline.face_pass` |
| Each skin figure's colour follows the local tone. | `tone_match` on the skin groups, sigma 20 L\* |

**Result.**
- The eyes now read as crisp almond shapes with iris and lids, and the skin modelling is smoother.
- Comparison: `.tmp/zoom/micro_cmp2.png` (goal, v8.1, and two v8.2 variants).
- Goal distance 37.75, the same as v8.1.
- Runs take about 60 s instead of 30 s.
- The 10 fresh portraits were re-rendered: `evidence/stage18_v8/fresh_contact_sheet.png`.

**Still short of the goal.**
- The goal's face has continuous, painterly shading (an AI skin wash) and near-photographic eyes.
- With motifs only, ours has visible figure grain in the skin and simpler eye detail.

## v8.3 (2026-11-17): the details the user listed against the goal

The user's list: proportions, a V-shaped black jacket that spreads and breaks up, motifs spread around the top of the hair, the collar, a sharp inner hairline, clearly visible ears, and no cut-off hair above the right ear. Rules stay strict (motifs and paper only). All changes are opt-in preset keys.

| detail | cause found | change (key) |
|---|---|---|
| hair cut above the right ear | segmentation labelled part of the hair, and slivers beside the cheeks, as *clothing* (large garment figures) | garment labels above eye level, and thin slivers hugging the head down to the chin, go to the nearest of hair or face (`framing.mask_fix`) |
| V-shaped jacket that breaks up | dispersal only faded the bottom and the far sides; the explicit densities of the shirt and tie ignored it | the bust half-width narrows from 0.29 at 74 % height to 0 at the bottom (γ 1.1, measured row by row on both goals), with a 0.08 fade band; explicit garment densities thin with it (`framing.dispersal.v`) |
| jacket like the goal's crowd | figures too small and too uniform: coverage 0.31 vs 0.40, colour share 0.03 vs 0.07 | larger figures (0.0125–0.0175), a darker curve (fmin 0.14), navy, grey, rust, mustard and red figures in the mix |
| tie and shirt below the photo | the photo's last row was continued straight down: a full-width tie to the bottom and a light shirt strip | the tie ends in a point; below the photo the jacket closes under it (`regions.accent.tip`) |
| motifs spread around the hair | the hair volume ended in a hard contour | a halo of hair figures continuing from the dense edge and thinning out to 0.055 of the canvas (`regions.hair.volume.halo`) |
| sharp inner hairline | soft mixed boundary | a thin band of dense, small, dark figures where dark hair meets the forehead; grey or light hair stays soft (`regions.hair.hairline`) |
| visible ears | ear edges fell inside the ink lines' edge margin | ears are found as the parts of the face mask that stick out of its smoothed oval; they are outlined, and their inner ridges drawn (`regions.face.ears`) |
| collar | no lines in light garments | long dark ridges inside light garments drawn with dark figures; texture, and lines alongside the jacket edge, are left out (`regions.clothing.lines`) |

**Checked on all 10 fresh portraits.** Three regressions were found and fixed on the way:
- cheek outlines, fixed by detecting the ears as bumps;
- a shoulder turned into face, fixed by limiting the mask fix;
- scribbles on a textured jacket, fixed by keeping long lines only.

**Score.** Goal distance 37.51, the best of the v8 line with the eye lift (v8.2 37.75; v7 37.1).

**Evidence.**
- `~/Desktop/Goal_vs_ours_pair_01.png`, `_pair_02.png`, `Ten_fresh_portraits_v8.3.png`
- `evidence/stage18_v8/`

**Still different from the goal:**
- The goal's skin is darker, with sculpted shading, and its eyes are near-photographic: its AI generator paints a wash under the figures, which the strict rules exclude (the user chose that).
- The goal's shirt is mostly bare paper; ours is filled with light figures.
- The goal's tie is a brighter red.

## v8.4 (2026-11-17): face shading, hairline trail, mouth and moustache, eyes, shirt, tie

User points:
- the face shading;
- the shirt;
- the tie colour;
- "the mouth and mustache is slightly different";
- "a trace or trail of whites in the inner hairline";
- the app must work on any image.

Every change is an opt-in preset key, checked on both pairs and on all 10 fresh portraits.

| point | cause found | change (key) |
|---|---|---|
| white trail under the hairline | the forehead tone jumped from black hair to near-paper at the mask edge; darkening it only added more near-white figures | the skin tone darkens gradually over 0.018 of the canvas into dark hair, and no near-white figures are used in that band (`regions.hair.hairline_shade`) |
| flat, light face | the analysis estimated the lighting with a blur that mixes in hair and beard, so the skin beside them looked brightly lit | the lighting is estimated from skin pixels only, and more of the local light and shade is kept, alpha_local 0.45 (`regions.face.illum_masked`) |
| moustache and lip line too solid | the finest, densest figures packed the darks into a black mass | in a mouth zone, dark figures are 40 % less dense and not shrunk below 65 %, so the moustache is spaced dark figures and the lip line thinner (`regions.face.mouth_zone`) |
| eyes: a dark mass, small whites | figures larger than the whites spilled over them; the iris was near black | open whites (`regions.face.sclera`); the iris drawn mid-dark and textured, with a dark pupil at its centre; only strong lines under the eye; the finest figures (28 %) in the eye zone (`regions.face.eye_zone`) |
| shirt too filled | too many light figures | light garments at 1.6 instead of 3.2 figures/h² |
| tie brick red | a shadowed tie gave a dark accent colour | accent lightness floor 0.42 (`palettes.accent_params.min_lightness`) |
| scribbles on a light blouse (fresh photo) | collar-line detector on the hem | collar lines only within 1.5 interocular distances of the chin |

Comparisons: `.tmp/detail/k7_hairline.png`, `m10_mouth.png`, `eyes_e5_e6.png`; `~/Desktop/Goal_vs_ours_pair_0*.png`.

**Costs.** Runs take 90–100 s instead of about 60 s (about 80k figures). goal_score rises to about 38.9, because its eye region prefers the goal's darker lids; the eyes were chosen by eye at 3× zoom, where the user judges.

## v8.5 (2026-11-17): tie, jacket spread, neck and collar

| point | change (key) |
|---|---|
| neck blended into the shirt | below the chin, the local-lighting lift fades out, so the neck keeps its real shadow and reads as a dark column, as in the goal (`regions.face.neck`) |
| collar points missing | lower ridge threshold for collar lines within 0.9 interocular distances of the chin, on plain fabric only; patterned or textured garments keep the normal threshold, so they don't turn into scribbles (`regions.clothing.lines.neck_threshold`) |
| tie brick red, too wide-looking | vivid lit red: saturation ≥ 0.85, lightness ≥ 0.5, gain 1.25, fewer light and dark figures (`palettes.accent_params`: `gain`, `min_lightness`, `min_saturation`) |
| jacket a clean V block | wider V fade band; garments thin toward their outer edge (`framing.dispersal.edge_break`); extra walkers scattered around the lower bust (`scatter.near_boost`) |
| shirt too filled | light garments 1.0 figures/h² (mostly paper, as in the goal) |

Checked on both pairs and 4 fresh portraits (one patterned blouse caused the plain-fabric rule). Goal distance about 38.5 (v8.4 39.1).
