"""App logo v2: a side-profile portrait formed by miniature people on paper (cameo), made with the renderer."""
import sys
from pathlib import Path
sys.path.insert(0, ".")
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi
from crowd_art.analysis.target import G, GROUPS
from crowd_art.assets.atlas import Atlas
from crowd_art.schemas import StylePreset
from crowd_art.sampling.placement import initialize_scene, _make_obj, palette_groups, _palettes_for, _draw_assets
from crowd_art.rendering.compositor import render_scene

OUT = Path(sys.argv[1]); R = 512
pr = StylePreset.load("crowd_art/style/presets/people_v8_frozen.json")
pr.canvas = dict(pr.canvas, aspect=[1, 1]); pr.scatter = dict(pr.scatter, near_density=0, far_density=0)
atlas = Atlas("assets_runtime/people_atlas_v2")


class LUT:
    def __init__(self): self.curves = {g: None for g in GROUPS[1:]}; self.data = {"lut_id": "logo"}
    def nu_for(self, g, T): return np.full_like(T, 6.0, dtype=np.float32)


def spline(pts, n=24):
    P = np.array(pts, float); out = []
    for i in range(len(P)):
        p0, p1, p2, p3 = P[i - 1], P[i], P[(i + 1) % len(P)], P[(i + 2) % len(P)]
        for t in np.linspace(0, 1, n, endpoint=False):
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    return [tuple(q) for q in out]


def poly_mask(pts):
    im = Image.new("L", (R, R), 0); ImageDraw.Draw(im).polygon(spline(pts), fill=255); return np.asarray(im) > 127


# head facing right (refined)
head = [(212, 530), (214, 430), (176, 360), (160, 270), (182, 175), (246, 116), (316, 116), (350, 156), (356, 200),
        (360, 234), (378, 274), (384, 292), (374, 303), (362, 309), (370, 326), (362, 338), (366, 352), (356, 368),
        (352, 394), (330, 410), (306, 416), (300, 530)]
hair_poly = [(160, 270), (182, 175), (246, 116), (316, 116), (348, 150), (352, 176), (312, 166), (276, 176), (252, 214),
             (246, 262), (240, 318), (222, 356), (188, 366)]
prof = poly_mask(head)
hp = poly_mask(hair_poly)
hair = hp & prof
skin = prof & ~hair
yy, xx = np.mgrid[0:R, 0:R]
# almond eye with an upper lash line; a soft brow
d_eye = ((xx - 328) / 12.0) ** 2 + ((yy - 227) / 5.5) ** 2
white = (d_eye < 1) & skin
iris = (((xx - 332) / 4.2) ** 2 + ((yy - 227) / 4.6) ** 2 < 1) & white
eye = iris
lash = (np.abs(yy - (221.5 + 0.035 * (xx - 328) ** 2 / 10)) < 1.4) & (np.abs(xx - 328) < 14) & skin & ~white
brow = (np.abs(yy - (205 - 0.0025 * (xx - 322) ** 2 * 3)) < 2.2) & (np.abs(xx - 322) < 20) & skin
# ear: a thin C open toward the face
rr = np.hypot(xx - 262, (yy - 272) / 1.35)
ear = (np.abs(rr - 15) < 2.0) & skin & (xx < 270)
lips = (np.abs(yy - (338 + 0.06 * (xx - 352))) < 1.6) & (xx > 346) & (xx < 366) & skin
nostril = (((xx - 366) / 6.0) ** 2 + ((yy - 300) / 2.5) ** 2 < 1) & skin
jaw = (np.abs(np.hypot((xx - 300) / 1.0, (yy - 330) / 1.0) - 82) < 1.5) & skin & (yy > 340) & (xx < 300) & (xx > 240)
ink = (eye | lash | brow | ear | lips | nostril)
# shading: lit from the front-left (face side lighter), jaw and neck darker
shade = np.clip(0.55 + 0.0016 * (xx - 250) - 0.0012 * (yy - 260), 0.35, 0.85)
neck = skin & (yy > 400)


