# Stage 14: assembly animation (figures walk in and form the artwork)

Status: **done.** It is available in the app (Animation tab, **Animate**, **Export video…**) and on the command line (`crowd_art.cli animate`).

## What it does

The user asked for an animation in which the motif people start scattered, move across the canvas, and come together to form the image.

- **Start.** Every figure of the finished scene stands at a random point on the canvas, facing the way it is about to go.
- **Gather.** Figures set off at staggered times. Each one walks a gently curved path to its own place in the artwork.
  - It uses the atlas's four-step walk cycle (`walk_c → walk_a → walk_d → walk_b`) in whichever of the 8 headings is closest to its direction on screen.
  - Seen up close they really walk, legs and shadows included, rather than slide.
- **Arrival.** Each figure switches to its own pose, heading and colours from the scene. The last frame is the still artwork: at most 1 sRGB8 level from `render_scene`, on under 0.1 % of pixels.
- **Hold.** The finished artwork stays on screen for 1.6 s.

The default film is 7.2 s at 30 fps: 0.6 s scattered, 5 s gather, 1.6 s hold.

**Order**, which decides who arrives first:
- `random`: the whole picture comes into focus at once.
- `center_out`: the face forms first, then the shoulders and fringe.
- `outside_in`: the edges fill first.

## Design

- **Source.** The animation is derived only from the saved scene, the preset, the atlas and a seed (`crowd_art/rendering/animation.py`). No photograph is involved and nothing is regenerated. The same scene and settings always give the same film (test).
- **Painter order** follows each figure's current feet position, so the crowd overlaps correctly while moving and converges to the scene's exact depth order.
- **Renderer.** The same image model as the still compositor: paper, max-combined ground shadows from the one sun, and premultiplied linear "over".
  - It is compiled with numba and runs in parallel horizontal bands. Each band walks all figures in painter order, so the per-pixel result matches the compositor.
  - Without numba a numpy loop gives the same frames, about 30× slower (measured 661 ms against 23 ms).
- **Butterflies and pin nails** have no walk cycle, so they glide along the same paths as themselves.

## Performance (M4, measured)

| | |
|---|---|
| Preparing a scene (motion plan + sprites) | 1.9–2.5 s for 19k–27k figures (4 s in the app on first use, including the one-time compile) |
| One frame, 1080×1350 or 1122×1402 | 16–28 ms |
| Live playback in the app (1402 px) | 26 fps shown, offscreen test, in real time (7.2 s film played in 7.24 s) |
| MP4 export 1080×1350, 217 frames | 15–20 s (H.264, about 25–32 MB) |

## In the app

- **Animate** (side panel): opens the Animation tab and plays the animation of the artwork on display. Settings:
  - **Animation order**
  - **Gather time**: 2–20 s
  - **Loop playback**
- **Animation tab**
  - Play/Pause (⌘P) and Replay.
  - A time scrubber; dragging it pauses playback.
  - Zoom and pan work while playing, so you can zoom in and watch individual figures walk.
- **Export video…** (also File → Export animation (MP4)…): writes an MP4 at **Video long edge** (default 1350 px), with a progress bar. Cancel stops it.
- **Responsiveness.** Frames are rendered on their own thread. The view asks for the frame at the current time whenever the last one has arrived, so a slow machine drops frames instead of falling behind.

## Command line

```bash
.venv/bin/python -m crowd_art.cli animate out/my_portrait/project.json out/assembly.mp4 \
    --long 1350 --fps 30 --gather 5 --order random --hold-start 0.6 --hold-end 1.6 --swirl 0.35 --seed 7
```

- **Encoders.** H.264 (yuv420p, CRF 17) when `ffmpeg` is on PATH (installed here via Homebrew). Otherwise MPEG-4 through OpenCV, which is larger and softer.
- **Size.** Odd frame sizes are padded by one pixel for the encoder.

## Evidence (`evidence/stage14_animation/`)

- **Assembly videos:** `assembly_Harry_Kane_v51.mp4`, `assembly_Harry_Kane_v51_center_out.mp4`, `assembly_IMG_2807.mp4`, `assembly_pair_01.mp4`.
- **App test:** `ui_anim_smoke_report.json` from `tools/anim_ui_smoke.py`. It covers playback to the end, frames in time order, last frame against the still, scrubbing, and an in-app export checked with ffprobe (217 frames, h264).
- **Window screenshots:** `ui_animation_tab_*.png`.
- **Tests:** `test_animation_starts_scattered_and_ends_on_the_scene` and `test_walk_heading_follows_screen_direction` (down = 0°, right = 90°, up = 180°, left = 270°).

## Limits

- **Speed and gait.** Walkers cover up to the whole canvas in a few seconds, faster than real walking pace for their size. The stride (2.2 cycles/s) reads as brisk walking when zoomed in. At full-canvas view the motion reads as a converging swarm.
- **Arrival.** A figure's pose changes in one frame when it arrives (walk pose → its scene pose).
- **Heading steps.** Headings come in 45° steps, so a figure on a curved path turns in steps.
- **Mid-gather density.** Around the middle of the gather, the dense centre briefly looks like a dark cloud before features resolve.
- **Playback resolution.** Live playback is at preview resolution (1402 px). For larger video, export with a bigger **Video long edge**: about 4× the time at 2700 px.
