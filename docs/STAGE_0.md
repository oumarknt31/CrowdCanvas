# Stage 0: reference analysis and project contracts

Status: **COMPLETE.** The starter preset remains **UNCALIBRATED**. This stage makes no accuracy claim.

Reproduce every number in this document with:

```bash
cd Crowd_Art_Offline_Build_Kit
python3 tools/verify_references.py                       # hashes (stdlib only)
.venv/bin/python tools/measure_reference_style.py --out evidence/stage0
```

The evidence is in `evidence/stage0/`: `reference_measurements.json`, the annotation overlays, the pixel-class maps, and the ×4 close-ups.

## 0.1 Reference integrity

`tools/verify_references.py` printed `OK` for all four files (pair_01 input/target and pair_02 input/target), and the SHA-256 values match `REFERENCE_MANIFEST.json`. The renderer never reads these files. The analysis tools only read them.

| File | Role | Size |
|---|---|---|
| pair_01/input.jpg | content/pose for calibration pair 1 | 1116×965 |
| pair_01/target.png | **primary style authority** (RGBA with an all-255 alpha) | 1122×1402 |
| pair_02/input.jpg | content/pose for calibration pair 2 (selfie, large ceiling) | 1152×2048 |
| pair_02/target.png | approved style-preserving **edit of pair_01's target** (not independent) | 1122×1402 |

## 0.2 Observed facts (direct pixel measurement, method in `crowd_art/evaluation/reference_stats.py`)

| Quantity | pair_01 | pair_02 | Method / caveat |
|---|---|---|---|
| Canvas | 1122×1402 (0.800 aspect = 4:5) | same | file header |
| Paper, corner median sRGB8 | (237,228,217) | (237,229,219) | 4 corner patches of 12 %, includes sparse people |
| Paper, *unmarked* median sRGB8 | (239,231,221) | (239,231,221) | pixels ≥6 px from any non-paper pixel |
| Paper luma std (unmarked) | 3.2 | 2.6 | sRGB8 levels |
| Paper fine grain std (σ<2 px) | 1.8 | 1.1 | high-pass |
| Paper mottling std (2–24 px band) | 7.3 | 6.6 | band-pass, so the texture is mostly low-frequency mottling |
| Isolated fringe figures detected | 65 | 62 | sparse zones, connected components, auto-detected (not hand-checked) |
| Fringe figure height, median | 25 px = **0.018 × longest edge** | 26.5 px = **0.019** | bbox of figure pixels, excluding the shadow |
| Fringe figure h/w | 2.09 | 2.17 | |
| Shadow direction (0°=right, 90°=down) | median 34°, IQR 30–42° | median 36°, IQR 29–40° | feet→shadow centroid; some detections hit a neighbor's shadow |
| Shadow length / figure height | median 0.74, IQR 0.61–0.95 | 0.71, IQR 0.60–0.82 | 98th percentile of shadow pixel projection |
| Shadow darkness (1 − shadow/paper) | 0.12 | 0.11 | soft and light gray |

Region statistics use the agent-annotated polygons in `annotations/pair_0X_target.json`. Those polygons were drawn by the agent, checked against the overlay, and are **not human-checked ground truth**. Fractions are of region pixels. "Coverage σ6" is the non-paper fraction after a σ=6 px blur, given as p10/p50/p90.

| Region | p01 paper / figure / shadow | p01 coverage σ6 | p02 paper / figure / shadow | p02 coverage σ6 |
|---|---|---|---|---|
| hair | 0.11 / 0.82 / 0.08 | .60/.98/1.0 | 0.06 / 0.89 / 0.05 | .80/.99/1.0 |
| face | 0.27 / 0.64 / 0.09 | .28/.83/.99 | 0.15 / 0.80 / 0.05 | .64/.89/.99 |
| eyes | 0.05 / 0.86 | .85/.96/.99 | 0.05 / 0.90 | .88/.97/1.0 |
| mouth | 0.21 / 0.72 | .50/.86/.96 | 0.12 / 0.85 | .74/.92/.99 |
| neck/collar | 0.60 / 0.35 | .05/.29/.97 | 0.07 / 0.89 | .75/.98/1.0 |
| tie / shirt body | tie 0.12 / 0.82 | .42/.99/1.0 | shirt 0.50 / 0.40 | .03/.54/.85 |
| jacket | 0.46 / 0.41 / 0.14 | .01/.58/.99 | (none) | |
| fringe | 0.92 / 0.05 / 0.03 | 0/.01/.29 | 0.93 / 0.04 / 0.03 | 0/0/.29 |

Dominant figure colors (k-means on figure-classified pixels, sRGB8, share):

