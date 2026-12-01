"""Offline crowd-art renderer.

Headless core: analysis -> tone target -> placement -> render-based optimization
-> compositing. The renderer consumes only a PlacementScene, an atlas of
pre-rendered miniature motifs, and the shared paper background of a StylePreset.
It never receives the source photograph or a reference target.
"""
from pathlib import Path

__version__ = "0.2.0"
SCHEMA_VERSION = 1
PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
