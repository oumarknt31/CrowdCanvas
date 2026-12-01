# Evaluation and the 99% target

## 1. Separate the claims

“99% accurate” has no useful meaning until the task, denominator, conditions, and test procedure are specified. Do not combine these different claims:

| Claim | What must be measured |
|---|---|
| Repeatability | Same input, annotations, scene settings, preset, assets, and seed reproduce the same scene. |
| Mechanical style conformance | Allowed motifs, camera/light, background, spacing/size limits, and no source-photo layer. |
| Detail/likeness fidelity | Source contours, expression, and significant features survive the transformation. |
| Aesthetic style agreement | Reviewers judge the output as belonging to the approved visual family. |
| Generalization | The same frozen style behaves well on representative new inputs. |
| Pixel reproduction | Matching the exact raster of a particular target, including its incidental people positions and texture. |

The last claim is not the main goal for new inputs. A renderer can be deterministic and mechanically conforming while producing a poor portrait. It can also produce a good crowd portrait with a different valid arrangement of miniature people from the target.

## 2. Calibration, development, and final evaluation

The two provided pairs are CALIBRATION DATA. Use them to select assets, camera, light, tone curves, and shared style parameters. They do not count toward an unbiased new-input success rate. The second target is related to the first through the generation workflow.

Use a separate development set to identify general failures. Once an image has influenced a fix, it belongs to development, not untouched final evaluation. Freeze the final preset, assets, algorithms, thresholds, UI default behavior, and permitted assistance before evaluating a held-out set.

Split data by source and, where relevant, subject/scene so near-duplicate photos and crops do not leak across the split. Repeated seeds or crops of one photo are useful robustness checks, not independent new-input samples.

Define the supported population. A frontal portrait application does not establish success on tiny faces, crowds, paintings, landscapes, and text. If broad support is claimed, include those classes with an explicit mode and evaluate them. In-scope images that the app rejects or fails to process must not disappear from the denominator.

Track fully automatic performance separately from assisted performance. For assisted evaluation, predeclare the allowed actions and a budget, such as mask/framing edits, instead of secretly hand-fixing each failed final image.

## 3. Required technical tests

1. **Offline:** after installation/assets are present, block network access and run import, analysis, rendering, project reopen, and export. No keys or downloads are needed.
2. **No source underpainting:** the renderer consumes scene/atlas/background only. Turning off people and shadows yields only the common paper background. Object/debug passes explain the portrait pixels. A neutral target map may guide placement but cannot become a visible raster layer.
3. **Reference integrity:** all four original reference hashes match. References are never mutated by optimization.
4. **Determinism:** identical scene inputs create identical canonical scene data. Record raster tolerances separately if platforms differ.
5. **Gamma:** identity and endpoints are correct; increasing gamma brightens the source target under the declared convention. Verify rendered uniform patches respond in the intended direction.
6. **Geometry:** input framing and masks preserve aspect ratio and important contours. No automatic replacement of the person's face with a template.
7. **Compositing:** alpha edges have no dark/light halos; body and shadow passes have correct conventions; overlaps obey depth/order; all people share one world light.
8. **Export:** preview and large export use the same scene. Tiled and monolithic renders agree within a documented resampling tolerance. No seams, clipping, shifted feet anchors, or omitted shadow tails.
9. **Jobs:** cancelled/stale renders cannot replace the latest result. Export captures source, scene, and settings consistently.
10. **Resources:** measure runtime, peak RAM, decoded atlas/cache use, cancellation behavior, and disk use. Include large and elongated images.

## 4. Visual comparison views

For each calibration or evaluation image, save the original input; framing/mask diagnostics; full artwork at normal viewing size; matched-size crops of eyes/brows, nose/lips, hair, clothing, and sparse fringe; and a close-up sufficient to inspect actual motif shapes. Include a thumbnail view because low-frequency structure matters too.

For calibration pairs, show approved target and candidate side by side at the same scale, using the saved framing transform. For new inputs without a stylized target, judge structure against the source and style against the approved style board; do not pretend an unavailable ideal output exists.

## 5. Quantitative measurements

Compute scores on foreground and named feature regions, not just the full rectangle. The large ivory background can make a weak image appear highly similar.

