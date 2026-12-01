# Stage 20: a gallery-grade desktop app

Status: **done (offscreen-tested).** The app was redesigned from default Qt widgets in a form layout to a calm, gallery-like studio. Every earlier feature still works, and the existing app tests pass (results below). Screenshots: `evidence/stage20_ui/`.

```bash
.venv/bin/python -m crowd_art.ui.app [photo | project.json]
QT_QPA_PLATFORM=offscreen .venv/bin/python tools/stage20_ui_shots.py --out evidence/stage20_ui   # screenshots (runs one real render)
```

## Design

**Idea.** The portrait is the exhibit; the app is the gallery around it. Paper and ink in daylight, or a charcoal room at night. Controls are quiet, grouped and explained in plain words; one dark button makes the portrait.

**Themes** (`crowd_art/ui/theme.py`). One set of colour tokens, two themes:

| token | light ("paper") | dark ("charcoal") |
|---|---|---|
| window / panels | ivory `#F4F0E8` / `#F9F6F0` | `#161618` / `#1C1C1F` |
| canvas wall | warm grey `#E6E0D5` | near-black `#0E0E10` |
| text / secondary / hint | `#1C1A17` / `#5A544B` / `#716A5E` | `#EEE9E0` / `#ABA59B` / `#8A847B` |
| accent | sienna `#9A5631` | brass `#D9A774` |
| primary button | ink `#1C1A17` on ivory text | ivory `#EEE7DA` on charcoal text |
| focus ring | `#2F6FDB` | `#7FA6FF` |

- The theme follows the macOS appearance (`QStyleHints.colorScheme`, live). The header's appearance button and **View → Appearance** switch between *Follow macOS*, *Light* and *Dark* (⌥⌘T toggles). The choice is kept in QSettings.
- Contrast (WCAG): text 12–17:1, secondary text 5.7–7.9:1 in both themes; hint text 4.7–5.4:1 on the light panels and 4.6–4.9:1 on the dark ones (about 4.1:1 on dark cards and on the light wall); the accent on its button 5.6:1 (light) and 8.4:1 (dark).

**Typography.** SF (the system UI font) for controls, 13 px. New York (loaded from `/System/Library/Fonts`, falling back to Iowan Old Style, Baskerville, Georgia) for the wordmark, the empty state, overlay titles and the wall label. Section headers are small capitals with letter spacing.

**Drawing.** Everything is local: icons are QPainter line drawings (`crowd_art/ui/icons.py`); switch, radio and chevron images for the style sheet are painted at start into a temp folder; Qt's Fusion style is the base so the style sheet renders the same everywhere. The macOS menu bar stays native.

## Layout

```
┌ Header: Crowd Art · OFFLINE STUDIO     [Photo|Masks|Artwork|Animation|Mockup]     open · appearance · shortcuts · Export ┐
│ Left: make           │ Canvas (gallery wall)                                    │ Right: work with the result  │
│  photo card          │   picture with a soft shadow, fitted with margins         │  wall label                  │
│  STYLE  3 cards      │   floating zoom bar  − 47 % + │ fit 1:1 │ compare brush   │  REFINE AN AREA              │
│   Earlier versions ▸ │   overlays: empty state, rendering, drop, busy pill       │  FILM                        │
│  TONE   4 sliders    │──────────────────────────────────────────────────────────│  EXPORT (+ gallery mockup)   │
│  FINISH  CAPTION     │ THIS SESSION  [thumb][thumb]…                             │                              │
│  MASKS ▸             │                                                           │                              │
│ [ Create portrait ]  │                                                           │                              │
└ status bar: message                                          People · v8   31,789 motifs   1 min 05 s   Zoom 47 % ┘
```

