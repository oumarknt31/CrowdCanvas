"""App logo made with the renderer itself: a head-and-shoulders silhouette formed by miniature people on
paper, with a red tie. Usage: .venv/bin/python design/logo/make_logo.py OUT_DIR"""
import sys, json
from pathlib import Path
sys.path.insert(0, ".")
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from crowd_art.analysis.target import G, GROUPS
from crowd_art.assets.atlas import Atlas
from crowd_art.schemas import StylePreset
from crowd_art.sampling.placement import initialize_scene
from crowd_art.rendering.compositor import render_scene

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
R = 512
pr = StylePreset.load("crowd_art/style/presets/people_v8_frozen.json")
pr.canvas = dict(pr.canvas, aspect=[1, 1])
atlas = Atlas("assets_runtime/people_atlas_v2")


class LUT:
    def __init__(self, nu): self.nu = nu; self.curves = {g: None for g in GROUPS[1:]}; self.data = {"lut_id": "logo"}
    def nu_for(self, g, T): return np.full_like(T, self.nu, dtype=np.float32)


def bust_masks(variant):
    """(body, tie, halo) masks: a classic bust silhouette, centred."""
    im = Image.new("L", (R, R), 0); d = ImageDraw.Draw(im)
    cx = R / 2
    if variant == "bust":
        d.ellipse([cx - 92, 70, cx + 92, 300], fill=255)                       # head
        d.rectangle([cx - 48, 270, cx + 48, 340], fill=255)                    # neck
        d.pieslice([cx - 210, 300, cx + 210, 700], 180, 360, fill=255)          # shoulders
    elif variant == "round":
        d.ellipse([cx - 80, 92, cx + 80, 292], fill=255)
        d.rectangle([cx - 42, 270, cx + 42, 330], fill=255)
        d.pieslice([cx - 190, 310, cx + 190, 690], 180, 360, fill=255)
    body = np.asarray(im) > 127
    t = Image.new("L", (R, R), 0); d = ImageDraw.Draw(t)
    d.polygon([(cx - 16, 336), (cx + 16, 336), (cx + 28, 470), (cx, 505), (cx - 28, 470)], fill=255)
    d.polygon([(cx - 22, 318), (cx + 22, 318), (cx + 14, 340), (cx - 14, 340)], fill=255)
    tie = np.asarray(t) > 127
    # collar: light V either side of the tie
    c = Image.new("L", (R, R), 0); d = ImageDraw.Draw(c)
    d.polygon([(cx - 60, 318), (cx + 60, 318), (cx + 12, 420), (cx - 12, 420)], fill=255)
    shirt = (np.asarray(c) > 127) & ~tie
    return body & ~shirt & ~tie, tie, shirt


def target(body, tie, shirt, h):
    n = (R, R)
    group = np.zeros(n, np.int8)
    group[body] = G["dark"]; group[shirt] = G["light_garment"]; group[tie] = G["accent"]
    active = body | tie | shirt
    T = np.ones(n, np.float32); T[body] = 0.12; T[tie] = 0.3; T[shirt] = 0.85
    nu = np.full(n, np.nan, np.float32); nu[body] = 9.0; nu[tie] = 10.0; nu[shirt] = 2.0
    # soft edges: thin out at the silhouette border
    from scipy import ndimage as ndi
    dist = ndi.distance_transform_edt(active)
    nu = np.where(active, nu * np.clip(dist / 10.0, 0.25, 1.0), nu)
    return dict(T_rel=T, group=group, active=active, h_lo=np.full(n, h * 0.8, np.float32), h_hi=np.full(n, h * 1.25, np.float32),
                W=np.ones(n, np.float32), dispersal=np.ones(n, np.float32), silhouette=active, nu_fix=nu,
                raster_size=(R, R), accent_srgb8=[196, 36, 34], groups=GROUPS, blocked=None)


def make(variant, h, seed, scatter_n, bg):
    body, tie, shirt = bust_masks(variant)
    tg = target(body, tie, shirt, h)
    pr.scatter = dict(pr.scatter, near_density=0, far_density=0)
    sc = initialize_scene(tg, pr, atlas, LUT(9.0), dict(layout=seed, wardrobe=seed + 1, scatter=seed + 2), ext=(1, 1))
    # a few walkers around the bust, heading in (the crowd gathering)
    from crowd_art.sampling.placement import _make_obj, palette_groups, _palettes_for, _draw_assets
    rng = np.random.default_rng(seed + 9)
    pts = []
    while len(pts) < scatter_n:
        p = rng.uniform(0.04, 0.96, 2)
        if not body[min(R - 1, int(p[1] * R)), min(R - 1, int(p[0] * R))] and np.hypot(p[0] - 0.5, p[1] - 0.55) > 0.36:
            pts.append(p)
    groups = palette_groups(tg, "people", pr)
    grp = np.full(len(pts), G["fringe"], np.int8)
    pals = _palettes_for(grp, groups, rng)
    aids = _draw_assets(atlas, pr, ["fringe"] * len(pts), rng)
    n0 = len(sc.objects)
    for i, p in enumerate(pts):
        sc.objects.append(_make_obj(n0 + i + 1, aids[i], tuple(p), h * 1.5, "fringe", pals[i], atlas, "scatter", rng.random()))
    pr.background = dict(pr.background, paper_srgb8=bg)
    r = render_scene(sc, pr, atlas, 1024)
    return r["srgb8"]


variants = [("A_bust", "bust", 0.022, 11, 26, [239, 231, 221]),
            ("B_bust_fine", "bust", 0.016, 5, 34, [239, 231, 221]),
            ("C_round_warm", "round", 0.02, 21, 22, [236, 224, 206])]
for name, v, h, seed, ns, bg in variants:
    img = make(v, h, seed, ns, bg)
    Image.fromarray(img).save(OUT / f"logo_{name}_1024.png")
# preview sheet: each at 1024, 180, 60 and 29 px (home screen, settings), with iOS corner mask
tiles = []
for name, *_ in variants:
    im = Image.open(OUT / f"logo_{name}_1024.png").convert("RGB")
    row = Image.new("RGB", (1024 // 2 + 180 + 60 + 29 + 80, 512), (245, 245, 245))
    mask = Image.new("L", (1024, 1024), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, 1023, 1023], 230, fill=255)
    x = 0
    for s in (512, 180, 60, 29):
        t = im.resize((s, s), Image.LANCZOS); m = mask.resize((s, s), Image.LANCZOS)
        row.paste(t, (x, (512 - s) // 2), m); x += s + 20
    tiles.append(row)
sheet = Image.new("RGB", (tiles[0].size[0], 512 * len(tiles) + 20 * (len(tiles) - 1)), "white")
for i, t in enumerate(tiles): sheet.paste(t, (0, i * 532))
sheet.save(OUT / "logo_candidates.png")
