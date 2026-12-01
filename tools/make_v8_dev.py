"""Build people_v8_candidate.json from people_v7_frozen.json (user review 2026-11-17).

The user: "when zoomed the details/motifs look pixelated instead of looking like motifs of
different sizes like in the reference". Side by side with the approved goal at the same scale,
v7's face is a uniform carpet of compact 75-degree figures (heads and shoulders from above):
each reads as a round blob, all of nearly one size, so the face reads as noise / pixels.
The goal's face figures are standing people (visible body, legs, dark head, shadow) of clearly
different sizes; only the dark lines are packed tight.
Changes (shared style only; v7 renders as before):
  * light and mid skin drawn with oblique 55-degree standing people (readable at any zoom);
    dark features, ink lines and hair keep the compact figures that make dense darks
  * log-uniform heights with a 9 % tail of 1.4-2.1x larger figures (placement.size_law):
    motifs of clearly different sizes; light areas get the larger figures
  * the mixture table is re-solved for the new figures (tools/mixture_calib.py --solve --write)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = json.loads((ROOT / "crowd_art/style/presets/people_v7_frozen.json").read_text())
p["preset_id"] = "people_v8_candidate"
p["status"] = "CANDIDATE_NOT_VALIDATED"
R = p["regions"]
R["skin_light"]["heights"] = [0.0048, 0.0085]
R["face"]["heights"] = [0.0044, 0.0075]
R["feature"]["heights"] = [0.0034, 0.0052]
R["ink"]["heights"] = [0.0026, 0.0038]
R["hair"]["heights"] = [0.0050, 0.0085]
p["placement"]["group_assets"] = {"skin_light": "e55_", "warm_face": "e55_", "dark_warm": "e75_", "ink": "e75_",
                                  "hair": "e75_", "hair_light": "e75_", "*": "e55_"}
p["placement"]["size_law"] = {"kind": "loguniform", "tail_p": 0.09, "tail_scale": [1.4, 2.1]}
# development steps (.tmp/v8, scored with tools/goal_score.py; v7 = 37.1, lower is better):
#   a  e55 skin + size law                           visually readable people, salt-and-pepper skin
#   b  + tone-matched colours, banded mixture        44.4: smooth but loses the goal's light/dark mix
#   f  v7 mixture re-solved, denser (e55 covers less) 40.0: readable, features soft (big figures on lines)
#   g  + detail zones (compact, smaller figures where the importance map is high: eyes, brows, nose, mouth)  38.6
#   i  + warmer, more coloured skin palettes          38.1
#   j  + denser light/mid skin (goal coverage 0.64-0.80)  37.8
#   k  + light-skin figures as bright as paper (gain 1.55, light skin/hair parts)  35.8  <- this recipe
# Mixture probabilities below are tools/mixture_calib.py --solve output for this preset.
p["placement"]["detail"] = {"W_above": 2.6, "prefix": "e75_", "height_scale": 0.8, "groups": ["skin_light", "warm_face"]}
PG = p["palettes"]["groups"]
for g in ("skin_light", "warm_face"):
    for part in ("top", "bottom", "skin", "hair"):
        PG[g][part] = {"skin_light": {"top": [[248, 236, 216, 3.5], [242, 220, 192, 3.5], [236, 204, 170, 3], [230, 186, 146, 4.4], [252, 248, 240, 1.2], [232, 150, 92, 2.4], [222, 96, 72, 1.8], [150, 176, 222, 1.6], [238, 202, 96, 1.2], [200, 120, 80, 1.6]], "bottom": [[236, 214, 186, 3], [222, 196, 164, 3], [200, 166, 130, 2], [168, 126, 94, 1.2], [90, 100, 130, 0.6]], "skin": [[250, 228, 206, 3], [242, 214, 188, 3], [230, 196, 166, 2]], "hair": [[236, 220, 196, 2], [214, 186, 150, 2], [246, 238, 222, 1.5], [170, 130, 92, 0.6]]}, "warm_face": {"top": [[228, 182, 132, 6.0], [214, 142, 84, 6.4], [198, 110, 56, 6.0], [172, 84, 40, 5.0], [140, 66, 32, 4.0], [106, 52, 28, 3.0], [240, 226, 206, 1.2], [70, 40, 26, 1.2], [210, 62, 46, 2.2], [64, 96, 156, 1.6], [226, 178, 44, 1.2]], "bottom": [[150, 100, 66, 3], [100, 64, 40, 3], [50, 36, 30, 2], [214, 190, 160, 1.5]], "skin": [[236, 196, 164, 1], [214, 166, 130, 2], [180, 128, 94, 2], [146, 98, 70, 2], [112, 74, 52, 2], [78, 52, 38, 1]], "hair": [[30, 20, 14, 4], [60, 38, 24, 3], [110, 70, 40, 1.5]]}}[g][part]
PG["skin_light"]["gain"] = 1.55
R["face"]["mixture"]["nu"] = [16.8, 15.4, 11.2, 10.0, 8.0, 4.0, 0.5]
R["face"]["mixture"]["p"] = {"skin_light": [0.057, 0.299, 0.463, 0.734, 0.999, 1.0, 1.0], "warm_face": [0.441, 0.41, 0.4, 0.169, 0.0, 0.0, 0.0], "dark_warm": [0.501, 0.0, 0.0, 0.079, 0.0, 0.0, 0.0], "ink": [0.001, 0.291, 0.137, 0.018, 0.001, 0.0, 0.0]}
# light garments (fresh-photo check: a cream jacket and a floral blouse almost vanished, because v7/v8
# never set clothing.light_nu): dense paper-bright figures with faint shadows, as the goal's white shirt
# (goal shirt coverage 0.40, light share 0.58; distance 35.78 -> 35.95, the shirt itself 20.9 -> ~20)
R["clothing"]["light_nu"] = 3.2
LG = p["palettes"]["groups"]["light_garment"]
LG["gain"] = 1.55
LG["skin"] = [[250, 228, 206, 3], [242, 214, 188, 3], [214, 170, 134, 1.5], [160, 112, 82, 1]]
LG["hair"] = [[236, 220, 196, 2], [214, 186, 150, 1.5], [246, 238, 222, 1.5], [90, 70, 56, 1]]
LG["shoes"] = [[246, 242, 236, 3], [214, 200, 186, 1]]
p["light"]["group_shadow_scale"]["light_garment"] = 0.15
# eye lift (v8.1): the goals draw crisp lids, iris and lashes on LIGHT skin; a photo's shadowed sockets
# turned the whole eye into one dark mass. Socket skin is lifted toward paper (not the eye opening, not the
# ink lines). Visually much closer to the goal eyes at 2-3x zoom; goal_score's "eyes" region (which
# includes the goal's dark lids) prefers darker: distance 35.95 -> ~37.6 at strength 0.3. Chosen by eye.
R["face"]["eye_lift"] = {"rx": 0.6, "ry": 0.36, "inner_rx": 0.2, "inner_ry": 0.075, "strength": 0.3}
# v8.2 (user, 2026-11-17: "at least as good as the AI image generator"; rules kept strict: motifs + paper only)
#  * micro-motifs: figures shrink smoothly to 40 % in the core of the features (importance W 2.5 -> 4.5),
#    so eyes, lips and nostrils are drawn with many fine figures (regions.face.micro)
#  * face pass: a second optimisation on the face only, with half-size tiles and a lower residual
#    threshold (optimization.face_pass)
#  * smooth skin: each skin figure's colour follows the local tone (tone_match, sigma 20 L*)
# Visual: crisp almond eyes with iris and lids, smoother skin modelling (.tmp/zoom/micro_cmp2.png);
# goal distance 37.75 (= v8.1); render time ~60 s instead of ~30 s.
R["face"]["micro"] = {"W0": 2.5, "W1": 4.5, "scale": 0.4}
p["optimization"]["face_pass"] = {"iterations": 16, "tile": 0.015, "residual_threshold": 0.006, "seconds": 150}
for g in ("skin_light", "warm_face", "dark_warm"):
    p["palettes"]["groups"][g]["tone_match"] = {"sigma_L": 20.0, "cov": 0.75, "shade": 0.8, "parts": ["top", "bottom"]}
# v8.3 (user, 2026-11-17: proportions, V-shaped jacket that breaks up, hair halo, collar, crisp
# hairline, visible ears, no hair cut above the ear). Rules strict (motifs + paper only).
p["framing"]["mask_fix"] = {"above_chin_iod": 0.15}                       # garment labels around the head -> hair/face
p["framing"]["dispersal"].update(y0=0.88, y1=0.995, v={"y_top": 0.74, "hw_top": 0.29, "y_apex": 1.0, "gamma": 1.1, "band": 0.08})
R["face"]["ears"] = {"x_iod": 0.85, "above_iod": 0.25, "below_iod": 0.05, "band_iod": 0.03, "ridge_gain": 0.8, "level": 0.2}
R["hair"]["volume"]["halo"] = {"r": 0.055, "t0": 0.6, "power": 1.6, "below_eye_iod": -0.3, "start": 0.5}
R["hair"]["hairline"] = {"band": 0.006, "level": 0.15, "nu": 12.0}
R["clothing"]["lines"] = {"sigma": 0.003, "threshold": 0.1, "level": 0.25, "nu": 10.0, "min_len": 0.045}
R["accent"]["tip"] = {"length": 0.35}
# jacket as in the goal: larger, individually visible figures with some colour, darker overall
# (goal jacket coverage 0.40 / colour share 0.07; ours was 0.31 / 0.03); brighter tie figures
R["clothing"]["heights"] = [0.0125, 0.0175]
R["clothing"]["curve"]["fmin"] = 0.14
p["palettes"]["groups"]["dark"]["top"] += [[52, 70, 118, 2.4], [150, 70, 40, 1.0], [200, 160, 60, 0.6], [110, 116, 124, 1.6], [170, 40, 40, 0.6]]
p["palettes"]["accent_params"].update(dark_weight=0.35, bottom_dark_weight=0.25)
# v8.4 (user, 2026-11-17: face shading, shirt, tie colour, mouth and moustache, white trail under the
# hairline; must work on any photo; checked on both pairs and the 10 fresh portraits)
#  * lighting estimated from skin only, and more of the local light/shade kept (alpha_local 0.45):
#    darker, more sculpted cheeks and jaw; the analysis' blur had mixed hair/beard into the skin lighting
R["face"]["illum_masked"] = {"sigma_iod": 0.2}
R["face"]["curve"]["alpha_local"] = 0.45
#  * hairline: skin darkens gradually into the hair, and no near-white figures along it (the white trail)
R["hair"]["hairline_shade"] = {"band": 0.018, "level": 0.5, "power": 1.5}
#  * shirt: fewer light figures, more paper (goal shirt coverage 0.40); tie: a vivid accent even in shade
R["clothing"]["light_nu"] = 1.6
p["palettes"]["accent_params"]["min_lightness"] = 0.42
R["clothing"]["lines"]["near_neck_iod"] = 1.5
#  * mouth and moustache: spaced dark figures (density x0.6, figures not below 65 %), not a solid mass
R["face"]["mouth_zone"] = {"rx": 0.62, "ry": 0.38, "dy": -0.12, "density": 0.6, "micro_scale": 0.65}
R["face"]["mixture"]["nu"] = [10.0, 10.0, 11.2, 10.0, 8.0, 4.0, 0.5]
R["face"]["mixture"]["p"] = {"skin_light": [0.1, 0.3, 0.463, 0.734, 0.999, 1.0, 1.0], "warm_face": [0.15, 0.25, 0.4, 0.169, 0.0, 0.0, 0.0], "dark_warm": [0.3, 0.1, 0.0, 0.079, 0.0, 0.0, 0.0], "ink": [0.45, 0.35, 0.137, 0.018, 0.001, 0.0, 0.0]}
#  * eyes: open whites, a mid-tone textured iris with a dark pupil, the finest figures in the eye zone,
#    only strong lines under the eye
R["face"]["sclera"] = {"rx": 0.3, "ry": 0.14, "above_local": 1.05, "level": 0.9, "iris": {"rx": 0.21, "ry": 0.085, "level": 0.2, "pupil": 0.45, "under_rx": 0.45, "under_ry": 0.16, "under_dy": 0.22, "under_gain": 1.8}}
R["face"]["eye_zone"] = {"rx": 0.42, "ry": 0.2, "scale": 0.28}
# v8.5 (user, 2026-11-17: tie, jacket spread, neck and collar; checked on both pairs + 4 fresh portraits)
#  * neck keeps its real shadow (no local-lighting lift below the chin), as in the goal
R["face"]["neck"] = {"start_iod": -0.1, "ramp_iod": 0.2, "alpha": 0.0}
#  * collar points: lower line threshold near the neck, on plain fabric only (patterns stay clean)
R["clothing"]["lines"]["neck_threshold"] = 0.03
#  * tie: vivid, lit red (saturation 0.85, lightness 0.5, gain 1.25, few light/dark figures)
p["palettes"]["accent_params"].update({"gain": 1.25, "min_lightness": 0.5, "light_weight": 0.12, "tint_weight": 0.25, "dark_weight": 0.3, "min_saturation": 0.85})
#  * jacket breaks up: wider V fade band, garments thin toward their outer edge, more walkers around the bust
p["framing"]["dispersal"]["v"]["band"] = 0.16
p["framing"]["dispersal"]["edge_break"] = {"width": 0.035, "floor": 0.15}
p["scatter"]["near_boost"] = {"y0": 0.6, "y1": 0.85, "gain": 1.4, "decay": 0.035}
#  * shirt: mostly paper (goal), light garments 1.0 figures/h^2
R["clothing"]["light_nu"] = 1.0
p["notes"] = "v8 development: see tools/make_v8_dev.py"
out = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "crowd_art/style/presets/people_v8_candidate.json")
out.write_text(json.dumps(p, indent=2))
print("wrote", out)
