# Stage 28: Craig Alan's effects (Aerial crowd v5), 2026-11-20

**Request.** Craig Alan often lets people spread away from part of the portrait, does some parts
differently, and makes a part of the picture an exit or entry. Study this online and in the user's
references, then build it in. By default the app should choose the best effect and spot itself, and the user
should be able to apply effects manually.

## 1. Study

**Written sources** say how he works but not about these effects:
- He turns stipple drawing's dots into people.
- Stencilled figures are sprayed, then hand-painted.
- Each piece holds 400–1,800 people.
- He plans "the people's interactions" within the image, with figures running, walking and talking.

Sources: [Merritt Gallery, Simply Complex](https://www.merrittgallery.com/craig-alan-simply-complex/),
[Merritt Gallery, studio chat](https://www.merrittgallery.com/studio-chat-craig-alan/),
[My Modern Met](https://mymodernmet.com/craig-alan-unique-portrait-art/),
[Art Leaders](https://www.artleaders.com/?p=20077),
[Galerie Mensing](https://www.galerie-mensing.de/en/artists/craig-alan) ("each of the tiny figures assumes a
different posture and direction of movement"). None of them names the effects, so they were studied from
the paintings.

**Paintings studied (12 portraits).** The user's 9 (`references/craig_alan_user/`: Audrey ×2, Mandela, a
composer, Warhol, Einstein, Prince, Queen Elizabeth, Joker) and 3 from gallery listings
(`references/craig_alan_web/`: Jesus, Marilyn "Money Machine", Two Hearts Club, all from 1stdibs).

| Effect | What it looks like | Where he puts it |
|---|---|---|
| **Breaking away** | Part of the crowd's edge loosens and its people drift outward. The spacing grows with distance, and walkers face away. | Hair on one side: Marilyn left, Audrey top right, Warhol top left, Mandela top left, Jesus top. The whole hair halo in Prince. Sometimes the shoulders (Marilyn lower left). |
| **Trail in / out** ("exit / entry") | A thin file of walkers leaves the portrait, or arrives, and walks off the canvas edge, in pairs near the crowd and alone further out. | From the neck or bust down through the bottom edge (Audrey, Jesus, Mandela). Diagonally to a corner (Marilyn lower left). An arc from the hair (Warhol top left). |
| **Open (lost) side** | The lit side of a strongly lit face has no outline at all. | Audrey right half, Jesus right, Mandela, Joker. |
| **Drift** | The bust's bottom dissolve walks away, down and outward. | Almost every piece. |

Rules seen across the pieces:
- He does not use every effect every time.
- One breaking-away spot and at most one trail, usually on different sides (balance).
- Effects sit where there is open ground and never touch the eyes, nose or mouth.

## 2. What was built

- **Engine** (`crowd_art/sampling/aerial_effects.py`, used by `crowd_art/sampling/aerial.py`; preset
  `aerial_v5_frozen.json` = v4 plus `placement.aerial.effects = true`):
  - **Analysis:** 16 directions from the head centre. Along each, the code finds the crowd's last edge and
    measures:
    - the open ground from there to the border;
    - how free of other drawing that ground is;
    - how much crowd there is to break away (and whether it is hair);
    - the overlap with the face;
    - the distance from the features.
  - **Breaking away score:** open ground × free × mass × hair × away from the face. It favours up and sideways,
    because the bust usually meets the canvas edge.
  - **Trail score:** open ground (at least 0.1 of the canvas) × free × some crowd to leave from × away from the
    face. It favours downward.
  - **Choosing:** the trail keeps at least 90° from the breaking-away spot. The variation number (seed) picks
    among the top three spots, so New variation can move the effects. An effect is applied only when its spot
    scores above a threshold; otherwise the portrait gets none.
  - **Open side:** applied when the cheek lightness differs strongly between the two sides (contrast ≥ 0.12).
  - **Breaking away (`apply_disperse`):** walkers in a sector of the edge leave their places. They drift
    outward along a fanned direction, with distances drawn so the crowd thins with distance. They never
    stand on each other or on the remaining crowd, face features never leave, and walkers that find no free
    place are dropped.
  - **Trail (`stream_points`):** a gentle curve from the crowd's edge to the border. Walkers are in pairs near
    the crowd and alone further out, with spacing growing along the trail. They face out (Leaving) or in
    (Arriving).
  - **Open side (`apply_open_side`):** removes the lit side's face and head outline and thins its faint
    marks. Strong features stay.
  - **Drift:** 70 % of the walkers in the bottom dissolve head down and outward.
  - **Record:** the chosen effects are written to the scene provenance (`effects`), with direction, score
    and figure count.
- **App** (left panel, **Effects**, shown for Aerial crowd only):
  - **Automatic** is the default; **My choice** and **Off** are the alternatives.
  - My choice offers: Crowd breaking away (where: best spot or one of 8 directions; strength); Trail of
    walkers (where; Leaving / Arriving; strength); Open lit side (automatic, left or right).
  - After a render, a line says what was applied ("On the portrait shown: breaking away ↖ top left · trail
    leaving ↙ bottom left"). **Adjust from the automatic choice** copies it into My choice.
  - The settings are saved in the project.
- **Settings:** `settings["effects"]` (see the module docstring).

## 3. Results (`evidence/stage28_effects/`)

- `effects_off_vs_auto_6_portraits.jpg`: six portraits with effects off and automatic. Breaking away was
  placed on the hair in all six. Trails were placed on four. The open side was applied to four strongly lit
  faces (the user's photo, Zuckerberg, Mbappé, Reddington).
- `manual_examples_IMG_2807.jpg`: the user's photo with three manual choices.
- `app_effects_panel.png`: the Effects section in the app.
- Tests 58/58, including `tests/test_effects.py`: the automatic choice is deterministic and recorded, Off
  removes all effects, a manual direction is respected, Arriving trails face inward, and trails thin out
  toward the border.

## 4. Limits (honest)

- Our default framing puts the bust against the canvas edges, so trails leaving through the bottom are
  short. Reframe (Stage 27) with a wider frame gives the effects more room, as in the references.
- Props seen in the references (umbrellas, dogs, balloons, signs) are not in the figure atlas, so they are
  not drawn.
- The open side removes the lit jaw line. On a three-quarter face this can take away part of the far
  cheek line.
- The spot choice and the strengths were tuned by eye on 8 portraits. No independent review.
