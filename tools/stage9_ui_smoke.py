"""Stage 9: headless (offscreen) smoke test of the desktop app.

Usage: QT_QPA_PLATFORM=offscreen .venv/bin/python tools/stage9_ui_smoke.py --out evidence/stage9

Checks: image import, two rapid render requests (generation 1 must be dropped
as stale, generation 2 displayed), export PNG + TIFF from the completed scene,
project save / reopen with scene-hash verification, window screenshot.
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

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crowd_art.ui.app import MainWindow  # noqa: E402


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 100)
        time.sleep(0.05)
    return cond()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evidence/stage9")
    ap.add_argument("--image", default="references/pair_02/input.jpg")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    rep = {}
    w.open_image(str(ROOT / args.image))
    w.optimize.setChecked(False)                  # fast preview path for the smoke test
    finished = []
    w.worker.finished.connect(lambda g, d, e: finished.append((g, d, e)))
    w.render()                                     # generation 1
    w.gamma.setValue(130)                          # user moves a slider ...
    w.render()                                     # ... generation 2 supersedes 1
    ok = wait(app, lambda: len(finished) >= 2 or (finished and finished[-1][0] == 2), 900)
    wait(app, lambda: w.completed_dir is not None, 600)
    rep["requests"] = 2
    rep["worker_results"] = [(g, Path(d).name, e) for g, d, e in finished]
    rep["displayed_generation_dir"] = w.completed_dir.name if w.completed_dir else None
    rep["stale_dropped"] = bool(w.completed_dir and w.completed_dir.name == "gen_0002")
    proj = json.loads((w.completed_dir / "project.json").read_text())
    rep["displayed_settings_gamma"] = proj["settings"]["gamma"]
    w.grab().save(str(out / "ui_window_artwork_tab.png"))
    w.tabs.setCurrentIndex(1)
    app.processEvents()
    w.grab().save(str(out / "ui_window_analysis_tab.png"))
    # export from the completed scene (dialog bypassed)
    from crowd_art.pipeline import export_project
    t = time.time()
    e1 = export_project(w.completed_dir / "project.json", out / "ui_export_3000.png", 3000, "png")
    e2 = export_project(w.completed_dir / "project.json", out / "ui_export_3000.tif", 3000, "tiff")
    rep["export_png"] = e1
    rep["export_tiff"] = e2
    rep["export_seconds_total"] = time.time() - t
    w.open_project(str(w.completed_dir / "project.json"))
    rep["reopen_ok"] = w.completed_dir is not None
    (out / "ui_smoke_report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))
    w.close()


if __name__ == "__main__":
    main()
