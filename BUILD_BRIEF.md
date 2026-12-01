# Engineering brief: consistent offline miniature-people artwork

## 1. What can and cannot be promised

The goal is an offline program that turns a new source image into the approved visual family: pale textured ground, small dimensional people, dense hair and contours, airy facial highlights, occasional garment color accents, and one coherent light direction.

The reference outputs came from an image-generation model conditioned on photos and approved artwork. Its internal synthesis process, model weights, latent state, and exact object geometry are not available here. The prompts describe the desired picture; they are not executable crowd-placement algorithms.

Two input/output pairs do not determine a unique rendering algorithm. Many different tone curves, masks, point distributions, assets, and compositing procedures could resemble those two outputs and behave differently on a third input. Their crops also differ from their source photographs. The second approved output was created by editing the first approved artwork, so the two targets are not independent style demonstrations.

Treat 99% as an evaluation ambition that needs a defined denominator, task, and held-out population. Do not promise 99% pixel identity, 99% likeness, or 99% aesthetic agreement on arbitrary new images. Identical style parameters and deterministic repeatability are engineering requirements; perceived quality still needs measurement and review.

This is a research-and-engineering project. A capable agent can implement the pipeline, but high-quality human assets, useful calibration, and broad validation require real work and iteration. Do not fabricate evidence or call an illustrative prototype a reference-level renderer.

## 2. Define the result before coding

Freeze a written style contract and approve a small pilot image sheet. Distinguish three kinds of parameters:

**Global style parameters:** paper color and texture, camera, light, motif family, human proportions, palette rules, allowed size distribution, general spacing, edge dispersion, color management, and shadow softness. Fit these to the approved examples and keep them fixed for new images.

**Input-dependent content parameters:** crop, subject mask, source tones, edges, feature locations, clothing/accent masks, and placement positions. These must come from the new input or an explicit user edit.

**User controls:** gamma, contrast, density/detail, motif size, seed, source background/outline, output size, and optional lighting controls. Controls must preserve the style family unless the user intentionally leaves the approved preset.

Never implement a special face template for these two photographs. Do not copy their facial pixels, their portrait-shaped placement fields, or their completed target scenes into unrelated inputs. A fixed paper texture, asset library, camera, and style seed are legitimate shared style elements; a fixed reference face is not.

## 3. Reference preparation and alignment

Use `REFERENCE_MANIFEST.json`. Verify all four hashes before processing. Keep the original files immutable.

For each pair, create separate annotations for the source photo and approved target: subject silhouette; hair; face/neck; eyes and eyebrows; nose; lips; facial hair; clothing; accent garment; and background. Store manual corrections as editable vector paths or masks. An annotation that is unavailable must stay marked unavailable, never silently guessed and reported as ground truth.

Establish a source-to-canvas framing transform using the crop and a small number of corresponding feature locations. Preserve source proportions and expression. Do not warp a person's features to the reference person's geometry. Use translation, scale, and only justified global rotation for framing; retain the original head angle unless the user requests a different pose.

The second input has a large ceiling area; the approved output is a centered bust. Matching this requires subject-aware framing, not stretching the entire photograph into the output canvas.

Store the transforms, masks, annotation version, and consented evaluation data in sidecars. Keep estimated masks distinct from hand-checked masks. For nonportrait inputs, use a general subject mask and structural edges; do not invent facial regions.

Measure style in the targets using region-conditioned statistics: background color distribution, motif heights and widths from manually checked isolated samples, nearest-neighbor spacing in sparse and dense zones, shadow direction/length, foreground coverage at several scales, palette proportions, and tone distributions in hair, face highlights, facial contours, clothing, and fringe.

Do not claim a precise 3D camera angle or exact number of people was recovered from these 2D images. Those variables are underdetermined. Fit plausible values with a controlled pilot. The JSON starter records initial estimates as uncalibrated.

## 4. Recommended architecture

Build a headless core first, with thin UI adapters. A useful module layout is:

```text
crowd_art/
  io/                 image import, EXIF, color profiles, project files
  analysis/           masks, crop, luminance, contrast, edges, feature maps
  style/              versioned presets, calibration, constraints
  assets/             metadata, atlas loading, licenses/provenance
  sampling/           variable-density point initialization and relaxation
  optimization/       full-image and local render-error minimization
  rendering/          linear-light compositing, shadows, depth, tiles
  evaluation/         ROI metrics, style checks, reports
  ui/                 PySide6 controls and worker orchestration
  cli/                analyze, render, calibrate, evaluate, export
blender_assets/       source scenes and reproducible atlas scripts
tests/                numerical, renderer, pipeline, and regression checks
benchmarks/           calibration versus held-out manifests
```

