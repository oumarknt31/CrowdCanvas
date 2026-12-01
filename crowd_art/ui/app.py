"""PySide6 desktop application (offline). Thin adapter over crowd_art.pipeline.

Run:  .venv/bin/python -m crowd_art.ui.app [image | project.json]

Layout (Stage 20, docs/STAGE_20_UI.md): a header with the view switcher (Photo · Masks ·
Artwork · Animation), a left panel to make the portrait (photo, style cards, tone, finish, masks,
and the primary "Create portrait" button), the canvas in the middle (a gallery wall with a
floating zoom bar, the empty state, the rendering overlay and the session strip below), a
right panel to work with the result (wall label, area corrections, animation, export), and a
status bar with style, figure count, time and zoom. Light and dark themes follow macOS.

Job model: every render request snapshots (source, annotations, settings,
style) into an immutable dict with a monotonically increasing generation id.
A worker thread runs the pipeline into its own job directory. Results whose
generation is not the latest are discarded, so a slow old job can never
overwrite a newer slider result. Export always renders the scene of the
completed project being displayed (never regenerates it).

Sharp zoom: the Artwork view shows a preview raster; when zoomed in it asks a
detail thread to render just the visible area from the saved scene at screen
resolution (first at 1x, then at the display's pixel ratio), and lays it over the
preview. The figures stay crisp people at any zoom instead of magnified pixels.

Animation tab: either "Gather" (the motifs of the displayed scene start scattered and walk /
flutter / drop into place, crowd_art.rendering.animation.Assembly) or "Reveal" (the camera
opens on the eyes and pulls back, animation.Reveal). A second worker thread prepares the
film and renders frames on request; the UI asks for the frame at the current playback time
whenever the previous one has arrived, so slow machines drop frames instead of falling
behind. MP4 export runs on the same thread.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QObject, QRectF, QSize, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QActionGroup, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QFileDialog, QFrame, QGraphicsView, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import PROJECT_ROOT
from ..cli.__main__ import STYLES
from . import icons, theme
from .theme import color
from .views import AnimPanel, ZoomView, to_qimage  # noqa: F401  (re-exported for tools and tests)
from .widgets import (BusyPill, ChoiceGroup, EmptyState, FloatingBar, Overlay, RenderOverlay, Section, SessionStrip,
                      ShortcutSheet, StyleCard, Thumb, ValueSlider, field, hairline, label, retint, row, tool_button)

ASSETS = Path(__file__).resolve().parent / "assets"
SAMPLE_PHOTO = PROJECT_ROOT / "references/People Motif Style/pair_01/input.jpg"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp")

# name, version line, one-sentence description
STYLE_INFO = {
    "people": ("People", "v8 · default", "Tiny standing people, each one dressed and lit, gather into the portrait."),
    "butterflies": ("Butterflies", "v2", "A swarm of painted wings: warm wings build the skin, dark ones the hair."),
    "pin_nails": ("Pin nails", "v2", "Polished nail heads catch a single light, like a pin-art relief."),
    "aerial": ("Aerial crowd", "v5 · new", "Seen from high above, a crowd of walkers draws the portrait like a stipple "
               "drawing: only the darks and contours are peopled, the rest is open ground."),
    "people_v7": ("People v7", "tonal mixture", "Compact figures mixed light and dark by tone (Stage 16)."),
    "people_v6": ("People v6", "standing figures", "All standing figures with larger subject sizes (Stage 15)."),
    "people_v5_1": ("People v5.1", "compact figures", "Compact figures with a photo-edge fade (Stage 13)."),
    "butterflies_v1": ("Butterflies v1", "first wings", "The first butterfly set (Stage 10)."),
    "pin_nails_v1": ("Pin nails v1", "first nails", "The first pin-nail set (Stage 10)."),
}
MAIN_STYLES = ("people", "butterflies", "pin_nails", "aerial")
LEGACY_STYLES = ("people_v7", "people_v6", "people_v5_1", "butterflies_v1", "pin_nails_v1")

FILM_TIPS = {
    "gather": "The motifs start scattered and travel to their places until the portrait forms.",
    "reveal": "The camera opens close on the eyes, motif by motif, and pulls back to the whole portrait.",
}
MOTIONS = (("auto", "Natural for the style", "People walk in, butterflies flutter in, nail heads drop in"),
           ("walk", "Walk in", "Figures walk to their places (people styles)"),
           ("flutter", "Flutter in", "Wavy flight from just outside the frame, wings beating"),
           ("drop", "Drop in", "Fall from above and land with a small bounce"),
           ("glide", "Glide in", "Slide smoothly to their places"))
ORDERS = (("random", "Random", "Figures arrive in no particular order"),
          ("center_out", "Centre first", "The middle of the picture forms first"),
          ("outside_in", "Edges first", "The edges form first, the face last"),
          ("top_down", "Top to bottom", "The picture forms from the top down"))


def _preset_iterations(preset_path):
    try:
        d = json.loads(Path(preset_path).read_text())
        for v in d.values():
            if isinstance(v, dict) and isinstance(v.get("iterations"), int):
                return v["iterations"]
    except Exception:
        pass
    return 12


def _fmt_secs(s):
    s = int(round(s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


class ElidedLabel(QLabel):
    """A one-line label that elides long text on screen; text() stays complete."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)

    def setText(self, t):
        super().setText(t)
        self.setToolTip(t if len(t) > 60 else "")

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        fm = self.fontMetrics()
        r = self.contentsRect()
        p.drawText(r, int(Qt.AlignLeft | Qt.AlignVCenter), fm.elidedText(self.text(), Qt.ElideRight, r.width()))
        p.end()


class Worker(QObject):
    finished = Signal(int, str, str)               # generation, job_dir, error
    progress = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.cancel_event = threading.Event()

    @Slot(dict)
    def run(self, job):
        from ..pipeline import run_project
        gen = job["generation"]
        self.cancel_event.clear()
        try:
            st = STYLES[job["settings"]["style"]]
            run_project(job["source"], job["dir"], job["settings"], str(PROJECT_ROOT / st["preset"]),
                        str(PROJECT_ROOT / st["atlas"]), str(PROJECT_ROOT / st["lut"]), job.get("annotations"),
                        log=lambda m: self.progress.emit(gen, m), cancel=self.cancel_event.is_set)
            self.finished.emit(gen, job["dir"], "")
        except Exception as ex:  # surfaced in the UI, never silently swallowed
            self.finished.emit(gen, job["dir"], f"{type(ex).__name__}: {ex}")


class DetailWorker(QObject):
    """Renders the visible part of the artwork from the saved scene at screen resolution.
    Also renders the small live preview of the first layout while a portrait is being made."""
    done = Signal(int, QImage, int, int, float)    # request id, image, detail x0, y0, detail px per image px
    preview_done = Signal(int, QImage)             # generation, preview of scene_init.json

    def __init__(self):
        super().__init__()
        self.key = None
        self.vr = None
        self.lut = None

    @Slot(int, str, float, float, float, float, float)
    def render(self, rid, project, f, x0, y0, x1, y1):
        from ..pipeline import _checked_project
        from ..rendering.compositor import ViewRenderer, output_size
        from ..rendering.fastkernel import HAVE_NUMBA, srgb8_lut, to_srgb8
        try:
            key = (project, Path(project).stat().st_mtime_ns)     # a correction rewrites project.json
            if self.key != key:
                proj, scene, preset, atlas = _checked_project(project)
                self.vr, self.key = ViewRenderer(scene, preset, atlas), key
                self.preview_long = proj["settings"].get("preview_long", 1402)
                self.lut = srgb8_lut()
            L = self.preview_long * f
            W, H = output_size(self.vr.scene, L)
            px0, py0 = max(0, int(math.floor(x0 * f))), max(0, int(math.floor(y0 * f)))
            px1, py1 = min(W, int(math.ceil(x1 * f))), min(H, int(math.ceil(y1 * f)))
            # the numpy renderer is too slow for interactive zoom: without numba the preview stays as is
            if HAVE_NUMBA and px1 > px0 and py1 > py0:
                img = to_srgb8(self.vr.region(L, (px0, py0, px1, py1))["rgb"], self.lut)
                self.done.emit(rid, to_qimage(img), px0, py0, f)
                return
        except Exception:                           # zoom detail is a convenience; the preview stays visible
            import traceback
            traceback.print_exc()
        self.done.emit(rid, QImage(), 0, 0, f)      # always answer, so the window can send the next request

    @Slot(int, str, str, str)
    def preview(self, gen, scene_path, preset_path, atlas_path):
        try:
            from ..pipeline import load_atlas
            from ..rendering.compositor import render_scene
            from ..schemas import PlacementScene, StylePreset
            scene = PlacementScene.load(scene_path)
            r = render_scene(scene, StylePreset.load(preset_path), load_atlas(atlas_path), 560)
            self.preview_done.emit(gen, to_qimage(r["srgb8"]))
        except Exception:                           # the live preview is decoration; the render goes on
            pass


class EditWorker(QObject):
    """Applies, undoes and redoes area corrections of the displayed project (crowd_art.editing)."""
    done = Signal(str, str, dict, str)             # action, project.json, summary, error
    progress = Signal(str)

    def __init__(self):
        super().__init__()
        self.cancel_event = threading.Event()

    @Slot(str, str, dict)
    def run(self, action, project, corr):
        from .. import editing
        self.cancel_event.clear()
        try:
            if action == "apply":
                r = editing.apply_correction(project, corr, log=self.progress.emit, cancel=self.cancel_event.is_set)
            elif action == "undo":
                r = editing.undo(project) or {}
            else:
                r = editing.redo(project) or {}
            self.done.emit(action, project, dict(r), "")
        except Exception as ex:                    # surfaced in the UI; the project stays as it was
            self.done.emit(action, project, {}, f"{type(ex).__name__}: {ex}")


class ExportWorker(QObject):
    """Large PNG / TIFF export from the saved scene, off the UI thread."""
    done = Signal(str, str)                        # message, error

    @Slot(str, str, int, str, int)
    def run(self, project, path, long_px, fmt, dpi):
        from ..pipeline import export_project
        try:
            r = export_project(project, path, long_px, fmt, dpi=dpi)
            self.done.emit(f"Exported {r['size'][0]}×{r['size'][1]} {fmt.upper()} in {r['seconds']:.1f}s "
                           f"from scene {r['scene_hash'][:10]}… to {path}", "")
        except Exception as ex:
            self.done.emit("", f"{type(ex).__name__}: {ex}")


class MockupWorker(QObject):
    """Gallery mockup (crowd_art.rendering.mockup): the artwork framed on a wall. The artwork is
    rendered once per project state (about 1800 px) and reused for every frame / wall choice."""
    done = Signal(int, QImage, str, str)           # request id, mockup, saved path ("" = preview only), error

    def __init__(self):
        super().__init__()
        self.key = None
        self.art = None

    @Slot(int, str, str, str, str)
    def run(self, rid, project, frame, wall, path):
        try:
            from ..pipeline import _checked_project
            from ..rendering.compositor import render_scene
            from ..rendering.mockup import mockup
            key = (project, Path(project).stat().st_mtime_ns)
            if key != self.key:
                _, scene, preset, atlas = _checked_project(project)
                self.art, self.key = render_scene(scene, preset, atlas, 1800)["srgb8"], key
            img = mockup(self.art, frame=frame, wall=wall, out_size=(2400, 1800))
            if path:
                from PIL import Image
                Image.fromarray(img).save(path)
            self.done.emit(rid, to_qimage(img), path, "")
        except Exception as ex:
            self.done.emit(rid, QImage(), path, f"{type(ex).__name__}: {ex}")


class AnimWorker(QObject):
    """Owns the film (Assembly or Reveal) and renders its frames."""
    ready = Signal(int, float, str)                # anim generation, duration (s), error
    frame = Signal(int, float, QImage)             # anim generation, time, frame
    exported = Signal(str, str)                    # message, error
    progress = Signal(int, int)                    # frames done, total

    def __init__(self):
        super().__init__()
        self.asm = None
        self.gen = 0
        self.cancel_event = threading.Event()

    @Slot(int, str, int, dict)
    def prepare(self, gen, project, long_px, params):
        from ..pipeline import project_assembly
        try:
            self.asm, self.gen = None, gen
            params = dict(params)
            if params.pop("film", "gather") == "reveal":
                from ..pipeline import _checked_project, project_focus
                from ..rendering.animation import Reveal
                _, scene, preset, atlas = _checked_project(project)
                self.asm = Reveal(scene, preset, atlas, long_px, focus=project_focus(project),
                                  params={k: params[k] for k in ("fps",) if k in params})
            else:
                self.asm = project_assembly(project, long_px, params)
            self.ready.emit(gen, self.asm.duration, "")
        except Exception as ex:
            self.ready.emit(gen, 0.0, f"{type(ex).__name__}: {ex}")

    @Slot(int, float)
    def render(self, gen, t):
        if self.asm is None or gen != self.gen:
            return
        self.frame.emit(gen, t, to_qimage(self.asm.frame(t)))

    @Slot(str, str, int, dict)
    def export(self, project, path, long_px, params):
        from ..pipeline import animate_project
        self.cancel_event.clear()
        try:
            r = animate_project(project, path, long_px, params, progress=lambda k, n: self.progress.emit(k, n),
                                cancel=self.cancel_event.is_set)
            self.exported.emit(f"Exported animation {r['size'][0]}×{r['size'][1]}, {r['frames']} frames at "
                               f"{r['fps']} fps ({r['codec']}) in {r['seconds']:.0f}s to {r['path']}", "")
        except Exception as ex:
            self.exported.emit("", f"{type(ex).__name__}: {ex}")


class DropOverlay(Overlay):
    """Shown while a file is dragged over a window that already has a photo."""

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), color("veil"))
        r = QRectF(self.rect()).adjusted(28, 28, -28, -28)
        pen = QPen(color("accent"), 1.6)
        pen.setDashPattern([5, 5])
        p.setPen(pen)
        p.setBrush(color("accent_soft", 0.5))
        p.drawRoundedRect(r, 22, 22)
        p.setPen(color("text"))
        p.setFont(theme.Fonts.font("serif", 28))
        p.drawText(r, Qt.AlignCenter, "Release to open")
        p.end()


class CanvasArea(QWidget):
    """The middle of the window: the stacked views plus floating overlays."""

    def __init__(self, tabs):
        super().__init__()
        self.setObjectName("Canvas")
        self.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(tabs)
        self.overlays = []
        self.bar = None
        self.pill = None

    def add_overlay(self, w):
        self.overlays.append(w)
        w.setGeometry(self.rect())
        return w

    def resizeEvent(self, e):
        super().resizeEvent(e)
        for w in self.overlays:
            w.setGeometry(self.rect())
        if self.bar is not None:
            self.bar.place()
        if self.pill is not None and self.pill.isVisible():
            self.pill._place()


