# Crowd Art: mobile app (Flutter, iOS and Android)

An offline phone app that turns a portrait photo into a picture drawn from thousands of tiny motifs on pale paper. There are three materials:

- **People** (the main style): miniature people.
- **Butterflies.**
- **Pin nails.**

It is a port of the desktop engine in `../crowd_art/`. The app reads that engine's assets; it does not change them.

- **Fully offline.** Nothing is downloaded at runtime and there are no network calls.
- **No photo in the art.** The artwork contains only paper, ground shadows and motif sprites, drawn on the GPU.
- **Deterministic.** The same photo, settings and seed give the same scene.

## Layout

```
mobile/
  tools/export_assets.py      desktop atlases/presets/LUTs -> compact mobile assets (run with ../.venv)
  tools/fetch_face_model.sh   build-time fetch of MediaPipe BlazeFace (224 KB, Apache-2.0)
  tools/make_fixtures.py      host-test fixtures (model outputs for test photos)
  tools/render_dart_scene.py  renders a Dart scene with the DESKTOP compositor (cross-check)
  evidence/                   screenshots, device renders, comparisons, exported PNG/MP4
  crowd_art_mobile/           the Flutter app
    lib/engine/   pure-Dart engine (runs in a worker isolate and in host tests)
    lib/render/   GPU drawing of a scene (drawRawAtlas)
    lib/ml/       on-device TFLite helpers (face / segmentation)
    lib/app/      services: studio (engine + kits + models), gallery store, video export
    lib/ui/       screens: onboarding, home/gallery, create (style picker), result
    test/         unit + widget tests, host render harnesses
    tool/bench_engine.dart    AOT timing of the engine
```

## Build and run

```bash
export PATH="/opt/homebrew/bin:$PATH"                       # Flutter 3.50
cd mobile && ./tools/fetch_face_model.sh                    # once (build time only)
../.venv/bin/python tools/export_assets.py                  # regenerate assets after desktop changes
cd crowd_art_mobile
flutter pub get
flutter test                                                # unit + widget tests (host)
xcrun simctl boot "iPhone 15 Pro"
flutter run -d <simulator-id>                               # or: flutter build ios --simulator
flutter build apk --debug                                   # Android (see Limits)
```

Development aids:

- **Host renders.** `flutter test test/render_host_test.dart --dart-define=PHOTOS=pair_01,harry_kane --dart-define=FAMILIES=people,butterflies,pin_nails` writes `build/host_renders/*.png`. It uses the same drawer as the app, through Skia software rendering, which is close to the device but not identical.
- **Animation frames.** `flutter test test/anim_host_test.dart` writes animation frames for all three styles.
- **Device evidence.** `flutter run --dart-define=EVIDENCE=true` renders the bundled samples, plus any photos in `<app Documents>/evidence_inputs`, in all three styles at 1402 px on the device GPU. It writes them to `<app Documents>/evidence_out`.
- **Engine timing.** `dart compile exe tool/bench_engine.dart -o build/bench && build/bench pair_01` gives AOT timings of the engine.

## Assets (`export_assets.py`)

| | |
|---|---|
| Styles | `people` is `people_v8_frozen`, re-frozen as v8.4 (see the section below). `butterflies` and `pin_nails` are the v2 frozen presets. `butterflies` is `butterflies_v2_frozen`. `pin_nails` is `pin_nails_v2_frozen`. The script falls back to v1 when v2 is absent. |
| Coverage LUTs | `coverage_people_atlas_v2_v7`, `coverage_butterflies_atlas_v2`, `coverage_pin_nails_atlas_v2` |
| Sprite sheets | One RGBA sheet of figure tiles per family, at native atlas resolution: people 4096×1892 (figure height up to 144 px, so figures stay recognisable people at deep zoom). Plus a half-resolution sheet of shadow tiles. |
| Paper | The desktop's procedural paper, baked once as a 2048 px JPEG. |
| Models | `selfie_multiclass_256x256.tflite` (hair, face, body and clothes classes) and `blaze_face_short_range.tflite` (eyes). |

Total assets are 30 MB, of which 16 MB is the segmentation model.

