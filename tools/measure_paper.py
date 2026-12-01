"""Measure paper statistics of any crowd-art image with the Stage 0 method.

Usage: .venv/bin/python tools/measure_paper.py IMAGE [IMAGE ...]
"""
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy import ndimage as ndi

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from crowd_art.evaluation import reference_stats as rs  # noqa: E402


def paper_stats(rgb8):
    paper, _ = rs.corner_paper_estimate(rgb8)
    paper_m, _, _ = rs.classify_pixels(rgb8, paper)
    far = ~ndi.binary_dilation(~paper_m, iterations=6)
    g = cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY).astype(np.float32)
    m = paper_m.astype(np.float32)

    def nblur(s):   # normalised convolution: only paper pixels contribute
        return cv2.GaussianBlur(g * m, (0, 0), s) / np.maximum(cv2.GaussianBlur(m, (0, 0), s), 1e-3)
    b2, b24, b120 = nblur(2), nblur(24), nblur(120)
    fine = g - b2
    band = b2 - b24
    large = b24 - b120
    return dict(unmarked_median=np.median(rgb8[far], 0).tolist(), fine_std=float(fine[far].std()),
                mottle_2_24_std=float(band[far].std()), large_24_120_std=float(large[far].std()),
                unmarked_fraction=float(far.mean()))


if __name__ == "__main__":
    for p in sys.argv[1:]:
        s = paper_stats(np.asarray(Image.open(p).convert("RGB")))
        print(p, {k: (np.round(v, 2).tolist() if isinstance(v, list) else round(v, 3)) for k, v in s.items()})