Use Python for the reference implementation, NumPy/SciPy/OpenCV for image processing and optimization, and PySide6 for the desktop UI. Verify compatible Python/package versions on the actual machine and lock them after a working smoke test. Do not reuse an existing environment blindly. The Qt getting-started documentation recommends an isolated environment.

Blender is for locally creating and rendering motif assets and, optionally, high-quality final 3D scene renders. The everyday application should not need internet access or an API key. A 2.5D atlas renderer can be the main path if its quality meets the asset and output gates. Keep an optional full-scene renderer for difficult occlusion or relighting cases.

No generative model is required. Ordinary mask tools and image processing are sufficient for the baseline. Optional local segmentation/landmark models are permitted only as analysis helpers, with explicitly supplied weights, provenance, and an offline fallback; they must not synthesize the final artwork. Do not introduce them merely to avoid implementing masks.

## 5. The asset library is a central requirement

Replacing gray dots with toy-like vector people will not reproduce the reference. Start with real, sufficiently detailed miniature human meshes or high-quality manually authored assets. Body proportions, pose, clothing, camera, shading, and the visible head/torso/limbs must resemble the reference at the intended size.

Build a small high-quality pilot before a large atlas: several standing/walking poses, varied clothing, a few body shapes, and a controlled set of world-space facing directions. Render the same assets at several candidate elevated camera angles with one fixed neutral lighting rig. Compare them against isolated people from the approved target.

Once the pilot is accepted, a reasonable initial library might use eight poses, eight facing directions, and six wardrobe variants: 384 combinations before any optional body-shape expansion. These counts are starting engineering choices, not quantities measured in the reference. Reduce redundant combinations if needed; do not sacrifice basic figure quality to increase a number.

Render each object with:

- RGBA color at sufficient resolution, with documented premultiplied-alpha handling;
- an anchor at the feet on the common ground plane;
- a separately compositable shadow/transmittance pass;
- alpha silhouette, approximate ground footprint, and bounding box;
- depth information when projected overlap requires it;
- camera, light, pose, wardrobe, and asset-version metadata.

Render facing directions by rotating the model in 3D world space BEFORE rendering. Do not arbitrarily rotate a standing-person sprite in the image plane. That can make people lie sideways and rotate the lighting. Do not rotate a baked shadow with each person's heading; the world light is shared.

Keep the ground transparent in object assets; the application owns the common paper background. Remove opaque rectangles, halos, baked paper, and source-image fragments. Store texture channels and alpha conventions explicitly.

Budget the decoded active atlas. At 256×384 RGBA, 384 color sprites alone occupy about 144 MiB; additional shadow, alpha, depth, mip, and metadata channels increase this. Establish a measured active-style budget, such as 512 MiB initially, and use bounded caches. Do not load every full-resolution asset into memory for an 8K render.

Assets need a reproducible source path and usage rights appropriate to the project. A coding agent must report missing high-quality assets; it must not quietly use copyrighted reference crops as its entire reusable people library or claim that placeholder cylinders match the target.

## 6. Prepare a stylized tone target from the input

Read EXIF orientation, preserve aspect ratio, and handle alpha. Convert source colors through a documented sRGB/linear-light pipeline. A standard luminance calculation uses linear-light RGB:

```text
Y = 0.2126 R + 0.7152 G + 0.0722 B
Y_gamma = clamp(Y, 0, 1) ** (1 / gamma)
```

Define the UI convention clearly: gamma > 1 brightens; gamma < 1 darkens; gamma = 1 is neutral. If the implementation instead uses a display-referred artistic gamma, document that convention and test it; do not mix pipelines silently.

Estimate broad illumination separately from important local structures. Suppress source-room color casts and texture that should not become thousands of false motifs. Preserve eye shapes, brows, nose edges, closed lip line, jaw, hairline, garment edges, and the actual expression. Do not invent a smile or symmetrize a face.

The approved style represents most skin highlights as bare ivory ground. Therefore a direct mapping from the photograph's original skin RGB to a broad brown fill is wrong for this preset. Express source facial structure mainly through neutral motif density and local contrast. This is a tonal art transformation, not a literal skin-color renderer.

Use bounded, monotone tone curves that may differ for hair, facial highlights/contours, facial hair, clothing, and general objects. Fit shared curves to the two calibration pairs, regularized toward simple functions. Do not fit a free per-pixel transfer function or a hidden special case for each source.

Produce an explicit target luminance/coverage field `T` and an importance field `W`. The latter gives extra weight to important small features. Importance is not the same as desired darkness: a bright eye highlight or white collar edge can be important without becoming a black stripe.

For color accents, use a separate editable mask. The first example's red tie is a garment accent; warm skin must not be classified as red clothing. Use controlled color-space criteria plus region membership or user selection. Do not force red accents into inputs with no red garment.