How a figure tile is built. The desktop compositor tints a sprite with a 5-colour palette: colour = Σₖ Qₖ·Cₖ.

- On the GPU each figure is up to five quads in one `drawRawAtlas` call, using `BlendMode.modulate` with a per-quad colour.
- The first quad is the whole silhouette, tinted with the "top" colour.
- The others are the bottom, skin, hair and shoe part masks, each tinted with its own colour.
- Because a figure's quads are consecutive, painter order between figures is exact.

## Desktop people v8.2–v8.4 port (2026-11-17)

These opt-in preset keys are ported to `lib/engine/target.dart`, `style.dart` and `placement.dart`. Each mirrors the Python in `crowd_art/analysis/target.py` and `crowd_art/style/palettes.py`.

**Framing and masks**
- `framing.mask_fix`: garment labels above eye level, or in slivers hugging the face or hair above the chin, are reassigned to hair or face.

**Face**
- `face.illum_masked`: the face's lighting is estimated from face pixels only. The new `alpha_local` value (0.45) ships with the preset.
- `face.eye_lift`.
- `face.sclera`: open eye whites; the iris drawn mid-tone with an ink pupil core; weak under-eye ink removed. This uses a port of `_feature_ellipse`.
- `face.ears`: the face mask minus its opening with a disk, giving an outline band plus inner ridges.
- `face.mouth_zone`: thinner dark densities around the mouth, with a micro-size floor.
- `face.micro` and `face.eye_zone`: smaller figures where importance is high, smallest in the eyes.

**Hair**
- `hair.hairline_shade`: skin darkens toward the hair, and the band carries no light figures after the mixture step.
- `hair.volume.halo`: a thinning ring of figures beyond the hair volume.
- `hair.hairline`: a dark ink band where dark hair meets the forehead.

**Clothing, tie and bust**
- `clothing.lines`: long dark ridges in light garments near the chin become ink.
- `accent.tip`: the tie ends in a point below the photo, and the shirt strip becomes jacket.
- `framing.dispersal.v`: a V-shaped bust; explicit garment densities follow the dispersal.

**Palettes and placement**
- `accent_params.min_lightness` and `bottom_dark_weight`.
- `tone_match`, `size_law` and `detail` were already in place from v8.

**Not ported:** `optimization.face_pass`, the second optimiser pass on the face. The desktop optimiser is not ported at all.

**Figure counts.** v8.4 gives 58–120k figures per portrait. They are not capped.
- The engine compose (AOT, Mac) takes 1.4–2.1 s.
- The iPhone 15 Pro simulator in debug takes 2–5 s per compose; the machine was loaded.
- Assembly playback of 74k figures in a simulator debug build ran at 23 fps, with 28 ms of frame layout.

**Rendering fixes made while porting.** The many micro figures exposed two GPU effects: aliasing, and averaging in sRGB space. Two fixes address them.
- **Overview sheet.** `assets/motifs/<family>/figures_lo.png` is a mip chain of every tile (÷2, ÷4, ÷8, ÷16), minified in linear light. Each figure is drawn from the level matching its on-screen size, all from one image, so painter order stays exact. The full-resolution sheet is used once you zoom in.
- **Density compensation.** Density lookups use `mobile.tone_gamma` = 1/1.14 (measured), and figure edge alpha is encoded as 1 − (1 − a)^(1/2.2).
- **Result.** On pair_01 the mean face sRGB value is now 182 (desktop compositor on the same scene: 190), up from 173.

## Pipeline (lib/engine)

1. **Decode.** The photo is decoded upright, long edge ≤ 1600 px (`Studio.openPhoto`).
2. **Eyes.** BlazeFace runs twice: once on the whole photo, then on a face-centred crop. The two eye keypoints are refined to the iris (darkest blob), which brings the interocular distance within about 1 % of the desktop's measurement.
3. **Segmentation.** The selfie multiclass model runs on a 256×256 version of the photo.
4. **Analysis** (`analysis.dart`), in canvas space at 1024 px. This step is cached per photo in the worker isolate.
   - Eye framing with the preset's `interocular_canvas` and `eye_mid_canvas`.
   - Part probabilities edge-refined with a guided filter.
   - Subject, face and neck, hair and clothing masks.
   - Lab skin model, and a garment accent (the tie).
   - Local illumination and the importance map.
