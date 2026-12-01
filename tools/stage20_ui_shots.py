"""Stage 20: offscreen screenshots of the redesigned desktop app, in light and dark theme.

Usage: QT_QPA_PLATFORM=offscreen .venv/bin/python tools/stage20_ui_shots.py --out evidence/stage20_ui
           [--project evidence/stage18_v8/v8_pair_01/project.json]
           [--photo "references/People Motif Style/pair_01/input.jpg"] [--skip-render] [--only NAME ...]

Drives the real MainWindow like a user (open, create, compare, select an area, play the film,
mockup, shortcuts sheet) and saves window grabs. The theme is forced per shot without
changing the user's saved appearance setting. The render-progress shots run a real render.
"""
import argparse
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QEventLoop, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crowd_art.ui import theme  # noqa: E402
from crowd_art.ui.app import MainWindow  # noqa: E402


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.01)
    return cond()


def settle(app, s=0.4):
    t0 = time.time()
    while time.time() - t0 < s:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.01)


def drag(app, view, pts_scene):
    vp = view.viewport()
    pts = [view.mapFromScene(QPointF(x, y)) for x, y in pts_scene]

    def ev(kind, p, b, bs):
        QApplication.sendEvent(vp, QMouseEvent(kind, QPointF(p), vp.mapToGlobal(QPointF(p)), b, bs, Qt.NoModifier))
    ev(QEvent.MouseButtonPress, pts[0], Qt.LeftButton, Qt.LeftButton)
    for a, b in zip(pts[:-1], pts[1:]):
        for k in range(1, 12):
            ev(QEvent.MouseMove, a + (b - a) * (k / 11), Qt.NoButton, Qt.LeftButton)
            app.processEvents()
    ev(QEvent.MouseButtonRelease, pts[-1], Qt.LeftButton, Qt.NoButton)
    app.processEvents()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="evidence/stage20_ui")
    ap.add_argument("--project", default="evidence/stage18_v8/v8_pair_01/project.json")
    ap.add_argument("--photo", default="references/People Motif Style/pair_01/input.jpg")
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--only", nargs="*", default=None)
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1440, 920)
    w.show()
    tm = theme.manager()
    shots = []

    def want(name):
        return a.only is None or any(name.startswith(o) for o in a.only)

    def shot(name, mode=None):
        if mode:
            tm.apply(force=mode)
            settle(app, 0.35)
        p = out / f"{name}.png"
        w.grab().save(str(p))
        shots.append(p.name)
        print(p.name, flush=True)

    for mode in ("light", "dark"):
        if want("01_empty"):
            shot(f"01_empty_{mode}", mode)
    tm.apply(force="light")
    if want("02") or want("03"):
        w.open_image(str(ROOT / a.photo))
        settle(app)
        if want("02"):
            shot("02_photo_light", "light")
        if not a.skip_render and want("03"):
            w.render()
            wait(app, lambda: w.render_ov.has_live and w.render_job["stage"] >= 2, 300)
            settle(app, 1.0)
            shot("03_rendering_light", "light")
            wait(app, lambda: "Pass 4" in w.render_ov.detail.text() or not w.rendering, 300)
            shot("03_rendering_dark", "dark")
            wait(app, lambda: not w.rendering, 900)
            settle(app, 1.0)
            shot("04_result_fresh_light", "light")
    w.open_project(str((ROOT / a.project).resolve()))
    settle(app, 1.0)
    if want("05"):
        shot("05_artwork_light", "light")
        shot("05_artwork_dark", "dark")
    if want("06"):
        w.cmp_btn.setChecked(True)
        w.view_art.set_split(0.46)
        settle(app)
        shot("06_compare_light", "light")
        shot("06_compare_dark", "dark")
        w.cmp_btn.setChecked(False)
    if want("07"):
        import json
        feats = json.loads((Path(w.completed_dir) / "analysis/analysis.json").read_text())["features"]
        ex, ey = feats["eye_right"][0] * 1402, feats["eye_right"][1] * 1402
        v = w.view_art
        v.resetTransform()
        v.scale(3.0, 3.0)
        v.centerOn(QPointF(ex, ey))
        w.sel_btn.setChecked(True)
        w.sel_brush.setValue(30)
        drag(app, v, [(ex - 30, ey), (ex + 30, ey + 4)])
        wait(app, lambda: v.detail.isVisible() and not w.detail_busy, 30)
        settle(app, 0.5)
        shot("07_correct_light", "light")
        shot("07_correct_dark", "dark")
        w.sel_btn.setChecked(False)
        w.clear_selection()
        v.fit()
    if want("08"):
        tm.apply(force="light")
        w.film_kind.setCurrentIndex(0)
        w.anim_start(restart=True)
        wait(app, lambda: w.anim_duration > 0, 120)
        wait(app, lambda: w.anim_t > 0.45 * w.anim_duration, 60)
        w.anim_pause()
        wait(app, lambda: not w.anim_busy, 10)
        settle(app, 0.4)
        shot("08_film_gather_light")
        shot("08_film_gather_dark", "dark")
        w.film_kind.setCurrentIndex(1)
        w.anim_start(restart=True)
        wait(app, lambda: w.anim_duration > 0, 120)
        wait(app, lambda: w.anim_t > 0.3 * w.anim_duration, 60)
        w.anim_pause()
        wait(app, lambda: not w.anim_busy, 10)
        settle(app, 0.4)
        shot("08_film_reveal_dark")
        shot("08_film_reveal_light", "light")
        w.film_kind.setCurrentIndex(0)
    if want("09"):
        tm.apply(force="light")
        w.mock_frame.setCurrentIndex(w.mock_frame.findData("oak"))
        w.mock_wall.setCurrentIndex(w.mock_wall.findData("sage"))
        w.show_mockup(switch=True)
        wait(app, lambda: not w.view_mock.item.pixmap().isNull(), 60)
        settle(app, 0.5)
        shot("09_mockup_light")
        w.mock_frame.setCurrentIndex(w.mock_frame.findData("black"))
        w.mock_wall.setCurrentIndex(w.mock_wall.findData("night"))
        n = w.mockup_id
        wait(app, lambda: w.mockup_id > n and not w.pill.spin.isVisible(), 60)
        settle(app, 0.8)
        shot("09_mockup_dark", "dark")
    if want("10"):
        w.tabs.setCurrentIndex(1)
        w.mask_section.set_expanded(True)
        settle(app)
        shot("10_masks_light", "light")
        w.mask_section.set_expanded(False)
    if want("11"):
        w.tabs.setCurrentIndex(2)
        w.show_shortcuts()
        settle(app, 0.5)
        shot("11_shortcuts_light", "light")
        shot("11_shortcuts_dark", "dark")
        w.sheet.hide()
    if want("12"):
        w.tabs.setCurrentIndex(2)
        w.caption_section.set_expanded(True)
        w.cap_text.setText("MAXWELL · 2026")
        w.legacy_btn.setChecked(True)
        settle(app)
        shot("12_caption_legacy_light", "light")
        w.cap_text.setText("")
        w.legacy_btn.setChecked(False)
        w.caption_section.set_expanded(False)
    if not a.skip_render and want("13"):
        # a quick draft in another style with a caption (Caption section -> settings["caption"])
        tm.apply(force="dark")
        w.open_image(str(ROOT / a.photo))
        w.set_style("pin_nails")
        w.optimize.setChecked(False)
        w.caption_section.set_expanded(True)
        w.cap_text.setText("MAXWELL · 2026")
        w.cap_pos.setCurrentIndex(w.cap_pos.findData("top"))
        w.render()
        wait(app, lambda: not w.rendering, 600)
        settle(app, 1.2)
        shot("13_caption_pin_nails_dark")
        w.optimize.setChecked(True)
    tm.apply()
    w.close()
    print(f"{len(shots)} screenshots in {out}")


if __name__ == "__main__":
    main()