Suggested measurements:

- Multiscale luminance/coverage error after the approved framing and tonal target conversion.
- Edge/contour distance, including small important structures.
- Landmark geometry error where manually checked landmarks exist. Normalize by head width or another declared dimension; do not score a tiny face as correct because the whole canvas is large.
- Motif-height distribution and nearest-neighbor/pair-correlation statistics in comparable density regions.
- Invalid overlap rate and out-of-bounds objects.
- Paper color/texture in verified unmarked regions.
- Shadow direction/length and variation across correctly identified isolated figures.
- Accent-mask leakage into face/skin and incorrect invented garment accents.
- Human judgments of individual motif quality and overall style.

SSIM can be one structural-similarity diagnostic, applied at a justified scale and region. SSIM is not an accuracy percentage. An SSIM value of 0.99 does not mean 99% of the subject's identity, style, or meaningful details are correct. Different motif arrangements and background coverage complicate its interpretation.

## 6. Example starting tolerances — not validated targets

The numbers below are proposed engineering starting points. Review them against the reference and pilot, adjust with a written rationale before the final test, then freeze them. They are not observations that the renderer already achieves these values.

| Check | Initial example tolerance |
|---|---|
| Unmarked paper median | Within 4 sRGB8 channel levels of the chosen fitted paper median. |
| Isolated motif median height | Within ±15% of the manually annotated reference median in the corresponding region. |
| Shared shadow direction | Median direction matches the preset; angular dispersion initially ≤5° on isolated, valid samples. |
| Important point placement | Initially within 1.5% of head width after framing, if landmarks can be defined reliably. |
| Foreground coarse tone error | Example normalized mean absolute error ≤0.05; inspect all ROIs and scales. |
| Source-photo underpainting | Zero permitted. |
| Reference-specific runtime face templates | Zero permitted. |
| Missing or malformed motif assets | Zero permitted in a release. |

A reviewer can still reject an image that meets these tolerances if the likeness, motif appearance, or overall style is poor. Conversely, do not force a physically implausible scene just to match incidental errors in an AI-generated reference.

## 7. Human rubric and failure logging

Use a written rubric with separate scores for: overall style agreement; source structure/expression/detail; miniature-person quality; spacing/negative space; and lighting/finish. For example, use a 1–5 scale and define a pass as at least 4 in every required category plus all hard technical gates. The exact threshold is a project decision to freeze before evaluation, not a guarantee in this kit.

Use blinded/randomized comparisons where practical. Have reviewers inspect the full image and close-ups, and record disagreements. Include an independent reviewer or the user; a coding agent's statement that its own image “looks exact” is not independent evidence.

Failure logs must include: input class; automatic/assisted mode; masks/framing; preset and asset versions; visible symptom; suspected subsystem; error images/crops; and whether the case influenced subsequent tuning.

## 8. A defensible interpretation of 99%+

One possible claim is: “Under the frozen assisted/automatic workflow, at least 99% of inputs in this declared population pass the predeclared style-and-fidelity acceptance criteria.” This is a success-rate claim with uncertainty, not a pixel-identity claim.

If `n` independent representative test cases all pass, a one-sided 95% exact binomial lower confidence bound for the success probability is:

```text
p_lower = 0.05 ** (1 / n)
```

For 300 independent cases with zero failures, this lower bound is approximately 0.990064. Under those assumptions, that supports a narrowly defined 99% success-rate statement at a one-sided 95% confidence level. It does not establish 99% pixel matching or universal future performance. A few cherry-picked photos, repeated seeds, correlated inputs, tuned test cases, or shifting pass criteria do not justify that calculation. Failures require the appropriate general confidence calculation and may require more evaluation or a weaker claim.

Report the numerator/denominator, supported population, sample selection, independence limitations, assistance budget, rubric, reviewers, confidence method, preset version, and failures. Do not average a few visual scores and label the result accuracy.

## 9. Practical release gate

Require credible output on the two calibration pairs, demonstrated improvement over simple density stamping, useful performance on a separate diverse development set, a locked final evaluation, technical reliability, and an honest limitations statement. A lack of evidence for 99% is a reportable limit, not permission to invent the number.
