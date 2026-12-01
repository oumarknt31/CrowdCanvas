# Stage 22: the mobile studio (desktop features on the phone)

Status: **done on the iOS simulator (driven with Maestro) and as a release build for the iPhone. Android still not built.**

The user (2026-11-18): "improve the mobile UI, it looks very poor and is lacking a lot of features".

## What the phone had before

- A result screen with five round buttons (Replay, Adjust, Reshuffle, Film, Save).
- Adjust offered three sliders: density, contrast and motif size.
- There was no area editing, sharpness, brightness, caption, mockup, export size, animation choice, undo or before/after.

## Engine (pure Dart, ported from the desktop)

**`lib/engine/edits.dart`:**
- **StrokeRaster:** brush strokes in canvas units, with end-of-stroke markers. A marker can fill a closed shape: gaps up to twice the brush diameter are bridged, and earlier holes stay open.
- **Edits:** corrections of kind *adjust* (gamma, contrast, density, size, sharpness), *redraw*, *fill* and *remove*. The JSON records are the same as on the desktop.
- **Whole-portrait sharpness.**
- **CaptionMask.**

**`target.dart`:**
- `UserSettings` gains `sharpness`, `corrections` and `caption`.
- `makeTarget` applies tone edits, fill/remove, area density and area size/importance.
- Area changes also adjust the dark-line threshold.
- The caption is written as dense ink motifs in its band, with a paper label cleared where the bust reaches it.
- `Target.blocked` keeps the fringe scatter off removed areas and the caption.

**`engine.dart` `correct()`, the port of `crowd_art/editing.py` without the optimiser:**
- Figures whose visual mass lies in the area are taken out.
- New figures are placed only in the area (seed + 7919 × step) and kept clear of the figures that stay.
- The result is merged in painter order.
- The worker command is `correct`.

**Caption rendering.** The caption is rendered on the UI isolate (Cormorant Bold, fitted to 86 % of the width, band at 5.5 % / 95.5 %) and sent to the worker as a mask.

**Tests:** `test/edits_test.dart`, 5 tests. All 18 Flutter tests pass.
- A ring fills; open strokes and erased holes don't.
- Adjust changes only the area.
- Sharpness 1.0 is identical; 1.6 gives 97k motifs vs 74k.
- Remove and Adjust keep all 65,258 motifs outside the area.
- A caption puts about 15.8k motifs in its band.

## UI

**Home (`lib/ui/home.dart`):**
- Logo and work count.
- *Choose a photo* / *Take a photo* cards and sample faces.
- A *Latest* card.
- A gallery with material filters (All / People / Butterflies / Pin nails).
- Tiles with motif count and date, and a long-press sheet: open, share as a picture, remove.

**Studio (`lib/ui/result.dart`):**
- The artwork on top. A tool panel and a 7-tab dock below: Style · Tone · Refine · Caption · Animate · Frame · Export.
- Undo and redo (12 steps) in the top bar.
- *Hold* shows the photo; a zoom pill resets the zoom.

| tool | what it does |
|---|---|
| **Style** | live thumbnails of the portrait in each material; *New arrangement*; *Colour accent* switch |
| **Tone** | *Whole picture* or *Selected area*: five parameter chips (Brightness, Contrast, Density, Motif size, Sharpness), each with a changed-dot, plus one large slider with a detent at 1.00. *Redraw portrait* (keeps the area edits) or *Apply to the area*. |
| **Refine** | brush bar (Paint / Erase / Move, brush size, *Fill closed shapes*, Clear), then *Redraw*, *Fill in* or *Remove* for the area |
| **Caption** | text, Top/Bottom, size; *Write* / *Update* / *Remove* caption |
| **Animate** | *Gather*: order (Edges first, Centre first, Random) and duration 3–12 s. *Reveal*: the camera pulls back from the eyes. *Play* and *Export video* (MP4, both kinds). |
| **Frame** | the gallery mockup (port of `rendering/mockup.py`): frames Black, Oak, Walnut, White; walls Warm, Grey, Sage, Night; *Save mockup* at 2400×1800 |
| **Export** | Screen 2048, Print 4096 or Large 6144 px, with print size at 300 dpi; wall label; *Share PNG* |

**Painting gestures (`lib/ui/selection.dart`).** One finger paints and two fingers zoom. The brush keeps its on-screen size at any zoom. The see-through tint is drawn with the same rasteriser the engine uses.

