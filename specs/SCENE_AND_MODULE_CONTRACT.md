# Proposed scene and module contract

This is a starting interface specification for the build agent, not implemented software. Amend it with a documented schema version if necessary before separate agents begin substantial code work.

## Coordinates and color

- Canvas size is expressed by aspect ratio and final pixel dimensions.
- Scene distances use the canvas's longest edge as one unit. A 4:5 canvas has x in `[0, 0.8]` and y in `[0, 1]`. Image y increases downward.
- `anchor_xy` identifies a person's feet on the common ground plane after projection. It is not the center of the visible sprite rectangle.
- `projected_height` is in the same normalized units. Scene size never depends on preview/export pixels.
- World yaw is resolved through the appropriate model/heading asset. A heading does not imply random 2D rotation of the whole standing figure.
- Analysis luminance and renderer colors are explicitly documented linear-light values. File encodings and alpha conventions are asset metadata. Convert straight-alpha sRGB files to the internal linear premultiplied representation exactly once.
- Background, shadows, object color, and texture are separate renderer inputs/passes. The renderer receives no source photograph or reference output texture.

## Public operations

```python
# Proposed signatures; implement the dataclasses and numerical contracts in Stage 0.
analyze(source, analysis_settings, annotations) -> SourceAnalysis
make_target(analysis, style_preset, user_settings) -> ToneTarget
initialize_scene(target, style_preset, atlas, seeds) -> PlacementScene
optimize_scene(scene, target, style_preset, atlas, budget, cancel) -> OptimizationResult
render_scene(scene, style_preset, atlas, render_settings, cancel) -> RenderResult
evaluate(result, evaluation_context, protocol_version) -> EvaluationReport
save_project(project, destination) -> SavedProject
load_project(path) -> Project
```

`OptimizationResult` includes a completed scene, loss history by term/region, accepted move counts, timing, and termination reason. A cancelled run must not masquerade as a completed current result.

`RenderResult` includes the final image or tile stream, output dimensions/profile, debug passes when requested, scene/style/asset hashes, timing, and warnings. It does not include a made-up accuracy percentage.

## Illustrative scene record

```json
{
  "schema_version": 1,
  "scene_id": "example_only_not_a_real_render",
  "frame_aspect": [4, 5],
  "style_id": "approved_crowd_portrait_candidate_v0",
  "style_hash": "FILLED_BY_IMPLEMENTATION",
  "atlas_hash": "FILLED_BY_IMPLEMENTATION",
  "source_hash": "METADATA_ONLY_NOT_A_RENDER_TEXTURE",
  "seed_layout": 104729,
  "seed_scatter": 130363,
  "objects": [
    {
      "instance_id": 1,
      "asset_id": "pose_03_heading_02_wardrobe_01",
      "anchor_xy": [0.4, 0.5],
      "projected_height": 0.01,
      "palette_group": "neutral_dark",
      "layer": "foreground",
      "depth_key": 0.5
    }
  ]
}
```

The example has one object to show the schema; a real scene stores all objects. Placeholders in this document are not valid production hashes or asset names.

## SourceAnalysis and ToneTarget

`SourceAnalysis` should retain source orientation/color metadata, framing transform, source/mask hashes, scalar luminance, region masks, contour fields, and feature annotations with uncertainty/provenance. Optional analysis models and their versions must be recorded.

`ToneTarget` should retain the scalar stylized tone target, importance maps, semantic regions, permitted accent field, active mask, target framing, style version, gamma/contrast convention, and coverage-calibration version. It is an optimization input; it is never directly composited onto the paper.

## Determinism and cache invalidation

Use separate seeded random streams for layout, wardrobe/pose assignment, scatter, and paper texture. Do not let UI slider event order accidentally consume a shared random stream and change unrelated outputs. Store the selected stream implementation/version and final scene.

Changing source, framing, masks, gamma/contrast, density, size, style, or assets must invalidate the affected analysis/target/placement/render caches. Changing export pixels alone retains the scene. Changing lighting invalidates any dependent shading/shadow atlas or render data. Cache keys must include content hashes and versioned settings, not filenames alone.

Canonical scene serialization is the reproducibility authority. Preserve enough precision for re-rendering and define any quantization. Record expected cross-platform raster tolerance instead of claiming every PNG byte must match on all graphics backends.

## Multi-agent ownership

The lead agent owns these contracts. Asset work owns atlas data and authoring scripts. Analysis/sampling work owns fields, placement, and optimization. Rendering work owns compositing, depth, and tiling. Evaluation owns independent measurements. UI consumes the public operations without embedding a second renderer. Any contract change needs a versioned migration and a note to dependent owners.