- **Header.** A segmented view switcher (⌥⌘1–5) replaces the tab bar. *Export* exports a PNG (⌘E).
- **Left panel: make the portrait.**
  - **Photo card**: thumbnail, file name and size, *Open… / Replace…*.
  - **Style**: three cards (People v8, Butterflies v2, Pin nails v2). Each shows a head-and-shoulders thumbnail; on hover it cross-fades to a close-up of the motifs, and the tooltip shows a larger picture. The legacy styles (People v7, v6, v5.1, Butterflies v1, Pin nails v1) sit under an *Earlier versions* disclosure as radio buttons. Thumbnails are static JPEGs (about 25–43 kB each) in `crowd_art/ui/assets/`, made once with the engine by `tools/make_ui_thumbnails.py`.
  - **Tone**: Brightness (gamma), Contrast, Density, Motif size as labelled sliders with live values; double-click a value to reset it.
  - **Finish**: *Fine finish* (render-optimise) and *Keep the colour accent* as switches; *Variation (seed)* with a die button that shuffles it.
  - **Caption** (collapsed): text, Top / Bottom, letter size 0.03–0.08. Sent as `settings["caption"]`; omitted when the text is empty. Saved in the project, restored when a project is opened, and kept by re-render.
  - **Masks** (collapsed): the mask brush (subject / accent, add / erase) and its size.
  - **Create portrait** (⌘R): the one primary button, always visible at the bottom. Its hint says what it will do: *Usually 30 s to 2 min*, *Settings changed — create again to see them* (the button then reads *Create again*), or *Up to date*.
- **Canvas.**
  - The picture hangs on a wall colour with a soft drop shadow and stays fitted when the window or panels change size, until you zoom. There are no scroll bars on the wall: drag to pan (as before), scroll or pinch to zoom.
  - **Floating zoom bar** at the bottom: zoom out / percentage / zoom in, fit (F), 100 % (1), and on the Artwork view *Compare* (C) and *Select area* (S). A band at the bottom of each view keeps the bar off the picture.
  - **Empty state**: "Drop a portrait here", a small dotted-crowd illustration, *Choose a photo…* and *or try the sample portrait*.
  - **Drag and drop** a photo or a `project.json` anywhere on the window; the window shows *Release to open*.
  - **Before / after**: on the Artwork view, the photo is laid under a draggable divider (photo left, artwork right, labelled). It is zoomable and pannable with the artwork, and the sharp zoom works on the artwork side. Parts of the canvas outside the photo show as paper.
  - **Session strip**: every portrait made or opened in this session, newest first; click one to bring it back (with its settings).
- **Rendering overlay.** While a portrait is made, a card over the canvas shows the photo, then a **live preview of the first layout** (rendered from `scene_init.json` as soon as placement finishes), the stage (**Analysing → Composing → Refining → Finishing**, three stages for a draft), a progress bar, the pass number (e.g. *Pass 4 of 10 · 31,207 motifs*), the elapsed time and *Cancel* (⌘.).
  - Progress comes from real milestones: `analysis/analysis.json` appearing, the `placement:` and `opt iter k` log lines, `scene.json` appearing. Between milestones the bar creeps slowly within the stage's band, so it never looks stuck and never runs ahead of a milestone.
- **Right panel: work with the result.** Hidden until there is an artwork; until then it lists what will be possible.
  - **Wall label**: "A crowd of 31,789 people", after "input.jpg" · People v8, variation, time, number of corrections, and *draft* when made without Fine finish.
  - **Refine an area** (the Stage 17 corrections, reworked 2026-11-18): *Select area* (S), clear, brush size, *Fill closed shapes* (on: painting just the outline around a part selects its inside on release); **Fix** as chips: *Adjust*, Redraw, Fill in, Remove. *Adjust* shows the left panel's controls for the area only (Brightness, Contrast, Density, Motif size, Sharpness, all 1.00 = unchanged) and *Reset*; *Apply to the area* (⌘↩); Undo / Redo (⌘Z / ⇧⌘Z).
  - **Animation** (called Film before 2026-11-18): *Gather* or *Reveal*; *Motion* (Natural for the style = auto, Walk, Flutter, Drop, Glide) and *Order* (Random, Centre first, Edges first, Top to bottom), both only for Gather; Gather time; Loop; *Play*; *Export video…*; video size. Changing the animation, motion or order while the Animation view is open restarts it at once. When a new artwork is shown the order defaults to *Top to bottom* for pin nails and *Centre first* for butterflies, unless you picked one yourself.
  - **Export**: size presets (Screen 2400, Print 6400, Large 12000 px), long edge, dpi, the resulting print size in cm and inches, *PNG…*, *TIFF…*, *Save project…*. Below it, **Gallery mockup**: frame (Black, Oak, Walnut, White) and wall (Warm, Grey, Sage, Night), *Preview* (the Mockup view) and *Save mockup…* (2400 × 1800 PNG, `crowd_art.rendering.mockup`).
