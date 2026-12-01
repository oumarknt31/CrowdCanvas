"""Build people_v7_candidate.json from people_v6_frozen.json (user review 2026-11-10).

Then: tools/mixture_calib.py --preset <it> --solve --write  (measured tonal-mixture probabilities),
      tools/stage4_coverage.py --extra-nus 10 13.5  (coverage lookup), tools/freeze_preset.py.

The user compared our pair_01 render with the approved goal at high zoom: the goal's
details are sharper and richer in every area. Measured with tools/goal_score.py
(goal / v6, figure-pixel statistics inside the annotated target regions):
  figure coverage   face 0.64-0.80 / 0.30-0.36, eyes 0.86-0.90 / 0.45-0.55, hair 0.81-0.89 / 0.55
  light figures     face 0.33-0.48 / 0.02: the goal draws light skin with DENSE LIGHT figures
                    (creams, beiges), not bare paper with sparse dark figures
  near-black marks  eyes 0.28-0.30 / 0.09-0.11; thin continuous dark lines at lids, lip line,
                    nostrils; warmth (b*) 10.7-15.2 / 7.5-8.1
  hair              median tone 0.17-0.22 / 0.30, at the darkest our figures reached
Changes (shared style only, opt-in preset keys; v1-v6 render as before):
  * tonal bands in the face: light skin (T >= light_above) -> new group skin_light with
    near-paper creams/beiges, so the coverage lookup places them densely; mid -> warm_face;
    dark -> dark_warm (regions.face.tone_bands)
  * ink lines: dark-ridge detector (Hessian) on the face; ridge pixels go to a new near-black
    group "ink" with small figures and extra importance (regions.face.ink)
  * palettes re-derived from the goal's figure-colour clusters per region (tools/region_palette.py),
    lightened for the figures' own shading (a rendered figure is darker than its swatch)
  * light skin figures cast faint ground shadows (light.group_shadow_scale), so dense light
    figures keep highlights near paper tone, as in the goal
  * light figures as bright as the paper (palette "gain") and face highlights capped just below
    paper (tone_bands.highlight_level), so highlights are drawn with light figures
  * smaller face, feature and line figures (the goal's face marks are 0.003-0.007 of the canvas)
  * denser packing allowed (coverage lookup measured to 13.5 figures/h^2) for darker hair/lines
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

src = json.loads((ROOT / "crowd_art/style/presets/people_v6_frozen.json").read_text())
p = json.loads(json.dumps(src))
p["preset_id"] = "people_v7_candidate"
p["status"] = "CANDIDATE_NOT_VALIDATED"
R = p["regions"]
R["face"]["tone_bands"] = {"light_above": 0.8, "highlight_level": 0.92}
R["face"]["ink"] = {"sigma_iod": 0.012, "threshold": 0.1, "level": 0.1, "importance": 4.0, "edge_margin_sigma": 3.0}
R["face"]["heights"] = [0.0042, 0.006]
R["feature"]["heights"] = [0.0036, 0.005]
R["skin_light"] = {"heights": [0.0042, 0.006]}
R["ink"] = {"heights": [0.0026, 0.0036]}
R["hair"]["heights"] = [0.0055, 0.008]

SKIN_L = [[240, 206, 176, 3], [222, 180, 146, 3], [196, 148, 112, 2], [160, 112, 82, 1]]
SKIN = [[236, 196, 164, 1], [214, 166, 130, 2], [180, 128, 94, 2], [146, 98, 70, 2], [112, 74, 52, 2], [78, 52, 38, 1]]
SHOES = [[28, 28, 30, 4], [64, 58, 52, 2], [228, 226, 220, 1.5], [96, 66, 44, 1]]
G = p["palettes"]["groups"]
# light skin: near-white warm figures with faint shadows fill highlights densely (goal: 33-48 % light figure pixels)
G["skin_light"] = {
    "top": [[248, 238, 222, 4], [242, 226, 204, 4], [236, 214, 188, 3], [228, 200, 170, 2], [252, 248, 240, 1.5],
            [226, 150, 96, 0.8], [220, 96, 76, 0.6], [140, 170, 220, 0.5], [236, 200, 90, 0.3]],
    "bottom": [[240, 226, 206, 3], [228, 208, 182, 3], [214, 190, 162, 2], [186, 150, 116, 1]],
    "skin": [[246, 220, 196, 3], [236, 204, 176, 3], [222, 184, 152, 2]],
    "hair": [[226, 206, 176, 2], [200, 168, 128, 2], [240, 228, 206, 1.5], [160, 120, 84, 0.6]],
    "shoes": [[246, 242, 236, 3], [214, 200, 186, 1]],
}
# mid skin: warm tans, rust and orange (goal clusters 183,148,124 / 147,116,100 / 171,99,65), a few whites
G["warm_face"] = {
    "top": [[226, 186, 140, 3], [212, 146, 88, 3], [196, 112, 56, 3], [170, 86, 40, 2.5], [138, 66, 32, 2],
            [104, 52, 28, 1.5], [240, 228, 210, 1.5], [70, 40, 26, 1.5], [206, 60, 44, 0.9], [60, 90, 150, 0.6],
            [224, 176, 40, 0.4]],
    "bottom": [[150, 100, 66, 3], [100, 64, 40, 3], [50, 36, 30, 2], [214, 190, 160, 1.5]],
    "skin": SKIN, "hair": [[30, 20, 14, 4], [60, 38, 24, 3], [110, 70, 40, 1.5]], "shoes": SHOES,
}
# dark features/shadow/beard: warm dark browns to near-black, some rust and a few light figures
G["dark_warm"] = {
    "top": [[110, 62, 36, 3], [84, 48, 30, 4], [60, 36, 24, 4], [40, 26, 20, 4], [22, 16, 14, 3], [140, 84, 48, 2],
            [180, 110, 60, 1], [220, 200, 176, 0.8], [150, 40, 30, 0.5]],
    "bottom": [[40, 28, 22, 4], [70, 44, 30, 3], [24, 18, 16, 3]],
    "skin": SKIN, "hair": [[16, 12, 10, 5], [40, 26, 18, 3]], "shoes": SHOES,
}
# ink lines: warm near-blacks
G["ink"] = {
    "top": [[44, 24, 14, 4], [30, 18, 12, 4], [62, 34, 18, 2.5], [20, 13, 10, 3], [90, 46, 22, 1]],
    "bottom": [[26, 16, 11, 5], [44, 26, 16, 3]],
    "skin": [[90, 56, 36, 2], [60, 36, 24, 2]], "hair": [[16, 10, 7, 5]], "shoes": [[22, 16, 12, 4]],
}
# hair: dark with warm browns and a small share of light and coloured figures (goal hair clusters)
G["hair"] = {
    "top": [[22, 16, 14, 5], [44, 30, 24, 4], [70, 48, 36, 3], [100, 72, 54, 2], [150, 110, 80, 1.2],
            [214, 190, 166, 0.8], [248, 242, 232, 0.7], [170, 96, 56, 0.7], [180, 50, 44, 0.3], [60, 80, 130, 0.4]],
    "bottom": [[18, 14, 13, 5], [36, 26, 22, 3], [64, 46, 36, 2]],
    "skin": SKIN, "hair": [[14, 10, 9, 5], [40, 28, 20, 3], [90, 60, 40, 0.8]], "shoes": SHOES,
}
p["light"]["group_shadow_scale"] = {"skin_light": 0.08, "warm_face": 0.6}
# a lit white shirt renders at ~0.6 of its swatch (shading); the gain brings light figures to paper brightness
G["skin_light"]["gain"] = 1.3
G["light_garment"]["gain"] = 1.3
G["dark"]["top"] += [[214, 194, 174, 1.0], [248, 244, 236, 1.0], [180, 150, 128, 1.0]]
# tonal mixture: coverage by tone from the approved targets (pair_01/pair_02 mean), converted to
# density with the measured coverage of side-view figures; palette-level probabilities set so
# light/dark figure-pixel shares and rendered tone follow the goal (tools/mixture_calib.py)
R["face"]["mixture"] = {
    "groups": ["skin_light", "warm_face", "dark_warm", "ink"],
    "T":  [0.15, 0.30, 0.42, 0.57, 0.72, 0.85, 0.95],
    # approved face coverage by tone (pair_01 is the style anchor for the highlights), converted to
    # density with the measured coverage of the compact 75-degree figures
    "nu": [12.0, 11.0, 8.0, 6.0, 4.2, 1.8, 0.8],
    # placeholder until tools/mixture_calib.py --solve --write measures and solves them
    "p": {"skin_light": [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.0], "warm_face": [0.2, 0.3, 0.3, 0.3, 0.2, 0.0, 0.0],
          "dark_warm": [0.3, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0], "ink": [0.5, 0.4, 0.3, 0.1, 0.0, 0.0, 0.0]},
    "ink_nu": 11.0, "seed": 7}
R["hair"]["nu"] = {"nu": 8.0, "below": 0.35}
R["hair"]["volume"] = {"grow": 0.02}
# a few full-size fringe figures walk across the light parts of the face, as in the approved targets
p["scatter"]["inside_fraction"] = 0.05
p["scatter"]["inside_min_T"] = 0.82
p["scatter"]["inside_clear"] = 0.012
# face, lines and hair from the compact 75-degree camera: in the approved targets' dense areas the
# figures read as heads and shoulders seen from above; clothing and the fringe stay oblique
p["placement"]["group_assets"] = {g: "e75_" for g in ("skin_light", "warm_face", "dark_warm", "ink", "hair", "hair_light")}
p["placement"]["group_assets"]["*"] = "e55_"
# the tie: smaller, denser, more saturated figures (approved tie coverage 0.82, saturated share 0.57)
R["accent"].update(nu=9.0, heights=[0.0075, 0.0105])
p["palettes"]["accent_params"].update(light_weight=0.5, dark_weight=0.7, tint_weight=0.8)
p["notes"] = "v7 development: see tools/make_v7_dev.py"
out = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "crowd_art/style/presets/people_v7_candidate.json")
out.write_text(json.dumps(p, indent=2))
print("wrote", out)