## 7. Calibrate tone against real motif coverage

A dark human sprite occupies a different area from a butterfly or nail head. Shadows also change local tone. Before portrait placement, render constant-tone test patches with the actual assets, camera, light, size ranges, and separation constraints.

Measure the resulting luminance after filtering at several scales. Build a monotone lookup from requested darkness to attainable motif density/size/palette. Repeat for the relevant asset groups. This lookup is a renderer calibration, not an AI training process.

Do not assume `density = 1 - luminance` automatically gives the intended appearance. Nor should a single radius parameter serve every style. Use measured coverage response. Detect unreachable dark levels caused by spacing or tiny motif footprints; report the trade-off and adjust within the allowed style range.

Weighted Voronoi placement is a useful initializer, not the whole renderer. Also verify its weight-to-point-density mapping empirically; it is not generally a one-to-one mapping. Calibrate grayscale patches rather than relying on an unverified density exponent.

## 8. Place motifs with tone-aware, shape-aware sampling

Use a seeded variable-density blue-noise distribution or weighted-centroid relaxation. These methods are established foundations for tone-aware stippling; work on distributing arbitrary objects extends the idea beyond dots. This brief's particular combination with the approved style and renderer-error loop is a proposed engineering design, not a recovered hidden algorithm.

Start from a placement intensity derived from calibrated tone coverage, mask, structure, and the chosen motif size. Use weighted rejection/dart initialization or another documented sampler, then constrained relaxation. An image-weighted centroid step can be expressed as:

```text
centroid(V_i) = integral_over_V_i( position * weight(position) )
                / integral_over_V_i( weight(position) )
```

Protect important boundaries and feature regions. Unconstrained uniform relaxation can erase thin eyebrows, pupils, lip contours, letter strokes, and silhouette details. Restrict moves or weight their error appropriately.

Use motif silhouettes and ground footprints, not a universal disk with radius equal to a person's full height. Such oversized separation disks make dark regions impossible to fill. Projected bodies may overlap while their feet remain physically separate; handle occlusion with depth/order rules rather than forbidding every silhouette overlap. Avoid interpenetrating or melted crowds.

Permit small, bounded scale variation where supported by the reference: finer central facial detail and somewhat more legible peripheral people. Preserve a shared scale distribution and camera. Do not freely shrink people to dots wherever matching the image is difficult.

Add a controlled sparse fringe outside the subject, using distance from the silhouette plus a small background scatter term. Scatter is a design layer with a fixed budget, not random noise over the whole face. Keep foreground and scatter seeds separate.

Dense motifs in hair and contours, sparse motifs in highlights, and an irregular yet controlled distribution should emerge without a grid, visible tiles, or repetitive stamps. Do not over-relax until the pattern becomes an obvious hexagonal lattice.

## 9. Render and optimize the image actually produced

Store a scene `P` containing every object's anchor position, asset identity, facing direction, size, wardrobe/palette choice, depth/order information, and style version. Render that scene with the actual motif images and shadows.

Use premultiplied alpha and linear-light compositing. For a premultiplied sprite color `C_s`:

```text
C_new = C_s + (1 - alpha_s) * C_old
```

Composite shadows through their documented opacity/transmittance convention; do not treat an opaque black rectangular shadow image as a valid pass. Texture belongs to the common background. Empty spaces within the face must expose that same background.

The renderer must not receive a photo texture to paste underneath the scene. Source analysis can supply scalar fields and masks, but the final visible portrait must come from the motifs, their shadows, and the shared background. An object-ID/depth/debug pass should explain which motif produced each visible object pixel.

After initialization, compare the rendered result to the stylized tone target at multiple scales. A useful proposed objective is:

```text
E(P) = sum_s a_s * mean( W_s * abs( blur_s(Y(render(P))) - blur_s(T) ) )
       + b_edge * feature_and_contour_error
       + b_style * style_distribution_error
       + b_overlap * invalid_overlap_penalty
       + b_bounds * out_of_bounds_penalty
```

Normalize all terms and define the regions on which they operate. Blank background must not dominate the score. Evaluate face, eyes/brows, nose/mouth, hair, clothing, and fringe separately. Filtering scales should relate to motif footprint and viewing size, not a single arbitrary pixel blur.

Use coarse-to-fine optimization. Propose bounded moves, insertions, deletions, asset swaps, palette changes, and small allowed size changes. Render affected patches with halos covering the full sprite and shadow extents. Accept improvements subject to hard style constraints. Record the error trace, seed, termination condition, and whether each pass actually improved important regions.

Do not optimize only the abstract point map. A center dot can match a pixel while the actual person's body covers an eye or its shadow darkens a cheek. Include real silhouettes and shadows in the loss.

