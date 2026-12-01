"""Image views of the desktop app.

ZoomView: zoomable image view on a 'gallery wall' (soft drop shadow around the picture),
with optional mask painting (Analysis tab), area selection for corrections and a
before/after split (Artwork tab), and the sharp-zoom detail overlay.

AnimPanel: the Animation tab - a ZoomView plus a transport bar (play/pause, replay, scrubber, time).
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView, QFrame, QHBoxLayout, QSlider, QToolButton,
                               QVBoxLayout, QWidget)

from . import icons
from .theme import Fonts, color, manager
from .widgets import label


def to_qimage(rgb8):
    rgb8 = np.ascontiguousarray(rgb8)
    h, w = rgb8.shape[:2]
    return QImage(rgb8.data, w, h, 3 * w, QImage.Format_RGB888).copy()


class ZoomView(QGraphicsView):
    """Zoomable image view; optionally paints a mask with the left mouse button.

    Zoom: mouse wheel / trackpad scroll (proportional to the scroll amount, so a
    trackpad's many small events do not compound), trackpad pinch, or the
    View menu. Zoom is clamped between half the fit-to-window size and 16
    screen px per image px. Double-click fits the image to the window.
    """
    painted = Signal(int, int, int, bool)          # x, y, radius (image px), add?
    stroke = Signal(float, float, float, float, float, bool)   # area selection: x0, y0, x1, y1, r (image px), add?
    stroke_end = Signal(bool)                      # area selection: the brush was released (add stroke?)
    detail_wanted = Signal(float, float, float, float, float)   # visible x0, y0, x1, y1 (image px), zoom
    scale_changed = Signal(float)                  # screen px per image px, after a zoom / fit
    MAX_SCALE = 16.0                               # screen px per image px (figures stay within ~2x of their sprite resolution)
    FIT_MARGIN = 28                                # screen px of wall around a fitted picture

    def __init__(self, placeholder=("", "")):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.NoFrame)
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.placeholder = placeholder
        self.shadow = True                         # soft drop shadow of the picture on the wall
        self._fitted = False                       # True while the picture is fitted: it stays fitted on resize
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setRenderHint(QPainter.Antialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)   # the wall shadow follows the picture
        # no scroll bars on the wall: pan by dragging (or two-finger scroll sideways); the bars still drive panning
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.paint_mode = None                     # None | "add" | "erase"
        self.brush = 12
        # sharp-zoom overlay (enabled for the artwork view only)
        self.detail_enabled = False
        self.detail = QGraphicsPixmapItem()
        self.detail.setZValue(1)
        self.detail.setTransformationMode(Qt.SmoothTransformation)
        self.detail.hide()
        self.scene().addItem(self.detail)
        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.setInterval(150)
        self._detail_timer.timeout.connect(self._want_detail)
        self.horizontalScrollBar().valueChanged.connect(self.schedule_detail)
        self.verticalScrollBar().valueChanged.connect(self.schedule_detail)
        # before / after: the photo, clipped to the left of a draggable divider (artwork view)
        self.compare_on = False
        self.split = 0.5
        self._split_drag = False
        self.cmp_clip = QGraphicsRectItem()
        self.cmp_clip.setPen(QPen(Qt.NoPen))
        self.cmp_clip.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)
        self.cmp_clip.setZValue(2)
        self.cmp_clip.hide()
        self.scene().addItem(self.cmp_clip)
        self.cmp_img = QGraphicsPixmapItem(self.cmp_clip)
        self.cmp_img.setTransformationMode(Qt.SmoothTransformation)
        # area selection for corrections (artwork view): left-drag paints, Option/Alt-drag erases,
        # right- or middle-drag pans, the wheel / pinch zooms as usual
        self.select_mode = False
        self.brush_screen = 24.0                   # brush radius in screen px (same feel at any zoom)
        self._last = None
        self._pan = None
        self.sel = QGraphicsPixmapItem()
        self.sel.setZValue(3)
        self.sel.hide()
        self.scene().addItem(self.sel)
        self.cursor_ring = QGraphicsEllipseItem()
        pen = QPen(QColor(20, 110, 255))
        pen.setCosmetic(True)
        pen.setWidthF(1.5)
        self.cursor_ring.setPen(pen)
        self.cursor_ring.setZValue(4)
        self.cursor_ring.hide()
        self.scene().addItem(self.cursor_ring)

    # ------------------------------------------------------------ image
    def set_image(self, rgb8):
        self.set_qimage(to_qimage(rgb8))

    def set_qimage(self, img):
        self.item.setPixmap(QPixmap.fromImage(img))
        self.scene().setSceneRect(self.item.boundingRect())
        self.detail.hide()
        self._layout_compare()
        self.schedule_detail()
        self.viewport().update()

    def clear(self):
        self.item.setPixmap(QPixmap())
        self.detail.hide()
        self.set_compare(False)
        self.viewport().update()

    # ------------------------------------------------------------ wall, shadow, placeholder, divider
    def drawBackground(self, p, rect):
        p.save()
        p.resetTransform()
        vp = QRectF(self.viewport().rect())
        p.fillRect(vp, color("wall"))
        if self.shadow and not self.item.pixmap().isNull():
            r = QRectF(self.mapFromScene(self.item.sceneBoundingRect()).boundingRect())
            sh = manager().tokens["shadow"]
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            strong = 0.9 if manager().name == "dark" else 1.0
            for i in range(14, 0, -1):
                a = int(strong * 16 * (1 - i / 15) ** 2) + 1
                p.setBrush(QColor(sh[0], sh[1], sh[2], a))
                p.drawRoundedRect(r.adjusted(-i, -i + 4, i, i + 4), i, i)
        p.restore()

    def drawForeground(self, p, rect):
        if self.item.pixmap().isNull():
            title, sub = self.placeholder
            if title:
                p.save()
                p.resetTransform()
                vp = QRectF(self.viewport().rect())
                p.setPen(color("text2"))
                p.setFont(Fonts.font("serif", 22))
                p.drawText(vp.adjusted(40, 0, -40, -30), Qt.AlignCenter | Qt.TextWordWrap, title)
                p.setPen(color("text3"))
                p.setFont(Fonts.font("ui", 13))
                p.drawText(vp.adjusted(40, 44, -40, 0), Qt.AlignCenter | Qt.TextWordWrap, sub)
                p.restore()
            return
        if not self.compare_on:
            return
        p.save()
        p.resetTransform()
        p.setRenderHint(QPainter.Antialiasing)
        ir = QRectF(self.mapFromScene(self.item.sceneBoundingRect()).boundingRect())
        vp = QRectF(self.viewport().rect())
        vis = ir & vp
        x = self._divider_x()
        if vis.left() - 1 <= x <= vis.right() + 1:
            p.setPen(QPen(QColor(0, 0, 0, 60), 4))
            p.drawLine(QPointF(x, vis.top()), QPointF(x, vis.bottom()))
            p.setPen(QPen(QColor(255, 255, 255, 235), 2))
            p.drawLine(QPointF(x, vis.top()), QPointF(x, vis.bottom()))
            cy = vis.center().y()
            p.setPen(QPen(QColor(0, 0, 0, 40), 1))
            p.setBrush(QColor(255, 255, 255, 245))
            p.drawEllipse(QPointF(x, cy), 17, 17)
            pen = QPen(QColor(30, 28, 24), 1.6)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            for s in (-1, 1):
                path = QPainterPath(QPointF(x + s * 3.5, cy - 4.5))
                path.lineTo(x + s * 8, cy)
                path.lineTo(x + s * 3.5, cy + 4.5)
                p.drawPath(path)
        f = Fonts.font("ui", 10.5, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        p.setFont(f)
        for text, left in (("PHOTO", True), ("ARTWORK", False)):
            if (left and x < vis.left() + 90) or (not left and x > vis.right() - 110):
                continue
            w = p.fontMetrics().horizontalAdvance(text) + 20
            r = QRectF(vis.left() + 14 if left else vis.right() - 14 - w, vis.top() + 14, w, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 18, 16, 150))
            p.drawRoundedRect(r, 11, 11)
            p.setPen(QColor(255, 255, 255, 240))
            p.drawText(r, Qt.AlignCenter, text)
        p.restore()

    # ------------------------------------------------------------ before / after
    def set_compare_image(self, img):
        """The 'before' picture (QImage, any size: it is stretched over the artwork's extent)."""
        if img is None or img.isNull():
            self.cmp_img.setPixmap(QPixmap())
            self.set_compare(False)
            return
        self.cmp_img.setPixmap(QPixmap.fromImage(img))
        self._layout_compare()

    def has_compare(self):
        return not self.cmp_img.pixmap().isNull() and not self.item.pixmap().isNull()

    def set_compare(self, on):
        self.compare_on = bool(on) and self.has_compare()
        self.cmp_clip.setVisible(self.compare_on)
        self.viewport().setMouseTracking(self.compare_on or self.select_mode)
        if not self.compare_on and not self.select_mode:
            self.viewport().setCursor(Qt.OpenHandCursor)
        self._layout_compare()
        self.viewport().update()

    def _layout_compare(self):
        r = self.item.boundingRect()
        pm = self.cmp_img.pixmap()
        if r.isEmpty() or pm.isNull():
            return
        self.cmp_img.setTransform(QTransform.fromScale(r.width() / pm.width(), r.height() / pm.height()))
        self.cmp_clip.setRect(QRectF(0, 0, r.width() * self.split, r.height()))

    def set_split(self, f):
        self.split = float(np.clip(f, 0.0, 1.0))
        self._layout_compare()
        self.viewport().update()

    def _divider_x(self):
        r = self.item.boundingRect()
        return self.mapFromScene(QPointF(r.width() * self.split, 0)).x()

    def _near_divider(self, pos):
        return self.compare_on and abs(pos.x() - self._divider_x()) <= 18

    # ------------------------------------------------------------ selection
    def set_select_mode(self, on):
        self.select_mode = bool(on)
        if on and self.compare_on:
            self.set_compare(False)
        self.setDragMode(QGraphicsView.NoDrag if on else QGraphicsView.ScrollHandDrag)
        self.viewport().setMouseTracking(bool(on) or self.compare_on)
        self.viewport().setCursor(Qt.CrossCursor if on else Qt.OpenHandCursor)
        if not on:
            self.cursor_ring.hide()
        self._last = self._pan = None

    def set_selection(self, img):
        """Overlay of the selected area (QImage at image resolution), or None to hide it."""
        if img is None:
            self.sel.hide()
            return
        self.sel.setPixmap(QPixmap.fromImage(img))
        self.sel.show()

    def _brush_r(self):
        return self.brush_screen / max(self.transform().m11(), 1e-6)

    def _ring(self, p):
        r = self._brush_r()
        self.cursor_ring.setRect(p.x() - r, p.y() - r, 2 * r, 2 * r)
        self.cursor_ring.show()

    def leaveEvent(self, e):
        self.cursor_ring.hide()
        super().leaveEvent(e)

    # ------------------------------------------------------------ sharp zoom
    def schedule_detail(self, *_):
        if self.detail_enabled:
            self._detail_timer.start()

    def _want_detail(self):
        if self.item.pixmap().isNull():
            return
        s = self.transform().m11()
        if s <= 1.05:                              # preview pixels are already at (or below) screen size
            self.detail.hide()
            return
        vis = self.mapToScene(self.viewport().rect()).boundingRect() & self.item.boundingRect()
        if vis.isEmpty():
            return
        self.detail_wanted.emit(vis.left(), vis.top(), vis.right(), vis.bottom(), s)

    def show_detail(self, img, x0, y0, f):
        """Overlay a render of image-px region starting at detail px (x0, y0), f detail px per image px."""
        self.detail.setPixmap(QPixmap.fromImage(img))
        self.detail.setPos(x0 / f, y0 / f)
        self.detail.setScale(1.0 / f)
        self.detail.show()

    # ------------------------------------------------------------ zoom
    def _fit_scale(self):
        r = self.item.boundingRect()
        if r.isEmpty():
            return 1.0
        vp = self.viewport().rect()
        m = self.FIT_MARGIN
        return max(0.01, min((vp.width() - 2 * m) / r.width(), (vp.height() - 2 * m) / r.height()))

    def zoom_by(self, f):
        """Multiply the zoom by f, clamped to [0.5 x fit, MAX_SCALE]."""
        if self.item.pixmap().isNull() or not np.isfinite(f) or f <= 0:
            return
        cur = self.transform().m11()
        target = float(np.clip(cur * f, 0.5 * self._fit_scale(), self.MAX_SCALE))
        if cur > 0 and abs(target / cur - 1.0) > 1e-6:
            self.scale(target / cur, target / cur)
            self.schedule_detail()
            self.zoom_changed()

    def actual_size(self):
        self.resetTransform()
        self.schedule_detail()
        self.scale_changed.emit(1.0)

    # any explicit transform change ends the "fitted" state (also when tools drive the view directly)
    def set_bottom_band(self, px):
        """Keep `px` screen pixels at the bottom free for the floating bar (wall colour, no picture)."""
        self.setViewportMargins(0, 0, 0, int(px))

    def scale(self, sx, sy):
        self._fitted = False
        super().scale(sx, sy)
        self.scale_changed.emit(self.transform().m11())

    def resetTransform(self):
        self._fitted = False
        super().resetTransform()
        self.scale_changed.emit(1.0)

    def fit(self):
        if self.item.pixmap().isNull():
            return
        s = self._fit_scale()
        self.resetTransform()
        self.scale(s, s)
        self.centerOn(self.item.boundingRect().center())
        self._fitted = True
        self.schedule_detail()
        self.scale_changed.emit(s)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fitted:                           # a fitted picture stays fitted when the window changes
            self.fit()
        self.schedule_detail()

    def showEvent(self, e):
        super().showEvent(e)
        if self._fitted:                           # fitted while hidden (another view was on screen)
            self.fit()

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy == 0:                                # horizontal scroll / gesture end: pan, never zoom
            super().wheelEvent(e)
            return
        self.zoom_by(1.0015 ** dy)                 # one mouse-wheel notch (120) = x1.2
        e.accept()

    def viewportEvent(self, e):
        if e.type() == QEvent.NativeGesture and e.gestureType() == Qt.ZoomNativeGesture:
            self.zoom_by(1.0 + e.value())          # trackpad pinch
            return True
        return super().viewportEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.select_mode:
            e.accept()
            return
        if not self.paint_mode:
            self.fit()
        else:
            super().mouseDoubleClickEvent(e)

    def _paint(self, e):
        p = self.mapToScene(e.position().toPoint())
        self.painted.emit(int(p.x()), int(p.y()), self.brush, self.paint_mode == "add")

    def mousePressEvent(self, e):
        if self.select_mode:
            if e.button() == Qt.LeftButton:
                p = self.mapToScene(e.position().toPoint())
                self._last = p
                self._stroke_add = not (e.modifiers() & Qt.AltModifier)
                self.stroke.emit(p.x(), p.y(), p.x(), p.y(), self._brush_r(), self._stroke_add)
            elif e.button() in (Qt.RightButton, Qt.MiddleButton):
                self._pan = e.position()
                self.viewport().setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        if e.button() == Qt.LeftButton and self._near_divider(e.position()):
            self._split_drag = True
            e.accept()
            return
        if self.paint_mode and e.button() == Qt.LeftButton:
            self._paint(e)
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.select_mode:
            p = self.mapToScene(e.position().toPoint())
            self._ring(p)
            if self._last is not None and e.buttons() & Qt.LeftButton:
                # a segment once the brush has moved a quarter of its radius (keeps strokes compact)
                if (p - self._last).manhattanLength() >= 0.25 * self._brush_r():
                    self.stroke.emit(self._last.x(), self._last.y(), p.x(), p.y(), self._brush_r(),
                                     not (e.modifiers() & Qt.AltModifier))
                    self._last = p
            elif self._pan is not None:
                d = e.position() - self._pan
                self._pan = e.position()
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(round(d.x())))
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(round(d.y())))
            e.accept()
            return
        if self._split_drag:
            p = self.mapToScene(e.position().toPoint())
            self.set_split(p.x() / max(self.item.boundingRect().width(), 1))
            e.accept()
            return
        if self.compare_on and not e.buttons():
            self.viewport().setCursor(Qt.SplitHCursor if self._near_divider(e.position()) else Qt.OpenHandCursor)
        if self.paint_mode and e.buttons() & Qt.LeftButton:
            self._paint(e)
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.select_mode:
            if self._pan is not None:
                self.viewport().setCursor(Qt.CrossCursor)
            if self._last is not None and e.button() == Qt.LeftButton:
                self.stroke_end.emit(bool(getattr(self, "_stroke_add", True)))
            self._last = self._pan = None
            e.accept()
            return
        if self._split_drag:
            self._split_drag = False
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def zoom_changed(self):
        if self.select_mode and self.cursor_ring.isVisible():
            c = self.cursor_ring.rect().center()
            self._ring(c)
        self.scale_changed.emit(self.transform().m11())