5. **Tone target** (`target.dart`), a port of `make_target`.
   - Face: logistic tone curve, local contrast, eye lift, tone bands, ink lines from Hessian dark ridges, and the tonal mixture of groups and densities.
   - Hair: lightness and volume.
   - Clothing and accent.
   - Garment continued below the photo, bust dispersal, and photo-edge fade.
6. **Placement** (`placement.dart`).
   - Density comes from the coverage LUT or from explicit densities.
   - Seeded weighted sampling, then partial Lloyd relaxation (blue-noise spacing; the Voronoi is found by splatting, damped on important features), then footprint thinning.
   - Size law with detail zones, and palettes (tone-matched when the preset opts in).
   - Asset pools per group, visual-mass anchor correction, and the fringe scatter layer.
7. **Drawing** (`render/scene_drawer.dart`).
   - Paper first.
   - Shadow tiles are max-combined with `lighten` in a layer, which is subtracted from the paper on restore (`difference`). This matches the desktop's paper·(1 − k·S).
   - Then the figure quads. A colour filter supplies brightness headroom, because sunlit light figures are brighter than the paper.
   - The still is recorded once as a `Picture` in 28 painter-order bands with cull rectangles. `InteractiveViewer` zooms up to 40×; double-tap steps 1× → 4× → 12×. The GPU re-samples the sprites at the current scale, so motifs never turn into pixels.
8. **Animation** (`engine/animation.dart`). The last frame is the still.
   - **People** walk in from outside the frame. They use the atlas walk cycle in the heading nearest their direction and fill the bust from the outside in, with the face appearing last. Fringe onlookers stroll a few steps.
   - **Butterflies** fly in above their ground shadows. Their wings cycle raised and open (or flat) across 12 headings.
   - **Pin nails** drop onto their spots from the centre outward, with a small bounce.
9. **Export.**
   - PNG at 4096 px on the long edge (3277×4096), through the share sheet (Save Image, Files, and so on).
   - The assembly film as 1080×1350 H.264 MP4, from the platform encoders: AVAssetWriter in `ios/Runner/AppDelegate.swift`, MediaCodec in `MainActivity.kt`.

The engine never gives the drawer any photo-derived raster. The test `no photo pixels` checks that every pixel outside motif and shadow footprints is exactly the bare paper.

## Tests (host, `flutter test test/engine_test.dart test/widget_test.dart`): 11 pass

- `rng`: determinism and normal statistics.
- `raster`: EDT against brute force, morphology, blur.
- `placement density is monotone in tone`: on a synthetic dark-to-light ramp, figures per tone band were 4258 / 2783 / 1983 / 1004 / 320.
- `same photo + settings + seed => identical scene`: also checked with a cold engine. Another seed gives a different scene.
- `scene round-trips through its binary form` (gallery).
- `the scene carries no image data`: its byte size is a function of the motif count only.
- `no photo pixels`: 0 of the uncovered pixels differ from bare paper.
- `BlazeFace decoding matches the Python reference`: within 0.5 px.
- Widget test of the onboarding flow.

## Measured

**On the iPhone 15 Pro simulator** (debug, JIT; release AOT will be faster):

- **Composing a portrait**, after the first, is 0.7–2 s. The first people style is 4.4 s, because it includes analysis.
- **Opening a photo** (decode, face and segmentation) takes 0.06–0.6 s.
- **Rendering 1402 px** to an image takes about 0.3 s.
- **Exporting a 4096 px PNG** takes 10.7 s (16.6 MB).
- **Filming** 200 frames at 1080×1350 takes about 45 s.
- **Assembly playback, people (32k figures):** 34 fps with a mean frame layout of 16 ms in debug.
- **Assembly playback, butterflies and nails (16–18k figures):** 53 fps.

**On the development Mac** (AOT build, `tool/bench_engine.dart`, machine heavily loaded by a parallel job): about 1.8–2.6 s per people portrait (analysis about 0.9 s, target 0.8 s, placement 0.65 s) and 0.7–1.4 s for the other styles.

