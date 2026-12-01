"""Contact sheet of an aerial atlas: every (body, pose, heading) dressed like the drawing crowd, on the ground
with its shadow. Usage: tools/aerial_pilot_sheet.py ATLAS_BASENAME OUT.png [--elev 60] [--long 1800]"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.io.images import save_png  # noqa: E402
from crowd_art.rendering.compositor import render_scene  # noqa: E402
from crowd_art.sampling.aerial import aerial_groups, _obj  # noqa: E402
from crowd_art.schemas import PlacementScene, StylePreset  # noqa: E402
from crowd_art.style.palettes import sample_many  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("atlas")
ap.add_argument("out")
ap.add_argument("--elev", type=float, default=None)
ap.add_argument("--long", type=int, default=1800)
ap.add_argument("--preset", default="crowd_art/style/presets/aerial_v1_dev.json")
a = ap.parse_args()
atlas = Atlas(a.atlas)
preset = StylePreset.load(a.preset)
ids = [i for i in atlas.ids if a.elev is None or abs(atlas.assets[i]["meta"]["elevation_deg"] - a.elev) < 1e-6]
ids.sort(key=lambda i: (atlas.assets[i]["meta"]["body"], atlas.assets[i]["meta"]["pose"], atlas.assets[i]["meta"]["heading_deg"]))
cols = int(np.ceil(np.sqrt(len(ids) * 1.0)))
rows = int(np.ceil(len(ids) / cols))
rng = np.random.default_rng(3)
g = aerial_groups([200, 30, 40])
names = ["ink", "ink", "shirt", "colour", "accent"]
objs = []
cell = 1.0 / max(cols, rows)
for k, aid in enumerate(ids):
    r, c = divmod(k, cols)
    gn = names[k % len(names)]
    pal = sample_many(g[gn], rng, 1)[0]
    objs.append(_obj(k + 1, aid, ((c + 0.6) * cell, (r + 0.55) * cell), cell * 0.55, gn, pal, atlas, "foreground", 0.0))
sc = PlacementScene(scene_id="sheet", frame_aspect=(cols, rows), style_id="sheet", style_hash="", atlas_hash=atlas.atlas_hash,
                    source_hash="", seeds={}, objects=objs)
save_png(render_scene(sc, preset, atlas, a.long)["srgb8"], a.out)
print(a.out, len(ids), "assets")
