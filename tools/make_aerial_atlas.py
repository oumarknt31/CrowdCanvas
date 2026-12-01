"""Pack the aerial-crowd atlas (Stage 23) from Blender renders and finish it.

  .venv/bin/python tools/make_aerial_atlas.py RENDER_DIR OUT_BASENAME [--atlas-id aerial_atlas_v1]

On top of the standard packer:
  1. Airbrushed shadows: the shadow opacity fades along the shadow direction (dark at the feet,
     soft at the tip), like the hand-sprayed shadows of painted aerial crowds.
  2. Lying figures: their alpha bbox is a lying body, so figure_height_px is set to the standing
     height of the same body. Otherwise the renderer, which scales sprites to a target figure
     height, would draw them several times too large.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crowd_art.assets.atlas import pack_atlas  # noqa: E402
from crowd_art.schemas import sha256_bytes  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("render_dir")
ap.add_argument("out")
ap.add_argument("--atlas-id", default="aerial_atlas_v1")
ap.add_argument("--fade", type=float, default=0.8, help="opacity lost from the feet to the shadow tip")
ap.add_argument("--fade-power", type=float, default=1.1)
ap.add_argument("--shadow-gain", type=float, default=1.15, help="opacity gain near the feet (clipped to 1)")
a = ap.parse_args()

out = Path(a.out)
pack_atlas(a.render_dir, out, a.atlas_id, elevation=None)
doc = json.loads(out.with_suffix(".json").read_text())
z = dict(np.load(out.with_suffix(".npz")))
stand_h = {}
for m in doc["assets"]:
    if m["pose"] in ("stand_a", "stand_b", "walk_a", "walk_b", "walk_c", "walk_d"):
        stand_h.setdefault((m["body"], m["elevation_deg"]), []).append(m["figure_height_px"])
n_lie = 0
for m in doc["assets"]:
    aid = m["asset_id"]
    sun = m["sun"]
    # screen direction of the shadow from the anchor: ground dir (x right, y away) -> screen (x, -y sin e)
    e = math.radians(m["elevation_deg"])
    gx, gy = sun["ground_dir"]
    sx, sy = gx, -gy * math.sin(e)
    nrm = math.hypot(sx, sy)
    sx, sy = sx / nrm, sy / nrm
    if m["pose"].startswith("lie"):
        m["figure_height_px"] = float(np.median(stand_h[(m["body"], m["elevation_deg"])]))
        m["lying"] = True
        n_lie += 1
    fh = m["figure_height_px"]
    L = 1.15 * fh * 1.1                          # reach of the shadow (screen px) incl. head
    S = z[aid + "/shadow"].astype(np.float32)
    H, W = S.shape
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    ax, ay = m["anchor_px"]
    t = np.clip(((xs + 0.5 - ax) * sx + (ys + 0.5 - ay) * sy) / L, 0, 1)
    fade = np.clip(1.0 - a.fade * t ** a.fade_power, 0.0, 1.0)
    z[aid + "/shadow"] = np.clip(S * fade * a.shadow_gain, 0, 1).astype(np.float16)
    m["shadow_finish"] = dict(fade=a.fade, power=a.fade_power, gain=a.shadow_gain, screen_dir=[sx, sy])
np.savez_compressed(out.with_suffix(".npz"), **z)
doc["atlas_hash"] = sha256_bytes(out.with_suffix(".npz").read_bytes())
doc["finish"] = "tools/make_aerial_atlas.py: airbrushed shadow fade; lying figures sized by standing height"
out.with_suffix(".json").write_text(json.dumps(doc, indent=1))
print("atlas", a.atlas_id, "assets", len(doc["assets"]), "lying", n_lie, "hash", doc["atlas_hash"])
