"""Gallery mockup: the finished artwork in a matted frame on a softly lit wall (for showing or selling).

Procedural and offline: a wall with a gentle light falloff and fine plaster grain, a drop shadow,
a moulded frame (black, oak, white or walnut) with a lit top edge and a bevelled passe-partout
(mat) with its inner shadow. Only the rendered artwork is placed inside; no photograph is involved.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

FRAMES = {
    "black": dict(base=(28, 27, 26), light=(70, 68, 66)),
    "oak": dict(base=(158, 118, 76), light=(204, 166, 118), grain=True),
    "walnut": dict(base=(88, 58, 40), light=(140, 100, 70), grain=True),
    "white": dict(base=(236, 234, 228), light=(252, 251, 248)),
}
WALLS = {"warm": (226, 220, 210), "grey": (206, 206, 204), "sage": (196, 204, 190), "night": (52, 54, 58)}


def mockup(art, frame="black", wall="warm", out_size=(2400, 1800), seed=3):
    """art: HxWx3 uint8 artwork. Returns an RGB uint8 image of the framed artwork on a wall."""
    W, H = out_size
    rng = np.random.default_rng(seed)
    F = FRAMES[frame]
    wc = np.array(WALLS[wall], np.float32)
    # wall: soft light from the upper left, fine plaster grain
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.hypot((xx - 0.35 * W) / W, (yy - 0.15 * H) / H)
    light = 1.06 - 0.22 * np.clip(d, 0, 1.4) ** 1.4
    grain = np.asarray(Image.fromarray((rng.normal(128, 30, (H // 2, W // 2))).clip(0, 255).astype(np.uint8))
                       .filter(ImageFilter.GaussianBlur(0.8)).resize((W, H), Image.BILINEAR), np.float32) / 128 - 1
    img = wc[None, None] * light[..., None] * (1 + 0.025 * grain[..., None])
    # framed piece geometry: artwork height 62 % of the image
    ah, aw = art.shape[:2]
    art_h = int(0.62 * H)
    art_w = int(round(art_h * aw / ah))
    mat = int(0.085 * art_h)
    fw = int(0.045 * art_h)
    ow, oh = art_w + 2 * (mat + fw), art_h + 2 * (mat + fw)
    x0, y0 = (W - ow) // 2, int(0.47 * H - oh / 2)
    # drop shadow (light from the upper left: shadow down-right)
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rectangle([x0 + 18, y0 + 30, x0 + ow + 18, y0 + oh + 30], fill=150)
    sh = np.asarray(sh.filter(ImageFilter.GaussianBlur(28)), np.float32) / 255
    img *= (1 - 0.55 * sh)[..., None]
    # frame moulding: base colour, lit top/left bevel, darker bottom/right, optional wood grain
    base, lit = np.array(F["base"], np.float32), np.array(F["light"], np.float32)
    fr = np.zeros((oh, ow, 3), np.float32) + base
    fy, fx = np.mgrid[0:oh, 0:ow].astype(np.float32)
    edge = np.minimum.reduce([fx, fy, ow - 1 - fx, oh - 1 - fy])
    t = np.clip(edge / max(fw, 1), 0, 1)
    top_left = (fy < fw) & (fy <= fx) & (fy <= ow - 1 - fx) | (fx < fw) & (fx < fy) & (fx < oh - 1 - fy)
    shade = np.where(top_left, 0.55 + 0.45 * np.sin(np.pi * t), 0.55 - 0.25 * np.sin(np.pi * t))
    fr = base + (lit - base) * shade[..., None]
    if F.get("grain"):
        g = rng.normal(0, 1, (oh, 1)) * 0.6 + rng.normal(0, 1, (1, ow)) * 0.6
        fr *= (1 + 0.05 * np.tanh(g))[..., None]
    # mat (passe-partout): warm white with a bevel and a faint inner shadow onto the artwork
    m0 = fw
    fr[m0:oh - m0, m0:ow - m0] = np.array([246, 244, 238], np.float32)
    bev = 6
    fr[m0 + mat - bev:m0 + mat, m0 + mat - bev:ow - m0 - mat + bev] = (252, 251, 247)
    fr[m0 + mat - bev:oh - m0 - mat + bev, m0 + mat - bev:m0 + mat] = (252, 251, 247)
    a = np.asarray(Image.fromarray(art).resize((art_w, art_h), Image.LANCZOS), np.float32)
    inner = np.ones((art_h, art_w), np.float32)
    for k in range(10):
        f = 1 - 0.035 * (10 - k) / 10
        inner[k, :] *= f
        inner[:, k] *= f
    fr[m0 + mat:m0 + mat + art_h, m0 + mat:m0 + mat + art_w] = a * inner[..., None]
    img[y0:y0 + oh, x0:x0 + ow] = fr
    # a hint of glass: very faint diagonal sheen over the glazed area
    gy, gx = np.mgrid[0:oh - 2 * fw, 0:ow - 2 * fw].astype(np.float32)
    sheen = 0.035 * np.clip(1 - np.abs((gx + gy) / (ow + oh) * 2.2 - 0.55) / 0.12, 0, 1)
    img[y0 + fw:y0 + oh - fw, x0 + fw:x0 + ow - fw] += 255 * sheen[..., None]
    return np.clip(img, 0, 255).astype(np.uint8)
