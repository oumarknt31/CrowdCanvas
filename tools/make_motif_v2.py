"""Build butterflies_v2_candidate.json and pin_nails_v2_candidate.json (user goal images, 2026-11-17).

Usage: .venv/bin/python tools/make_motif_v2.py
Then per family: tools/stage4_coverage.py (coverage lookup on the v2 atlas), tools/mixture_calib.py --solve --write.

The user supplied goal images for both families (references/Butterfly Style, references/Pin Nails;
same sitter, same composition and paper as the people goals). Compared with v1:
  * v1 butterflies were sparse, toy-coloured blobs seen at 55 degrees; the goal is a dense,
    overlapping cover of realistic butterflies (monarch-like orange with black veins, dark
    browns and blacks, creams and whites) seen nearly from above; a few larger ones scatter.
  * v1 nails were sparse grey metal mushrooms; the goal packs glossy painted heads (creams,
    tans, browns, black; white on the shirt, red on the tie) edge to edge.
Changes (shared style machinery of people_v8: tone curves, ink lines, tonal mixture, hair
volume, accent; motif-specific assets, sizes, palettes and densities):
  * v2 Blender models (blender_assets/motif_models.py: build_butterfly_v2, build_nail_v2),
    butterflies seen at 75 degrees, nails at 60 degrees
  * palettes from k-means clusters of the goal images per region (.tmp/fam/clusters.py), in each
    family's slot convention (butterfly: top = wing, hair = veins/margin, bottom = spots,
    skin = body/wing base, shoes = antennae; nail: top = head, bottom = shank)
  * face and light-garment groups pick their colour by the local tone (palettes.tone_match): the goal
    makes tone with the colour of densely packed motifs, not with paper showing between them. Groups
    whose density comes from the coverage lookup (dark clothing, hair) keep plain palettes, because
    the lookup is measured on uniform mid-tone patches
  * motif sizes read like the goal (butterfly wingspan ~1.1-1.8 % of the canvas, nail heads ~0.8 %)
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
base = json.loads((ROOT / "crowd_art/style/presets/people_v8_frozen.json").read_text())

TM = {"sigma_L": 16.0, "cov": 0.85, "shade": 0.8, "parts": ["top"]}


def grp(top, bottom, skin, hair, shoes, tm=True, gain=None):
    g = {"top": top, "bottom": bottom, "skin": skin, "hair": hair, "shoes": shoes}
    if tm:
        g["tone_match"] = TM
    if gain:
        g["gain"] = gain
    return g


def common(p, family, atlas):
    p["family"] = family
    p["atlas_id"] = atlas
    p["status"] = "CANDIDATE_NOT_VALIDATED"
    p["placement"].pop("group_assets", None)
    p["placement"].pop("detail", None)
    p["placement"]["size_law"] = {"kind": "loguniform", "tail_p": 0.06, "tail_scale": [1.3, 1.7]}
    p["scatter"]["inside_fraction"] = 0.0
    return p


# ------------------------------------------------------------------ butterflies
b = common(json.loads(json.dumps(base)), "butterflies", "butterflies_atlas_v2")
b["preset_id"] = "butterflies_v2_candidate"
R = b["regions"]
R["face"]["heights"] = [0.0085, 0.0125]
R["skin_light"]["heights"] = [0.009, 0.013]
R["feature"]["heights"] = [0.007, 0.010]
R["ink"]["heights"] = [0.0055, 0.0075]
R["hair"]["heights"] = [0.010, 0.0145]
R["clothing"]["heights"] = [0.012, 0.017]
R["accent"]["heights"] = [0.010, 0.014]
b["scatter"]["heights"] = [0.016, 0.024]
b["scatter"]["near_density"] = 2600
b["scatter"]["far_density"] = 420
b["scatter"]["min_sep"] = 1.4
b["placement"]["min_sep"] = 0.16
BODY = [[40, 28, 22, 4], [24, 18, 16, 3]]
ANT = [[24, 20, 18, 4]]
SPOT = [[252, 250, 242, 4], [236, 226, 210, 2]]
G = b["palettes"]["groups"]
G["skin_light"] = grp([[233, 207, 180, 4], [229, 205, 179, 3], [252, 250, 242, 2.5], [211, 172, 137, 2], [240, 222, 196, 2]],
                      SPOT, [[150, 120, 96, 3]], [[176, 140, 108, 3], [130, 96, 70, 2]], ANT, gain=1.35)
G["warm_face"] = grp([[209, 176, 144, 3], [179, 137, 103, 3], [177, 131, 99, 2.5], [143, 86, 55, 2.5], [191, 92, 36, 1.5],
                      [214, 132, 52, 1.2], [233, 207, 180, 1.5]],
                     SPOT, BODY, [[70, 44, 32, 3], [40, 28, 22, 2]], ANT)
G["dark_warm"] = grp([[132, 90, 67, 3], [80, 55, 44, 3], [68, 40, 29, 3], [110, 62, 36, 2], [160, 88, 40, 1]],
                     [[214, 196, 170, 3], [120, 90, 70, 1]], BODY, [[30, 22, 18, 4]], ANT)
G["ink"] = grp([[31, 22, 19, 4], [20, 15, 14, 4], [48, 32, 24, 2]], [[90, 70, 56, 2]], BODY, [[12, 10, 9, 4]], ANT)
G["hair"] = grp([[20, 15, 14, 4], [57, 44, 40, 3], [91, 82, 78, 1.5], [154, 138, 122, 0.8], [161, 89, 38, 0.6], [213, 198, 179, 0.5]],
                [[214, 200, 182, 2], [120, 110, 100, 1]], BODY, [[12, 10, 9, 4]], ANT, tm=False)
G["hair_light"] = grp([[150, 108, 70, 4], [178, 140, 96, 3], [206, 176, 128, 2]], SPOT, BODY, [[60, 44, 30, 3]], ANT, tm=False)
G["dark"] = grp([[25, 17, 16, 4], [72, 54, 46, 3], [123, 107, 95, 1.5], [182, 162, 142, 1], [166, 70, 30, 0.8], [217, 205, 190, 0.8],
                 [60, 72, 104, 0.8]],
                [[230, 220, 206, 3], [150, 130, 110, 1]], BODY, [[14, 12, 11, 4]], ANT, tm=False)
G["light_garment"] = grp([[217, 199, 181, 3], [252, 249, 243, 3], [236, 226, 212, 2], [174, 145, 123, 1]],
                         [[252, 250, 245, 3]], [[120, 100, 84, 2]], [[190, 170, 150, 2], [140, 120, 100, 1]], ANT, gain=1.3)
G["fringe"] = grp([[214, 110, 34, 3], [191, 71, 26, 2], [26, 17, 18, 3], [75, 53, 51, 2], [70, 92, 140, 1.4], [184, 30, 34, 1.2],
                   [221, 211, 199, 1.6], [236, 196, 90, 0.6]],
                  SPOT, BODY, [[20, 16, 14, 5], [60, 40, 30, 1]], ANT, tm=False)

# ------------------------------------------------------------------ pin nails
n = common(json.loads(json.dumps(base)), "pin_nails", "pin_nails_atlas_v2")
n["preset_id"] = "pin_nails_v2_candidate"
R = n["regions"]
R["face"]["heights"] = [0.0062, 0.0085]
R["skin_light"]["heights"] = [0.0065, 0.009]
R["feature"]["heights"] = [0.0052, 0.0072]
R["ink"]["heights"] = [0.0045, 0.006]
R["hair"]["heights"] = [0.0065, 0.0095]
R["clothing"]["heights"] = [0.0075, 0.011]
R["accent"]["heights"] = [0.007, 0.0095]
n["scatter"]["heights"] = [0.010, 0.014]
n["scatter"]["near_density"] = 3600
n["scatter"]["far_density"] = 560
n["placement"]["min_sep"] = 0.30
SHANK = [[150, 150, 156, 4], [120, 118, 116, 2]]
U = [[128, 128, 128, 1]]
G = n["palettes"]["groups"]


def nail(heads, tm=True, gain=None):
    return grp(heads, SHANK, U, U, U, tm, gain)


G["skin_light"] = nail([[226, 202, 176, 4], [205, 170, 138, 3], [252, 250, 243, 2], [236, 214, 188, 2]], gain=1.25)
G["warm_face"] = nail([[205, 170, 138, 3], [173, 133, 102, 3], [197, 149, 113, 3], [145, 87, 54, 2.5], [150, 101, 73, 2],
                       [190, 96, 40, 0.8]])
G["dark_warm"] = nail([[92, 60, 44, 3], [80, 45, 29, 3], [120, 76, 50, 2], [60, 40, 30, 2]])
G["ink"] = nail([[34, 23, 18, 4], [17, 12, 10, 3], [50, 34, 26, 2]])
G["hair"] = nail([[17, 12, 10, 4], [51, 39, 35, 3], [86, 78, 74, 1.5], [145, 134, 125, 0.9], [164, 88, 33, 0.5], [209, 197, 182, 0.6]], tm=False)
G["hair_light"] = nail([[150, 108, 70, 4], [178, 140, 96, 3], [206, 176, 128, 2]], tm=False)
G["dark"] = nail([[27, 20, 17, 4], [74, 55, 46, 3], [130, 112, 97, 1.5], [179, 161, 144, 1.2], [167, 69, 27, 0.6], [216, 204, 189, 1.0]], tm=False)
G["light_garment"] = nail([[220, 203, 183, 3], [252, 250, 245, 3], [236, 226, 212, 2], [191, 167, 144, 1.2]], gain=1.25)
G["fringe"] = nail([[45, 31, 26, 3], [93, 81, 74, 2], [152, 136, 121, 2], [201, 67, 29, 1], [190, 30, 34, 1], [222, 210, 196, 1.5],
                    [30, 30, 34, 2]], tm=False)

# round 2 (side by side with the goals): the goals' jackets are dark and dense (ours came out grey and
# sparse), their scatter is smaller and mostly dark/orange/red, and their face motifs a little finer
for p in (b, n):
    p["regions"]["clothing"]["curve"]["fmin"] = 0.10
    p["regions"]["clothing"]["curve"]["power"] = 0.9
    for k in ("face", "skin_light", "feature", "ink"):
        p["regions"][k]["heights"] = [round(v * 0.88, 5) for v in p["regions"][k]["heights"]]
b["palettes"]["groups"]["dark"]["top"] = [[25, 17, 16, 5], [44, 32, 28, 4], [72, 54, 46, 3], [123, 107, 95, 1.0], [166, 70, 30, 0.8],
                                          [217, 205, 190, 0.5], [50, 62, 96, 1.0]]
b["palettes"]["groups"]["fringe"]["top"] = [[214, 110, 34, 3], [191, 71, 26, 2.5], [26, 17, 18, 4], [75, 53, 51, 2.5], [70, 92, 140, 0.8],
                                            [184, 30, 34, 1.2], [221, 211, 199, 1.2], [236, 196, 90, 0.4]]
b["scatter"]["heights"] = [0.013, 0.019]
n["palettes"]["groups"]["dark"]["top"] = [[27, 20, 17, 5], [46, 34, 28, 4], [74, 55, 46, 3], [130, 112, 97, 1.0], [167, 69, 27, 0.5],
                                          [216, 204, 189, 0.6]]
n["palettes"]["groups"]["fringe"]["top"] = [[45, 31, 26, 4], [93, 81, 74, 2.5], [152, 136, 121, 1.5], [201, 67, 29, 0.8], [190, 30, 34, 1],
                                            [222, 210, 196, 1.0], [30, 30, 34, 3]]
n["scatter"]["heights"] = [0.0085, 0.0115]

for p, name in ((b, "butterflies_v2_candidate"), (n, "pin_nails_v2_candidate")):
    p["notes"] = "v2 development: see tools/make_motif_v2.py"
    out = ROOT / f"crowd_art/style/presets/{name}.json"
    out.write_text(json.dumps(p, indent=2))
    print("wrote", out)
