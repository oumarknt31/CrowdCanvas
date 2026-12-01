# Master project instruction — paste this into your coding agent

You are building a real offline computational artwork application. The output must closely follow the approved miniature-people portrait style in the supplied reference pairs while depicting the content of a new input image. Read this whole folder before coding. The priority is visual output quality and controlled consistency.

Read `README.md`, `BUILD_BRIEF.md`, `REFERENCE_MANIFEST.json`, `specs/STYLE_CONTRACT_STARTER.json`, `specs/SCENE_AND_MODULE_CONTRACT.md`, and `specs/ACCEPTANCE_PROTOCOL.md`. Inspect all four paired images. Verify them with `python3 tools/verify_references.py`. Pair 01 is the primary style authority. Pair 02 is an approved style-preserving adaptation, not independent validation. The targets were made with an image model; your program must synthesize its own output through graphics algorithms.

**Non-negotiable requirements**

1. Run locally. The runtime must require no API key, cloud inference, external service, generative image model, or network download. Do not install a hidden local diffusion model as a substitute for the requested renderer. Optional local analysis models need an explicit offline fallback and documented weights; the core image synthesis must remain motif rendering.
2. Build the image entirely from a shared pale textured ground, individual motif assets, and their physically coherent shadows. Do not paste the source photo, a recolored source raster, target artwork, or a painted giant face under or over the motifs.
3. Preserve the new input's likeness, expression, proportions, hair, clothing, and significant structural details. Replace its setting with the approved artwork's ground when portrait mode is selected. Do not copy the reference subject's face or red tie into another input.
4. Reproduce the style with good three-dimensional human assets, camera/light calibration, tonal density and negative space, small realistic figure proportions, refined contour detail, controlled scatter, and coherent short shadows. Empty areas within the face expose the same ivory ground as the outer background. Avoid orange skin fill and large plastic-looking figurines.
5. Use one versioned style preset across new inputs. Do not change the global style per photo to hide failures. Per-photo source analysis, masks, crop, and explicit user adjustments are allowed and must be recorded.
6. Support gamma correction, people/butterflies/pin-nails style selection, sensible detail/density/size controls, a subject mask editor, deterministic seeds, preview, project save/reopen, and high-quality PNG/TIFF export. Implement the people engine first; extend the same architecture to the other styles after the main output is credible.
7. Preview and large export use the same placement scene. No secretly regenerating the scene when exporting larger. Use documented color management, alpha compositing, bounded caches, and seam-free tiled rendering.
8. No fabricated “99% accuracy” claim. Separate repeatability, technical conformance, source/detail fidelity, miniature quality, and style agreement. Use the supplied acceptance protocol and held-out inputs. Failed and unsupported in-scope cases count in the reported results.

**Technical direction**

Build a headless Python rendering engine with a CLI before the desktop interface. Use a verified compatible Python environment, NumPy/SciPy/OpenCV, and PySide6. Use locally authored or appropriately sourced Blender human meshes to create a consistent atlas with foot anchors, alpha, separate shadow passes, metadata, and depth where needed. Keep asset quality visible and measurable. Placeholder dots or cylinders cannot pass the reference-style gate.

Analyze the input into masks, normalized luminance, gamma-adjusted tones, local structure, and feature importance. Build a stylized target with shared bounded region-aware tone curves. Calibrate density against real motif coverage on grayscale patches. Use seeded variable-density placement and constrained relaxation, then a multiscale optimization loop on the actual rendered people and shadows. Optimize motif positions, insert/delete decisions, asset variants, palette selections, and bounded scales while respecting style and collision constraints.

Keep content separate from style and keep renderer inputs separate from the source photograph. Save an explicit scene with object identities, positions, orientations, sizes, colors, seeds, and asset/style versions. A debug object-ID pass must explain the rendered portrait. Turning off motifs and shadows must leave only the common background.

Changing a person's facing direction must use a world-space model rotation or an appropriate heading asset; do not rotate a complete baked people-and-shadow image randomly in 2D. One light direction applies to every figure. Defer movable lighting until body shading and shadows can update together correctly.

**Execution order**

Follow `prompts/STAGED_AGENT_PROMPTS.md`. Begin with reference analysis and contracts. Then prove the asset pilot, atlas quality, tone/coverage calibration, placement, rendered-image optimization, shared style fit, and new-input behavior. Build the finished UI and additional styles after the people-rendering result is credible. Do not spend the first stage polishing the interface.

Execute the assigned stage fully with reversible local work and meaningful checks. Surface missing inputs or irreducible asset-quality issues clearly. Do not hide a weak result behind a successful test command. Keep a stage status table with evidence and concrete remaining work.

If multiple agents are used, give one lead responsibility for shared contracts and integration. Assign separate ownership to assets/rendering, analysis/sampling/optimization, evaluation, and UI/integration. Parallel work must honor the shared scene/preset schemas and avoid simultaneous incompatible edits. Evaluators must not silently loosen thresholds to make the implementation pass.

**Every handoff must include**

- What was implemented and which files changed.
- Exact commands to reproduce the result from an input and preset.
- Full artwork and standard close-ups showing both likeness and individual motifs.
- Scene/preset/asset versions, source hash, settings, and seed.
- Meaningful test results, per-region errors, timing, and peak memory where relevant.
- Known limitations, actual failed cases, and the recommended next step.

Your first deliverable is the reference/style analysis, an implementation plan, schemas, and a small asset-pilot plan. Do not claim the complete software or 99% accuracy is finished at that point.
