"""Build people_v5_dev.json from people_v4_frozen.json (user review 2026-10-27).

User feedback on the pair_01 render: features not crisp/dark enough, figure colours too
uniform (mostly dark with no small share of other colours, little skin-tone variety),
face marks read as dots rather than people. Measured against the approved targets with
tools/detail_stats.py and tools/region_palette.py:
  face/eyes near-black mark share 0.19-0.28 target vs ~0.00 ours; light marks 0.26 vs 0.08;
  figure coverage in face 0.64 vs 0.41; face mark width 3 px vs 2 px; jacket/tie colour
  share 0.07/0.57 vs 0.01/0.29.
Changes (shared style only, nothing per photo):
  * palettes: broad tonal mix per group (whites/creams through browns to near-black) plus
    small shares of saturated colours; full skin-tone range in every group
  * sizes: face/feature/hair/clothing figures larger so a figure reads as a person
  * figure shape: face, feature and hair figures come from a 75-degree camera (compact,
    near-top-down people as in the approved targets' dense areas) instead of the 55-degree
    figures, whose tall thin silhouettes smear horizontal features (lids, brows, lips)
  * local feature contrast in the face tone target (opt-in regions.face.local_contrast)
  * face groups: warm hair/near-blacks for top-down marks, rust/orange swatches (pair_02 face colour share 0.19 target vs 0.00 ours)
  * accent: saturation floor and light tints (opt-in accent_params)
The coverage lookup must be re-measured for these palettes (tools/stage4_coverage.py).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from crowd_art.style.palettes import SKIN, SHOES  # noqa: E402

HAIR_MIX = [[18, 16, 16, 5], [40, 30, 24, 3], [76, 54, 36, 1.5], [120, 88, 56, 0.8], [196, 160, 110, 0.5],
            [150, 80, 50, 0.3]]
G = {
    # light skin is drawn with many LIGHT figures (creams, tans, whites, oranges), not a few dark
    # ones on bare paper: approved face figure coverage 0.64 vs 0.36 ours with a mixed palette
    "warm_face": {
        "top": [[246, 240, 230, 3], [238, 220, 198, 3.5], [222, 190, 160, 3], [206, 160, 120, 2.5],
                [226, 150, 66, 1.5], [200, 110, 56, 1.5], [164, 96, 58, 1.2], [120, 74, 48, 1],
                [44, 30, 24, 0.8], [200, 64, 50, 0.4], [60, 82, 132, 0.3]],
        "bottom": [[236, 222, 202, 2.5], [200, 170, 140, 2], [150, 104, 74, 1], [60, 46, 40, 0.8], [70, 82, 112, 0.6]],
        "skin": SKIN, "hair": [[62, 38, 22, 2], [98, 60, 34, 2.5], [140, 88, 50, 2], [178, 120, 70, 1.5],
                               [214, 170, 110, 1], [30, 20, 14, 1.5]],
        "shoes": SHOES,
    },
    "dark_warm": {
        # dark facial areas keep a share of light/tan figures (approved eyes/mouth: 12-38 % light marks)
        "top": [[26, 18, 14, 5], [48, 32, 22, 4], [78, 50, 32, 3], [112, 64, 36, 2], [156, 82, 42, 1.8],
                [192, 116, 64, 1.5], [176, 110, 66, 1.5], [200, 150, 110, 1.5], [222, 202, 178, 2],
                [238, 220, 196, 1.5], [150, 52, 40, 0.4], [50, 60, 90, 0.5]],
        "bottom": [[26, 20, 18, 4], [54, 38, 30, 3], [92, 64, 44, 1.5], [40, 50, 80, 1]],
        "skin": SKIN, "hair": [[20, 14, 12, 5], [46, 30, 20, 3], [96, 60, 36, 1.2]], "shoes": SHOES,
    },
    "hair": {
        "top": [[18, 16, 18, 5], [34, 28, 26, 4], [56, 44, 38, 3], [90, 76, 68, 2], [130, 116, 106, 1.2],
                [200, 180, 160, 0.8], [244, 238, 228, 0.6], [150, 90, 60, 0.5], [40, 50, 80, 0.8]],
        "bottom": [[16, 16, 18, 5], [30, 28, 30, 3], [44, 34, 28, 2], [40, 50, 74, 1]],
        "skin": SKIN, "hair": [[16, 14, 14, 5], [40, 30, 24, 3], [90, 64, 44, 0.8], [190, 160, 110, 0.3]],
        "shoes": SHOES,
    },
    "dark": {
        "top": [[22, 20, 22, 4], [36, 32, 34, 4], [60, 50, 46, 3], [34, 40, 62, 1.5], [96, 86, 80, 2],
                [130, 120, 112, 1.5], [180, 150, 126, 1.2], [214, 196, 176, 1], [244, 240, 232, 1],
                [160, 86, 58, 0.6], [190, 50, 44, 0.3], [70, 100, 140, 0.4]],
        "bottom": [[22, 22, 24, 4], [36, 36, 40, 3], [40, 50, 74, 2], [64, 52, 42, 1.5], [110, 104, 98, 1],
                   [200, 190, 176, 0.5]],
        "skin": SKIN, "hair": HAIR_MIX, "shoes": SHOES,
    },
    "light_garment": {
        "top": [[246, 242, 234, 4], [236, 216, 196, 3], [220, 194, 170, 2.5], [198, 166, 140, 1.5],
                [160, 126, 106, 1], [120, 90, 76, 0.8], [70, 54, 50, 0.6], [28, 22, 24, 0.6], [70, 100, 150, 0.2]],
        "bottom": [[230, 214, 188, 3], [214, 198, 172, 2], [242, 238, 230, 2], [170, 158, 146, 0.8], [40, 40, 44, 0.5]],
        "skin": SKIN, "hair": HAIR_MIX, "shoes": [[220, 210, 196, 2], [150, 130, 110, 1.5], [60, 56, 54, 0.6]],
    },
}


def main():
    d = json.loads((ROOT / "crowd_art/style/presets/people_v4_frozen.json").read_text())
    groups = d["palettes"]["groups"]
    for k, v in G.items():
        groups[k] = v
    # hair_light and fringe unchanged (fringe already varied; hair_light is the v4 rule)
    d["palettes"]["accent_params"] = dict(min_saturation=0.75, light_weight=1.2, dark_weight=1.4, tint_weight=1.5)
    # face, features and hair use compact 75-degree figures (people_atlas_v2 "e75_" assets);
    # their projected height is ~0.6x that of a 55-degree figure of the same person
    d["atlas_id"] = "people_atlas_v2"
    d["placement"]["group_assets"] = {"warm_face": "e75_", "dark_warm": "e75_", "hair": "e75_",
                                      "hair_light": "e75_", "*": "e55_"}
    R = d["regions"]
    R["face"]["heights"] = [0.0050, 0.0075]      # larger marks on plain skin, small ones on features
    R["face"]["dark_feature_below"] = 0.6        # mid tones use the dark feature palette
    R["feature"]["heights"] = [0.0030, 0.0044]
    R["hair"]["heights"] = [0.0060, 0.0085]
    # features darker than the surrounding skin (fitted jointly by tools/stage7_fit.py)
    R["face"]["local_contrast"] = {"sigma_iod": 0.25, "beta": 0.5, "detail_sigma_iod": 0.04}
    R["clothing"]["heights"] = [0.012, 0.017]
    d["preset_id"] = "people_v5_dev"
    d["status"] = "DEV 2026-10-27: v4 + user-review palette/size changes; tuned on the 2 calibration pairs only"
    d["notes"] = __doc__.strip()
    d["calibration"] = {"coverage_lookup": "crowd_art/style/calibration/coverage_people_atlas_v2_v5.json"}
    out = ROOT / "crowd_art/style/presets/people_v5_dev.json"
    out.write_text(json.dumps(d, indent=2))
    print("wrote", out)


if __name__ == "__main__":
    main()
