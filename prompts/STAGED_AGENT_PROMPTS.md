# Sequential implementation prompts

Give the master instruction first. Then assign one stage at a time. A stage is complete when its concrete outputs and checks exist, not when the agent says it understands. The numbers below establish dependency order; independent asset and annotation work can overlap once contracts agree.

## Stage 0 — reference analysis and project contracts

```text
Read the complete build kit and inspect the two source/approved-target pairs. Verify the hashes. Produce a written style analysis that distinguishes observed facts, estimates, unknowns, and proposed implementation choices. Explain how the rejected continuous-skin look differs from the approved pale, finely structured crowd style.

Document the approved framing, paper color/texture, motif appearance and size distribution, dense versus sparse regions, face/neck negative space, palette behavior, scatter, and shadow direction. Do not invent exact camera angles or human counts from the images. Explain the crop/alignment needed for each pair and the limited evidence provided by two related targets.

Create immutable input/reference records and initial schemas for SourceAnalysis, StylePreset, AtlasAsset, MotifInstance, PlacementScene, RenderJob, and EvaluationReport. Use explicit coordinate systems, color spaces, alpha conventions, units, and versions. All geometry must be independent of export resolution. Separate shared style parameters from per-photo analysis and user controls.

Create the headless module skeleton, CLI skeleton, dependency compatibility plan, and staged implementation plan. Keep substantive future functions unimplemented with honest errors instead of fake successful outputs. Do not build the polished UI yet.

Deliver the analysis, schema examples, source/target annotation checklist, asset-pilot plan, and first commands. Label the starter style preset UNCALIBRATED. No 99% claim.
```

Gate: file roles and schemas are unambiguous; no source-photo layer is permitted in the renderer; a single shared style is the intended fit.

## Stage 1 — miniature-human asset pilot

```text
Implement a small reproducible Blender asset pilot with a few detailed standing/walking people. Use properly sourced meshes or sufficiently detailed authored geometry. Match the approved reference's adult proportions, clothing, visible head/torso/arms/legs, and restrained miniature realism. Placeholder cylinders, stick figures, or chunky toys do not pass.

Render a comparison sheet of several elevated orthographic camera candidates and one consistent upper-left lighting rig. Include several world-space body headings and natural poses. Show the miniature next to manually checked isolated figure samples from the target, at the actual intended output scale and a larger inspection scale.

Keep camera, light, scale, exposure, and color management explicit. Render transparency, a feet anchor, and a separable shadow. Check that a heading change turns the model in world space and leaves light direction consistent. Do not rotate a complete baked sprite and shadow arbitrarily in 2D.

Deliver source scene/script, asset provenance, pilot images, measurement notes, and a recommendation for the best candidate. State visible mismatches. If the meshes are too crude, report the asset bottleneck and the concrete asset requirements rather than starting to fit portraits with bad assets.
```

Gate: the individual miniature people plausibly belong in the approved series when viewed close up. Asset counts are secondary to this visual requirement.

## Stage 2 — production atlas and trustworthy compositor

```text
Using the chosen pilot, generate a bounded human asset atlas with pose, wardrobe, and world-space heading variation. Start with a manageable set, such as 8 poses × 8 headings × 6 wardrobes; adjust counts to avoid redundancy and meet memory limits. Keep source scenes reproducible and version every atlas.

For each asset store feet anchor, RGBA/color-space/alpha convention, alpha silhouette, separate shadow/transmittance pass, footprint, bounding box, camera/light metadata, and optional depth. Keep paper out of the asset. Test translucent edges over both light and dark backgrounds to find halos and alpha errors.

Implement a renderer that accepts only scene objects, atlas assets, and the background preset. The renderer must not require the source photograph or a completed target image. Use linear-light premultiplied-alpha compositing internally, consistent shared shadows, and depth/order handling for projected overlap.

Produce single-object, multiple-heading, dense-cluster, overlap, and shadow-only test scenes. Every object pixel must be explainable through an ID/debug pass. Removing people and shadows must leave the shared paper background only. Measure decoded atlas memory and cache behavior.
```

Gate: no halos, baked background rectangles, tilted sideways people, rotating world shadows, or photo underpainting; dense crowds remain individually meaningful.

## Stage 3 — input analysis and editable source target

```text
Implement source import, EXIF orientation, alpha handling, source framing, masks, gamma, and structure analysis. Use a documented color pipeline and gamma convention: >1 brightens, <1 darkens, 1 is neutral. Provide manual or ordinary-CV mask tools and editable feature annotations; no cloud inference or runtime downloads.

For each source/target pair create separate silhouette, hair, face/neck, important feature, clothing, accent, and background masks. Store estimated versus checked annotations distinctly. Do not warp a source face into the reference face. Preserve expression, pose, clothing, and aspect ratio through a documented framing transform.

Generate a stylized luminance/coverage target and separate importance maps. Use bounded shared regional tone curves that support the pale open face treatment. Suppress room color casts and irrelevant texture. A direct broad brown skin fill is not part of this preset. Important bright details must not automatically become dark edges.

Implement selective garment accents with an editable region mask. Warm skin must not turn into red clothing. Pair 01 may preserve the red tie; pair 02 has no reason to acquire one. Include a generic nonportrait analysis path without facial assumptions.

Deliver diagnostics for both pairs: framing overlay, masks, gamma source view, target tone field, structure/importance maps, and known weak regions. Test numerical gamma direction and endpoints, mask behavior, and color-accent isolation.
```

