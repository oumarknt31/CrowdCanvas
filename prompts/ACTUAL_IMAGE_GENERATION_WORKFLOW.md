# What actually produced the images in this conversation

## The process that was used

1. I inspected your source photograph and the supplied crowd-art references.
2. For the first portrait, I used the source photo plus two example crowd artworks as image references in the image-generation tool. The prompt specified likeness, miniature people, density/empty-space construction, pale ground, and consistent shadows.
3. The tool synthesized an artwork. I did not run a custom weighted-Voronoi program, manually place the people, or export an underlying 3D crowd scene for that output.
4. Later, a new-photo result drifted toward a more continuously shaded, orange/skin-colored face. You correctly rejected the style inconsistency.
5. For the corrected result, I changed the reference hierarchy: the approved artwork became **image 1, the base artwork and style authority**; the new photograph became **image 2, the likeness and clothing reference only**.
6. I explicitly required the pale open face, miniature scale, density treatment, texture, framing, and shadow behavior of the approved artwork. I told the model to replace the face/clothing while retaining the artwork's visual treatment.
7. The tool generated the corrected image. I inspected the result visually. No quantitative 99% score was established.

The useful transferable idea is to separate a fixed visual style from the new image's content. A deterministic local program must implement that separation as assets, presets, fields, placement, rendering, and optimization. A text prompt alone does not implement those components.

The exact internal image model algorithm and latent state are not available from these images. There is no exposed deterministic crowd-scene seed, people-placement list, or mesh library to reuse. The workflow above is a factual description of the interactions; the build brief is a proposed graphics-engine replacement.

## Last successful image-generation reference order

- **Image 1:** `references/pair_01/target.png` — approved crowd-art style/base artwork.
- **Image 2:** `references/pair_02/input.jpg` — new photograph, identity/pose/outfit only.
- **Result:** `references/pair_02/target.png`.

The original file paths differed; the image roles are the same. The prompt below is the body used for that corrected generation. It is supplied as historical visual direction, **not as a runtime dependency, software implementation, hidden model procedure, or accuracy guarantee**.

## Prompt body used for the corrected generation

```text
Use case: style-transfer / identity-preserve.
EDIT IMAGE 1, the approved crowd-art portrait. Its exact visual style is LOCKED. Change the portrait likeness and outfit to match the man in IMAGE 2. The finished artwork must look like another piece from precisely the same series as image 1, by the same hand, with the same miniature people, rendering, density treatment, canvas texture, tonal values and lighting.

IMAGE ROLES:
Image 1 is the BASE ARTWORK and absolute authority for style, composition, scale of individual people, high overhead camera, beige ground, open spacing, facial rendering and shadows.
Image 2 supplies ONLY the new portrait likeness, expression, hair and ivory embroidered shirt. Its photographic lighting, skin rendering and room background must NOT enter the artwork.

Retain image 1's exact pale ivory, airy almost-monochrome treatment of the entire FACE AND NECK. Ivory ground must remain visible between the tiny people throughout the face; forehead and cheeks are mostly the same exposed pale ground as the surrounding background. There must be NO solid brown or orange facial fill, NO smooth skin gradient, NO photo beneath the figures, NO sculpted giant head, and NO people merely superimposed on a normal face. This is the essential correction. Copy the way image 1 creates facial tone exclusively from small discrete dark figures, sparse tiny neutral marks and the negative space between them. Match its delicate stippled human-motif texture and intricate yet understated eyes, nose and mouth.

Replace image 1's face shape with the precise recognizable facial proportions of image 2: the man's eyebrow angles, eye spacing and slightly downward selfie gaze, broad nose, closed full lips, jaw contour, subtle mustache and small chin beard. Preserve the natural expression and slight head angle from image 2. Reconstruct these entirely through tiny people. Change hair to the short dense natural textured hair and hairline in image 2, with the same separated miniature-human texture as image 1's hair, not a continuous black hair surface.

Replace the suit, tie and collar in image 1 with image 2's light ivory traditional shirt, round collar and narrow central button placket. Suggest the subtle embroidery and fabric folds through sparse cream and gray-clothed people and denser charcoal details where needed. No tie, no red clothing patch, no dark sweater. Avoid drawing the shirt as continuous photographic fabric; it must be constructed from miniature people and open ivory spaces, like the base artwork.

Use precisely the small realistic human motif style in image 1: tiny standing and walking people seen from above, recognizable heads, clothed torsos, arms and legs, muted varied outfits, delicate short shadows. Keep the BASE ARTWORK'S FIGURE SCALE: most individual people are very small, with refined dense clusters building hair and facial contours, and slightly larger isolated peripheral figures as in the reference. Avoid oversized figurines, chunky toy-like bodies, regular rows, identical stamps, and melted clusters. Retain the same sparse distribution of scattered people around the portrait, the same gentle upper-left light, and the same small soft gray shadows toward lower right. No dramatic long shadows or large dark 3D relief.

Keep image 1's vertical 4:5 fine-art canvas, centered head-and-shoulders arrangement, generous surrounding pale textured space, portrait occupying the same proportion of the frame, and softly dispersing outer edges. Entirely remove the room in image 2. No text, signature, border, watermark or frame. The result must match IMAGE 1'S STYLE FIRST while faithfully depicting the person and shirt from IMAGE 2.
```

## How the offline software translates the visual direction

| Generation direction | Required software mechanism |
|---|---|
| Keep the same visual series | Versioned shared style, assets, camera, light, color pipeline, and output framing policy. |
| Change only portrait content | New-input masks, crop, source tones, features, and garment regions. |
| Pale face with exposed ground | Region-aware tonal abstraction and sparse neutral motifs; no source-photo underpaint. |
| Small consistent people | Good 3D source assets and calibrated projected-size distributions. |
| Density builds facial detail | Tone-calibrated placement plus multiscale rendered-image optimization. |
| One light and coherent shadows | A shared world-space rig, correctly built heading assets, and separate shadow handling. |
| Keep the expression/details | Source-structure targets, feature preservation, and independent output review. |
| Reuse the style on new inputs | Freeze shared parameters, then evaluate held-out images. |

For the coding agent, use the master and staged prompts rather than asking it to turn the image-generation prompt into a filter. The historical prompt expresses a goal; the other files specify an implementation and an honest evaluation plan.
