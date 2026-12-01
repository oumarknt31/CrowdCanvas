"""Stage 17: offscreen check of the app's "Correct an area" tool, driven like a user.

Usage: QT_QPA_PLATFORM=offscreen .venv/bin/python tools/correct_ui_smoke.py PROJECT_JSON --out evidence/stage17_corrections

Opens a saved project, zooms in on an eye, turns on Select area and drags the mouse in a
ring around the eye (real mouse events on the view; "Fill closed shapes" selects the inside),
picks "Adjust" with sharpness 1.6 and brightness 1.15, applies, then undoes and redoes from
the Edit menu. Checks:
  * the ring's inside is selected on release (closed-shape fill);
  * the painted selection equals the area the engine edits (same rasteriser);
  * the opened project is not modified (corrections go to a working copy);
  * the artwork changes only near the selected area;
  * undo restores the original artwork exactly, redo the corrected one;
  * a re-render of the same photo carries the correction in its settings.
Saves window screenshots: selection painted, after the correction.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crowd_art.ui.app import MainWindow  # noqa: E402


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.005)
    return cond()


def mouse(vp, kind, pos, button, buttons, mods=Qt.NoModifier):
    p = QPointF(pos)
    ev = QMouseEvent(kind, p, vp.mapToGlobal(p), button, buttons, mods)
    QApplication.sendEvent(vp, ev)


def drag(app, view, pts_scene):
    vp = view.viewport()
    pts = [view.mapFromScene(QPointF(x, y)) for x, y in pts_scene]
    mouse(vp, QEvent.MouseButtonPress, pts[0], Qt.LeftButton, Qt.LeftButton)
    for a, b in zip(pts[:-1], pts[1:]):
        for t in np.linspace(0, 1, 12)[1:]:
            mouse(vp, QEvent.MouseMove, a + (b - a) * float(t), Qt.NoButton, Qt.LeftButton)
            app.processEvents()
    mouse(vp, QEvent.MouseButtonRelease, pts[-1], Qt.LeftButton, Qt.NoButton)
    app.processEvents()


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def art(d):
    return np.asarray(Image.open(Path(d) / "artwork.png").convert("RGB")).astype(int)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--out", default="evidence/stage17_corrections")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    src = Path(a.project).resolve()
    src_hash = {f: sha(src.parent / f) for f in ("project.json", "artwork.png")}
    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    w.open_project(str(src))
    app.processEvents()
    v = w.view_art
    feats = json.loads((src.parent / "analysis/analysis.json").read_text())["features"]
    L = max(art(src.parent).shape[:2])
    ex, ey = (np.array(feats["eye_right"]) * L)
    v.resetTransform()
    v.scale(3.0, 3.0)
    v.centerOn(QPointF(ex, ey))
    app.processEvents()
    w.sel_btn.setChecked(True)
    w.sel_brush.setValue(30)                     # screen px -> 10 preview px at 3x
    ring = [(ex + 34 * np.cos(t), ey + 20 * np.sin(t)) for t in np.linspace(0, 2 * np.pi, 25)]
    drag(app, v, ring)
    wait(app, lambda: v.sel.isVisible(), 5)
    rep = dict(strokes=len(w.sel_strokes), selected_px=int(w.sel_mask.astype(bool).sum()),
               centre_selected=bool(w.sel_mask[int(ey), int(ex)]))
    from crowd_art.analysis.corrections import rasterize
    H, W = w.sel_mask.shape
    rep["selection_equals_engine_area"] = bool(np.array_equal(rasterize(w.sel_strokes, W, H), w.sel_mask > 0))
    w.grab().save(str(out / "ui_correct_1_selected.png"))
    # the original artwork as rendered from its saved scene (projects made before Stage 17 rendered
    # artwork.png from the unrounded in-memory scene, up to ~0.1 % of pixels different)
    from crowd_art.pipeline import _checked_project
    from crowd_art.rendering.compositor import render_scene
    proj, scene0, preset, atlas = _checked_project(src)
    before = render_scene(scene0, preset, atlas, proj["settings"].get("preview_long", 1402))["srgb8"].astype(int)
    w.fix_kind.setCurrentIndex(w.fix_kind.findData("adjust"))
    w.adj["sharpness"].setValue(1.6)
    w.adj["gamma"].setValue(1.15)
    app.processEvents()
    t0 = time.time()
    w.apply_correction()
    ok = wait(app, lambda: not w.edit_busy, 120)
    rep.update(applied=ok, seconds=round(time.time() - t0, 1), status=w.status.text(),
               working_copy=str(w.completed_dir), label=w.edit_lbl.text())
    after = art(w.completed_dir)
    from scipy import ndimage as ndi
    area = w.sel_mask > 0
    diff = np.abs(after - before).max(-1) > 0
    rep["changed_px_in_area"] = int(diff[area].sum())
    rep["changed_px_beyond_area_plus_20px"] = int(diff[~ndi.binary_dilation(area, iterations=20)].sum())
    wait(app, lambda: v.detail.isVisible() and not w.detail_busy, 30)
    w.grab().save(str(out / "ui_correct_2_after_detail.png"))
    w.sel_btn.setChecked(False)
    w.clear_selection()
    app.processEvents()
    w.grab().save(str(out / "ui_correct_3_after_no_selection.png"))
    w.act_undo.trigger()
    wait(app, lambda: not w.edit_busy, 60)
    rep["undo_restores_original"] = bool(np.array_equal(art(w.completed_dir), before))
    rep["label_after_undo"] = w.edit_lbl.text()
    w.act_redo.trigger()
    wait(app, lambda: not w.edit_busy, 60)
    rep["redo_restores_corrected"] = bool(np.array_equal(art(w.completed_dir), after))
    rep["rerender_keeps"] = [c["kind"] for c in w.current_corrections()]
    rep["opened_project_unchanged"] = all(sha(src.parent / f) == h for f, h in src_hash.items())
    # crop of the eye: before | after (preview pixels, 3x)
    m = 40
    y0, y1, x0, x1 = int(ey - m), int(ey + m), int(ex - 2 * m), int(ex + 2 * m)
    Image.fromarray(np.concatenate([before[y0:y1, x0:x1], np.full((y1 - y0, 4, 3), 255), after[y0:y1, x0:x1]], 1)
                    .astype(np.uint8)).resize((3 * (2 * (x1 - x0) + 4), 3 * (y1 - y0)), Image.NEAREST
                                              ).save(out / "ui_correct_eye_before_after_3x.png")
    (out / "ui_correct_smoke_report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    w.close()


if __name__ == "__main__":
    main()
