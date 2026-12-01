# Stage 19: butterflies and pin nails v2 (against the new goal images), and new films

Status: **done; `butterflies` and `pin_nails` now mean v2 (v1 kept as `butterflies_v1`, `pin_nails_v1`). Fitted by eye and statistics on one goal image per family; not validated.**

The user added goal images on 2026-11-17:
- `references/Butterfly Style/A Man’s Portrait Crafted from Butterflies.png`
- `references/Pin Nails/Portrait sculpted from miniature nails.png`

Both were made from `input.jpg`, the same sitter as the people goals, with the same composition and paper.

## What was wrong with v1

| | goal | v1 |
|---|---|---|
| butterflies | dense, overlapping cover of realistic butterflies (monarch-like orange with black veins, browns, blacks, creams, whites), seen nearly from above; dark dense jacket, white shirt, red tie | sparse blobs seen at 55°, toy primary colours, paper showing everywhere |
| pin nails | glossy painted domed heads packed edge to edge in skin tones, black hair and jacket, white shirt, red tie | sparse grey metal "mushrooms"; skin tones missing |

## v2

### Models (`blender_assets/motif_models.py`)

**`build_butterfly_v2`: four species-like wings.**
- monarch: veins, black margin with white spots
- swallowtail: dark band, tails
- morpho: broad wing, spotted margin
- cabbage white: dark apex and spot

Each is built as a polar mesh, so veins and spots are real geometry assigned to palette slots:
- top: wing
- hair: veins and margin
- bottom: spots
- skin: body and wing base
- shoes: antennae

Poses are open and raised (raised gives the wing-beat in the films). They are rendered at 75° elevation with 12 headings.

**`build_nail_v2`.** Domed, flat and small heads on three shank lengths. Only the shank is metal; the heads are glossy painted lacquer. Rendered at 60° elevation with 8 headings.

**Size reference.** For both models the size reference sits on the vertical axis, so every heading of a model has the same scale. In v1 the reference turned with the model, which made sideways butterflies larger.

**Build commands.** `blender_assets/build_atlas.py --family butterflies --model 2 ...`, likewise for pin nails. The commands are in the doc's appendix. The atlases are `assets_runtime/butterflies_atlas_v2`, `pin_nails_atlas_v2`.

### Presets (`tools/make_motif_v2.py` → `*_v2_frozen.json`)

**Machinery and sizes.**
- Built on people v8's machinery: tone curves, ink lines, the tonal mixture of the face, hair volume, and the accent (tie).
- Motif-specific sizes: butterfly wingspan ≈ 1–1.6 % of the canvas, nail heads ≈ 0.6–0.8 %.

**Colour.**
- Palettes come from k-means clusters of each goal image per region: hair, light face, face, shirt, jacket, tie, scatter (`.tmp/fam/clusters.py`). They are written in each family's slot convention.
- **Tone-matched colours** (`palettes.groups.<g>.tone_match`, Stage 18). The face and light-garment groups pick each motif's colour by the local tone: dense motifs make tone by their colour, as in the goals, not by paper between them.
- Groups whose density comes from the coverage lookup (dark clothing, hair) keep plain palettes, because the lookup is measured on uniform mid-tone patches.

**Calibration.**
- Coverage lookups are measured on the v2 atlases (`coverage_*_atlas_v2.json`).
- Face mixture probabilities are solved with `tools/mixture_calib.py --solve`.

**Round 2, side by side with the goals.**
- Darker, denser jackets: clothing curve fmin 0.10 and darker jacket palettes.
- Smaller scatter, mostly dark, orange and red.
- Face motifs 12 % smaller.

Evidence in `evidence/stage19_motifs_v2/`:
- `contact_sheet.png`: the goal input plus three fresh photos, for both families.
- The full projects.
- `.tmp/fam/*_side3.png`: goal and ours side by side.

## Films (`crowd_art/rendering/animation.py`, CLI `animate`, app)

| film / motion | what happens |
|---|---|
| gather · walk (people, as before) | figures start scattered, walk in with the walk cycle, and form the portrait |
| gather · **flutter** (butterflies, auto) | butterflies fly in from beyond the frame on wavy paths, flapping (open/raised poses alternate at about 7 beats/s) and turning toward where they fly; each settles into its place |
| gather · **drop** (pin nails, auto) | nails fall from above the canvas, accelerating, and land with a small bounce |
| **reveal** (any style) | the camera opens close on the eyes, where the motifs are seen one by one, and pulls back (exponential zoom, smootherstep easing) until the whole portrait is in view; every frame is re-rendered at its zoom, so the motifs stay crisp |
| order **top_down** (new) | the picture forms from the top down (made for falling nails) |

