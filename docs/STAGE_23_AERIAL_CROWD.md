# Stage 23: aerial-crowd drawing style ("Aerial crowd", style key `aerial`)

Requested 2026-11-19: a fourth style in the manner of Craig Alan's *Populus* portraits, distinct from
the three existing styles. **No accuracy or "better than the artist" claim is made.** Quality was judged by
eye against the study set, by the agent, not by an independent reviewer.

## 1. Study (what the style is)

Sources read: My Modern Met (2022 feature), Merritt Gallery "Studio Chat" and "Simply Complex", gallery
pages (Galerie Mensing, Art Leaders, Dawson Cole, 1stdibs listing for *Shift in the Spectrum*), and the
popwebdesign.net overview with 14 portrait images. Study images were viewed only to measure the style
and kept in the session scratchpad. None are in the repository, used as assets, or used as targets.

What the artist says or galleries report:
- Origin: a 2007 photo of a wedding party taken from a high balcony (Orange Beach, Alabama). One group of people seemed to form an eye.
- Concept: "changing the dots of stipple drawing into figures of people".
- Process: from photographs to Mylar stencils, then acrylic spray paint. Shadows and details are added by hand.
- Scale: 400–1,800 people per piece; up to 150 hours on one section.
- Colour: most figures are painted black. Lips (Marilyn, Audrey) are red.

What I measured in about 20 works (Marilyn ×3, Audrey ×3, MLK + detail, Ali + detail, Lennon, Dean,
Mandela, Picasso, Prince, Warhol, Jagger, the Joker detail, the Polaroid cover, *Coastal Crush*, *Shift in the
Spectrum*), plus studio photos of works in progress:

| Trait | Observation | How the engine does it |
|---|---|---|
| Ground | off-white plaster with palette-knife streaks; sometimes cream, kraft or gold | paper (241, 238, 231) + anisotropic "streak" octaves |
| What is peopled | only darks and contour lines: hair, brows, eyes, nostrils, lip line, the shadow side of the jaw, dark garments; the face interior stays bare | drawing map = max(tone darkness, dark-ridge lines, shadow-side outline) |
| Density | darkest features packed (figures overlap); broad masses airy, with ground between streams; mid-tones as sparse stipple | variable-radius blue noise; broad masses capped, features and lines can pack |
| Flow | figures walk in streams along strokes (brows, hair locks); people lie down to make thin horizontal lines (Dean's eyes) | headings from the structure-tensor tangent; lying figures on horizontal dark lines |
| Figures | about 1.5–2 % of the canvas tall; seen from about 60° above; dark suits, skin-tone heads and arms, a white shirt here and there; walking, running, waving, lying | new Blender set: 4 bodies × 13 poses × 8 headings at 60°; dark wardrobe palettes |
| Shadows | long (about 1 figure height), soft, to the lower left, sprayed: dark at the feet, fading at the tip | sun baked at 132° screen, 1.1 h, 7° disc; fade applied at pack time |
| Colour | mostly black; accents for red lips or garments (Ali's gloves); some works sprinkle bright tops (Lennon, Prince, Warhol) | lip and garment accent groups; 5 % "confetti" tops |
| Edges | the bust dissolves into scattered walkers; stray walkers and small groups wander the open ground | bottom dissolve below the chin, photo-edge fade, stray layer |
| Count | 400–1,800 | about 800–2,700 at default density (Density slider) |

## 2. What was built
- `blender_assets/human_model.py`: `AERIAL_POSES` (run, wave, cheer, point, two lying poses; walk/stand are unchanged so the film's walk cycle still works) and `build_aerial_mesh` (lying = built upright, then laid on its back). Existing poses and atlases are untouched.
- `blender_assets/build_atlas.py`: family `aerial`; `--sun_angle`, `--light_version`, `--target_x` options (defaults reproduce the earlier builds).
- `tools/make_aerial_atlas.py`: packs `assets_runtime/aerial_atlas_v1`, fades the shadows, and gives lying figures the standing height so they are not drawn several times too large.
- `crowd_art/sampling/aerial.py`: the engine (drawing map, strand texture, compiled dart throwing, flow headings, poses, wardrobe, red-lip accent, strays, area corrections).
- `crowd_art/pipeline.py`: an aerial branch (no tone target, no optimiser). Saves `analysis/drawing.npz` and re-applies saved corrections.
- `crowd_art/editing.py`: aerial area corrections (darker, detail, fill, lighter, smoother, redraw, remove); undo/redo unchanged.
- `crowd_art/rendering/compositor.py`: optional `cell_y` per paper octave (square octaves give identical pixels as before).
- App: style card "Aerial crowd". CLI: `--style aerial`. Tests: `tests/test_aerial.py`.

## 3. How it was improved (each step judged by eye against the study set)
1. **First render.** Clearly in the family, but the eye clusters were loose and the smile got pink "lip" figures. Fixes: tighter packing, a feature boost, and a strict red-lip test (lipstick only).
2. **Solid hair, hard torso cut, 4–5k figures** (`iteration1_solid_hair.jpg`). Fixes: broad masses capped and broken into flow-aligned strands, a fade at the photo edge, lighter garments. Result: 800–2,700 figures (`iteration2_strands.jpg`).
3. **Dark-skinned faces filled solid** (`before_face_exposure_fix.jpg`: IMG_2807, Clyburn), because a white shirt made the skin read as dark. Fix: the face is exposed for itself (face-relative lightness, soft blend). These faces are now drawn by their features and shadow side, as in the reference MLK, Ali and Mandela pieces.

## 4. Results (aerial_v1_frozen)
- **12 portraits** (10 public-domain Commons portraits + the user's IMG_2807 and Harry Kane): all recognisable by the agent's visual check. 850–2,800 figures each, 5–10 s per portrait on the M4 (`contact_sheet_12_portraits.jpg`, `boards/`, `eval_summary.json`).
- **Red-lip accent** fired only on the one subject wearing lipstick (Lofgren).
- **App** (`ui_app_aerial.jpg`, `ui_style_cards.jpg`): 4th style card. The style row is now a 2 × 2 grid, so all names fit. The render overlay skips "refining" for this style. The four UI smoke tests pass when run on an aerial project (render, film, area correction, zoom).
- **Film:** the walk-in assembly works unchanged (`film_mid_frame.jpg`).
- **Showcase exports:** 4800 px PNGs (`showcase_*.png`).
- **Tests:** 45/45 (`.venv/bin/python -m pytest -q tests`).

## 5. Limits (honest)
- **No measurable "surpass" or "god tier" claim.** There is no metric for that. The style was matched by eye to about 20 study images, by the agent, without the user's or any independent review.
- **Close-up realism.** Up close the figures are clean CG mannequins: no faces, cloth folds or painted brushwork; props (umbrellas, signs, dogs) are not modelled. The artist's figures are hand-painted and individually characterised, and his scenes contain small stories. These are the clearest remaining gaps.
- **Composition.** Only the portrait bust is supported (no objects, scenes or text as subjects). The ground is one off-white plaster; cream, kraft or gold grounds would need preset variants.
- **Light hair** (blond, grey) becomes sparse outline strands. That is faithful to the reference Picasso piece, but it can look thin.
- **Captions** are not supported in this style (the caption path belongs to the tonal engine).
- **Phone app:** the Flutter app has not been ported.
- **Naming:** the app says "Aerial crowd" and does not use the artist's name. The docs credit the inspiration.

## 6. Stage 24 (2026-11-19): feature-first face, after the user's review

**User review of v1:** "almost impossible to recognize the face… you can't even see the features like eyes, ears,
nose, mouth, beard… It's too crowded." Bare skin (forehead, cheeks, jaw) was getting figures, so the features
merged with it. Skin-only areas should stay nearly empty. Marks that sit on the skin (scars, accessories) may
be drawn.

**Change (`_face_drawing` in `crowd_art/sampling/aerial.py`, preset `aerial_v2_frozen`, `skin_mode: "features"`):**
- **Marks, not shading.** Inside the face, darkness is measured against the skin right around each point. A
  grey closing removes dark shapes narrower than 0.25 IOD, and the difference keeps only narrow marks: lids,
  irises, nostrils, the lip line, glasses frames, scars. Broad shadows (a shaded half-face, a cheek in shade)
  count as skin and stay open ground.
- **Feature zones.** Eyes, brows, nose, mouth and ears (from the face geometry) are drawn with moderate
  marks, using per-feature thresholds: the faint lip line gets a low bar, the broad under-nose shadow a higher
  one. Bare skin is drawn only for strong marks.
- **Beard and moustache.** A region in the lower face is drawn only when it is darker than the lit skin AND
  has hair grain (fine texture at least 1.6× the cheek's). Smooth shading under the chin no longer becomes a
  "beard". A faint moustache or stubble is drawn lighter than a full beard.
- **Finer figures.** Figure height is 1.45 % of the canvas (was 1.75 %), with slightly wider spacing, so an
  eye is drawn by more, smaller figures with the white of the eye left open.
- v1 behaviour is unchanged (`aerial_v1_frozen` still reproduces). The CLI, app and eval tool now use v2.

**Results** (`evidence/stage24_aerial_v2/`: v1 vs v2 contact sheets, boards, a 4800 px showcase of IMG_2807):
- Mean drawing density on bare skin (cheeks plus forehead) at 768 px, v1 → v2: Clyburn 0.125 → 0.015, Crockett 0.042 → 0.000, Bergman 0.033 → 0.022. The test `test_v2_leaves_bare_skin_open_and_draws_features` holds this.
- 950–3,200 figures per portrait, 6–11 s. Tests: 46/46.

**Still weak (honest):**
- On IMG_2807 the nose underside, moustache and lips still merge into one mass. Nostrils are not separate.
- Eyes are tight clumps with an open centre, not crisp drawn lids.
- Ears are only outlined where the photo shows a clear edge.
- Judged by the agent's eye only. The user's review is the real test.

## 7. Stage 25 (2026-11-19): each face's own features from landmarks, after the user's second review

**User review of v2:**
- "you can't see the pupil and a white around it".
- The light moustache and the mouth merged; the goatee was gone; the nose and face contours were poor.
- "Several other inputs will be used… each face vary… you have to well represent each distinctive feature
  other than bare skin."

**Diagnosis.** v2 placed features with a generic face layout, scaled from the eye positions. On the user's
photo the real mouth sits about 0.4 IOD lower than that layout assumed, so the "mouth zone" was drawing the
nose base. Generic zones cannot serve many different faces.

**Change:**
- **Landmark model** (`crowd_art/analysis/landmarks.py`). The MediaPipe Face Landmarker mesh model
  (Apache-2.0; 478 points including irises) runs offline through LiteRT, in two passes as the MediaPipe
  tracker does. It takes 15–30 ms per face. The model file and its sha256 are in
  `assets_runtime/models/landmarks_manifest.json`. If the model is missing, the engine falls back to v2.
- **Only for aerial presets** (`placement.aerial.landmarks: true`). The iris centres replace the Haar eye
  estimate for framing, and nose, mouth and chin come from the mesh. Other styles are unchanged.
- **`_face_drawing_lm`** draws, per face and only where the photo shows it:
  - **Eyes:** the upper lid as one line of walkers, the iris/pupil as a packed cluster, and the white of the eye
    kept open (keep-out). The lower lid is light. Sunglasses become filled lenses.
  - **Lid gap:** an open band of lid skin above every upper lid, so brow and eye never merge (hooded eyes
    included). Lid lines and irises are protected from keep-outs.
  - **Brows:** density follows how dark the brow is.
  - **Nose:** the side lines (the shadow side stronger), the nose base and the nostrils.
  - **Mouth:** the lip line, the corners, the upper or lower lip if darker than the skin, and the shadow under the
    lower lip. An open mouth shows its teeth as open ground.
  - **Facial hair:** hair grain plus "darker than the skin, or greyer than it". Grey goatees count; redness
    around the lips and smile folds do not. Facial hair is kept apart from the lips by a band of open ground.
  - **Contour and ears:** the face contour (jaw, cheeks, temples) is weighted by the photo's edge. Ears are
    drawn as skin outside the face oval. Glasses frames, scars and moles are drawn as narrow marks.
- **Rendering.** The face is larger in the frame (interocular 0.19 of the canvas, was 0.165). Feature
  figures are 0.8× size, and walkers in the eyes are 0.68× size and packed tighter. Feature figures cast
  fainter shadows (`light.group_shadow_scale`, 0.35), so long shadows do not fill the whites.
- **Red lips:** the red accent now needs real lipstick, measured on the exact lip outline (red on at least 30 %
  of the lips, a* at least 18 above the cheek). It fired on 5 of 6 men's natural lips before this fix and on
  Lofgren only after.

**Results** (`evidence/stage25_aerial_v3/`):
- 12/12 portraits show eyes with irises, nose lines, separate lips, jaw lines, ears where visible, glasses
  (Clyburn, Lofgren), beards (Frost, Kane, Bera, Crockett) and Fetterman's grey goatee. Barragan and Meng
  get no false beard.
- 1,200–3,800 figures, 9–14 s per portrait. Tests 47/47, including
  `test_v3_landmark_face_keeps_eye_whites_open_and_draws_lids`.

**Still weak (honest):**
- Narrow or squinting eyes (Fetterman's left) are only a lid line with a small iris cluster.
- At this figure size, an eye is about 1.5 figures tall.
- Ears depend on the segmenter labelling them as skin.
- Hair is unchanged from v1.
- Judged by the agent's eye only.

## 8. Stage 26 (2026-11-20): feature lines as files of walkers, after the user's third review

**User review of v3** (own photo plus four new test photos in the app): better, but the eyes and hair are not
well made ("I liked the hair on the previous one"), the nose should be more defined, some faces miss
details, and the mouth, lips and teeth group into one mass. The user added 9 Craig Alan works
(`references/craig_alan_user/`).

**What the references show.** Every feature is its own group of figures with open ground around it. Lines
(upper lids, lip line, jaw, nose side) are files of figures standing or lying shoulder to shoulder, not a
scatter. The iris is a dark clump under the lid. Lips are an upper band and a lower band with a gap (teeth
left open, e.g. the Mandela piece). The nose is mostly a small cluster at its base plus the shadow-side line.
The outline is a heavy band on the shadow side and opens on the lit side. Hair is a loose flowing crowd.

**What changed (preset `aerial_v4_frozen.json`, `placement.aerial.chains = true`):**
- **Files of walkers** (`_chain`, `chain_points`, `chain_band` in `crowd_art/sampling/aerial.py`). Upper lids
  (two files when the lash line is dark, a little past the outer corner), the lower lid (sparse, only where
  marked), lip line(s), the shadow under the lower lip, nose sides (shadow side stronger, from higher on the
  bridge) and the nose base, the jaw/cheek/temple contour (a second inner file where the edge is strong) are
  laid as walkers stepped along each face's landmark curves. The step widens where the line is faint, and
  the line is left open where it is fainter still. The scattered crowd is cleared around each file.
  Walkers in a file head along it (some lie along it).
- **Clusters.** Each iris is a compact hexagonal cluster of small walkers clipped to the eye opening. A
  narrow or smiling eye still gets a small clump. Each nostril is 2–4 walkers, by how dark it is. Eye, lip
  line and nostril walkers are dark (no coloured coats in an iris).
- **Eyes:** the crease band is drawn above the eye only. Under-eye shadows and bags are no longer drawn.
- **Mouth:** an open mouth's teeth are found per pixel (the light part of the opening) and kept open. The dark
  cavity and gums are drawn. The upper and lower inner contours are separate files.
- **Hair:** the face model stops where the hair begins, so the hair keeps the v2 drawing
  (`hair_outside_face_model`).
- **Head outline** (`_head_outline`): the head's silhouette where no hair draws it (bald scalp, shaved sides,
  ears), weighted by the edge contrast.
- **Contour breaks** where a turned face's far cheek line passes the lips, nose or eye.
- **Turn-robust framing** (`landmarks.face_iod`): a three-quarter face is sized by its 3-D eye-corner span (the
  iris landmarks carry no depth) instead of the foreshortened eye distance. It was over-zoomed 1.33× on the
  Zuckerberg photo. Frontal faces are unchanged (ratio 1.00).

**Results** (`evidence/stage26_aerial_v4/`):
- `before_after_your_5_tests_v3_v4.jpg`: the user's five app tests, v3 against v4.
- `contact_sheet_17_portraits_v4.jpg` and `boards/` (eye and mouth close-ups): the 12 study portraits, the
  user's photo, Harry Kane and the four new test photos.
- All 17 show a pupil cluster in each eye with open white around it, separate lip files, a defined nose
  base and shadow side, and the jaw. Bezos and Fetterman get the scalp outline and ears; the beards, both
  pairs of glasses and the one real lipstick remain.
- 1,500–4,300 figures, 10–24 s per portrait. Tests 49/49, including
  `test_v4_feature_files_iris_clusters_and_clear_bands` and `test_face_iod_is_turn_robust`.

**Still weak (honest):**
- Bezos's light grey stubble is fainter than in v3.
- Lying walkers in the lid and lip files can read as dark streaks when zoomed in.
- The jaw file is drawn on both sides of high-contrast faces (dark skin on a light background), where
  Craig Alan would leave the lit side open.
- Hair is the v2 drawing, not the looser flowing crowd of the references.
- Judged by the agent's eye only.