Gate: source features are aligned and preserved; the target describes the approved tonal abstraction rather than an overlaid photograph.

## Stage 4 — measured motif coverage response

```text
Render a suite of uniform grayscale/coverage patches using the actual people assets and shadows. Sweep size, spacing/density, and allowed palette groups. Measure blurred luminance and coverage at several motif-relative scales, nearest-neighbor statistics, invalid overlaps, and object legibility.

Build a monotone calibrated lookup from requested darkness to attainable placement density and bounded motif variation. Do not assume dot density or one radius fits all styles. Verify how the chosen relaxation weights affect achieved point density. Label the lookup with atlas, camera, light, and compositor versions.

Add synthetic ramps, thin light/dark strokes, circles, a sharp silhouette, a red accent on a neutral field, and a skin-like warm patch. Demonstrate monotonic tone response without losing important thin features. Detect and report unattainable darkest levels within the style's physical spacing/size constraints.

Deliver the calibration sheet, lookup data, numerical curves, performance measurements, and limits. Do not start tuning on portrait target pixels until the uniform-patch response is understood.
```

Gate: density changes affect the actual rendered image predictably, and the renderer can reach a useful dark-to-light range while keeping motifs plausible.

## Stage 5 — feature-preserving placement

```text
Implement deterministic variable-density blue-noise or image-weighted centroid placement from the calibrated target. Include masked boundaries, seeded initialization, constrained relaxation, and a separate fringe scatter budget. Keep all positions in canvas-relative coordinates.

Preserve eyes, eyebrows, nose contours, lips, hairline, garment edges, and silhouette. For text/general shapes, protect stroke topology. Use actual footprints and projected silhouettes; do not impose a minimum disk radius equal to the full projected human height. Allow physically plausible projected occlusion without interpenetration.

Use bounded motif-size variation consistent with the reference. Do not freely shrink difficult areas into dots. Avoid visible grids and excessive relaxation into a hexagonal lattice. Dense hair and contour regions must remain sharper than large highlight areas.

Render both calibration portraits at multiple sizes from the SAME placement scene. Provide full images plus eye, mouth, hair, shirt, and sparse-fringe crops. Add synthetic tests for masks, thin contours, tone ordering, seed repeatability, and resolution-independent scene geometry.

Deliver the initial placement engine and honestly identify likeness/style gaps. This stage is initialization, not the final quality proof.
```

Gate: the portrait is recognizable, contours survive, and the pattern's spatial behavior is controlled. Mere successful motif stamping is insufficient.

## Stage 6 — optimize the rendered result

```text
Add coarse-to-fine optimization driven by the image rendered from the actual people and shadows. Define normalized multiscale tone error, feature/contour error, style-distribution penalties, and invalid-overlap constraints. Score important foreground regions separately from empty paper.

Implement local proposals: move, insert, delete, asset/heading swap, palette adjustment, and small allowed scale changes. Re-render affected patches with complete sprite/shadow/filter halos. Accept changes only when the defined objective improves without violating hard style rules. Keep a deterministic error trace and cancellation support.

Do not optimize abstract point centers alone, and do not paint a source-derived raster under the crowd to improve the metric. Add an ablation showing the difference between placement-only output and render-optimized output, including eyes and lips. If one term improves while motif quality or another region worsens, report the trade-off.

Deliver before/after artwork, close-ups, per-region and per-scale metrics, valid-overlap checks, iteration/time/memory traces, and residual failures. Make optimizer stopping budgets explicit. Do not convert the loss to a made-up accuracy percentage.
```

Gate: measured improvements are also visible in likeness and style, without tiny people degrading into featureless texture.

## Stage 7 — jointly fit and freeze the approved style

```text
Calibrate one shared style preset against both annotated and aligned reference pairs. Fit camera/light within a plausible pilot range, paper statistics, regional tone curves, motif-size distribution, spacing, palette/accent behavior, and scatter. Keep per-photo framing/masks separate from shared style.

Use bounded, reproducible parameter search. Keep a small model with regularization; do not build per-pixel lookup tables, per-reference face templates, or rules keyed by filename/hash. Do not compare exact individual people positions as though only one arrangement is valid. Compare multiscale foreground structure and measured style statistics.

Create an A/B comparison board: each approved target and the software's corresponding render, with standard close-ups at matching scale. Report all differences, especially pale face negative space, small human appearance, dense hair, contour detail, and shadow coherence.

Freeze the candidate preset, source/asset hashes, measurement method, and evaluation thresholds BEFORE new-input evaluation. Mark the preset candidate rather than claiming 99% accuracy. Include a method for deliberate future preset versioning.
```

