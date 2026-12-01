"""Export the desktop engine's motif atlases, presets, palettes and coverage lookups as compact
mobile assets for the Flutter app (mobile/crowd_art_mobile/assets/).

Run with the project's venv:   .venv/bin/python mobile/tools/export_assets.py

Read-only with respect to the desktop engine: it only reads assets_runtime/ and crowd_art/.

Per motif family it writes
  assets/motifs/<family>/figures.png   RGBA sheet of figure tiles (straight alpha)
  assets/motifs/<family>/shadows.png   RGBA sheet of ground-shadow tiles (opaque grey = opacity)
  assets/motifs/<family>/atlas.json    per asset: pose, body, heading, elevation, figure height,
                                       feet anchor, visual-mass offset, tile rectangles
  assets/styles/<family>.json          preset (+ mobile overlay), palette groups, coverage lookup

Figure tiles. The desktop compositor tints a sprite with a 5-colour palette C as
    premultiplied colour = sum_k Q_k C_k,   Q_k = shade * id_k * alpha
and composites it "over" the ground. On the GPU every figure is drawn as up to five quads in
one drawAtlas call (BlendMode.modulate with a per-quad colour):
    base      alpha = alpha,          grey = shade      tinted with the "top" colour
    overlays  alpha = id_k * alpha,   grey = shade      tinted with bottom / skin / hair / shoes
drawn in that order, so painter order between figures is preserved and the result equals the
desktop model up to antialiased part boundaries. grey stores sRGB(shade / SHADE_MAX); the app
multiplies colours by SHADE_MAX (shade reaches 1.25 for sunlit white, ALBEDO 0.8).

Shadow tiles are opaque: grey = shadow opacity, black elsewhere, at SHADOW_SCALE resolution
(shadows are soft); the app max-combines them (BlendMode.lighten) like the desktop compositor.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from crowd_art.style.palettes import FAMILY_GROUPS  # noqa: E402

APP = ROOT / "mobile/crowd_art_mobile"
OUT = APP / "assets"
SHADE_MAX = 1.25
TONE_GAMMA = float(sys.argv[sys.argv.index('--tone-gamma') + 1]) if '--tone-gamma' in sys.argv else round(1 / 1.14, 4)
EDGE_EXP = float(sys.argv[sys.argv.index('--edge-exp') + 1]) if '--edge-exp' in sys.argv else 1 / 2.2
SHADOW_SCALE = 0.5
GUTTER = 6           # transparent pixels between tiles (limits mip-level bleeding)
SHEET_W = 4096
ALPHA_EPS = 1.0 / 255

def _newest(*cands):
    """First existing candidate (desktop v2 butterfly / nail assets when rendered, else v1)."""
    for c in cands:
        if all((ROOT / p).exists() for p in c[1]):
            return c[0]
    return cands[-1][0]


FAMILIES = {
    "people": dict(atlas="people_atlas_v2", preset=None, lut="coverage_people_atlas_v2_v7.json", scale=1.0),
    "butterflies": _newest(
        (dict(atlas="butterflies_atlas_v2", preset="butterflies_v2_frozen.json", lut="coverage_butterflies_atlas_v2.json",
              scale=0.85), ["assets_runtime/butterflies_atlas_v2.json", "crowd_art/style/presets/butterflies_v2_frozen.json",
                            "crowd_art/style/calibration/coverage_butterflies_atlas_v2.json"]),
        (dict(atlas="butterflies_atlas_v2", preset="butterflies_v2_candidate.json", lut="coverage_butterflies_atlas_v2.json",
              scale=0.85), ["assets_runtime/butterflies_atlas_v2.json", "crowd_art/style/presets/butterflies_v2_candidate.json",
                            "crowd_art/style/calibration/coverage_butterflies_atlas_v2.json"]),
        (dict(atlas="butterflies_atlas_v1", preset="butterflies_v1.json", lut="coverage_butterflies_atlas_v1.json",
              scale=0.85), [])),
    "pin_nails": _newest(
        (dict(atlas="pin_nails_atlas_v2", preset="pin_nails_v2_frozen.json", lut="coverage_pin_nails_atlas_v2.json",
              scale=1.0), ["assets_runtime/pin_nails_atlas_v2.json", "crowd_art/style/presets/pin_nails_v2_frozen.json",
                           "crowd_art/style/calibration/coverage_pin_nails_atlas_v2.json"]),
        (dict(atlas="pin_nails_atlas_v2", preset="pin_nails_v2_candidate.json", lut="coverage_pin_nails_atlas_v2.json",
              scale=1.0), ["assets_runtime/pin_nails_atlas_v2.json", "crowd_art/style/presets/pin_nails_v2_candidate.json",
                           "crowd_art/style/calibration/coverage_pin_nails_atlas_v2.json"]),
        (dict(atlas="pin_nails_atlas_v1", preset="pin_nails_v1.json", lut="coverage_pin_nails_atlas_v1.json", scale=1.0), [])),
    # Stage 29: the aerial crowd (Craig Alan Populus manner): no coverage LUT (a drawing, not a tone match);
    # figures are small on the canvas, so the sheet is stored at 0.6 of the atlas resolution
    "aerial": dict(atlas="aerial_atlas_v1", preset="aerial_v5_frozen.json", lut=None, scale=0.6),
}


def lin_to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def resize(a, scale):
    if abs(scale - 1.0) < 1e-6:
        return a
    import cv2
    h, w = a.shape[:2]
    nh, nw = max(1, int(round(h * scale))), max(1, int(round(w * scale)))
    return cv2.resize(a, (nw, nh), interpolation=cv2.INTER_AREA)


def bbox(mask, pad=1):
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return None
    H, W = mask.shape
    return (max(0, xs.min() - pad), max(0, ys.min() - pad), min(W, xs.max() + 1 + pad), min(H, ys.max() + 1 + pad))


LO_LEVELS = [2, 4, 8, 16]


def _minify(rgba, f):
    """Box-minify a straight-alpha tile (grey = sRGB shade, alpha edge-encoded) by f in linear light."""
    h, w = rgba.shape[:2]
    H, W = -(-h // f) * f, -(-w // f) * f
    a8 = np.zeros((H, W), np.float64)
    g8 = np.zeros((H, W), np.float64)
    ae = rgba[..., 3] / 255.0
    a8[:h, :w] = 1.0 - np.power(np.clip(1.0 - ae, 0, 1), 1.0 / EDGE_EXP)     # undo the edge encoding
    gs = rgba[..., 0] / 255.0
    g8[:h, :w] = np.where(gs <= 0.04045, gs / 12.92, ((gs + 0.055) / 1.055) ** 2.4)
    pm = (g8 * a8).reshape(H // f, f, W // f, f).mean((1, 3))
    am = a8.reshape(H // f, f, W // f, f).mean((1, 3))
    gl = np.where(am > 1e-6, pm / np.maximum(am, 1e-6), 0.0)
    out = np.zeros((H // f, W // f, 4), np.uint8)
    g = np.round(lin_to_srgb(gl) * 255).astype(np.uint8)
    out[..., 0] = out[..., 1] = out[..., 2] = g
    out[..., 3] = np.round((1.0 - np.power(1.0 - am, EDGE_EXP)) * 255).astype(np.uint8)
    return out


class ShelfPacker:
    def __init__(self, width, gutter):
        self.W, self.g = width, gutter
        self.x = self.y = self.shelf_h = 0
        self.gutter = gutter

    def place(self, w, h):
        g = self.g
        if self.x + w + g > self.W:
            self.y += self.shelf_h + g
            self.x, self.shelf_h = 0, 0
        pos = (self.x + g, self.y + g)
        self.x += w + g
        self.shelf_h = max(self.shelf_h, h + g)
        return pos

    @property
    def height(self):
        return self.y + self.shelf_h + self.g


def export_family(name, cfg):
    meta = json.loads((ROOT / f"assets_runtime/{cfg['atlas']}.json").read_text())
    npz = np.load(ROOT / f"assets_runtime/{cfg['atlas']}.npz")
    s = cfg["scale"]
    tiles, shadows, assets = [], [], []
    for m in meta["assets"]:
        aid = m["asset_id"]
        Q = npz[aid + "/Q"].astype(np.float32)
        al = npz[aid + "/alpha"].astype(np.float32)
        sh = npz[aid + "/shadow"].astype(np.float32)
        # visual mass (alpha centroid) relative to the feet anchor, units of figure height (full res)
        ys, xs = np.mgrid[0:al.shape[0], 0:al.shape[1]]
        sa = al.sum()
        fh0 = m["figure_height_px"]
        mass = (((xs * al).sum() / sa + 0.5 - m["anchor_px"][0]) / fh0, ((ys * al).sum() / sa + 0.5 - m["anchor_px"][1]) / fh0)
        Qs = np.stack([resize(Q[..., k], s) for k in range(5)], -1)
        als = np.clip(resize(al, s), 0, 1)
        shade = Qs.sum(-1) / np.maximum(als, 1e-4)
        grey = lin_to_srgb(np.clip(shade / SHADE_MAX, 0, 1))
        idk = Qs / np.maximum(Qs.sum(-1, keepdims=True), 1e-6)
        part_alpha = [als] + [idk[..., k] * als for k in range(1, 5)]
        rec_tiles = []
        for k, pa in enumerate(part_alpha):
            b = bbox(pa > ALPHA_EPS)
            if b is None or (k > 0 and pa.max() < 8 / 255):
                rec_tiles.append(None)
                continue
            x0, y0, x1, y1 = b
            rgba = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
            g8 = np.round(grey[y0:y1, x0:x1] * 255).astype(np.uint8)
            rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = g8
            # GPU blending happens in sRGB space, which darkens every partly covered pixel of a figure
            # over the (lighter) paper; coverage a is stored as 1 - (1 - a)^EDGE_EXP so that an edge pixel
            # of a dark figure blends in sRGB about as it would in linear light (exact for black on paper
            # with EDGE_EXP = 1/2.2). Fully covered pixels are unchanged.
            a = np.clip(pa[y0:y1, x0:x1], 0, 1)
            a = 1.0 - np.power(1.0 - a, EDGE_EXP)
            rgba[..., 3] = np.round(a * 255).astype(np.uint8)
            rec_tiles.append(len(tiles))
            tiles.append(dict(img=rgba, off=(int(x0), int(y0))))
        shs = np.clip(resize(sh, s * SHADOW_SCALE), 0, 1)
        b = bbox(shs > ALPHA_EPS)
        if b is None:
            sh_tile = None
        else:
            x0, y0, x1, y1 = b
            rgba = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
            g8 = np.round(shs[y0:y1, x0:x1] * 255).astype(np.uint8)
            rgba[..., 0] = rgba[..., 1] = rgba[..., 2] = g8
            rgba[..., 3] = 255
            sh_tile = len(shadows)
            shadows.append(dict(img=rgba, off=(int(x0), int(y0))))
        assets.append(dict(id=aid, pose=m["pose"], body=m["body"], heading=float(m["heading_deg"]),
                           elev=float(m.get("elevation_deg", 55.0)), fh=fh0 * s,
                           anchor=[m["anchor_px"][0] * s, m["anchor_px"][1] * s], mass=[float(mass[0]), float(mass[1])],
                           _tiles=rec_tiles, _shadow=sh_tile))

    def pack(items, width, gutter, out_png):
        order = sorted(range(len(items)), key=lambda i: -items[i]["img"].shape[0])
        pk = ShelfPacker(width, gutter)
        pos = {}
        for i in order:
            h, w = items[i]["img"].shape[:2]
            pos[i] = tuple(int(v) for v in pk.place(w, h))
        H = int(np.ceil(pk.height / 4) * 4)
        sheet = np.zeros((H, width, 4), np.uint8)
        for i, (x, y) in pos.items():
            im = items[i]["img"]
            sheet[y:y + im.shape[0], x:x + im.shape[1]] = im
        Image.fromarray(sheet, "RGBA").save(out_png, optimize=True)
        return pos, (width, H)

    d = OUT / "motifs" / name
    d.mkdir(parents=True, exist_ok=True)
    tpos, tsize = pack(tiles, SHEET_W, GUTTER, d / "figures.png")
    sw = 2048
    spos, ssize = pack(shadows, sw, 3, d / "shadows.png")
    # Overview sheet: a mip chain of every tile (minified by 2, 4, 8, 16 in LINEAR light, premultiplied
    # box average) in one image, so small figures keep the desktop's average colour and do not alias
    # (GPU samplers may not mip-map, and mipmaps of sRGB-encoded texels darken shaded figures). The app
    # picks each figure's level from its on-screen size; one image keeps painter order exact.
    lo_items, lo_index = [], {}
    for ti, t in enumerate(tiles):
        for li, f in enumerate(LO_LEVELS):
            lo_index[(ti, li)] = len(lo_items)
            lo_items.append(dict(img=_minify(t["img"], f), off=t["off"]))
    lpos, lsize = pack(lo_items, 2048, 2, d / "figures_lo.png")
    for a in assets:
        a["_tiles_keep"] = list(a["_tiles"])
        a["tiles"] = [None if t is None else [tpos[t][0], tpos[t][1], tiles[t]["img"].shape[1], tiles[t]["img"].shape[0],
                                              tiles[t]["off"][0], tiles[t]["off"][1]] for t in a.pop("_tiles")]
        a["tiles_lo"] = [None if t is None else
                         [[lpos[lo_index[(t, li)]][0], lpos[lo_index[(t, li)]][1],
                           lo_items[lo_index[(t, li)]]["img"].shape[1], lo_items[lo_index[(t, li)]]["img"].shape[0]]
                          for li in range(len(LO_LEVELS))] for t in a["_tiles_keep"]]
        a.pop("_tiles_keep")
        t = a.pop("_shadow")
        a["shadow"] = None if t is None else [spos[t][0], spos[t][1], shadows[t]["img"].shape[1], shadows[t]["img"].shape[0],
                                              shadows[t]["off"][0], shadows[t]["off"][1]]
    doc = dict(family=name, source_atlas=meta["atlas_id"], source_atlas_hash=meta["atlas_hash"], scale=s,
               shade_max=SHADE_MAX, shadow_scale=SHADOW_SCALE, parts=["top", "bottom", "skin", "hair", "shoes"],
               figures_sheet=list(tsize), shadows_sheet=list(ssize), lo_levels=LO_LEVELS, figures_lo_sheet=list(lsize),
               tile_format="[x, y, w, h, offset_x, offset_y] (offset: tile origin in sprite px at this scale; "
                           "shadow offsets are in shadow-sheet px = sprite px * shadow_scale)",
               assets=assets)
    (d / "atlas.json").write_text(json.dumps(doc, separators=(",", ":"), default=lambda o: o.item()))
    print(f"{name}: {len(assets)} assets, {len(tiles)} figure tiles -> {tsize}, {len(shadows)} shadows -> {ssize}")


def people_preset():
    """Newest people preset: v8 frozen/candidate when the desktop has one, else v7 + the v8 overlay."""
    pd = ROOT / "crowd_art/style/presets"
    for f in ("people_v8_frozen.json", "people_v8_candidate.json"):
        if (pd / f).exists():
            return json.loads((pd / f).read_text()), f
    p = json.loads((pd / "people_v7_frozen.json").read_text())
    # the desktop v8 recipe (tools/make_v8_dev.py, 2026-11-17), applied here as an overlay
    R = p["regions"]
    R["skin_light"]["heights"] = [0.0048, 0.0085]
    R["face"]["heights"] = [0.0044, 0.0075]
    R["feature"]["heights"] = [0.0034, 0.0052]
    R["ink"]["heights"] = [0.0026, 0.0038]
    R["hair"]["heights"] = [0.0050, 0.0085]
    p["placement"]["group_assets"] = {"skin_light": "e55_", "warm_face": "e55_", "dark_warm": "e75_", "ink": "e75_",
                                      "hair": "e75_", "hair_light": "e75_", "*": "e55_"}
    p["placement"]["size_law"] = {"kind": "loguniform", "tail_p": 0.09, "tail_scale": [1.4, 2.1]}
    TM = {"sigma_L": 14.0, "cov": 0.75, "shade": 0.8, "parts": ["top", "bottom"]}
    for g in ("skin_light", "warm_face", "dark_warm"):
        p["palettes"]["groups"][g]["tone_match"] = TM
    mx = R["face"]["mixture"]
    mx["p"] = {"skin_light": [0.0, 0.0, 0.05, 0.3, 0.75, 1.0, 1.0], "warm_face": [0.2, 0.55, 0.8, 0.7, 0.25, 0.0, 0.0],
               "dark_warm": [0.6, 0.4, 0.15, 0.0, 0.0, 0.0, 0.0], "ink": [0.2, 0.05, 0.0, 0.0, 0.0, 0.0, 0.0]}
    p["preset_id"] = "people_v7_frozen+v8_overlay_mobile"
    return p, "people_v7_frozen.json + v8 overlay (tools/make_v8_dev.py recipe)"


def export_style(name, cfg):
    if name == "people":
        p, src = people_preset()
    else:
        src = cfg["preset"]
        p = json.loads((ROOT / "crowd_art/style/presets" / src).read_text())
    pal = p.get("palettes") or {}
    if (p.get("placement") or {}).get("engine") == "aerial":
        from crowd_art.sampling.aerial import aerial_groups
        groups = aerial_groups(None)
        groups["dark"] = groups["ink"]
        doc = dict(family="aerial", engine="aerial", preset_id=p["preset_id"], preset_source=src,
                   canvas=p["canvas"], background=p["background"], framing=p["framing"], light=p["light"],
                   regions=p.get("regions") or {}, placement=p["placement"], scatter=p.get("scatter") or {},
                   palettes=dict(groups=groups, accent_params=None), mobile=dict(tone_gamma=1.0, edge_exp=EDGE_EXP),
                   coverage=dict(lut_id=None, groups={}))
        d = OUT / "styles"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(json.dumps(doc, separators=(",", ":")))
        print(f"style {name}: {doc['preset_id']} ({src})")
        return
    groups = dict(pal.get("groups") or FAMILY_GROUPS[p["family"]])
    for g, v in FAMILY_GROUPS[p["family"]].items():      # family defaults for groups a preset does not embed
        groups.setdefault(g, v)
    groups.setdefault("skin_light", groups.get("warm_face"))
    groups.setdefault("ink", groups.get("hair") or groups.get("dark"))
    lut = json.loads((ROOT / "crowd_art/style/calibration" / cfg["lut"]).read_text())
    doc = dict(family=p["family"], preset_id=p["preset_id"], preset_source=src,
               canvas=p["canvas"], background=p["background"], framing=p["framing"], light=p["light"],
               regions=p["regions"], placement=p["placement"], scatter=p["scatter"],
               palettes=dict(groups=groups, accent_params=pal.get("accent_params")),
               mobile=dict(tone_gamma=TONE_GAMMA, edge_exp=EDGE_EXP,
                           note="GPU compositing blends in sRGB space, which darkens partly covered pixels; placement "
                                "looks up densities for T**tone_gamma (measured: GPU tone ~ desktop tone**1.14 at preview "
                                "scale, mobile/tools/render_dart_scene.py)"),
               coverage=dict(lut_id=lut.get("lut_id"), groups={g: dict(nu=c["nu"], T_rel=c["T_rel"])
                                                                for g, c in lut["groups"].items()}))
    d = OUT / "styles"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps(doc, separators=(",", ":")))
    print(f"style {name}: {doc['preset_id']} ({src})")


def export_paper(name, long_px=2048):
    """The desktop's procedural paper (compositor.paper), baked once per style as a JPEG."""
    from crowd_art.rendering.compositor import paper
    doc = json.loads((OUT / "styles" / f"{name}.json").read_text())
    a = doc["canvas"]["aspect"]
    ext = (a[0] / max(a), a[1] / max(a))
    W, H = int(round(ext[0] * long_px)), int(round(ext[1] * long_px))
    lin = paper(doc["background"], ext, long_px, (0, 0, W, H))
    srgb = np.round(lin_to_srgb(lin) * 255).astype(np.uint8)
    d = OUT / "paper"
    d.mkdir(parents=True, exist_ok=True)
    Image.fromarray(srgb, "RGB").save(d / f"{name}.jpg", quality=94, subsampling=0)