class AnimPanel(QWidget):
    """Animation tab: a ZoomView plus a transport bar (play/pause, replay, scrubber, time)."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.view = ZoomView(("Your animation appears here",
                              "Press Play (Space) to watch the motifs gather into the portrait."))
        v.addWidget(self.view, 1)
        bar = QWidget()
        self.transport = bar
        bar.setObjectName("Transport")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(bar)
        h.setContentsMargins(18, 10, 18, 10)
        h.setSpacing(12)
        self.play = QToolButton()
        self.play.setObjectName("Play")
        self.play.setFixedSize(38, 38)
        self.play.setIconSize(QSize(18, 18))
        self.play.setProperty("icon_name", "play")
        self.play.setProperty("icon_role", "primary_text")
        self.play.setToolTip("Play / pause the animation (Space)")
        self.play.setAccessibleName("Play")
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.setFocusPolicy(Qt.TabFocus)
        self.replay = QToolButton()
        self.replay.setFixedSize(32, 32)
        self.replay.setIconSize(QSize(18, 18))
        self.replay.setProperty("icon_name", "replay")
        self.replay.setToolTip("Play again from the start")
        self.replay.setAccessibleName("Replay")
        self.replay.setCursor(Qt.PointingHandCursor)
        self.replay.setFocusPolicy(Qt.TabFocus)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setToolTip("Drag to scrub through the animation")
        self.slider.setAccessibleName("Animation position")
        self.time_lbl = label("0.0 / 0.0 s", "value")
        self.time_lbl.setMinimumWidth(84)
        self.time_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.caption = label("", "hint")
        h.addWidget(self.play)
        h.addWidget(self.replay)
        h.addSpacing(4)
        h.addWidget(self.slider, 1)
        h.addWidget(self.time_lbl)
        h.addSpacing(6)
        h.addWidget(self.caption)
        v.addWidget(bar)
        self.playing = False

    def set_playing(self, on):
        self.playing = bool(on)
        self.play.setProperty("icon_name", "pause" if on else "play")
        self.play.setAccessibleName("Pause" if on else "Play")
        self.play.setIcon(icons.icon("pause" if on else "play", color("primary_text").name(), 20))

    # View-menu actions act on the current tab's widget
    def fit(self):
        self.view.fit()

    def actual_size(self):
        self.view.actual_size()

    def zoom_by(self, f):
        self.view.zoom_by(f)