- **Hair:** near-black (26,20,21), dark brown-gray (56,43,42), (89,71,65), and mid gray (119,106,100). These are charcoal neutrals with slight warmth.
- **Face:** light warm cream (232,211,190), tan (210,181,157), (184,148,125), and mid brown (148,117,100). The face is warm, light, and fine-grained, **not** a continuous brown fill.
- **Eyes:** dark browns and blacks, (93,70,60), (62,46,41), and (30,24,23).
- **Tie:** reds (194,38,36) and (109,44,42), plus pinkish cream (227,179,162). The AI target shows a faint red wash under the tie figures. **We do not reproduce that wash**, because it would be an underpaint.
- **pair_02 shirt:** cream (236,217,196), (219,194,171), white (250,243,232), and tan (196,163,139). The garment is built from light-clothed figures and open paper.
- **Fringe:** varied saturated outfits on top of the paper: red, yellow, denim blue, black, and white.

Visual observations from the ×4 close-ups (`evidence/stage0/p0*_x4.png`):

1. **Fringe figures** are realistic adults seen from an elevated camera. The head, torso, both arms, and both legs are readable. Most walk toward or away from the viewer or sideways. Each has a soft gray shadow to the lower right. A thin light rim around figures is visible, which is probably an artifact of the generator.
2. **Hair, jacket, and tie** use dense, heavily overlapping projected bodies about 12–18 px tall (≈0.009–0.013). Paper shows through only at the edges. Individual heads remain distinguishable.
3. **Face and pair_02 shirt** mostly use very small marks about 2–8 px (≈0.002–0.006). These are head-sized dots in warm brown, tan, and charcoal, plus occasional legible 10–12 px figures. Facial highlights (forehead, cheekbones, nose bridge, upper lip) are **bare ivory paper**. Contours (brows, lids, nostrils, lip line, jaw, beard) are dense dark clusters.
4. **Bust edges disperse.** Shoulders and the lower torso break into sparse people with distance from the core. There is no hard outline at the canvas bottom or sides.
5. **One light** governs every figure. No figure has a shadow pointing another way.

## 0.3 Estimates (plausible fits, not recovered values)

- **Camera:** orthographic or long-lens, elevated roughly 50–65° above the ground. This is inferred from the visible fronts and backs of torsos and legs together with the h/w≈2.1 of the fringe figures. **Not recovered.** Stage 1 renders the candidates 50/58/65° for comparison.
- **Light:** the shadows fall toward the screen lower right at ≈35° below horizontal, with length ≈0.7× figure height. That puts a sun behind and to the left of the scene at moderate elevation. The length depends on both sun elevation and camera elevation, so it is fit jointly in Stage 1.
- **Figure count:** **unknown.** Dense regions merge figures, so connected-component counts are not people counts. A rough density reading suggests on the order of 10⁴ marks in total. We do not claim a number.
- **Size distribution** (fraction of longest edge): fringe ≈0.018–0.019, clothing/hair ≈0.009–0.013, face fine marks ≈0.003–0.007 mixed with ≈0.008 figures. The ratio of fringe to face scale is about 3–6×.
- **Framing** (agent-annotated eye points in target pixels): the eye midpoint is at (0.492 W, 0.385 H) for p01 and (0.491 W, 0.393 H) for p02. Interocular distance is 0.174 W and 0.184 W. The hair top is at ≈0.107 H and 0.132 H, and the chin at ≈0.628 H and 0.613 H.

## 0.4 Unknowns

- The generator's internal process, seed, and any 3D scene. None of these exist.
- The exact camera and sun angles, and the true people count.
- Whether the warm cream marks in the face are figures, heads, or generator texture. We treat them as tiny warm-clothed figures or heads, which is a legal motif choice.
- How the style should treat light skin, gray hair, glasses, and bright patterned clothes. Two related targets with similar subjects do not show this. Stage 8 must test it.

## 0.5 Approved style vs the rejected continuous-skin look

The rejected rendition (excluded from the kit, described in `ACTUAL_IMAGE_GENERATION_WORKFLOW.md`) painted the face as a **continuous orange-brown skin gradient** with figures on top: a sculpted giant head carrying a people texture. The approved style instead:

| Approved | Rejected |
|---|---|
| Tone comes only from figure density, figure color, and shadows | Tone comes from a smooth skin fill |
| Facial highlights are the *same ivory paper* as the background | Skin is filled everywhere |
| Warmth comes from many tiny tan/brown figures | Warmth comes from an orange underpaint |
| Discrete marks with visible gaps, even in shadows | Continuous shading with superimposed people |

In our renderer this is a hard constraint, not a tuning choice. The compositor only knows paper + shadows + sprites, so a continuous skin layer cannot exist. Test T-NoUnderpaint (Stage 2) verifies that removing all motifs leaves pure paper.

## 0.6 Framing and alignment per pair

- **pair_01:** the source (1116×965, landscape, head ≈40 % of width) must become a 4:5 bust. Use a similarity transform (uniform scale + translation, **no rotation**: the head is upright) that maps the source eye midpoint to the preset's canvas eye point and the source interocular distance to the preset's interocular distance. The source shows only to the upper chest, so the canvas below about y≈0.85 has no source content. Clothing coverage there must fade into dispersal, as the target does.
- **pair_02:** the source (1152×2048 selfie) has the head in the middle third and a large ceiling. The same eye-based similarity transform crops the ceiling away automatically. The head tilt is preserved (no rotation correction), because the target keeps the slight angle.
- **Style vs per-photo split:** the canvas eye point, interocular fraction, and dispersal profile are **shared style** (`framing` in the preset). The eye locations in the source are **per-photo analysis**, from a Haar detector with a manual override sidecar.