def copy_models():
    d = OUT / "models"
    d.mkdir(parents=True, exist_ok=True)
    src = ROOT / "assets_runtime/models/selfie_multiclass_256x256.tflite"
    shutil.copyfile(src, d / src.name)
    # Stage 29: MediaPipe face mesh (478 landmarks incl. irises, Apache-2.0) for the aerial style
    lm = ROOT / "assets_runtime/models/mediapipe_face_landmarks_detector.tflite"
    if lm.exists():
        shutil.copyfile(lm, d / "face_landmarks_detector.tflite")
    face = ROOT / "mobile/tools/models/blaze_face_short_range.tflite"
    if face.exists():
        shutil.copyfile(face, d / face.name)
    else:
        print("note: run mobile/tools/fetch_face_model.sh to fetch the BlazeFace detector")
    man = {}
    for f in sorted(d.iterdir()):
        if f.suffix == ".tflite":
            man[f.name] = dict(bytes=f.stat().st_size, sha256=hashlib.sha256(f.read_bytes()).hexdigest())
    (d / "manifest.json").write_text(json.dumps(man, indent=1))


def copy_samples():
    d = OUT / "samples"
    d.mkdir(parents=True, exist_ok=True)
    refs = ROOT / "references/People Motif Style"
    for i, pair in enumerate(["pair_01", "pair_02"]):
        im = Image.open(refs / pair / "input.jpg").convert("RGB")
        im.thumbnail((1400, 1400))
        im.save(d / f"sample_{i + 1}.jpg", quality=90)


if __name__ == "__main__":
    args = [a for i, a in enumerate(sys.argv[1:]) if not a.startswith('--') and not (i > 0 and sys.argv[i].startswith('--'))]
    only = args or list(FAMILIES)
    for name in only:
        export_style(name, FAMILIES[name])
        export_family(name, FAMILIES[name])
        export_paper(name)
    copy_models()
    copy_samples()