- **Endings:** gather films end exactly on the still (tests), and the reveal ends on the still (test).
- **CLI:** `animate PROJECT OUT.mp4 --film gather|reveal --motion auto|walk|flutter|drop|glide --order random|center_out|outside_in|top_down`.
- **Timing (M4):** about 64 s for the reveal at 1080 px, 181 frames.
- **Samples:** `evidence/stage19_motifs_v2/films/`.

## Limits

- Each family was fitted on one goal image made from the same photo as the people goals. The fresh photos were only judged by eye.
- The goals' eyes are near-photographic, drawn by their AI generator. Ours are drawn by motifs and are less detailed.
- A garment accent is only detected for saturated colours (red tie yes, light-blue tie no).

## Appendix: atlas build commands

```
blender_assets/run_build.sh blender_assets/out/butterflies_atlas_v2 --family butterflies --model 2 \
  --atlas-version butterflies_atlas_v2 --elevations 75 --headings 0 30 60 90 120 150 180 210 240 270 300 330 \
  --res 400 --ortho 4.4 --samples 48 --shadow_angle 48 --shadow_len 0.82
blender_assets/run_build.sh blender_assets/out/pin_nails_atlas_v2 --family pin_nails --model 2 \
  --atlas-version pin_nails_atlas_v2 --elevations 60 --res 320 --samples 48 --shadow_angle 48 --shadow_len 0.82
.venv/bin/python -m crowd_art.cli pack-atlas blender_assets/out/butterflies_atlas_v2 assets_runtime/butterflies_atlas_v2 --atlas-id butterflies_atlas_v2 --elevation 75
.venv/bin/python -m crowd_art.cli pack-atlas blender_assets/out/pin_nails_atlas_v2 assets_runtime/pin_nails_atlas_v2 --atlas-id pin_nails_atlas_v2 --elevation 60
```

## Eye lift (people v8.1, also in the butterfly and nail v2 styles)

`regions.face.eye_lift = {rx 0.6, ry 0.36, inner_rx 0.2, inner_ry 0.075, strength 0.3}` (in interocular distances):

- **What changes:** the skin of the eye sockets is lifted toward paper. The eye opening and the ink lines (lids, lashes) are left as they are.
- **Why:** the goals draw crisp lids and irises on light skin, while a photo's shadowed sockets turned the eyes into dark masses.
- **Comparison:** `.tmp/zoom/eyes_lift_cmp.png` shows the goal, v8 and the lift, at 2×.
- **Score:** goal_score's "eyes" region includes the goal's dark lids and prefers darker, so the total distance rises from 35.95 to about 37.6. The setting was chosen by eye, at the zoom the user inspects.

## Caption: a name or date written with the motifs

`settings["caption"] = {"text": "MAXWELL · 2026", "position": "top"|"bottom", "size": 0.05}`. The CLI equivalent is `run ... --caption "TEXT" --caption-position top --caption-size 0.05`.

- The text is set in Georgia Bold, centred in the free paper band, and fitted to 86 % of the width.
- It is filled with dense, small, near-black figures (the ink group). The fringe scatter keeps clear of it.
- It is saved with the project's settings, so a re-render keeps it.
- If the portrait already fills that band (a bust reaching the bottom edge), a paper label is cleared behind the letters, so the caption still reads (`.tmp/cap_bottom/artwork.png`).
- Example: `.tmp/cap_frost/artwork.png`. Test: `test_caption_is_drawn_in_the_paper_band_only`.

## Gallery mockup

`crowd_art/rendering/mockup.py`; CLI: `mockup PROJECT OUT.png --frame black|oak|walnut|white --wall warm|grey|sage|night`.

- **The scene:** the rendered artwork in a moulded frame with a lit top bevel, wood grain (oak and walnut only), a bevelled white mat, an inner shadow, a drop shadow on a softly lit plaster wall, and a faint glass sheen.
- **Procedural:** it uses only the artwork, and no photo of the sitter.
- **Example:** `.tmp/mockup_oak.png`.

## Vertical (9:16) films

`animate ... --vertical` (or `params["vertical"] = True` in `pipeline.animate_project`) centres any film on a paper-coloured 9:16 canvas (`animation.Letterbox`), ready for social media. Example: `.tmp/frost_vertical.mp4` (864×1536, 7.2 s, 15 s to encode).