def target(h):
    n = (R, R); group = np.zeros(n, np.int8); T = np.ones(n, np.float32); nu = np.full(n, np.nan, np.float32)
    group[skin] = G["warm_face"]; T[skin] = shade[skin]; nu[skin] = 6.0 + 6.0 * (1 - shade[skin])
    light = skin & (shade > 0.7); group[light] = G["skin_light"]; nu[light] = 7.0
    group[neck] = G["dark_warm"]; T[neck] = 0.4; nu[neck] = 9.0
    group[hair] = G["hair"]; T[hair] = 0.1; nu[hair] = 11.0
    group[ink] = G["ink"]; T[ink] = 0.08; nu[ink] = 12.0
    group[white & ~ink] = G["skin_light"]; T[white & ~ink] = 0.97; nu[white & ~ink] = 0.6
    # a halo of hair figures thinning out around the crown (as in the portraits)
    dh = ndi.distance_transform_edt(~hair)
    halo = (dh > 0) & (dh < 30) & ~prof & (yy < 330) & (xx < 330)
    group[halo] = G["hair"]; T[halo] = 0.3; nu[halo] = 11.0 * (1 - dh[halo] / 30.0) ** 1.6
    active = skin | hair | halo
    nu = np.where(active & (yy > 440), nu * np.clip((520 - yy) / 80.0, 0.08, 1.0), nu)   # neck dissolves into the crowd
    hlo = np.full(n, h * 0.8, np.float32); hhi = np.full(n, h * 1.3, np.float32)
    hlo[ink] *= 0.5; hhi[ink] *= 0.5
    return dict(T_rel=T, group=group, active=active, h_lo=hlo, h_hi=hhi, W=np.where(ink, 4.0, 1.0).astype(np.float32),
                dispersal=np.ones(n, np.float32), silhouette=active, nu_fix=nu, raster_size=(R, R), accent_srgb8=None,
                groups=GROUPS, blocked=None)


def make(name, h, seed, n_walk, bg, red=4):
    tg = target(h)
    pr.background = dict(pr.background, paper_srgb8=bg)
    sc = initialize_scene(tg, pr, atlas, LUT(), dict(layout=seed, wardrobe=seed + 1, scatter=seed + 2), ext=(1, 1))
    rng = np.random.default_rng(seed + 9)
    pts = []
    while len(pts) < n_walk:
        p = rng.uniform(0.05, 0.95, 2)
        if np.hypot(p[0] - 0.5, p[1] - 0.5) > 0.4 or (not prof[int(p[1] * R), int(p[0] * R)] and p[0] > 0.78):
            if not prof[min(R - 1, int(p[1] * R)), min(R - 1, int(p[0] * R))]:
                pts.append(p)
    groups = palette_groups(tg, "people", pr)
    pals = _palettes_for(np.full(len(pts), G["fringe"], np.int8), groups, rng)
    for k in range(min(red, len(pts))):         # a few people in red, the signature accent
        pals[k, 0] = (np.array([0.55, 0.03, 0.03], np.float32))
    aids = _draw_assets(atlas, pr, ["fringe"] * len(pts), rng)
    n0 = len(sc.objects)
    for i, p in enumerate(pts):
        sc.objects.append(_make_obj(n0 + i + 1, aids[i], tuple(p), h * 1.6, "fringe", pals[i], atlas, "scatter", rng.random()))
    img = render_scene(sc, pr, atlas, 1024)["srgb8"]
    Image.fromarray(img).save(OUT / f"logo_{name}_1024.png")
    return img


names = [("F_profile_warm", 0.016, 12, 26, [236, 224, 206]), ("G_profile_warm", 0.015, 31, 28, [236, 224, 206]),
         ("H_profile_warm", 0.015, 47, 24, [236, 224, 206])]
for nm, h, sd, nw, bg in names:
    make(nm, h, sd, nw, bg)
mask = Image.new("L", (1024, 1024), 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, 1023, 1023], 230, fill=255)
tiles = []
for nm, *_ in names:
    im = Image.open(OUT / f"logo_{nm}_1024.png").convert("RGB")
    row = Image.new("RGB", (512 + 180 + 60 + 29 + 80, 512), (245, 245, 245)); x = 0
    for s in (512, 180, 60, 29):
        row.paste(im.resize((s, s), Image.LANCZOS), (x, (512 - s) // 2), mask.resize((s, s), Image.LANCZOS)); x += s + 20
    tiles.append(row)
sheet = Image.new("RGB", (tiles[0].size[0], 532 * len(tiles) - 20), "white")
for i, t in enumerate(tiles): sheet.paste(t, (0, i * 532))
sheet.save(OUT / "logo_candidates_profile.png")