## Limits (honest)

- **Android: built and emulator-tested (2026-11-18), no physical device yet.**
  - `flutter build apk --release --target-platform android-arm64` → `mobile/dist/CrowdArt-1.0.0-android.apk` (70.7 MB, arm64 only, signed with the debug key: fine for direct install, not for Play Store).
  - Build fixes: `ndkVersion` = 28.2.13676358 (image_picker, share_plus, tflite_flutter and jni require it); `android/build.gradle.kts` makes each plugin's Kotlin JVM target follow its Java target (tflite_flutter 0.12.1 mixes Java 11 and Kotlin 21, which Gradle rejects). The heap-dump flag was dropped from `gradle.properties` (an 8 GB dump could fill the disk).
  - Checked on an Android 16 arm64 emulator: onboarding, sample photo, photo picker, on-device TFLite analysis, all three materials (people 74k–106k figures, about 20 s per portrait on the emulator), gathering animation, 4096 px PNG share (15 MB), and animation MP4 through MediaCodec (H.264 1080×1350, 200 frames, valid; about 3 min on the emulator). Screenshots: `evidence/android/`.
  - The build needs about 4 GB of free disk the first time (Gradle 9.5, AGP 9.3.1, NDK r28).
- **Tested on the simulator only.**
  - Not tested on a physical device or in release/AOT mode on a phone. All device numbers above are from the iOS simulator in debug mode.
  - TFLite ran fine in the simulator.
  - The EXIF orientation of camera photos relies on Flutter's decoder and image_picker. It is not verified on device.
- **No render-driven optimiser.** The desktop's optimiser, which takes about 11 s, is not ported, so it is not part of the mobile pipeline. Tone comes from the coverage lookup and the tonal mixture alone. Faces render about 7 sRGB levels darker than the desktop v8, and eye whites are less clean than in the desktop or the goal.
- **Mobile-only adjustment.** The accent (tie) palette is brightened on mobile (`mobile.accent_gain` 1.25). This brings the tie closer to the goal's vivid red, which the v8 desktop draws as brick red.
- **sRGB-space blending.** The GPU blends in sRGB space, which darkens partly covered pixels. This is partly compensated with `mobile.tone_gamma` (density lookups at T^0.926, measured against the desktop compositor rendering the same scene).
- **Video export is slower than the playback** because every frame is read back to the CPU. There is no GIF fallback. Film needs iOS or Android.
- **Gallery saving.** When a work is reopened and changed (another material or new settings), it overwrites that gallery entry rather than creating a new one.

## Evidence (`mobile/evidence/`)

| Files | What they show |
|---|---|
| `compare_pair01_people.png`, `compare_pair01_butterflies.png`, `compare_pair01_pin_nails.png`, `compare_pair02_people.png` | Goal next to the app's render (device GPU, 1402 px) |
| `compare_pair01_eyes_2x.png` | Eye close-ups, goal against the app |
| `device_renders/*.png` | Every sample and test photo in every style (`log.json` holds figure counts and timings) |
| `device_harry_kane_all_styles.png`, `device_dev_00_all_styles.png`, `device_sample_2_all_styles.png` | Two portraits outside the reference set, plus pair_02, in all three styles |
| `ios_01`–`ios_04` | Onboarding, empty home, photo-source sheet |
| `ios_05`, `ios_06`, `ios_23`–`ios_30` | Analysis, then the material picker with live thumbnails |
| `ios_07`, `ios_08` | Gathering, then the result |
| `ios_09`, `ios_32` | Gallery |
| `ios_10`, `ios_13`, `ios_14` | Saved work; zoom 4× and 12× (figures stay people) |
| `ios_15` | 4096 px PNG in the share sheet |
| `ios_17`–`ios_19` | Dark mode, and the adjust sheet |
| `ios_20`, `ios_21` | Redraw at density 137 % and size 89 % |
| `ios_22` | Photo picker |
| `ios_export_4096_*` | The exported 4096 px PNG (preview and eye crop) |
| `ios_assembly_people.mp4`, `ios_assembly_people_frames.png` | Exported film (H.264, 1080×1350, 200 frames) and frames taken from it |
