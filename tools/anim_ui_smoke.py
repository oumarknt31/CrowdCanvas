"""Stage 14: headless (offscreen) smoke test of the app's Animation tab.

Usage: QT_QPA_PLATFORM=offscreen .venv/bin/python tools/anim_ui_smoke.py PROJECT_JSON --out evidence/stage14_animation

Checks: Animate prepares the motion plan and plays to the end; frames arrive in
time order; the last displayed frame equals the still artwork's scene render
(within 1 sRGB8 level); scrubbing while paused shows the requested time; the
MP4 export from the app finishes and has the expected frame count.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PySide6.QtCore import QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from crowd_art.ui.app import MainWindow  # noqa: E402


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.005)
    return cond()


def qimage_rgb(img):
    img = img.convertToFormat(img.Format.Format_RGB888)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return a[:, :3 * img.width()].reshape(img.height(), img.width(), 3).copy()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--out", default="evidence/stage14_animation")
    args = ap.parse_args()
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    w.open_project(str(Path(args.project).resolve()))
    rep = {}
    frames = []
    w.anim_worker.frame.connect(lambda g, t, img: frames.append((t, img)))
    t0 = time.time()
    w.anim_start(restart=True)
    rep["prepared"] = wait(app, lambda: w.anim_duration > 0, 120)
    rep["prepare_s"] = round(time.time() - t0, 2)
    rep["duration_s"] = w.anim_duration
    t1 = time.time()
    wait(app, lambda: not w.anim_playing and w.anim_t >= w.anim_duration, w.anim_duration + 60)
    wait(app, lambda: not w.anim_busy, 10)
    rep["playback_wall_s"] = round(time.time() - t1, 2)
    times = [t for t, _ in frames]
    rep["frames_shown"] = len(frames)
    rep["shown_fps"] = round(len(frames) / max(rep["playback_wall_s"], 1e-6), 1)
    rep["times_monotonic"] = bool(np.all(np.diff(times) >= 0))
    rep["ended_at_duration"] = abs(times[-1] - w.anim_duration) < 1e-6
    from crowd_art.pipeline import _checked_project
    from crowd_art.rendering.compositor import render_scene
    _, scene, preset, atlas = _checked_project(w.completed_dir / "project.json")
    still = render_scene(scene, preset, atlas, 1402)["srgb8"]
    last = qimage_rgb(frames[-1][1])
    d = np.abs(last.astype(int) - still.astype(int))
    rep["last_frame_vs_still"] = dict(max_diff=int(d.max()), frac_differing=float((d > 0).mean()))
    w.grab().save(str(out / "ui_animation_tab_end.png"))
    # scrub while paused
    n = len(frames)
    w.anim.slider.setValue(400)
    w.anim_scrub(400)
    wait(app, lambda: len(frames) > n and not w.anim_busy, 10)
    rep["scrub_to_t"] = round(frames[-1][0], 3)
    rep["scrub_ok"] = abs(frames[-1][0] - 0.4 * w.anim_duration) < 1e-6
    w.grab().save(str(out / "ui_animation_tab_scrub40.png"))
    # export through the app's worker (file dialog bypassed)
    done = []
    w.anim_worker.exported.connect(lambda m, e: done.append((m, e)))
    mp4 = out / "ui_export_animation.mp4"
    t2 = time.time()
    w.anim_export.emit(str(w.completed_dir / "project.json"), str(mp4), 900, w.anim_params())
    wait(app, lambda: bool(done), 600)
    rep["export"] = dict(message=done[0][0], error=done[0][1], wall_s=round(time.time() - t2, 1))
    probe = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                            "stream=codec_name,width,height,nb_read_frames,r_frame_rate", "-of", "json", str(mp4)],
                           capture_output=True, text=True)
    rep["export_probe"] = json.loads(probe.stdout)["streams"][0] if probe.returncode == 0 else probe.stderr
    (out / "ui_anim_smoke_report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))
    w.close()


if __name__ == "__main__":
    main()