- **Animation view.** A transport bar under the picture: a round play/pause button, replay, scrubber, time, and a caption naming the film. Reveal frames come from `animation.Reveal` with the eye point from `pipeline.project_focus`; Gather from `pipeline.project_assembly` with `motion` and `order`. MP4 export passes `film` to `pipeline.animate_project`.
- **Mockup view.** The framed artwork on the chosen wall, made on a worker thread (the artwork is rendered once at 1800 px per project state and reused for every frame / wall choice).
- **Status bar.** The last message (elided, full text in the tooltip) on the left; style, motif count, time and zoom on the right.
- **Feedback.** Long actions (correction, film preparation and export, still export, mockup) show a small pill at the top of the canvas with a spinner and, for video, a progress bar; it turns into a check mark when done. Still exports now run on their own thread, so the window no longer freezes during a large export.

## Keyboard

A sheet (⌘/ or ?, also Help → Keyboard shortcuts) lists them all:

| | |
|---|---|
| ⌘O / ⇧⌘O / ⌘S | open photo / open project / save project |
| ⌘E / ⇧⌘E / ⌥⌘E | export PNG / TIFF / film |
| ⌘R / ⌘. | create portrait / cancel |
| ⌥⌘1–5 | Photo · Masks · Artwork · Animation · Mockup |
| F (⌘0) / 1 (⌘1) / ⌘+ / ⌘− | fit / 100 % / zoom in / zoom out |
| C | compare before / after |
| Space (⌘P) | play / pause the film |
| S / Esc / ⌘↩ / ⌘Z / ⇧⌘Z | select area / clear selection / apply / undo / redo |
| ⌥⌘T | light / dark |

Single-letter shortcuts are ignored while typing in a field. When a button, switch or menu box has keyboard focus, Space activates it rather than the film.

## Accessibility

- Every control has a tooltip in plain words and an accessible name; sliders report their value.
- Keyboard focus shows a 2 px focus ring (blue) on buttons, chips, switches, fields, sliders, cards and section headers. Mouse clicks do not leave rings on buttons (they take focus from the keyboard only).
- Sizes: buttons and fields are 32–34 px tall (segments 26 px inside a 30 px track), the primary button 42 px, slider handles 16 px.

## Code

| file | contents |
|---|---|
| `crowd_art/ui/app.py` | `MainWindow` (layout, actions, job model, workers: render, sharp zoom + live preview, corrections, film, still export, mockup) |
| `crowd_art/ui/views.py` | `ZoomView` (wall, shadow, placeholder, before/after split, selection, sharp-zoom overlay), `AnimPanel` |
| `crowd_art/ui/widgets.py` | `Section`, `ValueSlider`, `ChoiceGroup` (segmented / chips with a QComboBox-like API), `StyleCard`, `EmptyState`, `RenderOverlay`, `BusyPill`, `FloatingBar`, `SessionStrip`, `ShortcutSheet` |
| `crowd_art/ui/theme.py` | tokens, fonts, style sheet, `ThemeManager` |
| `crowd_art/ui/icons.py` | QPainter line icons |
| `crowd_art/ui/assets/` | style-card thumbnails (6 JPEGs, 172 kB total) |
| `tools/make_ui_thumbnails.py` | builds the thumbnails with the engine (run once) |
| `tools/stage20_ui_shots.py` | screenshots of the app in both themes |

No engine file was changed. The tools and tests drive the same attribute names as before (`gamma`, `optimize`, `tabs` index 0–3, `view_art`, `sel_btn`, `sel_brush`, `fix_kind`, `fix_amount`, `anim`, `anim_params()`, `act_undo`, …). `fix_kind` and `fix_amount` are now chip and segmented controls that keep the `findData` / `setCurrentIndex` / `currentData` / `currentText` API.

## Tests

All run offscreen on the redesigned app (logs and reports in `evidence/stage20_ui/tests/`); the tools themselves were not changed.

