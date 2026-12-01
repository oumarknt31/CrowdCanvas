# Stages 5–6: feature-preserving placement and render-driven optimisation

Status: **PASSED, with a documented weakness: the optimiser barely improves faces.**

## Reproduce

```bash
.venv/bin/python tools/stage5_6_portraits.py --preset crowd_art/style/presets/people_v1_dev.json --out evidence/stage5_6
.venv/bin/python tools/stage5_6_portraits.py --preset crowd_art/style/presets/people_v3_frozen.json --out evidence/stage7/frozen_v3_verification
```

Each pair directory contains the following:

- `artwork_placement_only_1402.png` and `artwork_optimized_1402.png`.
- `artwork_optimized_2804_same_scene.png`: the **same** scene rendered tiled at 2× size.
- `debug_object_ids_1402.png`.
- `closeup_{eyes_brows,nose_mouth,hair,clothing,fringe}.png`: approved target | placement only | optimised, at the same canvas window.
- `ab_target_placement_optimized.png`.
- `report.json`: per-region and per-scale errors, approved-target A/B statistics, timing, and memory.
- `optimization_trace.json`.

## Placement (`crowd_art/sampling/placement.py`)

1. **Density.** `n(x) = ν(T(x), group) / h(x)²`, with ν taken from the Stage 4 lookup measured on real renders.
2. **Seeded sampling.** Weighted sampling uses separate streams for layout, wardrobe, and scatter.
3. **Relaxation.** Three partial, step-capped weighted-centroid moves. They are damped by `1/importance`, so thin features (lids, lip line, brows) are not smeared. There is no full CVT, so no hexagonal lattice forms.
4. **Footprint thinning.** Anchors must be at least `0.18·h` apart. This is a ground footprint, not a full-height disk, so dense regions stay reachable.
5. **Anchor correction.** Feet anchors are offset by each asset's alpha-centroid. A figure's ink sits above its feet, so without this offset the tone field would shift up by about half a figure.
6. **Fringe scatter.** An independent seeded layer, with density `near·exp(−d/λ) + far` around the silhouette, its own size range, and a 1.2·h Poisson-disk spacing.

All geometry is in canvas units. The 1402 px and 2804 px renders come from one scene; the scene hash is unchanged by rendering (`test_resolution_independent_geometry`).

## Optimiser (`crowd_art/optimization/optimizer.py`)

**Loss.** The loss is computed on the luminance actually rendered from sprites and shadows. It is the sum over scales σ ∈ {0.003, 0.007, 0.015} canvas units (weights 0.3/0.45/0.25) of importance-weighted mean |blur(Y) − blur(T)| / paper, plus 0.5 × a feature-weighted gradient (contour) term.

- It is evaluated **only on the foreground mask**, so empty paper cannot dominate.
- Its renderer is proven identical to the shipping compositor: `test_optimizer_renderer_matches_compositor` asserts a max difference below 1e-5.

**Proposals.** For each 0.03-unit tile, the residual sign picks an insert, delete, move (along the residual gradient, coarse-to-fine step), palette swap, or asset/heading swap.

- The window used for scoring is the union of the old and new sprite plus shadow boxes, plus a 3σ blur halo.
- That window is re-rendered exactly and the change is **accepted only if the windowed loss decreases**.
- Hard rules are never relaxed: palette group and size range come from the target, footprint separation and canvas bounds apply, and scatter is fixed.

**Termination.** Iterations (10), a time budget, or a relative improvement below 0.2 %. Cancellation is supported, and a cancelled run raises instead of returning a partial "result".

### Ablation: placement only vs render-optimised (v2 candidate, `evidence/stage7/render_verification`)

Each cell gives the MAE / paper luminance at σ = 0.003 | 0.007 | 0.015, as before → after optimisation. All values are measured **against our own tone target T**, not the approved image.

| region | pair_01 | pair_02 |
|---|---|---|
| foreground (all) | .075→.059 · .050→**.031** · .036→.020 | .068→.054 · .045→**.029** · .031→.019 |
| face | .049→.046 · .037→.035 · .031→.029 | .049→.046 · .036→.033 · .029→.026 |
| eyes/brows/nose/mouth | .060→.057 · .049→.047 · .045→.043 | .051→.050 · .041→.039 · .034→.033 |
| hair | .078→.061 · .043→.025 · .024→.013 | .084→.064 · .046→.028 · .023→.013 |
| clothing | .086→.064 · .057→.030 · .040→.018 | .072→.054 · .047→.027 · .034→.017 |
| tie (accent) | .092→.067 · .051→.024 · .022→.008 | — |

**Proposal statistics.**

| | accepted | proposed | figures before → after | loss trace |
|---|---|---|---|---|
| pair_01 | insert 415, delete 461, move 581, palette 324, asset 124 | 4,246 | 38,567 → 38,521 | 0.078 → 0.0625, monotone over 10 iterations |
| pair_02 | 2,049 | 4,116 | | 0.068 → 0.055 |

**Honest reading**

- The optimiser clearly improves hair, garment, and accent tone (−40 to −55 % at σ=0.007).
- It improves the **face only by about 5 %.** One proposal per 0.03-unit tile per iteration is too coarse for 3–5 px face motifs, and most face tiles hit the time and iteration budget before converging.
- Visually, the two versions are hard to tell apart at full view (see the close-ups).
- **Next step:** importance-proportional proposal scheduling, with several proposals per face tile and smaller face tiles.

**Runtime and memory** (M4, single process; Blender was rendering in parallel during some runs)

| | pair_01 | pair_02 |
|---|---|---|
| analysis + target | 7.6 s | 2.8 s |
| placement | 7.5 s | 4.6 s |
| optimisation, 10 iterations | 121 s | 84 s |
| render, 1402 px | 15–20 s (cold sprite cache) | |
| Python heap peak | 796 MB | 630 MB |

After adding the sprite mip pyramid, a 1402 px render takes 5.3 s cold and 3.0 s warm.

## Gaps visible in the close-ups (frozen versions, `evidence/stage7/frozen_*`)

- **Eyes.** In v2 the tone target posterised the brow/lid band, so eyes became slits inside a dark mask. This was the main development failure, and v3 fixes it with a logistic face curve.
- **Hair.** Our hair follows the source silhouette. The approved targets exaggerate hair volume, so hair-polygon statistics differ (target p50 0.17–0.22 vs ours 0.25–0.5 × paper).
- **Motif character.** The target's facial marks are painterly, with warm dots and white rims. Ours are crisp CG figures. Warmth was raised in v2 (face a\* 2.4 → higher, b\* 7.2 → higher), but it remains below the target's chroma 12.
- **Coverage.** Same-method region statistics show the target fills faces with dense light figures (figure fraction 0.64–0.80), while ours mixes figures with more bare paper and ground shadow (about 0.37 figure, 0.28 shadow-class pixels).
