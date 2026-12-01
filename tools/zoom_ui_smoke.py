"""Stage 15: offscreen check of the Artwork tab's sharp zoom.

Usage: QT_QPA_PLATFORM=offscreen .venv/bin/python tools/zoom_ui_smoke.py PROJECT_JSON --out evidence/stage15_people_figures

Zooms the artwork view to 4x on the face, waits for the detail render, and saves the
window before (magnified preview) and after (detail overlay). Checks that the overlay
covers the visible area and equals a direct render of that region from the scene.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PySide6.QtCore import QEventLoop, QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crowd_art.ui.app import MainWindow  # noqa: E402


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.005)
    return cond()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--out", default="evidence/stage15_people_figures")
    ap.add_argument("--zoom", type=float, default=4.0)
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    w.open_project(str(Path(a.project).resolve()))
    v = w.view_art
    got = []
    w.detail_worker.done.connect(lambda rid, img, x0, y0, f: got.append((rid, img, x0, y0, f, time.time())))
    app.processEvents()
    v.resetTransform()
    v.scale(a.zoom, a.zoom)
    v.centerOn(QPointF(560, 600))                  # face / eyes
    v.detail.hide()
    app.processEvents()
    w.grab().save(str(out / "ui_zoom4x_preview_only.png"))
    t0 = time.time()
    v.schedule_detail()
    ok = wait(app, lambda: v.detail.isVisible() and not w.detail_busy, 60)
    rep = dict(detail_shown=ok, seconds=round(time.time() - t0, 2), requests=len(got))
    w.grab().save(str(out / "ui_zoom4x_sharp.png"))
    rid, img, x0, y0, f, _ = got[-1]
    vis = v.mapToScene(v.viewport().rect()).boundingRect()
    rep.update(detail_px=[img.width(), img.height()], factor=f,
               covers_view=bool(x0 / f <= vis.left() + 1 and y0 / f <= vis.top() + 1 and
                                (x0 + img.width()) / f >= min(vis.right(), 1122) - 1 and
                                (y0 + img.height()) / f >= min(vis.bottom(), 1402) - 1))
    # the overlay equals a direct render of the same region
    from crowd_art.pipeline import _checked_project
    from crowd_art.rendering.compositor import ViewRenderer, render_scene, linear_to_srgb
    _, scene, preset, atlas = _checked_project(w.completed_dir / "project.json")
    ref = ViewRenderer(scene, preset, atlas).render_srgb8(1402 * f, (x0, y0, x0 + img.width(), y0 + img.height()))
    q = img.convertToFormat(img.Format.Format_RGB888)
    arr = np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine())[:, :3 * q.width()].reshape(q.height(), q.width(), 3)
    rep["overlay_vs_direct_max_level_diff"] = int(np.abs(arr.astype(int) - ref.astype(int)).max())
    v.fit()
    rep["overlay_hidden_when_fit"] = wait(app, lambda: not v.detail.isVisible(), 5)
    (out / "ui_zoom_smoke_report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    w.close()


if __name__ == "__main__":
    main()
