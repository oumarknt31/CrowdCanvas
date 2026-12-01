"""Color management conventions.

Internal working space: linear-light Rec.709/sRGB primaries, float32 in [0, 1].
Files on disk (sources, atlas PNGs, exports) are sRGB-encoded 8/16-bit.
Alpha inside the renderer is premultiplied; atlas PNG files store straight alpha
and are converted exactly once at atlas load time.
"""
import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def srgb_to_linear(x):
    x = np.asarray(x, dtype=np.float32)
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x):
    x = np.clip(np.asarray(x, dtype=np.float32), 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055).astype(np.float32)


def srgb8_to_linear(rgb8):
    return srgb_to_linear(np.asarray(rgb8, dtype=np.float32) / 255.0)


def linear_to_srgb8(lin):
    return np.round(linear_to_srgb(lin) * 255.0).astype(np.uint8)


def luminance(lin_rgb):
    """Linear-light luminance Y of an (..., 3) linear RGB array."""
    return np.asarray(lin_rgb, dtype=np.float32) @ LUMA


def apply_gamma(y, gamma):
    """UI gamma convention: gamma > 1 brightens, < 1 darkens, 1 is identity.

    Y_gamma = clamp(Y, 0, 1) ** (1 / gamma)
    """
    if gamma <= 0:
        raise ValueError("gamma must be positive")
    return np.power(np.clip(y, 0.0, 1.0), 1.0 / gamma).astype(np.float32)