**Widgets** are in `lib/ui/studio_widgets.dart`; the mockup is in `lib/ui/mockup.dart`.

## Checked on the simulator

Driven with Maestro, in a debug build; screenshots are in `mobile/evidence/studio_2026-11-18/`:
- home;
- Style;
- four strokes around the tie fill the closed shape;
- *Apply to the area* with brightness 1.58: "3592 out, 3351 in", undo enabled;
- Frame mockup;
- Reveal mid-pull-back;
- caption "MAXWELL 2026" written with motifs, with the area edit kept;
- Refine.

The area edit took 21 s in the debug simulator build; release builds on the phone are several times faster.

## Limits

- No optimiser on the phone, so area edits are placement only.
- Gather motion follows the material, because walk and flight poses only exist in their own atlas.
- No Glide motion.
- On saved works from before this stage, Reveal opens at a default eye point. New works store the eye position.

## Update 2026-11-20 (Stage 29): Aerial crowd, Reframe and Effects on the phone (v1.1.0)

The phone app now has the desktop's newest work.

**Aerial crowd (desktop v5) ported to Dart:**
- `lib/engine/aerial.dart` and `aerial_geom.dart` port `crowd_art/sampling/aerial.py` and `aerial_effects.py`:
  the drawing map from the face's own landmarks, feature lines as files of walkers, iris and nostril
  clusters, per-pixel teeth, beard detection, head outline, v2 hair, Craig Alan effects, blue-noise
  darts, headings, strays and lip accent.
- `lib/engine/landmarks.dart` and `lib/ml/models.dart` run the same MediaPipe face mesh (478 points,
  Apache-2.0, 2.5 MB, offline) in two refit passes. The analysis frames on the irises with the
  turn-robust face size.
- Assets: `mobile/tools/export_assets.py aerial` exports 416 aerial figures at 0.6 scale, plus the paper and
  the mesh model.

**Reframe (all styles):** Style › Reframe opens the photo with a frame at the canvas aspect. Drag to move
it, pinch to resize. *Automatic* goes back to the app's own framing. The frame is saved with the work
(`UserSettings.frame`); `info['auto_frame_rect']` carries the automatic frame.

**Effects (Aerial crowd only):** an *Effects* tab with Automatic / My choice / Off.
- My choice offers: breaking away (direction chips and strength), a trail of walkers (direction, Leaving
  / Arriving, strength), and the open lit side (Lit side / Left / Right).
- A line says what was applied. *Redraw with effects* applies a change.
- For Aerial crowd the Refine and Caption tabs are hidden, and Tone covers the whole picture only. The
  aerial engine has no area corrections or captions yet.

**Speed (ahead-of-time compiled on the Mac):** about 5.5 s per Aerial portrait. Three optimisations made
this possible:
- subsampled percentiles;
- derivatives as differences of one shared blur;
- a linear-time grey closing.

On the Android emulator it took 30 s, against 49 s for People.

**Checks:**
- **Desktop vs phone:** `mobile/evidence/stage29_aerial_mobile/desktop_vs_phone_engine.jpg` shows the user's
  photo and Mbappé. The same features and the same automatic effects come out (Mbappé: open left side,
  breaking away 247.5°, trail 90°). Small differences come from the phone's selfie segmenter.
- **Tests:** 22/22 Flutter tests pass. The new `test/aerial_test.dart` checks:
  - the mesh framing, the feature files and determinism;
  - that the automatic frame fed back reproduces the portrait, and a 1.5× wider frame gives a face
    1.5× smaller;
  - that Effects Off removes the effects and a manual direction is respected;
  - the turn-robust face size.
- **iPhone 17 Pro simulator (iOS 26.3, debug build), driven with Maestro:** the style card, the Effects
  tab (automatic and My choice) and Reframe. Screenshots are in `mobile/evidence/stage29_aerial_mobile/`.
- **Android emulator (arm64, API 36, release APK):** the aerial portrait, the face mesh working on Android,
  and the Effects tab.
- **Builds:**
  - `dist/CrowdArt-1.1.0-android.apk` (119.5 MB, universal, signed with the development key like 1.0.0);
  - `flutter build ios --release --no-codesign` compiles (75.3 MB). Installing on an iPhone needs an Apple
    signing team.

**Not done:** aerial area corrections and captions; the aerial Gather animation uses the same walk poses as
the people style.
