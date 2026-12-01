"""Render a scene dumped by the Dart host test with the DESKTOP compositor (cross-check of the
mobile placement vs the mobile GPU image model).  usage: render_dart_scene.py scene.json out.png [long]"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from crowd_art.schemas import PlacementScene, MotifInstance, StylePreset
from crowd_art.pipeline import load_atlas
from crowd_art.rendering.compositor import render_scene
from crowd_art.style.palettes import PARTS
from crowd_art.analysis.target import GROUPS
d = json.loads(Path(sys.argv[1]).read_text())
fam = 'people' if 'people' in sys.argv[1] else ('butterflies' if 'butterflies' in sys.argv[1] else 'pin_nails')
pre = StylePreset.load(ROOT / {'people': 'crowd_art/style/presets/people_v8_frozen.json', 'butterflies': 'crowd_art/style/presets/butterflies_v2_frozen.json', 'pin_nails': 'crowd_art/style/presets/pin_nails_v2_frozen.json'}[fam])
at = load_atlas(ROOT / {'people': 'assets_runtime/people_atlas_v2', 'butterflies': 'assets_runtime/butterflies_atlas_v2', 'pin_nails': 'assets_runtime/pin_nails_atlas_v2'}[fam])
c = np.array(d['colors']).reshape(-1, 5, 3)
objs = [MotifInstance(instance_id=i + 1, asset_id=d['asset'][i], anchor_xy=(d['x'][i], d['y'][i]), projected_height=d['h'][i],
                      palette={p: c[i, k].tolist() for k, p in enumerate(PARTS)}, palette_group=GROUPS[d['group'][i]],
                      layer='scatter' if d['layer'][i] else 'foreground', depth_key=float(i)) for i in range(len(d['x']))]
sc = PlacementScene(scene_id='dart', frame_aspect=tuple(pre.canvas['aspect']), style_id=pre.preset_id, style_hash='', atlas_hash=at.atlas_hash,
                    source_hash='', seeds={}, objects=objs, provenance={})
r = render_scene(sc, pre, at, int(sys.argv[3]) if len(sys.argv) > 3 else 1402)
Image.fromarray(r['srgb8']).save(sys.argv[2])
print(r['srgb8'][330:800, 420:700].reshape(-1, 3).mean(0).round(1))