Two related targets give limited evidence. pair_02's target was produced by editing pair_01's target, so their framing, paper, scatter positions, and fringe people are near-identical. The fringe figure positions coincide visibly, so pair_02 confirms "same style" but not independence.

## 0.7 Contracts created

- `crowd_art/schemas.py`: `StylePreset`, `AtlasAsset`, `MotifInstance`, `PlacementScene`, `SourceAnalysis`, `RenderJob`, `EvaluationReport`. All have an explicit `schema_version`, coordinate conventions (longest edge = 1, y down, anchor = feet), canonical JSON hashing with 1e-7 quantization, and an `accuracy_percentage` that is always `None`.
- `crowd_art/color.py`: sRGB↔linear conversion, Rec.709 luminance, and the gamma convention (`Y**(1/γ)`, where γ>1 brightens).
- `crowd_art/style/presets/people_v0_uncalibrated.json`: the starter preset, status `UNCALIBRATED`.
- `docs/SCHEMA_EXAMPLES.md`: worked JSON examples of each record.

### Parameter classes

- **Shared style** (preset): paper, texture seed, camera and light (baked into the atlas), atlas id, region size ranges, palettes, tone-curve parameters, framing targets, dispersal, scatter budget, spacing, and optimizer weights.
- **Per-photo content** (SourceAnalysis): EXIF orientation, eye points, framing transform, masks (estimated or checked), luminance and structure fields, and the accent region.
- **User controls** (project settings): gamma, contrast, density, detail, motif size, seed, output size, style family, and accent on/off/color.

## 0.8 Source/target annotation checklist

For each pair, as both a source and a target annotation:

- [x] target eye/nose/mouth/chin points (agent-annotated)
- [x] target region polygons: hair, face, eyes, mouth, neck/collar, tie/shirt, jacket (agent-annotated, overlay-checked)
- [ ] **human-checked** target polygons: **UNAVAILABLE.** These must stay marked unavailable.
- [ ] source eye points (Stage 3: Haar detection, plus an agent-checked sidecar for the two calibration inputs)
- [ ] source silhouette / hair / face-neck / clothing / accent / background masks (Stage 3, estimated by GrabCut and color models, with provenance)
- [ ] source brows / nose / lips / facial-hair fine masks: not separately annotated in v0. Represented by the structure and importance fields instead.

## 0.9 Asset-pilot plan (Stage 1)

No human mesh library is installed, and none is downloadable under a license we can verify unattended. So the pilot **authors** its humans procedurally in Blender 5.2.3, which is installed for build time only. The body is skin-modifier geometry over a joint skeleton with an anatomical proportion table (8-head canon, adult). It has a separate ellipsoid head and hair cap and materials assigned per body part (top, bottom, skin, hair, shoes). Walking and standing poses are set as joint positions.

- **Camera candidates:** orthographic at 50°, 58°, and 65° elevation. One sun, fit so that the screen shadow angle and length match the measured ≈35° and ≈0.7 h.
- **Passes per model × heading:** a white-albedo *shade* pass with alpha, two *material-ID coverage* passes (an emission render with RGB = part coverage) so wardrobe colors are applied at composite time from preset palettes, and a *shadow* pass (Cycles shadow catcher, object invisible to the camera).
- **Heading:** the model is rotated in world space before rendering, while the light stays fixed. The shadow therefore changes shape with heading but never direction.
- **Gate:** a side-by-side sheet against target fringe crops at 1× and ×4. If figures look like toys or capsules, report the asset bottleneck before fitting portraits.

## 0.10 Dependency plan (verified on this machine)

| Component | Version | Note |
|---|---|---|
| macOS / CPU | Darwin 25.2, Apple M4, 10 cores, 32 GB | |
| Python | 3.11.9 (uv venv `.venv`) | system python untouched |
| numpy / scipy / opencv-python-headless / pillow | 2.4.6 / 1.17.1 / 5.0.0.93 / 13.0.0 | `requirements.lock` |
| PySide6 | 6.12.0 | UI only (Stage 9) |
| Blender | 5.2.3 LTS (Homebrew cask) | **build-time asset authoring only**, not needed at runtime |

The runtime path uses only numpy, scipy, OpenCV classical CV (Haar cascades bundled with the wheel, GrabCut), Pillow, and PySide6. There are no network calls, API keys, or neural or generative models.

## 0.11 Staged plan

The plan follows `prompts/STAGED_AGENT_PROMPTS.md` (stages 1–11), with status tracked in `docs/STATUS.md`. Unimplemented functions raise `NotImplementedError` with an explanation rather than returning fake output.