| test | result |
|---|---|
| `tools/stage9_ui_smoke.py --image "references/People Motif Style/pair_01/input.jpg"` | two rapid renders: gen 1 dropped as stale, gen 2 shown (γ 1.3); PNG and TIFF 2400×3000 from the shown scene; reopen OK |
| `tools/zoom_ui_smoke.py evidence/stage18_v8/v8_pair_01/project.json` (4×, and `--zoom 14`) | sharp detail shown in about 2 s, covers the view, max 1 level from a direct render, hidden again when fitted |
| `tools/anim_ui_smoke.py …` | film prepared and played to the end (32 fps shown), frames in time order, last frame within 1 level of the still, scrub OK, in-app MP4 export 720×900, 217 frames, h264 |
| `tools/correct_ui_smoke.py …` | selection equals the engine's area; correction in 7.6 s; 0 px changed beyond the area + 20 px; undo and redo exact; re-render keeps the correction; opened project untouched |
| `.venv/bin/python -m pytest -q tests` | 40 passed (the suite has grown from 33 since Stage 17; the new tests belong to engine work) |

Extra checks (offscreen, `.tmp/caption_check.py`, not kept as a tool): a pin-nail draft made with a caption saves `settings["caption"]` = `{text, position, size}`; a re-render with a new variation keeps it; reopening the project restores the caption fields; the film order switches to *Top to bottom* for pin nails.

## Screenshots (`evidence/stage20_ui/`)

| file | state |
|---|---|
| `01_empty_light.png`, `01_empty_dark.png` | empty state |
| `02_photo_light.png` | photo open, ready to create |
| `03_rendering_light.png`, `03_rendering_dark.png` | rendering overlay with the live first-layout preview |
| `04_result_fresh_light.png` | the portrait just made |
| `05_artwork_light.png`, `05_artwork_dark.png` | artwork with wall label and session strip |
| `06_compare_light.png`, `06_compare_dark.png` | before / after |
| `07_correct_light.png`, `07_correct_dark.png` | refining an area (selection on an eye, 3× zoom, sharp detail) |
| `08_film_gather_*.png`, `08_film_reveal_*.png` | the two films mid-play |
| `09_mockup_light.png` (oak, sage), `09_mockup_dark.png` (black, night) | gallery mockup |
| `10_masks_light.png` | mask view with the mask brush |
| `11_shortcuts_light.png`, `11_shortcuts_dark.png` | shortcuts sheet |
| `12_caption_legacy_light.png` | caption section and earlier versions open |
| `13_caption_pin_nails_dark.png` | a quick pin-nail draft made with a caption (top) |

## Limits

