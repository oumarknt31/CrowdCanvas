"""Source image import: EXIF orientation, alpha, hashing, safe export."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from ..schemas import sha256_file


def load_source(path):
    """Return dict(rgb8, alpha, orientation, sha256, size) with EXIF orientation applied.

    Alpha (if present) is returned separately; transparent pixels are treated
    as background by analysis. The RGB under transparent pixels is not used.
    """
    path = Path(path)
    im = Image.open(path)
    try:
        orientation = int(im.getexif().get(0x0112, 1))
    except Exception:
        orientation = 1
    im = ImageOps.exif_transpose(im)
    alpha = None
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        a = np.asarray(im)[..., 3].astype(np.float32) / 255.0
        if a.min() < 1.0:
            alpha = a
        rgb8 = np.asarray(im)[..., :3].copy()
    else:
        rgb8 = np.asarray(im.convert("RGB")).copy()
    return dict(rgb8=rgb8, alpha=alpha, orientation=orientation, sha256=sha256_file(path),
                size=(rgb8.shape[1], rgb8.shape[0]), path=str(path))


def save_png(rgb8, path, dpi=300):
    Image.fromarray(rgb8).save(path, dpi=(dpi, dpi), optimize=False)


def save_tiff(rgb8, path, dpi=300):
    Image.fromarray(rgb8).save(path, dpi=(dpi, dpi), compression="tiff_lzw")
