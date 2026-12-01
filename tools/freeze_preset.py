"""Freeze a fitted candidate preset: embed palettes, record hashes and evaluation thresholds.

Usage:
  .venv/bin/python tools/freeze_preset.py --candidate crowd_art/style/presets/people_v3_candidate.json \
      --out crowd_art/style/presets/people_v3_frozen.json --record evidence/stage7/FROZEN.json --note "..."

Thresholds are written BEFORE any Stage 8 evaluation of this version and are
never edited afterwards (a change requires a new preset version).
"""
import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crowd_art.assets.atlas import Atlas  # noqa: E402
from crowd_art.style.palettes import FAMILY_GROUPS  # noqa: E402

THRESHOLDS = {"foreground_tone_mae_sigma0.007_max": 0.05, "face_tone_mae_sigma0.007_max": 0.06,
              "paper_srgb8": [238, 230, 220], "paper_tolerance_srgb8": 4,
              "fringe_height": 0.0185, "fringe_height_rel_tol": 0.15,
              "shadow_angle_deg": 40.2, "shadow_angle_tol_deg": 5.0}
RATIONALE = {
    "tone": "ACCEPTANCE_PROTOCOL example foreground coarse tone error <=0.05, measured against our own stylised tone target T",
    "paper": "within 4 sRGB8 levels of the fitted paper median as rendered (corner median, includes scatter)",
    "fringe_height": "approved targets' isolated-figure median 0.0178-0.0189 of long edge, +-15% per protocol",
    "shadow": "protocol: median direction matches the PRESET (calibration renders 39.6-40.9 deg by the Stage 0 method); "
              "the approved targets measure 34-36 deg: a known ~5 deg style deviation, reported separately"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--record", default="evidence/stage7/FROZEN.json")
    ap.add_argument("--atlas", default="assets_runtime/people_atlas_v1")
    ap.add_argument("--lut", default="crowd_art/style/calibration/coverage_people_atlas_v1.json")
    ap.add_argument("--note", default="")
    ap.add_argument("--keep-palettes", action="store_true",
                    help="keep the candidate's own embedded palettes (v5+) instead of embedding the code defaults")
    a = ap.parse_args()
    d = json.loads((ROOT / a.candidate).read_text())
    vid = Path(a.out).stem
    d["preset_id"] = vid
    d["status"] = f"FROZEN_CANDIDATE {datetime.date.today()}: fitted on 2 related calibration pairs; not validated; no accuracy claim"
    if a.keep_palettes:
        d["palettes"] = dict(d["palettes"], embedded=True)
    else:
        d["palettes"] = {"groups": FAMILY_GROUPS[d["family"]], "accent_rule": "accent_group(source garment median colour)",
                         "embedded": True}
    d["notes"] = a.note or d.get("notes", "")
    (ROOT / a.out).write_text(json.dumps(d, indent=2))
    atlas = Atlas(ROOT / a.atlas)
    rec = dict(frozen_at=datetime.datetime.now().isoformat(timespec="seconds"), preset=a.out,
               preset_file_sha256=sha(ROOT / a.out), atlas=a.atlas, atlas_hash=atlas.atlas_hash, lut=a.lut,
               lut_file_sha256=sha(ROOT / a.lut), seed=104729, workflow="fully automatic (no manual mask/framing edits)",
               thresholds=THRESHOLDS, threshold_rationale=RATIONALE,
               human_review="not available overnight; agent visual notes are not independent review")
    (ROOT / a.record).write_text(json.dumps(rec, indent=2))
    print(json.dumps({k: rec[k] for k in ("preset", "preset_file_sha256", "atlas_hash", "lut_file_sha256")}, indent=1))


if __name__ == "__main__":
    main()