- Checked offscreen (Qt's offscreen platform) and by reading the code paths; **not yet used on a real macOS screen** in this stage. Native details to check by hand: menu bar, trackpad pinch on the new views, drag and drop from Finder, the system appearance switch, Retina rendering of the painted icons (they are drawn at 2×).
- The live preview shows the first layout only, not each optimiser pass (the engine reports no intermediate scenes; the engine was not changed).
- Progress inside the analysis stage is an estimate (no log line until placement).
- The style cards show the same reference portrait in each style, not the user's photo.
- The Animation view still magnifies its frames when zoomed (no sharp zoom for films), as before.

## Update 2026-11-18: area adjustments, closed-shape selection, Sharpness, "Animation"

The user asked for these four changes.

**1. Darker, Lighter, Sharper and Smoother are gone.** In their place is **Adjust**, a correction kind (`{"kind": "adjust", "adjust": {...}}` in `crowd_art/analysis/corrections.py`). It brings the left panel's controls to the selected area:

| control | what it does in the area |
|---|---|
| Brightness (gamma) | tone `T ** (1/g)`; brighter areas also keep fewer dark lines |
| Contrast | local contrast in L\* |
| Density | ink fraction and explicit densities × d |
| Motif size | figure heights × s |
| Sharpness | above 1: more local contrast, finer figures, more importance and more fine lines; below 1: the reverse |

Each control fades in from the area's edge, as the other corrections do. Old projects with darker, lighter, detail or smoother corrections still replay exactly, because those kinds stay in the engine.

**2. Sharpness slider** under *Motif size* in the left panel: `settings["sharpness"]`, 0–2, default 1.0. It applies the same sharpness adjustment to the whole canvas in `make_target`, and 1.0 is bit-identical to before.

**3. Fill closed shapes.**
- Each brush release now ends a stroke with a marker: `[0,0,0,0,0,2]` fills, `[0,0,0,0,0,3]` only ends it.
- The fill selects what that stroke newly encloses. Gaps up to twice the brush diameter count as closed.
- Holes that already existed, such as one erased on purpose, stay open, and so do open strokes.
- The engine rasterises the markers the same way (`StrokeRaster`), so the selection on screen is the area that gets edited. Records without markers rasterise as before.

**4. "Film" is now "Animation"** throughout the desktop app (view switcher, tab, section, menus, shortcuts sheet, messages) and on the phone app's result screen. The *Play film* button is now *Play*, so the panel keeps its width.

**Checked.**
- `tests/test_core.py`: 42 passed, including `test_selection_fills_closed_shapes_only` and `test_adjust_correction_and_global_sharpness`.
- `tools/correct_ui_smoke.py` drags a ring around an eye with real mouse events. The inside is selected, the app's selection equals the engine's area, and the run applies Adjust (sharpness 1.6, brightness 1.15) in 18.6 s. No pixel changes beyond the area plus 20 px, undo and redo are exact, a re-render keeps the adjustment, and the opened project is unchanged.
- Screenshots: `.tmp/adjust_smoke/`.

**5. Tone: Whole picture or Selected area** (left panel; the user asked the same day).
- The Tone section opens with **Apply to: Whole picture | Selected area**.
- **Whole picture** is as before: the five sliders set the next *Create portrait*.
- **Selected area** shows the area tools in the left panel:
  - *Select area* with clear, brush size and *Fill closed shapes*;
  - the five sliders for the area, *Reset*, and *Apply to the area*, which applies an Adjust correction and always uses Adjust.
- Choosing *Selected area* switches painting on when nothing is selected yet.
- The left area controls and *Refine an area* on the right share one selection, one brush and one set of values (kept in step both ways), so either side can be used.
- Checked offscreen:
  - choosing the scope starts painting;
  - the left sliders mirror into Refine;
  - a painted ring fills;
  - *Apply to the area* wrote `{"gamma": 1.4, "density": 0.8}` and redid only the area, in 23 s, even with Remove chosen on the right;
  - switching back shows the whole-picture sliders.

## Update 2026-11-20 (Stage 27): Reframe

The app frames a portrait by itself: it centres on the eyes at the style's face size, or fits the whole
photo when no face is found. When that framing is wrong, **Reframe…** (on the photo card, or Portrait ▸
Reframe photo…, ⌘⇧F) lets the user choose the framing.

- **The window** (`crowd_art/ui/reframe.py`, `ReframeDialog`): the photo with a crop frame at the style's
  canvas aspect (square for Aerial crowd, 4:5 for the others).
  - Drag the frame to move it. Drag a corner, scroll, or press + / − to resize. Arrow keys move it.
  - The frame may reach 25 % past the photo; that part stays open ground.
  - It opens on the current framing (your own, or the automatic one).
  - Buttons: **Automatic framing** (back to the app's framing), **Show automatic frame** (move the frame
    there to adjust from it), **Use this framing**.
- **Indicators.** Once set, the button reads "Reframed…", the photo card adds "· your framing" (when the
  card is wide enough to show it), and the create hint says settings changed. A new photo starts with
  automatic framing again.
- **Engine** (`crowd_art/analysis/source.py`): `settings["frame"] = {"rect": [x0, y0, w, h]}` (fractions of
  the photo after EXIF orientation) replaces the automatic transform (`manual_framing`).
  - Face detection, landmarks and masks still run, so every style keeps its face analysis.
  - `auto_frame_rect` gives the automatic frame for the window.
  - The setting is saved in `project.json`, is restored by Open project, and survives corrections.
- **Command line:** `--frame X0,Y0,W,H`.
- **Tests** (`tests/test_reframe.py`):
  - The automatic frame fed back as a manual one reproduces the automatic framing exactly (both a landmark
    style and a classic one).
  - A frame 1.5× wider makes the face 1.5× smaller.
  - The window keeps the aspect, and an untouched frame means automatic framing.
- **Evidence:** `evidence/stage27_reframe/`. `reframe_dialog.png` shows the window; `reframe_renders.jpg`
  shows Zuckerberg with automatic, wider and closer frames, in Aerial crowd (top) and People (bottom).
- **Not done:** the phone app (Stage 22) has no Reframe yet.