Gate: one shared preset credibly handles both inputs and no target-specific cheating is present. This still establishes calibration only.

## Stage 8 — new-input evaluation and targeted failure work

```text
Evaluate the frozen candidate on a separate manifest of new inputs. Begin with a development set spanning skin tones, hair types, lighting, expressions, head angles, glasses, facial hair, bright/dark clothes, portrait crops, and difficult masks. Keep final benchmark images disjoint from calibration and tuning. Include general objects, text, or groups only under declared modes; do not imply untested broad support.

For every input save the source, explicit user edits, settings/seed, scene, output, standard crops, metrics, pass/fail reasons, runtime, and memory. Evaluate face structure/likeness and style/miniature quality separately. Use human review where no validated automatic metric exists. Do not treat SSIM×100 as accuracy or let the empty ivory background dominate the score.

Group failure causes, fix the responsible general subsystem, and re-run affected regressions. Tuning on a case makes it development data; keep an untouched final set. Do not patch individual benchmark photos with hidden manual edits. Track automatic and user-assisted workflows separately.

If pursuing a 99% success-rate claim, use the predeclared protocol and confidence analysis in specs/ACCEPTANCE_PROTOCOL.md. Count in-scope rejections/failures, disclose sample size and uncertainty, and never generalize a small or correlated sample to all future inputs.
```

Gate: concrete unseen results demonstrate useful generalization; report what passed, what failed, and what remains unproven.

## Stage 9 — usable local desktop application

```text
Build the PySide6 application around the headless core and candidate preset. Include image import, source/analysis/artwork views, editable crop and subject masks, gamma with numeric value/reset, people/butterflies/pin-nails dropdown, size/detail/density, contrast, accent selection, seed/shuffle, zoom, progress/cancel, and project save/reopen.

Use immutable job snapshots and generation IDs. A stale render must not overwrite a newer slider result. Export the completed scene/settings snapshot; do not pair an old artwork with a new source name. Preview and 4K/8K export preserve the scene. Separate intentional finer-detail regeneration from resolution changes.

Implement tile exports with full filter and shadow halos, documented color/alpha handling, PNG and TIFF, output dimensions and print-size metadata. Test seams against a monolithic small render, low-memory behavior, cancellation, restart, invalid input, and source reorientation. Benchmark on the actual machine.

Keep the approved default lighting fixed. Add movable light only with correct shared body shading and shadow updates. Keep the runtime offline, including first launch after installation. No API-key field or hidden service call.
```

Gate: end-to-end local use is reliable, exports match previews, and technical usability has not reduced visual fidelity.

## Stage 10 — butterflies and pin nails

```text
Add butterflies and pin nails as real motif families using the existing interfaces. Author/render their own assets, silhouettes, shadow/depth behavior, size distributions, and tone-coverage lookups. Butterflies need recognizable wings/bodies; nails need convincing heads/stems and material response. Do not merely rename people assets or use their spacing lookup unchanged.

Reuse source analysis, target generation, placement, rendered-image optimization, project files, and tiled export. Fit coherent pale-ground palettes and any garment accent policy within each family. Keep each style version separate while maintaining the overall artwork family.

Exercise gamma, style switching, project reopen, and export for every family. Check that style-specific scene/atlas caches are invalidated correctly. Deliver full artwork and close-ups, synthetic tone sheets, per-style limits, and measured memory/performance.
```

Gate: all three dropdown choices are implemented and distinguishable, with believable motifs and stable shared image structure.

## Stage 11 — final evidence and packaging

```text
Package the local app, headless CLI, documented installation, reproducible asset-build path, required runtime assets, locked dependency/environment record, source code, asset provenance, preset/scene schemas, and meaningful tests. Include a small local demo and instructions for using a new input.

Run the supported release workflow with network disabled after installation. Verify no cloud calls, API-key dependencies, hidden runtime model downloads, source-photo underpainting, copied target artwork, or reference-filename special cases. Verify project determinism and seam-free output.

Produce a final evaluation report with the frozen preset version, all benchmark outcomes, failures, human-review method, machine specifications, time/memory measurements, sample size, and justified uncertainty. Do not print 99% unless the exact claim is supported by the declared test protocol. Label remaining gaps plainly.

Give the user the runnable application and full source plus reference-versus-output comparisons. End with concrete strengths, limitations, and the next improvement that would most improve the competition artwork.
```

## Optional team handoff template

```text
Owner:
Assigned stage and owned files:
Shared interfaces consumed/produced:
Input/reference/preset/asset versions:
What changed:
How to reproduce:
Actual outputs and standard close-ups:
Tests and quantitative evidence:
Timing / peak memory:
Known failures:
Next dependency / recommended next stage:
```