Do not collapse the objective into a fake “accuracy percentage.” Keep a dashboard of separate tone, contour, style, motif, and technical checks. Evaluate the trade-off between detailed likeness and legible miniature people explicitly.

## 10. Fit one style across both pairs

Use pair 01 as the style anchor. Pair 02 tests how the same style handles another photograph, head angle, lighting, and shirt. Annotate and align both before comparing them.

Fit shared camera, light, palette behavior, tone curves, size distributions, and spacing statistics jointly. Only framing/masks/feature fields are photo-specific. Use bounded parameter search, a grid or coarse search followed by derivative-free local optimization, or another documented fitting approach. Calibrate assets first so a parameter search cannot hide bad miniature appearance.

Match statistics and structure, not the exact unrelated positions of individual people. A reference target has one particular arrangement; a different valid arrangement can express the same style and subject. Exact pixel equality would penalize legitimate motif arrangements and reward copying the reference.

Once both pairs look credible, freeze a versioned preset and asset hash set. New images use that preset without per-image hidden global-style refitting. Input-specific tone analysis is allowed; changing the global style only when a difficult image appears is not evidence of consistency.

Hold out additional inputs completely. Broaden the calibration data only when needed and retain a separate evaluation set. Two examples can initialize a style; they cannot certify generalization.

## 11. Preview, large export, and deterministic project files

Store all placement coordinates and scales in canvas-relative units. A 1,200-pixel preview and a 6,400-pixel export must use the same scene. Larger export increases raster detail, not secretly the number of people or the face structure. A separate “regenerate at finer detail” action can deliberately change the scene, but must be named and recorded.

Use high-quality alpha resampling and sufficient asset resolution. Add mip selection/LOD where appropriate. Large exports should render in tiles with overlap halos covering sprites, shadows, filters, and resampling kernels, then crop and assemble without seams. Avoid a full `pixels × people` cost or giant unbounded intermediate arrays.

Persist source hash, mask/annotation hashes, framing transform, full user settings, style/asset versions, seeds, optimizer version, placement scene, color-management details, and output settings. Project reopening must reproduce the same scene. Exact PNG byte identity across all operating systems is not a realistic universal requirement; distinguish scene determinism from documented raster tolerance across environments.

Support cancellation, memory estimates, crash-safe project saves, and useful error messages. Benchmark on the actual target machine rather than inventing rendering times. Report source dimensions, motif count, analysis time, optimization time, raster/export time, and peak memory.

## 12. Desktop UI after the renderer passes

Provide upload/import; original/analysis/artwork views; source framing and mask editing; gamma slider with numeric readout and neutral reset; style dropdown for people/butterflies/pin nails; motif size/detail; density; contrast; selective accent mask/color; seed and shuffle; preview zoom; and PNG/TIFF export with size and physical-print metadata.

Use a worker job model with immutable snapshots and generation IDs. A slow old job must never overwrite a newer slider result. Export a completed scene and settings snapshot. Keep invalid or incomplete states visible instead of exporting an old result under a new filename.

The approved style should have a clearly named preset with locked default camera, background, palette behavior, and light. Advanced changes should create a modified preset rather than silently corrupting the approved one.

For a movable sun, implement actual consistent relighting: update body shading and the world-space shadow direction together. A 2D shadow offset alone is not physically complete relighting. Either regenerate/cache suitable atlas lighting variants locally, use validated normal/depth relighting, or render the actual 3D scene. Keep the approved light fixed until this feature works correctly.

## 13. Additional motif styles and broader inputs

Butterflies and nails use the same analysis, target, sampling, optimization, project, and export interfaces. Each needs its own real assets, footprint calibration, spacing, shadow model, and allowed scale distribution. Do not reuse the people density lookup blindly.

For text, line art, objects, pets, landscapes, groups, and difficult portraits, define supported modes and evaluate them separately. Text needs stroke/topology protection; a two-pixel gap cannot be represented by a motif far larger than that gap. General objects use structural masks without facial assumptions. Occluded, blurred, tiny, or unsupported inputs should return a clear quality limitation, not an invented confident face.

Resolve the people style first. A single beautiful, honest, well-tested renderer is more useful to this competition than three polished dropdown options with weak results.

## 14. What to demand from every agent handoff

Require changed files, reproducible run commands, the exact input/settings/seed, full output plus standard close-up crops, numerical checks, runtime/memory, known weaknesses, and a next-step recommendation. Keep outputs linked to scene and preset versions.

Do not accept: a fake 99% badge; an attractive UI as proof of artwork fidelity; a photograph under a motif layer; copied completed target artwork; source-specific face templates; high SSIM dominated by ivory background; new reference images silently generated with a cloud model; unmeasured performance claims; or unsupported assertions that two calibration pairs prove diverse-input accuracy.