class MainWindow(QMainWindow):
    request = Signal(dict)
    detail_request = Signal(int, str, float, float, float, float, float)
    preview_request = Signal(int, str, str, str)
    DETAIL_MAX_LONG = 48000                        # largest output size the zoom detail renders at (visible area only)
    anim_prepare = Signal(int, str, int, dict)
    anim_render = Signal(int, float)
    anim_export = Signal(str, str, int, dict)
    edit_request = Signal(str, str, dict)
    export_request = Signal(str, str, int, str, int)
    mockup_request = Signal(int, str, str, str, str)

    def __init__(self):
        super().__init__()
        self.theme = theme.manager(QApplication.instance())
        self.setWindowTitle("Crowd Art")
        self.setMinimumSize(1120, 720)
        self.resize(1440, 920)
        self.setAcceptDrops(True)
        self.workdir = Path(tempfile.mkdtemp(prefix="crowd_art_jobs_"))
        self.source = None
        self.src_thumb = None                      # QImage of the open photo (small)
        self.generation = 0
        self.completed_dir = None                  # job dir of the artwork on display
        self.shown_settings = None                 # settings of the artwork on display (for "changed since")
        self.mask_edits = {}                       # region -> bool array (canvas raster) or None
        self.frame_rect = None                     # manual framing [x0, y0, w, h] (photo fractions); None = automatic
        self._auto_frame = {}                      # (source, style aspect, preset) -> automatic frame rect
        self.analysis_rgb = None
        self.analysis_base = None
        self.rendering = False
        self.style_key = "people"
        self._build()
        self.thread = QThread(self)
        self.worker = Worker()
        self.worker.moveToThread(self.thread)
        self.request.connect(self.worker.run)
        self.worker.finished.connect(self.on_finished)
        self.worker.progress.connect(self.on_progress)
        self.thread.start()
        # animation: own thread, so playback never waits for a pipeline job (and vice versa)
        self.anim_gen = 0
        self.anim_key = None                       # (project dir, params) the prepared plan belongs to
        self.anim_duration = 0.0
        self.anim_t = 0.0
        self.anim_busy = False
        self.anim_pending = None                   # scrub time requested while a frame was rendering
        self.anim_playing = False
        self.anim_clock = 0.0                      # wall time that corresponds to anim_t = 0 while playing
        self.anim_first = True
        self.anim_thread = QThread(self)
        self.anim_worker = AnimWorker()
        self.anim_worker.moveToThread(self.anim_thread)
        self.anim_prepare.connect(self.anim_worker.prepare)
        self.anim_render.connect(self.anim_worker.render)
        self.anim_export.connect(self.anim_worker.export)
        self.anim_worker.ready.connect(self.on_anim_ready)
        self.anim_worker.frame.connect(self.on_anim_frame)
        self.anim_worker.exported.connect(self.on_anim_exported)
        self.anim_worker.progress.connect(self.on_anim_progress)
        self.anim_thread.start()
        self.anim_timer = QTimer(self)
        self.anim_timer.setInterval(15)
        self.anim_timer.timeout.connect(self.on_anim_tick)
        # sharp zoom for the artwork view (+ the live preview while rendering)
        self.detail_id = 0
        self.detail_busy = False
        self.detail_next = None                    # newest request waiting while one renders
        self.detail_refine = None                  # (id, args) full-pixel-ratio pass after the 1x pass
        self.detail_thread = QThread(self)
        self.detail_worker = DetailWorker()
        self.detail_worker.moveToThread(self.detail_thread)
        self.detail_request.connect(self.detail_worker.render)
        self.preview_request.connect(self.detail_worker.preview)
        self.detail_worker.done.connect(self.on_detail)
        self.detail_worker.preview_done.connect(self.on_preview)
        self.detail_thread.start()
        self.view_art.detail_enabled = True
        self.view_art.detail_wanted.connect(self.on_detail_wanted)
        # area corrections: own thread, so the view stays responsive while an area is redone
        self.sel_strokes = []                      # selection, canvas units [x0, y0, x1, y1, r, add]
        self.sel_mask = None                       # uint8 at artwork-preview resolution
        self.sel_fill = True
        self.edit_busy = False
        self._sel_timer = QTimer(self)
        self._sel_timer.setSingleShot(True)
        self._sel_timer.setInterval(30)
        self._sel_timer.timeout.connect(self._sel_refresh)
        self.edit_thread = QThread(self)
        self.edit_worker = EditWorker()
        self.edit_worker.moveToThread(self.edit_thread)
        self.edit_request.connect(self.edit_worker.run)
        self.edit_worker.done.connect(self.on_edit_done)
        self.edit_worker.progress.connect(self._edit_progress)
        self.edit_thread.start()
        # still export: own thread
        self.export_thread = QThread(self)
        self.export_worker = ExportWorker()
        self.export_worker.moveToThread(self.export_thread)
        self.export_request.connect(self.export_worker.run)
        self.export_worker.done.connect(self.on_exported)
        self.mockup_worker = MockupWorker()        # gallery mockups share the export thread
        self.mockup_worker.moveToThread(self.export_thread)
        self.mockup_request.connect(self.mockup_worker.run)
        self.mockup_worker.done.connect(self.on_mockup)
        self.mockup_id = 0
        self.mockup_key = None                     # (project state, frame, wall) shown in the Mockup view
        self.export_thread.start()
        self.view_art.stroke.connect(self.on_stroke)
        self.view_art.stroke_end.connect(self.on_stroke_end)
        # render progress
        self.render_timer = QTimer(self)
        self.render_timer.setInterval(200)
        self.render_timer.timeout.connect(self._render_tick)
        self._edit_buttons()
        self.theme.changed.connect(self._on_theme)
        self._on_theme()
        self._update_state()
        QApplication.instance().installEventFilter(self)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFocus(Qt.OtherFocusReason)          # no focus ring on a control until the keyboard is used

    # ================================================================ UI
    def _build(self):
        root = QWidget()
        root.setObjectName("Root")
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # views
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        self.view_src = ZoomView(("No photo yet", "Drop a portrait on the window or press ⌘O."))
        self.view_ana = ZoomView(("Masks appear with the first portrait",
                                  "They show what was found: the subject stays bright, the colour accent turns "
                                  "yellow. Paint on them to correct it."))
        self.view_art = ZoomView(("No artwork yet", "Choose a style and press Create portrait (⌘R)."))
        self.tabs.addTab(self.view_src, "Photo")
        self.tabs.addTab(self.view_ana, "Masks")
        self.tabs.addTab(self.view_art, "Artwork")
        self.anim = AnimPanel()
        self.tabs.addTab(self.anim, "Animation")
        self.view_mock = ZoomView(("No mockup yet", "The artwork, framed on a gallery wall. Pick a frame and a wall "
                                                    "in the Export panel."))
        self.view_mock.shadow = False              # the mockup has its own wall and shadow
        self.tabs.addTab(self.view_mock, "Mockup")
        self.anim.play.clicked.connect(self.anim_toggle)
        self.anim.replay.clicked.connect(lambda: self.anim_start(restart=True))
        self.anim.slider.sliderMoved.connect(self.anim_scrub)
        self.anim.slider.sliderPressed.connect(self.anim_pause)
        self.tabs.currentChanged.connect(self._on_tab)
        for v in (self.view_src, self.view_ana, self.view_art, self.anim.view, self.view_mock):
            v.set_bottom_band(58)                  # the floating zoom bar sits on the wall, never on the picture
            v.scale_changed.connect(lambda s, v=v: self._on_scale(v, s))
        outer.addWidget(self._build_header())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_left())
        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(0)
        self.canvas = CanvasArea(self.tabs)
        self._build_overlays()
        center.addWidget(self.canvas, 1)
        self.strip = SessionStrip()
        self.strip.hide()
        self.strip.activated.connect(self._open_from_strip)
        center.addWidget(self.strip)
        body.addLayout(center, 1)
        body.addWidget(self._build_right())
        outer.addLayout(body, 1)
        self.setCentralWidget(root)
        self.sheet = ShortcutSheet(root, self._shortcut_groups())
        self._build_status()
        self._build_menus()
        self.view_ana.painted.connect(self.on_painted)
        self._built = True

    # ---------------------------------------------------------------- header
    def _build_header(self):
        head = QWidget()
        head.setObjectName("Header")
        head.setAttribute(Qt.WA_StyledBackground, True)
        head.setFixedHeight(56)
        h = QHBoxLayout(head)
        h.setContentsMargins(22, 0, 16, 0)
        h.setSpacing(0)
        left = QHBoxLayout()
        left.setSpacing(10)
        mark = label("Crowd Art", "wordmark")
        left.addWidget(mark)
        tag = label("OFFLINE STUDIO", "tag")
        tag.setToolTip("Everything runs on this Mac: no network, no account, no cloud.")
        left.addWidget(tag, 0, Qt.AlignVCenter)
        left.addStretch(1)
        lw = QWidget()
        lw.setObjectName("Transparent")
        lw.setLayout(left)
        h.addWidget(lw, 1)
        self.switcher = ChoiceGroup([("photo", "Photo", "The photo you opened (⌥⌘1)"),
                                     ("masks", "Masks", "What was found in the photo: subject and colour accent; "
                                                        "paint here to correct it (⌥⌘2)"),
                                     ("artwork", "Artwork", "The finished portrait (⌥⌘3)"),
                                     ("film", "Animation", "Watch the portrait form, or the camera pull back (⌥⌘4)"),
                                     ("mockup", "Mockup", "The artwork framed on a gallery wall (⌥⌘5)")])
        self.switcher.setFixedWidth(420)
        self.switcher.currentIndexChanged.connect(lambda i: self.tabs.currentIndex() != i and self.tabs.setCurrentIndex(i))
        h.addWidget(self.switcher, 0, Qt.AlignCenter)
        right = QHBoxLayout()
        right.setSpacing(4)
        right.addStretch(1)
        b = tool_button("open", "Open a photo (⌘O) — or drop one on the window")
        b.clicked.connect(lambda: self.open_image())
        right.addWidget(b)
        self.theme_btn = tool_button("auto", "Appearance")
        self.theme_btn.clicked.connect(self.theme.cycle)
        right.addWidget(self.theme_btn)
        b = tool_button("keyboard", "Keyboard shortcuts (⌘/)")
        b.clicked.connect(self.show_shortcuts)
        right.addWidget(b)
        right.addSpacing(8)
        self.export_btn = QPushButton("Export")
        self.export_btn.setProperty("icon_name", "export")
        self.export_btn.setIconSize(QSize(16, 16))
        self.export_btn.setToolTip("Export the artwork as a large PNG (⌘E). More formats in the Export panel.")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.setFocusPolicy(Qt.TabFocus)
        self.export_btn.clicked.connect(lambda: self.export("png"))
        right.addWidget(self.export_btn)
        rw = QWidget()
        rw.setObjectName("Transparent")
        rw.setLayout(right)
        h.addWidget(rw, 1)
        return head

    # ---------------------------------------------------------------- left panel: make
    def _panel(self, side, width):
        panel = QWidget()
        panel.setObjectName("SidePanel")
        panel.setProperty("side", side)
        panel.setAttribute(Qt.WA_StyledBackground, True)
        panel.setFixedWidth(width)
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("PanelBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 20, 20, 24)
        lay.setSpacing(26)
        scroll.setWidget(body)
        v.addWidget(scroll, 1)
        return panel, v, lay

    def _build_left(self):
        panel, pv, lay = self._panel("left", 324)
        # photo card
        card = QFrame()
        card.setObjectName("PhotoCard")
        ch = QHBoxLayout(card)
        ch.setContentsMargins(10, 10, 12, 10)
        ch.setSpacing(12)
        self.photo_thumb = Thumb(48, 60, 7)
        ch.addWidget(self.photo_thumb)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.photo_name = ElidedLabel("No photo yet")
        self.photo_name.setProperty("role", "value")
        self.photo_meta = ElidedLabel("or drop one here")
        self.photo_meta.setProperty("role", "hint")
        col.addStretch(1)
        col.addWidget(self.photo_name)
        col.addWidget(self.photo_meta)
        col.addStretch(1)
        ch.addLayout(col, 1)
        self.photo_btn = QPushButton("Open…")
        self.photo_btn.setToolTip("Open a photo (⌘O)")
        self.photo_btn.setCursor(Qt.PointingHandCursor)
        self.photo_btn.setFocusPolicy(Qt.TabFocus)
        self.photo_btn.clicked.connect(lambda: self.open_image())
        self.reframe_btn = QPushButton("Reframe…")
        self.reframe_btn.setToolTip("Choose the framing yourself when the automatic one is wrong (⌘⇧F)")
        self.reframe_btn.setCursor(Qt.PointingHandCursor)
        self.reframe_btn.setFocusPolicy(Qt.TabFocus)
        self.reframe_btn.setEnabled(False)
        self.reframe_btn.clicked.connect(self.reframe)
        bcol = QVBoxLayout()
        bcol.setSpacing(4)
        bcol.addWidget(self.photo_btn)
        bcol.addWidget(self.reframe_btn)
        ch.addLayout(bcol)
        lay.addWidget(card)
        # style
        sec = Section("Style", collapsible=False)
        grid = QGridLayout()                       # 2 x 2: four styles fit the sidebar (Stage 23)
        grid.setSpacing(8)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.style_buttons = {}
        for k in MAIN_STYLES:
            name, sub, desc = STYLE_INFO[k]
            thumb, detail = ASSETS / f"style_{k}.jpg", ASSETS / f"style_{k}_detail.jpg"
            tip = (f"<b>{name}</b> ({sub})<br>{desc}<br><br>"
                   f"<img src='{thumb.as_posix()}' width='168' height='210'>" if thumb.exists() else f"{name}: {desc}")
            c = StyleCard(k, name, sub.replace(" · default", ""), thumb if thumb.exists() else None,
                          detail if detail.exists() else None, tip)
            c.setEnabled(k in STYLES)
            self.style_group.addButton(c)
            self.style_buttons[k] = c
            i = MAIN_STYLES.index(k)
            grid.addWidget(c, i // 2, i % 2)
        sec.add_layout(grid)
        self.style_desc = label("", "hint", wrap=True)
        sec.add(self.style_desc)
        self.legacy_btn = QPushButton("Earlier versions")
        self.legacy_btn.setObjectName("Disclosure")
        self.legacy_btn.setIconSize(QSize(12, 12))
        self.legacy_btn.setCheckable(True)
        self.legacy_btn.setCursor(Qt.PointingHandCursor)
        self.legacy_btn.setFocusPolicy(Qt.TabFocus)
        self.legacy_btn.setToolTip("Older versions of the styles, kept so earlier portraits can be made again")
        sec.add(self.legacy_btn)
        self.legacy_box = QWidget()
        self.legacy_box.setObjectName("Transparent")
        lv = QVBoxLayout(self.legacy_box)
        lv.setContentsMargins(4, 0, 0, 0)
        lv.setSpacing(2)
        for k in LEGACY_STYLES:
            name, sub, desc = STYLE_INFO[k]
            rb = QRadioButton(f"{name}  ·  {sub}")
            rb.setToolTip(desc)
            rb.setEnabled(k in STYLES)
            rb.setFocusPolicy(Qt.TabFocus)
            self.style_group.addButton(rb)
            self.style_buttons[k] = rb
            lv.addWidget(rb)
        self.legacy_box.hide()
        sec.add(self.legacy_box)
        self.legacy_btn.toggled.connect(self._toggle_legacy)
        for k, b in self.style_buttons.items():
            b.toggled.connect(lambda on, k=k: on and self._style_chosen(k))
        lay.addWidget(sec)
        # tone
        sec = Section("Tone")
        self.tone_scope = ChoiceGroup([("whole", "Whole picture", "The sliders set the whole portrait; press "
                                                                   "Create portrait to see them"),
                                       ("area", "Selected area", "Paint an area of the artwork and change only "
                                                                  "that part; nothing else moves")])
        sec.add(field("Apply to", self.tone_scope))
        self.tone_whole = QWidget()
        self.tone_whole.setObjectName("Transparent")
        tw = QVBoxLayout(self.tone_whole)
        tw.setContentsMargins(0, 0, 0, 0)
        tw.setSpacing(10)
        g = ValueSlider("Brightness (gamma)", 0.30, 3.00, 1.00, 100, "{:.2f}",
                        tip="Above 1 brightens the portrait, below 1 darkens it; 1.00 keeps the photo's tones.")
        self.gamma = g.slider                      # integer 30..300 (gamma x 100), as before
        self.gamma_row = g
        tw.addWidget(g)
        self.contrast = self._tw_add(tw, ValueSlider("Contrast", 0.5, 2.0, 1.0, 100, "{:.2f}",
                                            tip="How strongly light and dark parts of the face are separated."))
        self.density = self._tw_add(tw, ValueSlider("Density", 0.4, 1.8, 1.0, 100, "{:.2f}",
                                           tip="How closely the motifs pack together. More density = more motifs "
                                               "and richer darks; less = airier, more paper."))
        self.size = self._tw_add(tw, ValueSlider("Motif size", 0.6, 1.6, 1.0, 100, "{:.2f}",
                                        tip="Size of the motifs. Smaller motifs draw finer detail but each one "
                                            "is harder to make out."))
        self.sharpness = self._tw_add(tw, ValueSlider("Sharpness", 0.0, 2.0, 1.0, 100, "{:.2f}",
                                             tip="Above 1: crisper features (more local contrast, finer motifs, more "
                                                 "fine dark lines). Below 1: a calmer, softer portrait. 1.00 = as the "
                                                 "style draws it."))
        sec.add(self.tone_whole)
        sec.add(self._build_tone_area())
        self.tone_scope.currentIndexChanged.connect(lambda _: self._tone_scope_changed())
        lay.addWidget(sec)
        # finish
        sec = Section("Finish")
        self.optimize = QCheckBox("Fine finish")
        self.optimize.setChecked(True)
        self.optimize.setToolTip("Refines the placement against the photo, pass by pass, for a crisper likeness.\n"
                                 "Slower (about 1–2 minutes). Off: a quick draft in about 30 seconds.")
        sec.add(self.optimize)
        self.accent = QCheckBox("Keep the colour accent")
        self.accent.setChecked(True)
        self.accent.setToolTip("Keeps a strongly coloured garment detail (a red tie, a scarf) in its own colour.\n"
                               "Off: the accent is drawn with the same palette as the rest of the clothes.")
        sec.add(self.accent)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.setValue(104729)
        self.seed.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.seed.setToolTip("The arrangement number. The same photo, settings and number always give the same "
                             "portrait; a new number gives a new arrangement of the motifs.")
        self.seed.setAccessibleName("Variation number (seed)")
        sh = tool_button("shuffle", "New variation: pick a random arrangement number", size=34)
        sh.clicked.connect(lambda: self.seed.setValue(int(np.random.default_rng().integers(1, 2 ** 31 - 1))))
        sec.add(field("Variation (seed)", row(self.seed, sh, stretch_index=0)))
        lay.addWidget(sec)
        self._build_effects(lay)
        # caption
        sec = Section("Caption", expanded=False)
        self.caption_section = sec
        sec.add(label("A name or date written with the motifs in the paper band above or below the portrait.",
                      "hint", wrap=True))
        self.cap_text = QLineEdit()
        self.cap_text.setPlaceholderText("e.g. MAXWELL · 2026")
        self.cap_text.setMaxLength(60)
        self.cap_text.setClearButtonEnabled(True)
        self.cap_text.setToolTip("Leave empty for no caption. Short texts in capitals read best.")
        sec.add(field("Text", self.cap_text))
        self.cap_pos = ChoiceGroup([("top", "Top", "Above the portrait"), ("bottom", "Bottom", "Below the portrait")],
                                   current=1)
        sec.add(field("Position", self.cap_pos))
        self.cap_size = ValueSlider("Letter size", 0.03, 0.08, 0.05, 1000, "{:.3f}",
                                    tip="Letter height as a share of the canvas: 0.05 = one twentieth of the long edge")
        sec.add(self.cap_size)
        self.cap_text.textChanged.connect(self._update_state)
        self.cap_pos.currentIndexChanged.connect(self._update_state)
        self.cap_size.slider.valueChanged.connect(self._update_state)
        lay.addWidget(sec)
        # masks
        sec = Section("Masks", expanded=False)
        self.paint_box = QComboBox()
        self.paint_box.addItems(["Navigate", "Subject mask: add", "Subject mask: erase", "Accent mask: add",
                                 "Accent mask: erase"])
        self.paint_box.setToolTip("Paint on the Masks view to add to or erase from the subject (everything that "
                                  "becomes the portrait) or the colour accent.")
        self.paint_box.currentIndexChanged.connect(self.on_paint_mode)
        sec.add(field("Brush", self.paint_box))
        self.brush_row = ValueSlider("Brush size", 2, 80, 12, 1, "{:.0f} px",
                                     tip="Radius of the mask brush, in pixels of the mask")
        self.brush = self.brush_row.slider
        self.brush.valueChanged.connect(lambda v: setattr(self.view_ana, "brush", v))
        sec.add(self.brush_row)
        sec.add(label("Mask edits apply the next time you create the portrait.", "hint", wrap=True))
        self.mask_section = sec
        lay.addWidget(sec)
        lay.addStretch(1)
        # footer: primary action
        foot = QWidget()
        foot.setObjectName("Footer")
        foot.setAttribute(Qt.WA_StyledBackground, True)
        fv = QVBoxLayout(foot)
        fv.setContentsMargins(20, 16, 20, 16)
        fv.setSpacing(8)
        self.create_btn = QPushButton("Create portrait")
        self.create_btn.setObjectName("Primary")
        self.create_btn.setProperty("icon_name", "spark")
        self.create_btn.setProperty("icon_role", "primary_text")
        self.create_btn.setIconSize(QSize(16, 16))
        self.create_btn.setCursor(Qt.PointingHandCursor)
        self.create_btn.setToolTip("Make the portrait from the photo with these settings (⌘R)")
        self.create_btn.clicked.connect(self.render)
        fv.addWidget(self.create_btn)
        self.create_hint = label("", "hint")
        self.create_hint.setAlignment(Qt.AlignCenter)
        fv.addWidget(self.create_hint)
        pv.addWidget(foot)
        # anything that changes the next render refreshes the "changed since" hint
        for s in (self.gamma, self.contrast.slider, self.density.slider, self.size.slider, self.sharpness.slider):
            s.valueChanged.connect(self._update_state)
        for c in (self.optimize, self.accent):
            c.toggled.connect(self._update_state)
        self.seed.valueChanged.connect(self._update_state)
        self.set_style("people")
        return panel

    @staticmethod
    def _tw_add(lay, w):
        lay.addWidget(w)
        return w

    FX_DIRS = (("auto", "Best spot (automatic)"), (315, "↗  Top right"), (270, "↑  Top"), (225, "↖  Top left"),
               (180, "←  Left"), (0, "→  Right"), (135, "↙  Bottom left"), (90, "↓  Bottom"), (45, "↘  Bottom right"))

    def _build_effects(self, lay):
        """Stage 28: the aerial-crowd effects (studied on Craig Alan's work): breaking away, a trail in / out, the
        open lit side. The artist's name stays out of the UI."""
        sec = Section("Effects")
        self.fx_section = sec
        sec.add(label("Part of the crowd breaks away, a trail of walkers leaves or arrives, the lit side stays "
                      "open. Automatic picks the best spot for this photo.", "hint", wrap=True))
        self.fx_mode = ChoiceGroup([("auto", "Automatic", "The app studies the drawing and places the effects where "
                                                          "they work best (open ground, away from the eyes and mouth)"),
                                    ("custom", "My choice", "Choose the effects and where they go"),
                                    ("off", "Off", "No effects: the portrait only")])
        sec.add(self.fx_mode)
        self.fx_custom = QWidget()
        self.fx_custom.setObjectName("Transparent")
        cv = QVBoxLayout(self.fx_custom)
        cv.setContentsMargins(0, 4, 0, 0)
        cv.setSpacing(8)

        def dir_box(tip):
            b = QComboBox()
            for d, t in self.FX_DIRS:
                b.addItem(t, d)
            b.setToolTip(tip)
            return b
        self.fx_disp_on = QCheckBox("Crowd breaking away")
        self.fx_disp_on.setChecked(True)
        self.fx_disp_on.setToolTip("Part of the crowd's edge (usually the hair) loosens and its people drift away "
                                   "into the open ground")
        self.fx_disp_dir = dir_box("Which side of the portrait breaks away")
        self.fx_disp_amt = ValueSlider("Strength", 0.1, 1.0, 0.7, 100, "{:.2f}",
                                       tip="How much of the edge breaks away and how far the people drift")
        self.fx_str_on = QCheckBox("Trail of walkers")
        self.fx_str_on.setChecked(True)
        self.fx_str_on.setToolTip("A thin file of people walking from the portrait off the edge of the canvas "
                                  "(or arriving from it)")
        self.fx_str_dir = dir_box("Where the trail goes")
        self.fx_str_kind = ChoiceGroup([("exit", "Leaving", "The walkers head out of the picture"),
                                        ("entry", "Arriving", "The walkers head into the portrait")])
        self.fx_str_amt = ValueSlider("Strength", 0.1, 1.0, 0.7, 100, "{:.2f}",
                                      tip="How many walkers and how close together")
        self.fx_open_on = QCheckBox("Open lit side")
        self.fx_open_on.setChecked(True)
        self.fx_open_on.setToolTip("On a strongly lit face the lit side's outline is left out")
        self.fx_open_side = QComboBox()
        for d, t in (("auto", "The lit side (automatic)"), ("left", "Left side"), ("right", "Right side")):
            self.fx_open_side.addItem(t, d)
        for w in (self.fx_disp_on, field("Where", self.fx_disp_dir), self.fx_disp_amt, hairline(),
                  self.fx_str_on, field("Where", self.fx_str_dir), field("Walkers", self.fx_str_kind),
                  self.fx_str_amt, hairline(), self.fx_open_on, field("Side", self.fx_open_side)):
            cv.addWidget(w)
        sec.add(self.fx_custom)
        self.fx_last = label("", "hint", wrap=True)
        sec.add(self.fx_last)
        self.fx_copy = QPushButton("Adjust from the automatic choice")
        self.fx_copy.setObjectName("Link")
        self.fx_copy.setCursor(Qt.PointingHandCursor)
        self.fx_copy.setToolTip("Switch to My choice with the spots the app chose for the portrait on display")
        self.fx_copy.clicked.connect(self._fx_copy_auto)
        sec.add(self.fx_copy)
        self.fx_last_effects = None
        for sig in (self.fx_mode.currentIndexChanged, self.fx_disp_on.toggled, self.fx_disp_dir.currentIndexChanged,
                    self.fx_disp_amt.slider.valueChanged, self.fx_str_on.toggled, self.fx_str_dir.currentIndexChanged,
                    self.fx_str_kind.currentIndexChanged, self.fx_str_amt.slider.valueChanged, self.fx_open_on.toggled,
                    self.fx_open_side.currentIndexChanged):
            sig.connect(self._update_state)
        lay.addWidget(sec)

    def effects_settings(self):
        """settings["effects"] for the engine (Aerial crowd only); None = automatic (the default)."""
        mode = self.fx_mode.currentData()
        if mode == "auto":
            return None
        if mode == "off":
            return dict(mode="off")
        return dict(mode="custom",
                    disperse=dict(on=self.fx_disp_on.isChecked(), dir=self.fx_disp_dir.currentData(),
                                  amount=round(self.fx_disp_amt.value(), 3)),
                    stream=dict(on=self.fx_str_on.isChecked(), dir=self.fx_str_dir.currentData(),
                                kind=self.fx_str_kind.currentData(), amount=round(self.fx_str_amt.value(), 3)),
                    open_side=dict(on=self.fx_open_on.isChecked(), side=self.fx_open_side.currentData(), amount=1.0))

    def set_effects(self, eff):
        eff = eff or {}
        self.fx_mode.setCurrentIndex(max(0, self.fx_mode.findData(eff.get("mode", "auto"))))
        d, st, o = eff.get("disperse") or {}, eff.get("stream") or {}, eff.get("open_side") or {}

        def set_dir(box, v):
            i = box.findData(v if v == "auto" else int(round(float(v)))) if v is not None else 0
            box.setCurrentIndex(max(0, i))
        self.fx_disp_on.setChecked(bool(d.get("on", True)))
        set_dir(self.fx_disp_dir, d.get("dir", "auto"))
        self.fx_disp_amt.setValue(float(d.get("amount", 0.7)))
        self.fx_str_on.setChecked(bool(st.get("on", True)))
        set_dir(self.fx_str_dir, st.get("dir", "auto"))
        self.fx_str_kind.setCurrentIndex(max(0, self.fx_str_kind.findData(st.get("kind", "exit"))))
        self.fx_str_amt.setValue(float(st.get("amount", 0.7)))
        self.fx_open_on.setChecked(bool(o.get("on", True)))
        self.fx_open_side.setCurrentIndex(max(0, self.fx_open_side.findData(o.get("side", "auto"))))

    @staticmethod
    def _fx_dir_name(deg):
        names = {0: "→ right", 45: "↘ bottom right", 90: "↓ bottom", 135: "↙ bottom left", 180: "← left",
                 225: "↖ top left", 270: "↑ top", 315: "↗ top right"}
        k = int(round(float(deg) / 45.0) * 45) % 360
        return names[k]

    def _fx_describe(self, effects):
        if not effects:
            return "No effect fitted this portrait." if self.fx_mode.currentData() == "auto" else ""
        parts = []
        for e in effects:
            if e["kind"] == "disperse":
                parts.append(f"breaking away {self._fx_dir_name(e['dir'])}")
            elif e["kind"] == "stream":
                parts.append(f"trail {'leaving' if e.get('stream_kind', 'exit') == 'exit' else 'arriving'} "
                             f"{self._fx_dir_name(e['dir'])}")
            elif e["kind"] == "open_side":
                parts.append(f"open {e['side']} side")
        return "On the portrait shown: " + " · ".join(parts) + "."

    def _fx_copy_auto(self):
        """My choice, starting from what the automatic analysis chose for the portrait on display."""
        eff = dict(mode="custom", disperse=dict(on=False), stream=dict(on=False), open_side=dict(on=False))
        for e in self.fx_last_effects or []:
            k = int(round(float(e.get("dir", 0)) / 45.0) * 45) % 360
            if e["kind"] == "disperse":
                eff["disperse"] = dict(on=True, dir=k, amount=e.get("amount", 0.7))
            elif e["kind"] == "stream":
                eff["stream"] = dict(on=True, dir=k, kind=e.get("stream_kind", "exit"), amount=e.get("amount", 0.7))
            elif e["kind"] == "open_side":
                eff["open_side"] = dict(on=True, side=e["side"])
        self.set_effects(eff)
        self._update_state()

    def _build_tone_area(self):
        """Tone for a selected area only (same selection, brush and values as Refine an area)."""
        box = QWidget()
        box.setObjectName("Transparent")
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.ta_hint = label("", "hint", wrap=True)
        v.addWidget(self.ta_hint)
        self.ta_sel_btn = QPushButton("Select area")
        self.ta_sel_btn.setProperty("icon_name", "brush")
        self.ta_sel_btn.setIconSize(QSize(16, 16))
        self.ta_sel_btn.setCheckable(True)
        self.ta_sel_btn.setCursor(Qt.PointingHandCursor)
        self.ta_sel_btn.setFocusPolicy(Qt.TabFocus)
        self.ta_sel_btn.setToolTip("Paint the area on the Artwork view (S).\n"
                                   "Drag: paint · Option-drag: erase · right-drag: pan · scroll/pinch: zoom")
        clr = tool_button("clear", "Clear the selection (Esc)", size=34)
        clr.clicked.connect(lambda: self.clear_selection())
        v.addWidget(row(self.ta_sel_btn, clr, stretch_index=0))
        self.ta_brush = ValueSlider("Brush size", 3, 200, 24, 1, "{:.0f} px",
                                    tip="Brush radius on screen. Zoom in to paint finer areas.")
        v.addWidget(self.ta_brush)
        self.ta_autofill = QCheckBox("Fill closed shapes")
        self.ta_autofill.setChecked(True)
        self.ta_autofill.setToolTip("Paint just the outline around a part and everything inside it is selected "
                                    "when you let go.")
        v.addWidget(self.ta_autofill)
        self.ta_adj = {}
        for key, title, lo, hi, tip in (
                ("gamma", "Brightness", 0.30, 3.00, "Above 1 brightens the area, below 1 darkens it"),
                ("contrast", "Contrast", 0.5, 2.0, "How strongly light and dark are separated in the area"),
                ("density", "Density", 0.4, 1.8, "More motifs (richer darks) or fewer (more paper) in the area"),
                ("size", "Motif size", 0.6, 1.6, "Larger or smaller motifs in the area"),
                ("sharpness", "Sharpness", 0.0, 2.0, "Above 1: crisper, finer motifs and more fine lines; "
                                                      "below 1: calmer and softer")):
            w = ValueSlider(title, lo, hi, 1.0, 100, "{:.2f}", tip=tip)
            self.ta_adj[key] = w
            v.addWidget(w)
        self.ta_reset = QPushButton("Reset")
        self.ta_reset.setProperty("icon_name", "undo")
        self.ta_reset.setIconSize(QSize(14, 14))
        self.ta_reset.setToolTip("Put every area control back to 1.00")
        self.ta_reset.setCursor(Qt.PointingHandCursor)
        self.ta_reset.setEnabled(False)
        self.ta_reset.clicked.connect(lambda: [w.reset() for w in self.adj.values()])
        self.ta_apply = QPushButton("Apply to the area")
        self.ta_apply.setObjectName("Accent")
        self.ta_apply.setCursor(Qt.PointingHandCursor)
        self.ta_apply.setFocusPolicy(Qt.TabFocus)
        self.ta_apply.clicked.connect(self.apply_area_tone)
        v.addWidget(row(self.ta_reset, self.ta_apply, spacing=8, stretch_index=1))
        self.tone_area = box
        box.hide()
        return box

    def _wire_tone_area(self):
        """Keep the left panel's area controls and Refine an area in step (one selection, one set of values)."""
        def pair(a, b):
            a.valueChanged.connect(lambda v: b.value() != v and b.setValue(v))
            b.valueChanged.connect(lambda v: a.value() != v and a.setValue(v))
        for k, w in self.ta_adj.items():
            pair(w.slider, self.adj[k].slider)
        pair(self.ta_brush.slider, self.sel_brush)
        self.ta_autofill.toggled.connect(lambda on: self.sel_autofill.isChecked() != on and self.sel_autofill.setChecked(on))
        self.sel_autofill.toggled.connect(lambda on: self.ta_autofill.isChecked() != on and self.ta_autofill.setChecked(on))
        self.ta_sel_btn.toggled.connect(lambda on: self.sel_btn.isChecked() != on and self.sel_btn.setChecked(on))

    def _tone_scope_changed(self):
        area = self.tone_scope.currentData() == "area"
        self.tone_whole.setVisible(not area)
        self.tone_area.setVisible(area)
        if area and self.completed_dir is not None and (self.sel_mask is None or not self.sel_mask.any()):
            self.sel_btn.setChecked(True)          # straight to painting
        self._update_state()

    def apply_area_tone(self):
        """Left panel, Selected area: apply the area controls as an Adjust correction."""
        self.fix_kind.setCurrentIndex(self.fix_kind.findData("adjust"))
        self.apply_correction()

    # ---------------------------------------------------------------- right panel: refine, film, export
    def _build_right(self):
        panel, pv, lay = self._panel("right", 304)
        # wall label
        self.caption = QFrame()
        self.caption.setObjectName("Card")
        cv = QVBoxLayout(self.caption)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(3)
        self.cap_title = label("", "title", wrap=True)
        self.cap_sub = label("", "subtitle", wrap=True)
        self.cap_meta = label("", "hint", wrap=True)
        for w in (self.cap_title, self.cap_sub, self.cap_meta):
            cv.addWidget(w)
        lay.addWidget(self.caption)
        self.caption.hide()
        self.right_hint = QWidget()
        self.right_hint.setObjectName("Transparent")
        rh = QVBoxLayout(self.right_hint)
        rh.setContentsMargins(0, 0, 0, 0)
        rh.setSpacing(18)
        rh.addWidget(label("ONCE YOUR PORTRAIT IS MADE", "caps"))
        for ic, title, desc in (("brush", "Refine an area", "Paint over a part that looks wrong and fix only that part."),
                                ("film", "Watch it form", "A short animation: the motifs gather, or the camera pulls back."),
                                ("artwork", "Frame it", "See it framed on a gallery wall, ready to show."),
                                ("export", "Print it", "Export up to 16,000 px PNG or TIFF, sharp at any size.")):
            it = QHBoxLayout()
            it.setSpacing(12)
            g = QLabel()
            g.setProperty("glyph", ic)
            g.setFixedSize(30, 30)
            g.setAlignment(Qt.AlignCenter)
            it.addWidget(g, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(label(title, "value"))
            col.addWidget(label(desc, "hint", wrap=True))
            it.addLayout(col, 1)
            rh.addLayout(it)
        lay.addWidget(self.right_hint)
        lay.addWidget(self._build_correct())
        lay.addWidget(self._build_film())
        lay.addWidget(self._build_export())
        lay.addStretch(1)
        self._wire_tone_area()
        return panel

    def _build_correct(self):
        """Point out a wrong area of the artwork and fix just that area."""
        sec = Section("Refine an area")
        sec.setToolTip("Paint over a part of the artwork that looks wrong, choose a fix and apply it.\n"
                       "Only that area is redone; everything else stays exactly as it is.")
        self.correct_section = sec
        sec.add(label("Paint over a part (or just around it), pick a fix, apply. Only that area is redone.",
                      "hint", wrap=True))
        self.sel_btn = QPushButton("Select area")
        self.sel_btn.setProperty("icon_name", "brush")
        self.sel_btn.setIconSize(QSize(16, 16))
        self.sel_btn.setCheckable(True)
        self.sel_btn.setCursor(Qt.PointingHandCursor)
        self.sel_btn.setFocusPolicy(Qt.TabFocus)
        self.sel_btn.setToolTip("Paint the area on the Artwork view (S).\n"
                                "Drag: paint · Option-drag: erase · right-drag: pan · scroll/pinch: zoom")
        self.sel_btn.toggled.connect(self.on_select_mode)
        clr = tool_button("clear", "Clear the selection (Esc)", size=34)
        clr.clicked.connect(self.clear_selection)
        sec.add(row(self.sel_btn, clr, stretch_index=0))
        b = ValueSlider("Brush size", 3, 200, 24, 1, "{:.0f} px",
                        tip="Brush radius on screen. Zoom in to paint finer areas.")
        self.sel_brush = b.slider
        self.sel_brush.valueChanged.connect(lambda v: setattr(self.view_art, "brush_screen", float(v)))
        sec.add(b)
        self.sel_autofill = QCheckBox("Fill closed shapes")
        self.sel_autofill.setChecked(True)
        self.sel_autofill.setToolTip("Paint just the outline around a part (the tie, an ear) and everything inside "
                                     "it is selected when you let go.\nSmall gaps in the outline are closed for you. "
                                     "Holes you erase on purpose stay open.")
        sec.add(self.sel_autofill)
        tips = dict(adjust="Change brightness, contrast, density, motif size or sharpness of the area only",
                    redraw="Same tone, a fresh arrangement of figures (apply again for another one)",
                    fill="Add figures where the subject was missed (e.g. a bit of hair or shoulder)",
                    remove="Blank paper: removes every figure in the area, fringe walkers included")
        short = dict(adjust="Adjust", redraw="Redraw", fill="Fill in", remove="Remove")
        self.fix_kind = ChoiceGroup([(k, short[k], tips[k]) for k in ("adjust", "redraw", "fill", "remove")],
                                    mode="grid", columns=2)
        sec.add(field("Fix", self.fix_kind))
        # the left panel's tone controls, for the selected area only (1.00 = unchanged)
        self.adj_box = QWidget()
        self.adj_box.setObjectName("Transparent")
        av = QVBoxLayout(self.adj_box)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(10)
        self.adj = {}
        for key, title, lo, hi, tip in (
                ("gamma", "Brightness", 0.30, 3.00, "Above 1 brightens the area, below 1 darkens it"),
                ("contrast", "Contrast", 0.5, 2.0, "How strongly light and dark are separated in the area"),
                ("density", "Density", 0.4, 1.8, "More motifs (richer darks) or fewer (more paper) in the area"),
                ("size", "Motif size", 0.6, 1.6, "Larger or smaller motifs in the area"),
                ("sharpness", "Sharpness", 0.0, 2.0, "Above 1: crisper, finer motifs and more fine lines; "
                                                      "below 1: calmer and softer")):
            w = ValueSlider(title, lo, hi, 1.0, 100, "{:.2f}", tip=tip)
            w.slider.valueChanged.connect(lambda _: self._adj_changed())
            self.adj[key] = w
            av.addWidget(w)
        self.adj_reset = QPushButton("Reset")
        self.adj_reset.setProperty("icon_name", "undo")
        self.adj_reset.setIconSize(QSize(14, 14))
        self.adj_reset.setToolTip("Put every area control back to 1.00")
        self.adj_reset.setCursor(Qt.PointingHandCursor)
        self.adj_reset.clicked.connect(lambda: [w.reset() for w in self.adj.values()])
        self.adj_reset.setEnabled(False)
        av.addWidget(self.adj_reset, 0, Qt.AlignLeft)
        sec.add(self.adj_box)
        self.fix_kind.currentIndexChanged.connect(lambda _: self._adj_changed())
        self.apply_btn = QPushButton("Apply to the area")
        self.apply_btn.setObjectName("Accent")
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.setFocusPolicy(Qt.TabFocus)
        self.apply_btn.setToolTip("Redo the selected area with this fix (⌘↩)")
        self.apply_btn.clicked.connect(self.apply_correction)
        sec.add(self.apply_btn)
        self.adj_box.setVisible(True)
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setProperty("icon_name", "undo")
        self.undo_btn.setToolTip("Undo the last correction (⌘Z)")
        self.undo_btn.clicked.connect(lambda: self.edit_step("undo"))
        self.redo_btn = QPushButton("Redo")
        self.redo_btn.setProperty("icon_name", "redo")
        self.redo_btn.setToolTip("Redo the correction you undid (⇧⌘Z)")
        self.redo_btn.clicked.connect(lambda: self.edit_step("redo"))
        for b in (self.undo_btn, self.redo_btn):
            b.setIconSize(QSize(16, 16))
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
        self.edit_lbl = label("No corrections.", "hint")
        sec.add(row(self.undo_btn, self.redo_btn, None, spacing=8))
        sec.add(self.edit_lbl)
        return sec

    def _build_film(self):
        sec = Section("Animation")
        self.film_section = sec
        self.film_kind = ChoiceGroup([("gather", "Gather", FILM_TIPS["gather"]), ("reveal", "Reveal", FILM_TIPS["reveal"])])
        sec.add(self.film_kind)
        self.film_hint = label(FILM_TIPS["gather"], "hint", wrap=True)
        sec.add(self.film_hint)
        self.anim_motion = QComboBox()
        for k, lab, tip in MOTIONS:
            self.anim_motion.addItem(lab, k)
            self.anim_motion.setItemData(self.anim_motion.count() - 1, tip, Qt.ToolTipRole)
        self.anim_motion.setToolTip("How the motifs travel to their places")
        self.anim_order = QComboBox()
        for k, lab, tip in ORDERS:
            self.anim_order.addItem(lab, k)
            self.anim_order.setItemData(self.anim_order.count() - 1, tip, Qt.ToolTipRole)
        self.anim_order.setToolTip("Which motifs reach their place first")
        self._order_user_set = False
        self.anim_order.activated.connect(lambda _: setattr(self, "_order_user_set", True))
        mw, ow = field("Motion", self.anim_motion), field("Order", self.anim_order)
        sec.add(mw)
        sec.add(ow)
        self.anim_gather = ValueSlider("Gather time", 2.0, 20.0, 5.0, 2, "{:.1f} s",
                                       tip="Time from the first motif setting off to the last one arriving")
        sec.add(self.anim_gather)
        self.gather_only = (mw, ow, self.anim_gather)
        self.anim_loop = QCheckBox("Loop playback")
        self.anim_loop.setToolTip("Start again from the beginning when the animation ends")
        sec.add(self.anim_loop)
        self.play_btn = QPushButton("Play")
        self.play_btn.setProperty("icon_name", "play")
        self.play_btn.setToolTip("Open the Animation view and play (Space)")
        self.play_btn.clicked.connect(lambda: self.anim_start(restart=True))
        self.vid_btn = QPushButton("Export video…")
        self.vid_btn.setProperty("icon_name", "film")
        self.vid_btn.setToolTip("Write the animation as an MP4 video (⌥⌘E)")
        self.vid_btn.clicked.connect(self.export_video)
        for b in (self.play_btn, self.vid_btn):
            b.setIconSize(QSize(16, 16))
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        sec.add(row(self.play_btn, self.vid_btn, spacing=8))
        self.video_long = QSpinBox()
        self.video_long.setRange(480, 4096)
        self.video_long.setValue(1350)
        self.video_long.setSuffix(" px")
        self.video_long.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.video_long.setToolTip("Long edge of the exported video. 1350 px suits social media; 2160 px is 4K.")
        sec.add(field("Video size (long edge)", self.video_long))
        self.film_kind.currentIndexChanged.connect(self._film_changed)
        self.anim_motion.currentIndexChanged.connect(lambda _: self._film_changed(None))
        self.anim_order.currentIndexChanged.connect(lambda _: self._film_changed(None))
        return sec

    def _build_export(self):
        sec = Section("Export")
        self.export_section = sec
        self.export_long = QSpinBox()
        self.export_long.setRange(500, 16000)
        self.export_long.setValue(6400)
        self.export_long.setSuffix(" px")
        self.export_long.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.export_long.setToolTip("Long edge of the exported picture. The scene is re-drawn at this size, so "
                                    "the motifs stay sharp.")
        presets = ChoiceGroup([(2400, "Screen", "2400 px: screens and sharing"),
                               (6400, "Print", "6400 px: about 54 cm at 300 dpi"),
                               (12000, "Large", "12000 px: large prints (slower)")], current=1)
        presets.currentIndexChanged.connect(lambda i: self.export_long.setValue(presets.currentData()))
        self.export_presets = presets
        sec.add(presets)
        self.dpi = QSpinBox()
        self.dpi.setRange(72, 1200)
        self.dpi.setValue(300)
        self.dpi.setSuffix(" dpi")
        self.dpi.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.dpi.setToolTip("Print resolution written into the file. 300 dpi is standard for prints.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.addWidget(field("Long edge", self.export_long), 0, 0)
        grid.addWidget(field("Resolution", self.dpi), 0, 1)
        sec.add_layout(grid)
        self.print_lbl = label("", "hint", wrap=True)
        sec.add(self.print_lbl)
        for w in (self.export_long, self.dpi):
            w.valueChanged.connect(self._print_size)
        png = QPushButton("PNG…")
        png.setToolTip("Export a PNG (⌘E)")
        png.clicked.connect(lambda: self.export("png"))
        tif = QPushButton("TIFF…")
        tif.setToolTip("Export a TIFF for print (⇧⌘E)")
        tif.clicked.connect(lambda: self.export("tiff"))
        save = QPushButton("Save project…")
        save.setProperty("icon_name", "save")
        save.setIconSize(QSize(16, 16))
        save.setToolTip("Keep the whole project (scene, settings, corrections) in a folder (⌘S)")
        save.clicked.connect(self.save_project)
        for b in (png, tif, save):
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        sec.add(row(png, tif, spacing=8))
        sec.add(save)
        self._print_size()
        # gallery mockup
        from ..rendering.mockup import FRAMES, WALLS
        sec.add(label("GALLERY MOCKUP", "caps"))
        self.mock_frame = ChoiceGroup([(k, k.title(), f"{k.title()} frame") for k in FRAMES], mode="grid", columns=4)
        sec.add(field("Frame", self.mock_frame))
        self.mock_wall = ChoiceGroup([(k, k.title(), f"{k.title()} wall") for k in WALLS], mode="grid", columns=4)
        sec.add(field("Wall", self.mock_wall))
        mv = QPushButton("Preview")
        mv.setProperty("icon_name", "artwork")
        mv.setToolTip("Show the artwork framed on the wall (Mockup view, ⌥⌘5)")
        mv.clicked.connect(lambda: self.show_mockup(switch=True))
        ms = QPushButton("Save mockup…")
        ms.setProperty("icon_name", "export")
        ms.setToolTip("Save the framed artwork on the wall as a 2400 × 1800 PNG, for showing or selling")
        ms.clicked.connect(self.save_mockup)
        for b in (mv, ms):
            b.setIconSize(QSize(16, 16))
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        sec.add(row(mv, ms, spacing=8))
        self.mock_frame.currentIndexChanged.connect(lambda _: self._mockup_choice())
        self.mock_wall.currentIndexChanged.connect(lambda _: self._mockup_choice())
        return sec

    # ---------------------------------------------------------------- overlays, status, menus
    def _build_overlays(self):
        self.empty = self.canvas.add_overlay(EmptyState(self.canvas, has_sample=SAMPLE_PHOTO.exists()))
        self.empty.open_clicked.connect(lambda: self.open_image())
        self.empty.sample_clicked.connect(lambda: self.open_image(str(SAMPLE_PHOTO)))
        self.render_ov = self.canvas.add_overlay(RenderOverlay(self.canvas))
        self.render_ov.cancel_clicked.connect(self.cancel)
        self.drop_ov = self.canvas.add_overlay(DropOverlay(self.canvas))
        self.drop_ov.setAttribute(Qt.WA_TransparentForMouseEvents)
        bar = FloatingBar(self.canvas)
        self.zb_out = bar.add(tool_button("zoom_out", "Zoom out (⌘−)", size=30))
        self.zb_out.clicked.connect(lambda: self._cur_view_do(lambda w: w.zoom_by(0.8)))
        self.zoom_lbl = label("100 %", "value")
        self.zoom_lbl.setMinimumWidth(52)
        self.zoom_lbl.setAlignment(Qt.AlignCenter)
        self.zoom_lbl.setToolTip("Zoom: screen pixels per preview pixel")
        bar.add(self.zoom_lbl)
        self.zb_in = bar.add(tool_button("zoom_in", "Zoom in (⌘+)", size=30))
        self.zb_in.clicked.connect(lambda: self._cur_view_do(lambda w: w.zoom_by(1.25)))
        bar.sep()
        b = bar.add(tool_button("fit", "Fit to window (F)", size=30))
        b.clicked.connect(lambda: self._cur_view_do(lambda w: w.fit()))
        b = bar.add(tool_button("actual", "Actual size, 100 % (1)", size=30))
        b.clicked.connect(lambda: self._cur_view_do(lambda w: w.actual_size()))
        self.bar_sep = bar.h.count()
        bar.sep()
        self.cmp_btn = bar.add(tool_button("compare", "Before / after: drag the divider to compare the photo with "
                                                      "the artwork (C)", checkable=True, size=30))
        self.cmp_btn.toggled.connect(self.set_compare)
        self.sel_tb = bar.add(tool_button("brush", "Select an area to refine (S)", checkable=True, size=30))
        self.sel_tb.toggled.connect(lambda on: self.sel_btn.isChecked() != on and self.sel_btn.setChecked(on))
        self.canvas.bar = bar
        self.fbar = bar
        self.pill = BusyPill(self.canvas)
        self.canvas.pill = self.pill
        bar.place()

    def _build_status(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status = ElidedLabel("Open a photo to begin. Everything runs on this Mac.")
        self.status.setContentsMargins(14, 0, 8, 0)
        self.status.setProperty("role", "status")
        sb.addWidget(self.status, 1)
        self.sb_style = label("", "stat")
        self.sb_figures = label("", "stat")
        self.sb_time = label("", "stat")
        self.sb_zoom = label("", "stat")
        self.sb_style.setToolTip("Style of the artwork on display")
        self.sb_figures.setToolTip("Number of motifs in the artwork")
        self.sb_time.setToolTip("Time it took to make")
        self.sb_zoom.setToolTip("Zoom of the current view")
        for w in (self.sb_style, self.sb_figures, self.sb_time, self.sb_zoom):
            sb.addPermanentWidget(w)
        for w in (self.sb_style, self.sb_figures, self.sb_time):
            w.hide()

    def _act(self, menu, name, fn, keys=(), checkable=False):
        a = QAction(name, self)
        if keys:
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.setShortcutContext(Qt.WindowShortcut)
        a.setCheckable(checkable)
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("File")
        self._act(m, "Open photo…", lambda: self.open_image(), ["Ctrl+O"])
        self._act(m, "Open project…", lambda: self.open_project(), ["Ctrl+Shift+O"])
        self._act(m, "Save project…", self.save_project, ["Ctrl+S"])
        m.addSeparator()
        self._act(m, "Export PNG…", lambda: self.export("png"), ["Ctrl+E"])
        self._act(m, "Export TIFF…", lambda: self.export("tiff"), ["Ctrl+Shift+E"])
        self._act(m, "Export animation (MP4)…", self.export_video, ["Ctrl+Alt+E"])
        self._act(m, "Export gallery mockup…", self.save_mockup)
        m = mb.addMenu("Portrait")
        self._act(m, "Create portrait", self.render, ["Ctrl+R"])
        self._act(m, "Cancel", self.cancel, ["Ctrl+."])
        self._act(m, "Reframe photo…", self.reframe, ["Ctrl+Shift+F"])
        m.addSeparator()
        self._act(m, "New variation (shuffle)", lambda: self.seed.setValue(
            int(np.random.default_rng().integers(1, 2 ** 31 - 1))))
        e = mb.addMenu("Edit")
        self.act_undo = self._act(e, "Undo correction", lambda: self.edit_step("undo"), [QKeySequence.Undo])
        self.act_redo = self._act(e, "Redo correction", lambda: self.edit_step("redo"), [QKeySequence.Redo])
        e.addSeparator()
        self._act(e, "Select area to refine", lambda: self.sel_btn.toggle(), ["S"])
        self._act(e, "Clear selection", self.on_escape, ["Esc"])
        self._act(e, "Apply correction", self.apply_correction, ["Ctrl+Return"])
        v = mb.addMenu("View")
        for i, (name, _) in enumerate((("Photo", 0), ("Masks", 1), ("Artwork", 2), ("Animation", 3), ("Mockup", 4))):
            self._act(v, name, lambda _=False, i=i: self.tabs.setCurrentIndex(i), [f"Ctrl+Alt+{i + 1}"])
        v.addSeparator()
        for name, keys, fn in (("Fit to window", ["F", "Ctrl+0"], lambda w: w.fit()),
                               ("Actual size (100 %)", ["1", "Ctrl+1"], lambda w: w.actual_size()),
                               ("Zoom in", ["Ctrl+=", "Ctrl++"], lambda w: w.zoom_by(1.25)),
                               ("Zoom out", ["Ctrl+-"], lambda w: w.zoom_by(0.8))):
            self._act(v, name, lambda _=False, fn=fn: self._cur_view_do(fn), keys)
        self.act_compare = self._act(v, "Compare before / after", lambda: self.cmp_btn.toggle(), ["C"])
        v.addSeparator()
        self._act(v, "Play / pause animation", self.anim_toggle, ["Space", "Ctrl+P"])
        v.addSeparator()
        ap = v.addMenu("Appearance")
        grp = QActionGroup(self)
        self.theme_actions = {}
        for mode, name in (("system", "Follow macOS"), ("light", "Light (paper)"), ("dark", "Dark (charcoal)")):
            a = self._act(ap, name, lambda _=False, mode=mode: self.theme.set_mode(mode), checkable=True)
            grp.addAction(a)
            self.theme_actions[mode] = a
        self._act(v, "Toggle light / dark", self.theme.cycle, ["Ctrl+Alt+T"])
        h = mb.addMenu("Help")
        self._act(h, "Keyboard shortcuts", self.show_shortcuts, ["Ctrl+/", "?"])

    def _shortcut_groups(self):
        return [
            ("File", [(["⌘", "O"], "Open a photo"), (["⇧", "⌘", "O"], "Open a project"), (["⌘", "S"], "Save project"),
                      (["⌘", "E"], "Export PNG"), (["⇧", "⌘", "E"], "Export TIFF"), (["⌥", "⌘", "E"], "Export animation")]),
            ("Portrait", [(["⌘", "R"], "Create portrait"), (["⌘", "."], "Cancel"), (["⇧", "⌘", "F"], "Reframe the photo")]),
            ("Refine an area", [(["S"], "Select area"), (["Esc"], "Clear selection"), (["⌘", "↩"], "Apply correction"),
                                (["⌘", "Z"], "Undo"), (["⇧", "⌘", "Z"], "Redo")]),
            ("View", [(["⌥", "⌘", "1–5"], "Photo · Masks · Artwork · Animation · Mockup"), (["F"], "Fit to window"),
                      (["1"], "Actual size (100 %)"), (["⌘", "+"], "Zoom in"), (["⌘", "−"], "Zoom out"),
                      (["C"], "Compare before / after"), (["⌥", "⌘", "T"], "Light / dark")]),
            ("Animation", [(["Space"], "Play / pause"), (["⌘", "P"], "Play / pause")]),
            ("Help", [(["⌘", "/"], "This sheet")]),
        ]

    # ================================================================ state & theme
    def _on_theme(self, *_):
        retint(self)
        self.anim.set_playing(self.anim_playing if hasattr(self, "anim_playing") else False)
        for s in self.findChildren(Section):
            s.set_expanded(s.expanded)
        self._toggle_legacy(self.legacy_btn.isChecked())
        self._glyphs()
        mode = self.theme.mode
        self.theme_btn.setIcon(icons.icon({"system": "auto", "light": "sun", "dark": "moon"}[mode], color("text2").name()))
        nxt = {"system": "the opposite of macOS", "light": "dark", "dark": "light"}[mode]
        self.theme_btn.setToolTip(f"Appearance: {'follows macOS' if mode == 'system' else mode} "
                                  f"(now {self.theme.name}). Click for {nxt} (⌥⌘T).")
        if mode in getattr(self, "theme_actions", {}):
            self.theme_actions[mode].setChecked(True)
        for v in (self.view_src, self.view_ana, self.view_art, self.anim.view, self.view_mock):
            v.viewport().update()
        self.update()

    def _glyphs(self):
        for g in self.right_hint.findChildren(QLabel):
            name = g.property("glyph")
            if name:
                g.setPixmap(icons.pixmap(name, color("accent").name(), 20))
                g.setStyleSheet(f"background: {color('accent_soft').name()}; border-radius: 15px;")

    def _toggle_legacy(self, on):
        self.legacy_box.setVisible(on)
        self.legacy_btn.setIcon(icons.icon("chev_down" if on else "chev_right", color("text3").name(), 12))

    def set_style(self, key):
        b = self.style_buttons.get(key)
        if b is not None:
            b.setChecked(True)
            if key in LEGACY_STYLES and not self.legacy_btn.isChecked():
                self.legacy_btn.setChecked(True)
        self._style_chosen(key)

    def _style_chosen(self, key):
        self.style_key = key
        self.style_desc.setText(STYLE_INFO[key][2])
        self._update_state()

    def settings_snapshot(self):
        s = dict(style=self.style_key, gamma=self.gamma.value() / 100,
                 density=self.density.value(), size=self.size.value(), contrast=self.contrast.value(),
                 sharpness=self.sharpness.value(), accent=self.accent.isChecked(), optimize=self.optimize.isChecked(), seed=self.seed.value(),
                 preview_long=1402, analysis_long=1024)
        cap = self.caption_settings()
        if cap:
            s["caption"] = cap
        if self.frame_rect:
            s["frame"] = dict(rect=list(self.frame_rect))
        if self.style_key == "aerial":
            eff = self.effects_settings()
            if eff:
                s["effects"] = eff
        return s

    def caption_settings(self):
        """settings["caption"] for the engine, or None when the text is empty."""
        t = self.cap_text.text().strip()
        if not t:
            return None
        return dict(text=t, position=self.cap_pos.currentData(), size=round(self.cap_size.value(), 3))

    def set_caption(self, cap):
        cap = cap or {}
        self.cap_text.setText(str(cap.get("text", "")))
        self.cap_pos.setCurrentIndex(max(0, self.cap_pos.findData(cap.get("position", "bottom"))))
        self.cap_size.setValue(float(cap.get("size", 0.05)))
        if cap.get("text"):
            self.caption_section.set_expanded(True)

    def _changed_since_shown(self):
        if not self.shown_settings:
            return False
        cur = self.settings_snapshot()
        for k in ("style", "gamma", "density", "size", "contrast", "sharpness", "accent", "optimize", "seed"):
            a, b = cur.get(k), self.shown_settings.get(k, 1.0 if k == "sharpness" else cur.get(k))
            if isinstance(a, float) or isinstance(b, float):
                if abs(float(a) - float(b)) > 1e-6:
                    return True
            elif a != b:
                return True
        if (cur.get("frame") or None) != (self.shown_settings.get("frame") or None):
            return True
        if (cur.get("effects") or None) != (self.shown_settings.get("effects") or None):
            return True
        return (cur.get("caption") or None) != (self.shown_settings.get("caption") or None)

    def _update_state(self, *_):
        """Enable / describe controls for: no photo, photo only, artwork on display, rendering."""
        if not getattr(self, "_built", False):
            return
        has_src, has_art = bool(self.source), self.completed_dir is not None
        self.create_btn.setEnabled(has_src)
        self.reframe_btn.setEnabled(has_src and not self.rendering)
        self.fx_section.setVisible(self.style_key == "aerial")
        self.fx_custom.setVisible(self.fx_mode.currentData() == "custom")
        self.fx_copy.setVisible(bool(self.fx_last_effects) and self.fx_mode.currentData() != "custom")
        if not has_src:
            hint = "Open a photo to begin"
        elif self.rendering:
            hint = "Making the portrait… ⌘. cancels"
        elif not has_art:
            hint = "Usually 30 s to 2 min" if self.optimize.isChecked() else "A quick draft, usually under 30 s"
        elif self._changed_since_shown():
            hint = "Settings changed — create again to see them"
        else:
            hint = "Up to date · ⌘R makes it again"
        self.create_btn.setText("Create again" if has_art and self._changed_since_shown() and not self.rendering
                                else "Create portrait")
        self.create_hint.setText(hint)
        for sec in (self.correct_section, self.film_section, self.export_section):
            sec.setVisible(has_art)
        for w in (self.ta_sel_btn, self.ta_brush, self.ta_autofill, *self.ta_adj.values()):
            w.setEnabled(has_art and not self.rendering)
        self.ta_hint.setText("Paint the part to change on the artwork (or just around it), set the sliders, "
                             "then Apply. Only that area is redone." if has_art else
                             "Create a portrait first; then paint the part you want to change.")
        self.export_btn.setEnabled(has_art)
        self.right_hint.setVisible(not has_art)
        self.caption.setVisible(has_art)
        self.empty.setVisible(not has_src and not has_art)
        if self.empty.isVisible():
            self.empty.raise_()
        self._update_bar()

    def _update_bar(self):
        w = self.tabs.currentWidget()
        view = w.view if isinstance(w, AnimPanel) else w
        has_img = not view.item.pixmap().isNull()
        self.fbar.setVisible(has_img and not self.empty.isVisible())
        art = view is self.view_art
        self.fbar.bottom = 18 + (self.anim.transport.height() if w is self.anim else 0)
        self.cmp_btn.setVisible(art)
        self.sel_tb.setVisible(art)
        self.cmp_btn.setEnabled(self.view_art.has_compare())
        last_sep = self.fbar.h.itemAt(self.bar_sep + 1)
        if last_sep is not None and last_sep.widget() is not None:
            last_sep.widget().setVisible(art)
        self.fbar.place()
        self.fbar.raise_()
        for o in (self.render_ov, self.drop_ov, self.pill):   # overlays stay above the bar
            if o.isVisible():
                o.raise_()
        self._on_scale(view, view.transform().m11())

    def _on_tab(self, i):
        self.switcher.setCurrentIndex(i)
        if self.tabs.widget(i) is self.view_mock:
            self.show_mockup()
        self._update_bar()

    def _cur_view_do(self, fn):
        fn(self.tabs.currentWidget())

    def _on_scale(self, view, s):
        cur = self.tabs.currentWidget()
        cur = cur.view if isinstance(cur, AnimPanel) else cur
        if view is cur and not view.item.pixmap().isNull():
            t = f"{s * 100:.0f} %"
            self.zoom_lbl.setText(t)
            self.sb_zoom.setText(f"Zoom {t}")
        elif view is cur:
            self.sb_zoom.setText("")

    def set_compare(self, on):
        if on and self.sel_btn.isChecked():
            self.sel_btn.setChecked(False)
        if on:
            self.tabs.setCurrentWidget(self.view_art)
        self.view_art.set_compare(on)
        if self.cmp_btn.isChecked() != self.view_art.compare_on:
            self.cmp_btn.setChecked(self.view_art.compare_on)
        if self.view_art.compare_on:
            self.status.setText("Before / after: drag the divider. Photo on the left, artwork on the right.")

    def show_shortcuts(self):
        self.sheet.setGeometry(self.centralWidget().rect())
        self.sheet.show_animated()
        self.sheet.setFocus()

    def on_escape(self):
        if self.sheet.isVisible():
            self.sheet.hide_animated()
            return
        self.clear_selection()

    def eventFilter(self, obj, e):
        # let a focused button / box / switch take Space (keyboard access) instead of play / pause
        if e.type() == QEvent.ShortcutOverride and e.key() == Qt.Key_Space:
            fw = QApplication.focusWidget()
            if isinstance(fw, (QAbstractButton, QComboBox)) and fw.window() is self:
                e.accept()
                return False
        return super().eventFilter(obj, e)

    # ---------------------------------------------------------------- drag and drop
    def _dropped_path(self, e):
        md = e.mimeData()
        if not md.hasUrls():
            return None
        for u in md.urls():
            p = u.toLocalFile()
            if p and (p.lower().endswith(IMAGE_EXT) or p.lower().endswith(".json")):
                return p
        return None

    def dragEnterEvent(self, e):
        if self._dropped_path(e):
            e.acceptProposedAction()
            if self.empty.isVisible():
                self.empty.set_dragging(True)
            else:
                self.drop_ov.show_animated()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._dropped_path(e):
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.empty.set_dragging(False)
        self.drop_ov.hide_animated()

    def dropEvent(self, e):
        p = self._dropped_path(e)
        self.empty.set_dragging(False)
        self.drop_ov.hide_animated()
        if not p:
            return
        e.acceptProposedAction()
        if p.lower().endswith(".json"):
            self.open_project(p)
        else:
            self.open_image(p)

    # ================================================================ actions
    def open_image(self, path=None):
        path = path or QFileDialog.getOpenFileName(self, "Open a photo", "", "Images (*.jpg *.jpeg *.png *.tif *.tiff *.webp)")[0]
        if not path:
            return
        from ..io.images import load_source
        try:
            src = load_source(path)
        except Exception as ex:
            QMessageBox.warning(self, "Cannot open", str(ex))
            return
        self.source = path
        self.mask_edits = {}
        self.frame_rect = None                     # a new photo starts with automatic framing
        self.completed_dir = None                  # corrections belong to the previous photo's artwork
        self.shown_settings = None
        self.clear_selection()
        self._edit_buttons()
        self._set_photo(src["rgb8"], path, src["size"])
        self.view_src.set_image(src["rgb8"])
        self.view_src.fit()
        self.view_art.clear()
        self.view_ana.clear()
        self.analysis_base = None
        self.anim.view.clear()
        self.view_mock.clear()
        self.mockup_key = None
        self.anim_key = None
        self.cmp_btn.setChecked(False)
        self._stats(None)
        self.tabs.setCurrentIndex(0)
        self.status.setText(f"{Path(path).name}: {src['size'][0]}×{src['size'][1]}, EXIF orientation "
                            f"{src['orientation']}. Choose a style and press Create portrait.")
        self._update_state()

    def _set_photo(self, rgb8, path, size):
        img = to_qimage(rgb8)
        self.src_thumb = img.scaled(560, 560, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.photo_thumb.set_image(self.src_thumb)
        self.photo_name.setText(Path(path).name)
        self.photo_meta.setText(self._photo_meta_text(size))
        self.photo_btn.setText("Replace…")
        self.photo_btn.setToolTip("Open a different photo (⌘O)")
        self.setWindowTitle(f"{Path(path).name} — Crowd Art")

    def _photo_meta_text(self, size):
        self.reframe_btn.setText("Reframed…" if self.frame_rect else "Reframe…")
        self.reframe_btn.setToolTip("Your own framing is used. Open to change it or go back to automatic framing (⌘⇧F)"
                                    if self.frame_rect else
                                    "Choose the framing yourself when the automatic one is wrong (⌘⇧F)")
        return f"{size[0]} × {size[1]} px" + (" · your framing" if self.frame_rect else "")

    def _style_preset(self):
        from ..schemas import StylePreset
        return StylePreset.load(PROJECT_ROOT / STYLES[self.style_key]["preset"])

    def reframe(self):
        """Stage 27: let the user frame the photo when the automatic framing got it wrong."""
        if not self.source or self.rendering:
            return
        from ..analysis.source import auto_frame_rect
        from ..io.images import load_source
        from .reframe import ReframeDialog, fit_aspect
        preset = self._style_preset()
        asp = preset.canvas["aspect"]
        key = (str(self.source), tuple(asp), STYLES[self.style_key]["preset"])
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            src = load_source(self.source)
            if key not in self._auto_frame:
                self._auto_frame[key] = auto_frame_rect(self.source, preset)[0]
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot reframe", str(ex))
            return
        QApplication.restoreOverrideCursor()
        W, H = src["size"]
        aspect = asp[0] / asp[1]
        auto = fit_aspect(self._auto_frame[key], aspect, W, H)
        start = fit_aspect(self.frame_rect, aspect, W, H) if self.frame_rect else auto
        dlg = ReframeDialog(to_qimage(src["rgb8"]), start, auto, aspect, self)
        if dlg.exec() != ReframeDialog.Accepted:
            return
        self.frame_rect = dlg.result_rect
        self.photo_meta.setText(self._photo_meta_text(src["size"]))
        self.status.setText("Your framing is set. Press Create portrait to use it." if self.frame_rect else
                            "Automatic framing. Press Create portrait to use it.")
        self._update_state()

    def write_annotations(self, jobdir):
        if not self.mask_edits:
            return None
        import cv2
        ann = dict(provenance="manual:desktop_mask_editor", masks_canvas={}, _base_dir=str(jobdir))
        for region, m in self.mask_edits.items():
            p = Path(jobdir) / f"mask_{region}.png"
            cv2.imwrite(str(p), (m.astype(np.uint8) * 255))
            ann["masks_canvas"][region] = p.name
        ap = Path(jobdir) / "annotations.json"
        ap.write_text(json.dumps(ann, indent=1))
        return str(ap)

    def render(self):
        if not self.source:
            self.status.setText("Open a photo first.")
            return
        self.generation += 1
        self.worker.cancel_event.set()            # ask any running job to stop; its result will be stale anyway
        jobdir = self.workdir / f"gen_{self.generation:04d}"
        jobdir.mkdir(parents=True, exist_ok=True)
        settings = self.settings_snapshot()
        kept = self.current_corrections()
        if kept:
            settings["corrections"] = kept
        job = dict(generation=self.generation, source=self.source, settings=settings,
                   dir=str(jobdir), annotations=self.write_annotations(jobdir))
        (jobdir / "job_snapshot.json").write_text(json.dumps(job, indent=1))
        st = STYLES[settings["style"]]
        refine = settings["optimize"] and settings["style"] != "aerial"     # the aerial engine has no refining passes
        self.render_job = dict(dir=jobdir, optimize=refine, stage=0, frac=0.0, t0=time.monotonic(),
                               stage_t0=time.monotonic(), iters=_preset_iterations(PROJECT_ROOT / st["preset"]),
                               preset=str(PROJECT_ROOT / st["preset"]), atlas=str(PROJECT_ROOT / st["atlas"]))
        self.rendering = True
        self.render_ov.start(self.src_thumb, STYLE_INFO[settings["style"]][0])
        self.render_ov.steps.steps = RenderOverlay.STEPS if refine else ("Analysing", "Composing", "Finishing")
        self.render_timer.start()
        self.status.setText(f"Making the portrait (generation {self.generation}, {STYLE_INFO[settings['style']][0]})…")
        self._update_state()
        self.request.emit(job)

    def cancel(self):
        self.worker.cancel_event.set()
        self.anim_worker.cancel_event.set()
        self.edit_worker.cancel_event.set()
        if self.rendering:
            self.render_ov.set_stage(self.render_ov.steps.current, "Stopping…", "The artwork on display stays as it is")

    def _stage_of(self, name):
        steps = self.render_ov.steps.steps
        return steps.index(name) if name in steps else len(steps) - 1

    def _set_render_stage(self, name, title, detail=""):
        j = self.render_job
        i = self._stage_of(name)
        if i != j["stage"]:
            j["stage"], j["stage_t0"] = i, time.monotonic()
        self.render_ov.set_stage(i, title, detail)

    def _render_tick(self):
        """Progress between log messages: file milestones + a gentle creep within each stage."""
        if not self.rendering:
            self.render_timer.stop()
            return
        j = self.render_job
        d = j["dir"]
        name = self.render_ov.steps.steps[j["stage"]]
        if name == "Analysing" and (d / "analysis/analysis.json").exists():
            self._set_render_stage("Composing", "Composing", "Placing the motifs by tone and feature")
        elif name == "Refining" and (d / "scene.json").exists():
            self._set_render_stage("Finishing", "Finishing", "Drawing the preview")
        bands = {"Analysing": (0.0, 0.16, 6.0), "Composing": (0.16, 0.30, 10.0), "Refining": None,
                 "Finishing": (0.92, 0.995, 4.0)}
        if not j["optimize"]:
            bands.update(Composing=(0.20, 0.60, 12.0), Finishing=(0.60, 0.98, 6.0))
        name = self.render_ov.steps.steps[j["stage"]]
        b = bands.get(name)
        if b is not None:
            lo, hi, tau = b
            dt = time.monotonic() - j["stage_t0"]
            j["frac"] = max(j["frac"], lo + (hi - lo) * (1 - math.exp(-dt / tau)))
        self.render_ov.set_progress(j["frac"])
        self.render_ov.tick()

    @Slot(int, str)
    def on_progress(self, gen, msg):
        if gen != self.generation:
            return
        if not self.rendering:
            self.status.setText(f"[gen {gen}] {msg}")
            return
        j = self.render_job
        try:
            if msg.startswith("placement:"):
                n = int(msg.split()[1])
                if j["optimize"]:
                    self._set_render_stage("Refining", "Refining the likeness", f"{n:,} motifs placed · pass 0 of {j['iters']}")
                    j["frac"] = max(j["frac"], 0.30)
                else:
                    self._set_render_stage("Finishing", "Finishing", f"{n:,} motifs placed · drawing the preview")
                self.preview_request.emit(gen, str(j["dir"] / "scene_init.json"), j["preset"], j["atlas"])
            elif msg.startswith("opt iter"):
                parts = msg.split()
                k = int(parts[2])
                n = next((int(p[2:]) for p in parts if p.startswith("n=")), None)
                self._set_render_stage("Refining", "Refining the likeness",
                                       f"Pass {k} of {j['iters']}" + (f" · {n:,} motifs" if n else ""))
                j["frac"] = max(j["frac"], 0.30 + 0.62 * min(k / max(j["iters"], 1), 1.0))
            elif msg.startswith("done:"):
                self._set_render_stage("Finishing", "Finishing", "Almost there")
                j["frac"] = 1.0
        except (ValueError, IndexError):
            pass
        detail = self.render_ov.detail.text()
        self.status.setText(f"Making the portrait — {self.render_ov.title.text()}" + (f" · {detail}" if detail else ""))
        self.status.setToolTip(f"Engine log (generation {gen}): {msg}")

    @Slot(int, QImage)
    def on_preview(self, gen, img):
        if gen == self.generation and self.rendering and not img.isNull():
            self.render_ov.set_preview(img)

    @Slot(int, str, str)
    def on_finished(self, gen, jobdir, err):
        if gen != self.generation:
            return                                  # stale: a newer request exists
        self.rendering = False
        self.render_timer.stop()
        self.render_ov.set_progress(1.0)
        self.render_ov.hide_animated()
        if err:
            cancelled = "cancel" in err.lower()
            self.status.setText(f"Generation {gen} did not complete: {err}. The previous artwork (if any) is unchanged.")
            self.pill.flash("Cancelled — the artwork on display is unchanged" if cancelled
                            else "The portrait could not be made — see the status bar", ok=False, ms=5000)
            self._update_state()
            return
        self.completed_dir = Path(jobdir)
        self.show_result()

    def show_result(self):
        from PIL import Image
        self.anim_pause()                          # the film belongs to the previous scene until re-prepared
        d = self.completed_dir
        art = np.asarray(Image.open(d / "artwork.png").convert("RGB"))
        self.view_art.set_image(art)
        self.view_art.fit()
        if self.sel_mask is None or self.sel_mask.shape != art.shape[:2]:
            self.sel_mask = np.zeros(art.shape[:2], np.uint8)
            self._redraw_selection()
        self._edit_buttons()
        f = np.load(d / "analysis/analysis_fields.npz")
        from ..color import linear_to_srgb
        rgb = (linear_to_srgb(f["rgb_lin"]) * 255).astype(np.uint8)
        if "valid" in f.files:                     # outside the photo the canvas is paper: show it as paper
            rgb[~f["valid"].astype(bool)] = np.median(art[:12, :12].reshape(-1, 3), 0).astype(np.uint8)
        self.analysis_base = rgb
        self.analysis_fields = {k: f[k] for k in ("subject", "accent") if k in f.files}
        # masks from a portrait of another canvas shape (e.g. Aerial 1:1 after People 4:5) no longer fit
        for k in [k for k, m in self.mask_edits.items() if m is not None and m.shape != rgb.shape[:2]]:
            del self.mask_edits[k]
        for k in ("subject", "accent"):
            if k in self.analysis_fields:              # the base always follows the portrait on display
                self.mask_edits["_base_" + k] = self.analysis_fields[k].astype(bool)
        self.refresh_analysis()
        self.view_ana.fit()
        self.view_art.set_compare_image(to_qimage(rgb))
        if self.cmp_btn.isChecked():
            self.view_art.set_compare(True)
        proj = json.loads((d / "project.json").read_text())
        self.shown_settings = dict(proj["settings"])
        try:
            prov = json.loads((d / "scene.json").read_text()).get("provenance", {})
        except Exception:
            prov = {}
        self.fx_last_effects = prov.get("effects") if self.shown_settings.get("style") == "aerial" else None
        self.fx_last.setText(self._fx_describe(self.fx_last_effects) if self.fx_last_effects is not None else "")
        self.status.setText(f"Done: {proj['n_figures']} figures, {proj['timing']['total_s']:.0f}s. "
                            f"Preset {proj['preset_id']}, seed {proj['seeds']['layout']}.")
        self._stats(proj)
        self._strip_add(proj)
        self._film_defaults(self.shown_settings.get("style", ""))
        self.mockup_key = None
        self.view_mock.clear()
        self.tabs.setCurrentIndex(2)
        self._update_state()

    def _film_defaults(self, style):
        """A fitting arrival order per family (nails top to bottom, butterflies from the centre),
        unless the user has picked an order themselves."""
        if self._order_user_set:
            return
        order = "top_down" if style.startswith("pin_nails") else "center_out" if style.startswith("butterflies") else "random"
        self.anim_order.setCurrentIndex(self.anim_order.findData(order))

    def _stats(self, proj):
        """Status bar and wall label for the artwork on display (None: nothing displayed)."""
        if proj is None:
            for w in (self.sb_style, self.sb_figures, self.sb_time):
                w.hide()
            return
        s = proj["settings"]
        key = s.get("style") if s.get("style") in STYLE_INFO else None
        name = STYLE_INFO[key][0] if key else proj.get("preset_id", "")
        ver = STYLE_INFO[key][1].replace(" · default", "") if key else ""
        n = proj["n_figures"]
        secs = proj.get("timing", {}).get("total_s", 0)
        self.sb_style.setText(f"{name} · {ver}" if ver else name)
        self.sb_figures.setText(f"{n:,} motifs")
        self.sb_time.setText(_fmt_secs(secs))
        for w in (self.sb_style, self.sb_figures, self.sb_time):
            w.show()
        motif = {"people": "people", "butterflies": "butterflies", "pin_nails": "pin\u00a0nails", "aerial": "people"}
        fam = next((v for k, v in motif.items() if (key or "").startswith(k)), "motifs")
        self.cap_title.setText(f"A crowd of {n:,} {fam}")
        src = Path(str(proj.get("source", ""))).name
        self.cap_sub.setText(f"after “{src}” · {name}{' ' + ver if ver else ''}")
        corr = len(s.get("corrections", []))
        self.cap_meta.setText(f"Variation {s.get('seed', proj['seeds']['layout'])} · made in {_fmt_secs(secs)}"
                              + (f" · {corr} correction{'s' if corr != 1 else ''}" if corr else "")
                              + ("" if s.get("optimize", True) else " · draft"))

    def _strip_add(self, proj):
        from PIL import Image
        d = self.completed_dir
        im = Image.open(d / "artwork.png").convert("RGB")
        im.thumbnail((140, 176))
        s = proj["settings"]
        key = s.get("style")
        name = STYLE_INFO[key][0] if key in STYLE_INFO else proj.get("preset_id", "")
        tip = f"{name} · {proj['n_figures']:,} motifs · variation {s.get('seed')}\n{Path(str(proj['source'])).name}"
        self.strip.add(str(d), to_qimage(np.asarray(im)), tip)

    def _open_from_strip(self, key):
        p = Path(key) / "project.json"
        if p.exists() and Path(key) != self.completed_dir:
            self.open_project(str(p))

    def current_mask(self, region):
        return self.mask_edits.get(region, self.mask_edits.get("_base_" + region))

    def refresh_analysis(self):
        if getattr(self, "analysis_base", None) is None:
            return
        ov = self.analysis_base.astype(np.float32).copy()
        sub = self.current_mask("subject")
        acc = self.current_mask("accent")
        if sub is not None:
            ov[~sub] *= 0.35
        if acc is not None:
            ov[acc] = 0.5 * ov[acc] + 0.5 * np.array([255, 220, 0])
        self.view_ana.set_image(ov.astype(np.uint8))

    def on_paint_mode(self, i):
        self.view_ana.paint_mode = [None, "add", "erase", "add", "erase"][i]
        self.paint_region = [None, "subject", "subject", "accent", "accent"][i]
        self.view_ana.setDragMode(QGraphicsView.NoDrag if i else QGraphicsView.ScrollHandDrag)
        self.view_ana.viewport().setCursor(Qt.CrossCursor if i else Qt.OpenHandCursor)
        if i:
            self.tabs.setCurrentIndex(1)

    @Slot(int, int, int, bool)
    def on_painted(self, x, y, r, add):
        reg = getattr(self, "paint_region", None)
        base = self.current_mask(reg) if reg else None
        if base is None:
            return
        m = base.copy()
        yy, xx = np.ogrid[:m.shape[0], :m.shape[1]]
        m[(xx - x) ** 2 + (yy - y) ** 2 <= r * r] = add
        self.mask_edits[reg] = m
        self.refresh_analysis()
        self.status.setText("Mask edited (recorded as a manual override). Create the portrait again to apply it.")

    def save_project(self):
        if not self.completed_dir:
            self.status.setText("Nothing completed to save yet.")
            return
        d = QFileDialog.getExistingDirectory(self, "Choose an empty folder for the project")
        if d:
            dst = Path(d) / self.completed_dir.name
            shutil.copytree(self.completed_dir, dst, dirs_exist_ok=False)
            self.status.setText(f"Saved project to {dst}")
            self.pill.flash(f"Project saved to {dst.parent.name}/{dst.name}")

    def open_project(self, path=None):
        path = path or QFileDialog.getOpenFileName(self, "Open project.json", "", "project.json")[0]
        if not path:
            return
        from ..pipeline import load_project
        try:
            proj, _ = load_project(path)              # verifies the scene hash
        except Exception as ex:
            QMessageBox.warning(self, "Cannot open project", str(ex))
            return
        self.completed_dir = Path(path).parent
        self.source = proj["source"]
        s = proj["settings"]
        self.gamma.setValue(int(round(s["gamma"] * 100)))
        self.density.setValue(s["density"])
        self.size.setValue(s["size"])
        self.contrast.setValue(s["contrast"])
        self.sharpness.setValue(float(s.get("sharpness", 1.0)))
        self.accent.setChecked(s["accent"])
        self.optimize.setChecked(bool(s.get("optimize", True)))
        self.seed.setValue(int(s["seed"]))
        if s.get("style") in STYLES:
            self.set_style(s["style"])
        self.set_caption(s.get("caption"))
        self.set_effects(s.get("effects"))
        self.frame_rect = list(s["frame"]["rect"]) if (s.get("frame") or {}).get("rect") else None
        try:                                        # show the photo too, when it is still where it was
            from ..io.images import load_source
            src = load_source(self.source)
            self._set_photo(src["rgb8"], self.source, src["size"])
            self.view_src.set_image(src["rgb8"])
            self.view_src.fit()
        except Exception:
            self.photo_name.setText(Path(str(self.source)).name)
            self.photo_meta.setText("photo not found")
        self.show_result()

    def export(self, fmt):
        if not self.completed_dir:
            self.status.setText("Create a portrait first; export uses the completed scene on display.")
            return
        path = QFileDialog.getSaveFileName(self, "Export", f"artwork.{ 'tif' if fmt == 'tiff' else 'png'}")[0]
        if not path:
            return
        self.pill.busy(f"Exporting {self.export_long.value():,} px {fmt.upper()}…")
        self.status.setText(f"Exporting {fmt.upper()} at {self.export_long.value()} px…")
        self.export_request.emit(str(self.completed_dir / "project.json"), path, self.export_long.value(), fmt,
                                 self.dpi.value())

    @Slot(str, str)
    def on_exported(self, msg, err):
        self.status.setText(msg or f"Export did not complete: {err}")
        self.pill.flash("Exported" if msg else "Export did not complete", ok=bool(msg))

    def _print_size(self, *_):
        L, dpi = self.export_long.value(), max(self.dpi.value(), 1)
        a = 0.8
        if self.completed_dir is not None and self.view_art.item.pixmap().width():
            pm = self.view_art.item.pixmap()
            a = min(pm.width(), pm.height()) / max(pm.width(), pm.height())
        s = round(L * a)
        cm_l, cm_s = 2.54 * L / dpi, 2.54 * s / dpi
        self.print_lbl.setText(f"{s:,} × {L:,} px · prints at {cm_s:.0f} × {cm_l:.0f} cm "
                               f"({cm_s / 2.54:.1f} × {cm_l / 2.54:.1f} in) at {dpi} dpi")
        i = self.export_presets.findData(L)
        if i >= 0 and self.export_presets.currentIndex() != i:
            self.export_presets.setCurrentIndex(i)

    # ================================================================ area corrections
    def current_corrections(self):
        """Corrections in effect on the displayed artwork, if it was made from the current photo.

        A full re-render keeps them (applied to the whole new layout); "redraw" is a re-roll of one
        layout and is not carried over.
        """
        if not self.completed_dir:
            return []
        proj = json.loads((self.completed_dir / "project.json").read_text())
        if str(proj.get("source")) != str(self.source):
            return []
        return [c for c in proj["settings"].get("corrections", []) if c.get("kind") != "redraw"]

    def on_select_mode(self, on):
        if on:
            if not self.completed_dir:
                self.status.setText("Create a portrait (or open a project) first; corrections act on the artwork on display.")
                self.sel_btn.setChecked(False)
                return
            if self.cmp_btn.isChecked():
                self.cmp_btn.setChecked(False)
            self.tabs.setCurrentWidget(self.view_art)
            self.status.setText("Paint over the part that looks wrong (Option-drag erases, right-drag pans, "
                                "scroll to zoom). Painting just around a part selects all of it. Then choose a fix and press Apply.")
        self.view_art.set_select_mode(on)
        if self.sel_tb.isChecked() != on:
            self.sel_tb.setChecked(on)
        if self.ta_sel_btn.isChecked() != self.sel_btn.isChecked():
            self.ta_sel_btn.setChecked(self.sel_btn.isChecked())
        for b in (self.sel_btn, self.ta_sel_btn):
            b.setText("Painting…" if b.isChecked() else "Select area")

    def _adj_values(self):
        """The area controls that are away from 1.00 (the "adjust" correction record)."""
        return {k: round(w.value(), 2) for k, w in self.adj.items() if abs(w.value() - 1.0) > 1e-6}

    def _adj_changed(self):
        adjust = self.fix_kind.currentData() == "adjust"
        self.adj_box.setVisible(adjust)
        self.adj_reset.setEnabled(bool(self._adj_values()))
        self.ta_reset.setEnabled(bool(self._adj_values()))
        self._edit_buttons()

    def _sel_raster(self):
        from ..analysis.corrections import StrokeRaster
        if getattr(self, "_raster", None) is None or self._raster.m is not self.sel_mask:
            self._raster = StrokeRaster(self.sel_mask, max(self.sel_mask.shape))
        return self._raster

    @Slot(float, float, float, float, float, bool)
    def on_stroke(self, x0, y0, x1, y1, r, add):
        if self.sel_mask is None:
            return
        L = float(max(self.sel_mask.shape))
        st = [x0 / L, y0 / L, x1 / L, y1 / L, r / L, int(add)]
        self.sel_strokes.append(st)
        self.sel_fill = True
        self._sel_raster().add(st)
        self._sel_timer.start()                    # coalesce overlay updates while dragging

    @Slot(bool)
    def on_stroke_end(self, add):
        """Brush released: end the stroke; with "Fill closed shapes", select what it encloses."""
        if self.sel_mask is None or not self.sel_strokes:
            return
        from ..analysis.corrections import END_FILL, END_ONLY
        mk = [0.0, 0.0, 0.0, 0.0, 0.0, END_FILL if (add and self.sel_autofill.isChecked()) else END_ONLY]
        self.sel_strokes.append(mk)
        before = int(self.sel_mask.sum())
        self._sel_raster().add(mk)
        if int(self.sel_mask.sum()) > before:
            self.pill.flash("Closed shape filled · Option-drag to erase part of it")
        self._sel_refresh()

    def _redraw_selection(self):
        from ..analysis.corrections import draw_strokes
        if self.sel_mask is None:
            return
        self.sel_mask[:] = 0
        self._raster = None
        draw_strokes(self.sel_mask, self.sel_strokes, max(self.sel_mask.shape))
        self._sel_refresh()

    def _sel_refresh(self):
        import cv2
        m = self.sel_mask
        if m is None or not m.any():
            self.view_art.set_selection(None)
            return
        edge = m & ~cv2.erode(m, np.ones((3, 3), np.uint8))
        rgba = np.zeros(m.shape + (4,), np.uint8)
        if self.sel_fill:                          # while painting: a light tint shows what is selected
            rgba[m > 0] = (40, 150, 255, 32)
        rgba[edge > 0] = (20, 110, 255, 235)       # after a correction only the outline, to judge the result
        h, w = m.shape
        self.view_art.set_selection(QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy())

    def clear_selection(self):
        self.sel_strokes = []
        self._raster = None
        if self.sel_mask is not None:
            self.sel_mask[:] = 0
        self.view_art.set_selection(None)

    def _working_copy(self):
        """Corrections edit a project inside the app's job folder; an opened project is copied first."""
        d = self.completed_dir
        try:
            d.resolve().relative_to(self.workdir.resolve())
            return d
        except ValueError:
            k = 1
            while (self.workdir / f"edit_{k:03d}_{d.name}").exists():
                k += 1
            dst = self.workdir / f"edit_{k:03d}_{d.name}"
            shutil.copytree(d, dst)
            self.completed_dir = dst
            return dst

    def apply_correction(self):
        if self.edit_busy:
            return
        if not self.completed_dir:
            self.status.setText("Create a portrait (or open a project) first.")
            return
        if self.sel_mask is None or not self.sel_mask.any():
            self.status.setText("Select an area first: press Select area and paint over the part to fix.")
            self.pill.flash("Paint the area first (S)", ok=False)
            return
        kind = self.fix_kind.currentData()
        corr = dict(kind=kind, amount=2, strokes=self.sel_strokes)
        if kind == "adjust":
            corr["adjust"] = self._adj_values()
            if not corr["adjust"]:
                self.status.setText("Move at least one of the area controls away from 1.00 first.")
                self.pill.flash("Move a slider first", ok=False)
                return
            what = ", ".join(f"{self.adj[k].title_lbl.text().lower()} {v:.2f}" for k, v in corr["adjust"].items())
        else:
            what = self.fix_kind.currentText().lower()
        d = self._working_copy()
        self._edit_send("apply", d, corr, f"Refining the area: {what}…")

    def edit_step(self, action):
        if self.edit_busy or not self.completed_dir:
            return
        self._edit_send(action, self._working_copy(), {}, "Undoing…" if action == "undo" else "Redoing…")

    def _edit_send(self, action, d, corr, msg):
        self.edit_busy = True
        self._edit_buttons()
        self.pill.busy(msg)
        self.status.setText(msg)
        self.edit_request.emit(action, str(d / "project.json"), corr)

    def _edit_progress(self, m):
        self.status.setText(m)

    @Slot(str, str, dict, str)
    def on_edit_done(self, action, project, summary, err):
        self.edit_busy = False
        d = Path(project).parent
        if err:
            self.status.setText(f"Correction did not complete: {err}. The artwork is unchanged.")
            self.pill.flash("Correction did not complete — the artwork is unchanged", ok=False)
        elif self.completed_dir is not None and d == self.completed_dir:
            from PIL import Image
            self.anim_pause()
            self.view_art.item.setPixmap(QPixmap.fromImage(to_qimage(
                np.asarray(Image.open(d / "artwork.png").convert("RGB")))))
            self.view_art.detail.hide()            # zoom stays where it is; the sharp detail re-renders
            self.view_art.schedule_detail()
            proj = json.loads((d / "project.json").read_text())
            self._stats(proj)
            self._strip_add(proj)
            if action == "apply":
                self.sel_fill = False
                self._sel_refresh()
                from ..analysis.corrections import KINDS
                kname = "adjusted" if summary["kind"] == "adjust" else KINDS[summary["kind"]].lower()
                self.status.setText(f"Correction {summary['step']} ({kname}): "
                                    f"{summary['removed']} figures out, {summary['added']} in, "
                                    f"{summary['seconds']:.1f}s. Undo with Cmd+Z. File > Save project… keeps it.")
                self.pill.flash(f"Area refined in {summary['seconds']:.1f} s · ⌘Z to undo")
            elif summary:
                self.status.setText(f"{'Undone' if action == 'undo' else 'Redone'}: "
                                    f"{summary['step']} of {summary['available']} corrections in effect.")
                self.pill.flash("Undone" if action == "undo" else "Redone")
            else:
                self.status.setText(f"Nothing to {action}.")
                self.pill.done()
        else:
            self.pill.done()
        self._edit_buttons()

    def _edit_buttons(self):
        n = avail = 0
        if self.completed_dir is not None and (self.completed_dir / "project.json").exists():
            from ..editing import history
            h = history(self.completed_dir / "project.json")
            n, avail = h["pointer"], len(h["steps"])
        busy = self.edit_busy
        self.undo_btn.setEnabled(n > 0 and not busy)
        self.redo_btn.setEnabled(avail > n and not busy)
        self.act_undo.setEnabled(n > 0 and not busy)
        self.act_redo.setEnabled(avail > n and not busy)
        need_adj = self.fix_kind.currentData() == "adjust" and not self._adj_values()
        self.apply_btn.setEnabled(not busy and self.completed_dir is not None and not need_adj)
        self.apply_btn.setToolTip("Move at least one area control away from 1.00" if need_adj else
                                  "Redo the selected area with this fix (⌘↩)")
        no_adj = not self._adj_values()
        self.ta_apply.setEnabled(not busy and self.completed_dir is not None and not no_adj)
        self.ta_apply.setToolTip("Create a portrait first" if self.completed_dir is None else
                                 "Move at least one slider away from 1.00" if no_adj else
                                 "Change only the selected area (⌘↩ applies the fix chosen in Refine an area)")
        self.edit_lbl.setText("No corrections." if n == 0 and avail == 0 else
                              f"{n} correction{'s' if n != 1 else ''} applied" +
                              (f" ({avail - n} undone)" if avail > n else "") + ".")

    # ================================================================ sharp zoom
    @Slot(float, float, float, float, float)
    def on_detail_wanted(self, x0, y0, x1, y1, zoom):
        if not self.completed_dir:
            return
        self.detail_id += 1
        proj = str(self.completed_dir / "project.json")
        cap = self.DETAIL_MAX_LONG / 1402
        dpr = self.view_art.devicePixelRatioF()
        f1 = min(zoom, cap)
        self.detail_refine = (self.detail_id, (proj, min(zoom * dpr, cap), x0, y0, x1, y1)) if dpr > 1.01 and f1 < cap else None
        self._detail_send(self.detail_id, (proj, f1, x0, y0, x1, y1))

    def _detail_send(self, rid, args):
        if self.detail_busy:
            self.detail_next = (rid, args)
            return
        self.detail_busy = True
        self.detail_request.emit(rid, *args)

    @Slot(int, QImage, int, int, float)
    def on_detail(self, rid, img, x0, y0, f):
        self.detail_busy = False
        if rid == self.detail_id and not img.isNull():
            self.view_art.show_detail(img, x0, y0, f)
        if self.detail_next is not None:
            nxt, self.detail_next = self.detail_next, None
            self._detail_send(*nxt)
        elif self.detail_refine is not None and self.detail_refine[0] == self.detail_id:
            nxt, self.detail_refine = self.detail_refine, None
            self._detail_send(*nxt)

    # ================================================================ gallery mockup
    def _mockup_key(self):
        p = self.completed_dir / "project.json"
        return (str(p), p.stat().st_mtime_ns, self.mock_frame.currentData(), self.mock_wall.currentData())

    def _mockup_choice(self):
        if self.tabs.currentWidget() is self.view_mock:
            self.show_mockup()

    def show_mockup(self, switch=False):
        """Bring the Mockup view up to date with the artwork and the frame / wall choice."""
        if not self.completed_dir:
            if switch:
                self.status.setText("Create a portrait first; the mockup frames the artwork on display.")
            return
        if switch:
            self.tabs.setCurrentWidget(self.view_mock)  # _on_tab calls back here
            return
        key = self._mockup_key()
        if key == self.mockup_key:
            return
        self.mockup_key = key
        self.mockup_id += 1
        self.pill.busy("Framing the artwork…")
        self.mockup_request.emit(self.mockup_id, key[0], key[2], key[3], "")

    def save_mockup(self):
        if not self.completed_dir:
            self.status.setText("Create a portrait first; the mockup frames the artwork on display.")
            return
        path = QFileDialog.getSaveFileName(self, "Save gallery mockup", "mockup.png", "PNG image (*.png)")[0]
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        key = self._mockup_key()
        self.mockup_id += 1
        self.pill.busy("Framing and saving the mockup…")
        self.mockup_request.emit(self.mockup_id, key[0], key[2], key[3], path)

    @Slot(int, QImage, str, str)
    def on_mockup(self, rid, img, path, err):
        if err:
            self.mockup_key = None
            self.status.setText(f"The mockup could not be made: {err}")
            self.pill.flash("The mockup could not be made", ok=False)
            return
        if path:
            self.status.setText(f"Saved the gallery mockup ({self.mock_frame.currentText().lower()} frame, "
                                f"{self.mock_wall.currentText().lower()} wall) to {path}")
            self.pill.flash("Mockup saved")
        else:
            self.pill.done()
        if rid == self.mockup_id or path:
            first = self.view_mock.item.pixmap().isNull()
            self.view_mock.set_qimage(img)
            if first or not path:
                self.view_mock.fit()
            self._update_bar()

    # ================================================================ film
    def anim_params(self):
        return dict(order=self.anim_order.currentData(), gather=self.anim_gather.value(),
                    motion=self.anim_motion.currentData(), film=self.film_kind.currentData())

    def _film_changed(self, _):
        film = self.film_kind.currentData()
        self.film_hint.setText(FILM_TIPS[film])
        for w in self.gather_only:
            w.setEnabled(film == "gather")
        if self.tabs.currentWidget() is self.anim and self.completed_dir is not None and self.anim_duration > 0:
            self.anim_start(restart=True)          # instant feedback while the film is on screen

    def _film_caption(self):
        p = self.anim_params()
        if p["film"] == "reveal":
            return "Reveal · camera pulls back from the eyes"
        return f"Gather · {self.anim_motion.currentText().lower()} · {self.anim_order.currentText().lower()}"

    def anim_start(self, restart=False):
        """Show the Animation view and play; prepares the animation first if needed."""
        if not self.completed_dir:
            self.status.setText("Create a portrait first; the animation uses the completed scene on display.")
            return
        self.tabs.setCurrentWidget(self.anim)
        key = (str(self.completed_dir), (self.completed_dir / "project.json").stat().st_mtime_ns,
               json.dumps(self.anim_params(), sort_keys=True))
        if key != self.anim_key:
            self.anim_key = key
            self.anim_gen += 1
            self.anim_playing = False
            self.anim.set_playing(False)
            self.anim_timer.stop()
            self.anim_busy = False
            self.anim_pending = None
            self.anim_duration = 0.0
            self.anim.play.setEnabled(False)
            self.anim.caption.setText(self._film_caption())
            self.status.setText("Preparing the animation (motion paths and moving figures)…")
            self.pill.busy("Preparing the animation…")
            self.anim_prepare.emit(self.anim_gen, str(self.completed_dir / "project.json"), 1402, self.anim_params())
            return                                 # on_anim_ready starts playback
        if self.anim_duration <= 0:
            return                                 # still preparing
        if restart or self.anim_t >= self.anim_duration:
            self.anim_t = 0.0
        self.anim_play()

    @Slot(int, float, str)
    def on_anim_ready(self, gen, duration, err):
        if gen != self.anim_gen:
            return
        if err:
            self.anim_key = None
            self.status.setText(f"The animation could not be prepared: {err}")
            self.pill.flash("The animation could not be prepared", ok=False)
            return
        self.pill.done()
        self.anim_duration = duration
        self.anim_t = 0.0
        self.anim.play.setEnabled(True)
        self.anim_first = True
        self.status.setText(f"Animation ready: {duration:.1f}s. Zoom in while it plays to watch the motifs move.")
        self.anim_play()

    def anim_play(self):
        self.anim_playing = True
        self.anim.set_playing(True)
        self.anim_clock = time.monotonic() - self.anim_t
        self.anim_timer.start()

    def anim_pause(self):
        self.anim_playing = False
        self.anim.set_playing(False)
        self.anim_timer.stop()

    def anim_toggle(self):
        if self.anim_playing:
            self.anim_pause()
        else:
            self.anim_start()

    def on_anim_tick(self):
        if not self.anim_playing:
            return
        t = time.monotonic() - self.anim_clock
        if t >= self.anim_duration:
            if self.anim_loop.isChecked():
                self.anim_clock = time.monotonic()
                t = 0.0
            else:
                t = self.anim_duration
                self.anim_pause()
        self.anim_t = t
        self._anim_request(t)

    def anim_scrub(self, v):
        if self.anim_duration > 0:
            self.anim_t = self.anim_duration * v / 1000
            self._anim_request(self.anim_t)

    def _anim_request(self, t):
        if self.anim_busy:
            self.anim_pending = t                  # keep only the newest request
            return
        self.anim_busy = True
        self.anim_pending = None
        self.anim_render.emit(self.anim_gen, float(t))

    @Slot(int, float, QImage)
    def on_anim_frame(self, gen, t, img):
        if gen != self.anim_gen:
            return
        self.anim_busy = False
        first_image = self.anim.view.item.pixmap().isNull()
        self.anim.view.item.setPixmap(QPixmap.fromImage(img))
        self.anim.view.scene().setSceneRect(self.anim.view.item.boundingRect())
        if self.anim_first:
            self.anim.view.fit()
            self.anim_first = False
        if first_image:
            self._update_bar()
        self.anim.time_lbl.setText(f"{t:.1f} / {self.anim_duration:.1f} s")
        if not self.anim.slider.isSliderDown():
            self.anim.slider.setValue(int(round(1000 * t / max(self.anim_duration, 1e-6))))
        if self.anim_pending is not None and not self.anim_playing:
            self._anim_request(self.anim_pending)

    def export_video(self):
        if not self.completed_dir:
            self.status.setText("Create a portrait first; the animation uses the completed scene on display.")
            return
        path = QFileDialog.getSaveFileName(self, "Export animation", "animation.mp4", "MP4 video (*.mp4)")[0]
        if not path:
            return
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        self.anim_pause()
        self.pill.busy("Exporting the animation…", 0)
        self.status.setText("Exporting the animation…")
        self.anim_export.emit(str(self.completed_dir / "project.json"), path, self.video_long.value(),
                              self.anim_params())

    @Slot(int, int)
    def on_anim_progress(self, k, n):
        if self.pill.isVisible():
            self.pill.busy(f"Exporting the animation · frame {k} of {n}", 100 * k / max(n, 1))
        if k % 15 == 0 or k == n:
            self.status.setText(f"Exporting the animation: frame {k} of {n}…")

    @Slot(str, str)
    def on_anim_exported(self, msg, err):
        self.status.setText(msg or f"Animation export did not complete: {err}")
        self.pill.flash("Animation exported" if msg else "Animation export did not complete", ok=bool(msg))

    def closeEvent(self, e):
        QApplication.instance().removeEventFilter(self)
        self.worker.cancel_event.set()
        self.anim_worker.cancel_event.set()
        self.anim_timer.stop()
        self.render_timer.stop()
        self.thread.quit()
        self.anim_thread.quit()
        self.detail_thread.quit()
        self.export_thread.quit()
        self.edit_worker.cancel_event.set()
        self.edit_thread.quit()
        self.edit_thread.wait(8000)
        self.thread.wait(8000)
        self.anim_thread.wait(8000)
        self.detail_thread.wait(8000)
        self.export_thread.wait(8000)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Crowd Art")
    app.setApplicationDisplayName("Crowd Art")
    icon = Path(__file__).resolve().parent / "assets" / "app_icon_rounded.png"
    if icon.exists():                              # Dock and window icon: the crowd cameo logo
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        if sys.argv[1].endswith(".json"):
            w.open_project(sys.argv[1])            # a saved project.json: artwork + film without re-rendering
        else:
            w.open_image(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
