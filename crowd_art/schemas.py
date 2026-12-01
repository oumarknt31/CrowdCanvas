"""Versioned data contracts (schema_version 1).

Coordinate system ("canvas units"):
  * The canvas longest edge is 1.0. A 4:5 portrait canvas spans x in [0, 0.8],
    y in [0, 1.0]; y increases downward (image convention).
  * MotifInstance.anchor_xy is the projected feet point on the common ground
    plane, NOT the sprite center.
  * MotifInstance.projected_height is the projected figure height (head top to
    feet) in canvas units. Scene geometry never depends on output pixels.

Color: linear-light sRGB primaries internally, premultiplied alpha in the
renderer, sRGB-encoded straight alpha on disk (see crowd_art.color).
"""
from __future__ import annotations

import hashlib
import json
import copy
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

import numpy as np

from . import SCHEMA_VERSION


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def hash_json(obj) -> str:
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


# ---------------------------------------------------------------- style ----

@dataclass
class StylePreset:
    """Shared, versioned style. Global for every input; never refit per photo."""
    preset_id: str
    status: str
    family: str                      # "people" | "butterflies" | "pin_nails"
    atlas_id: str
    canvas: dict
    background: dict
    framing: dict
    light: dict
    regions: dict                    # per-region size / palette / tone-curve params
    palettes: dict
    placement: dict
    optimization: dict
    scatter: dict
    accent: dict
    calibration: dict = field(default_factory=dict)
    notes: str = ""
    schema_version: int = SCHEMA_VERSION

    @classmethod
    def load(cls, path) -> "StylePreset":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})

    def to_dict(self) -> dict:
        return asdict(self)

    def content_hash(self) -> str:
        return hash_json(self.to_dict())

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")


# ---------------------------------------------------------------- atlas ----

@dataclass
class AtlasAsset:
    """One pre-rendered motif (a model in one world heading) in an atlas.

    Pixel fields refer to the asset's own sprite raster. ``anchor_px`` is the
    projected feet point. ``px_per_height`` converts projected figure height
    (head top to feet, in sprite pixels) to scene units.
    """
    asset_id: str
    family: str
    model_id: str                    # pose + body + wardrobe-cut identity
    pose: str
    body: str
    heading_deg: float               # world-space yaw, rotated before render
    sprite_size: tuple               # (h, w) pixels
    anchor_px: tuple                 # (x, y) pixels in sprite
    figure_height_px: float          # projected head-top-to-feet height
    bbox_px: tuple                   # (x0, y0, x1, y1) alpha bbox
    footprint_radius_px: float       # approx ground footprint radius (screen)
    channels: list                   # e.g. ["shade", "alpha", "id_top", ...]
    color_space: str = "srgb_encoded_png_straight_alpha_on_disk; linear_premultiplied_in_memory"
    camera_version: str = ""
    light_version: str = ""
    asset_version: str = ""


# ---------------------------------------------------------------- scene ----

@dataclass
class MotifInstance:
    instance_id: int
    asset_id: str
    anchor_xy: tuple                 # canvas units, feet point
    projected_height: float          # canvas units
    palette: dict                    # part -> linear RGB triple
    palette_group: str
    layer: str                       # "foreground" | "scatter"
    depth_key: float                 # painter order (larger = nearer = later)


@dataclass
class PlacementScene:
    scene_id: str
    frame_aspect: tuple              # (w, h) e.g. (4, 5)
    style_id: str
    style_hash: str
    atlas_hash: str
    source_hash: str                 # metadata only, never a render texture
    seeds: dict
    objects: list                    # list[MotifInstance]
    provenance: dict = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION

    @property
    def extent(self):
        w, h = self.frame_aspect
        m = max(w, h)
        return w / m, h / m

    def to_dict(self) -> dict:
        # Same result as dataclasses.asdict + quantisation, built directly: asdict deep-copies
        # every value of 20k-50k figures and took several seconds per call.
        d = {}
        for f in fields(self):
            if f.name != "objects":
                d[f.name] = copy.deepcopy(getattr(self, f.name))
                continue
            # Quantize to 1e-7 canvas units (~0.0006 px at 6400 px) for canonical form.
            d["objects"] = [dict(instance_id=o.instance_id, asset_id=o.asset_id,
                                 anchor_xy=[round(float(v), 7) for v in o.anchor_xy],
                                 projected_height=round(float(o.projected_height), 7),
                                 palette={k: [round(float(c), 5) for c in v] for k, v in o.palette.items()},
                                 palette_group=o.palette_group, layer=o.layer, depth_key=round(float(o.depth_key), 7))
                            for o in self.objects]
        return d

    def canonical_hash(self) -> str:
        return hash_json(self.to_dict())

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_dict()), encoding="utf-8")

    @classmethod
    def from_dict(cls, d) -> "PlacementScene":
        objs = [MotifInstance(**o) for o in d["objects"]]
        d = dict(d)
        d["objects"] = objs
        d["frame_aspect"] = tuple(d["frame_aspect"])
        return cls(**d)

    @classmethod
    def load(cls, path) -> "PlacementScene":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    # Vectorized views used by the renderer/optimizer.
    def arrays(self):
        n = len(self.objects)
        xy = np.array([o.anchor_xy for o in self.objects], dtype=np.float64).reshape(n, 2)
        h = np.array([o.projected_height for o in self.objects], dtype=np.float64)
        return xy, h


# ------------------------------------------------------------- analysis ----

@dataclass
class SourceAnalysis:
    """Per-photo content analysis. Arrays live in a sidecar .npz.

    Every field here is input-dependent content, never shared style.
    ``fields`` names arrays in canvas raster space at ``analysis_size``.
    """
    source_path: str
    source_hash: str
    source_size: tuple               # (w, h) after EXIF orientation
    exif_orientation: int
    mode: str                        # "portrait" | "general"
    framing: dict                    # source->canvas similarity transform
    analysis_size: tuple             # (w, h) of field rasters
    masks_provenance: dict           # region -> "estimated" | "checked:<who>" | "unavailable"
    features: dict                   # named points in canvas units with provenance
    detector_versions: dict
    fields: list
    settings: dict
    schema_version: int = SCHEMA_VERSION


# ----------------------------------------------------------------- jobs ----

@dataclass
class RenderJob:
    job_id: str
    generation: int                  # monotonically increasing; stale results are dropped
    scene_hash: str
    style_hash: str
    output_size: tuple               # (w, h) pixels
    tile_size: int
    debug_passes: list
    output_path: str = ""
    format: str = "png"
    dpi: int = 300


@dataclass
class EvaluationReport:
    report_id: str
    protocol_version: str
    input_id: str
    split: str                       # "calibration" | "development" | "heldout"
    preset_id: str
    preset_hash: str
    scene_hash: str
    metrics: dict                    # per-region / per-scale numbers, no "accuracy %"
    technical_checks: dict           # pass/fail with evidence
    human_review: dict               # rubric scores or "NOT_REVIEWED"
    failures: list
    timing_s: dict
    peak_memory_mb: float
    notes: str = ""
    accuracy_percentage: Any = None  # intentionally always None
    schema_version: int = SCHEMA_VERSION

    def save(self, path):
        Path(path).write_text(json.dumps(asdict(self), indent=2, default=float), encoding="utf-8")
