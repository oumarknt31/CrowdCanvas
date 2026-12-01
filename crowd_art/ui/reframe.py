"""Reframe dialog (Stage 27): the user moves / resizes the crop frame on the photo when the automatic framing
is wrong. The frame keeps the style's canvas aspect; it may reach past the photo (open ground there).

The result is a source rectangle [x0, y0, w, h] in fractions of the photo's width and height (after EXIF
orientation), passed to the engine as settings["frame"] = {"rect": [...]} (analysis/source.py
manual_framing). "Automatic framing" returns None: the engine frames the face itself again.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .theme import color
from .widgets import label

MARGIN = 0.25          # how far past the photo the frame may reach, as a fraction of the photo's size
MIN_FRAC = 0.06        # smallest frame side, as a fraction of the photo's larger side


def fit_aspect(rect, aspect, W, H):
    """Same centre and about the same area, at the canvas aspect (w_px / h_px = aspect)."""
    x0, y0, w, h = rect
    cx, cy = (x0 + w / 2) * W, (y0 + h / 2) * H
    area = max(w * W * h * H, 1.0)
    hp = (area / aspect) ** 0.5
    wp = hp * aspect
    return [(cx - wp / 2) / W, (cy - hp / 2) / H, wp / W, hp / H]


class FrameCanvas(QWidget):
    """The photo with the crop frame on top. Drag inside to move, drag a corner to resize, scroll to zoom,
    arrow keys move, + / - zoom."""
    changed = Signal()

    def __init__(self, qimage, rect, aspect, parent=None):
        super().__init__(parent)
        self.pix = QPixmap.fromImage(qimage)
        self.W, self.H = qimage.width(), qimage.height()
        self.aspect = float(aspect)
        x0, y0, w, h = fit_aspect(rect, self.aspect, self.W, self.H)
        self.r = QRectF(x0 * self.W, y0 * self.H, w * self.W, h * self.H)   # frame in photo px
        self._clamp()
        self.drag = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(560, 460)

    # --- geometry: photo px <-> widget px (the view shows the photo plus the margin it may reach into)
    def _view(self):
        mw, mh = MARGIN * self.W, MARGIN * self.H
        vw, vh = self.W + 2 * mw, self.H + 2 * mh
        k = min((self.width() - 24) / vw, (self.height() - 24) / vh)
        ox = (self.width() - vw * k) / 2 + mw * k
        oy = (self.height() - vh * k) / 2 + mh * k
        return k, ox, oy

    def to_w(self, x, y):
        k, ox, oy = self._view()
        return QPointF(ox + x * k, oy + y * k)

    def to_p(self, pt):
        k, ox, oy = self._view()
        return (pt.x() - ox) / k, (pt.y() - oy) / k

    def _wrect(self):
        a, b = self.to_w(self.r.left(), self.r.top()), self.to_w(self.r.right(), self.r.bottom())
        return QRectF(a, b)

    def rect_fraction(self):
        return [self.r.left() / self.W, self.r.top() / self.H, self.r.width() / self.W, self.r.height() / self.H]

    def set_rect_fraction(self, rect):
        x0, y0, w, h = fit_aspect(rect, self.aspect, self.W, self.H)
        self.r = QRectF(x0 * self.W, y0 * self.H, w * self.W, h * self.H)
        self._clamp()
        self.update()
        self.changed.emit()

    def _clamp(self):
        """Keep the frame inside the reachable area and above the minimum size, at the canvas aspect."""
        mw, mh = MARGIN * self.W, MARGIN * self.H
        max_w = min(self.W + 2 * mw, (self.H + 2 * mh) * self.aspect)
        min_w = MIN_FRAC * max(self.W, self.H) * min(1.0, self.aspect)
        w = min(max(self.r.width(), min_w), max_w)
        h = w / self.aspect
        c = self.r.center()
        x = min(max(c.x() - w / 2, -mw), self.W + mw - w)
        y = min(max(c.y() - h / 2, -mh), self.H + mh - h)
        self.r = QRectF(x, y, w, h)

    def _corner_at(self, pos):
        wr = self._wrect()
        for name, p in (("tl", wr.topLeft()), ("tr", wr.topRight()), ("bl", wr.bottomLeft()), ("br", wr.bottomRight())):
            if (p - pos).manhattanLength() < 16:
                return name
        return None

    # --- interaction
    def mousePressEvent(self, e):
        pos = e.position()
        c = self._corner_at(pos)
        if c:
            self.drag = ("corner", c)
        elif self._wrect().contains(pos):
            x, y = self.to_p(pos)
            self.drag = ("move", x - self.r.left(), y - self.r.top())
        else:                                                    # click outside: centre the frame there
            x, y = self.to_p(pos)
            self.r.moveCenter(QPointF(x, y))
            self._clamp()
            self.drag = ("move", self.r.width() / 2, self.r.height() / 2)
            self.update()
            self.changed.emit()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if not self.drag:
            c = self._corner_at(pos)
            if c:
                self.setCursor(Qt.SizeFDiagCursor if c in ("tl", "br") else Qt.SizeBDiagCursor)
            elif self._wrect().contains(pos):
                self.setCursor(Qt.OpenHandCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        x, y = self.to_p(pos)
        if self.drag[0] == "move":
            self.setCursor(Qt.ClosedHandCursor)
            self.r.moveTopLeft(QPointF(x - self.drag[1], y - self.drag[2]))
        else:
            c = self.drag[1]
            ax = self.r.right() if c in ("tl", "bl") else self.r.left()      # the opposite corner stays put
            ay = self.r.bottom() if c in ("tl", "tr") else self.r.top()
            w = max(abs(x - ax), abs(y - ay) * self.aspect)
            h = w / self.aspect
            x0 = ax - w if c in ("tl", "bl") else ax
            y0 = ay - h if c in ("tl", "tr") else ay
            self.r = QRectF(x0, y0, w, h)
        self._clamp()
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, e):
        self.drag = None
        self.setCursor(Qt.OpenHandCursor if self._wrect().contains(e.position()) else Qt.ArrowCursor)

    def zoom(self, f):
        c = self.r.center()
        w = self.r.width() * f
        self.r = QRectF(c.x() - w / 2, c.y() - w / self.aspect / 2, w, w / self.aspect)
        self._clamp()
        self.update()
        self.changed.emit()

    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if d:
            self.zoom(0.92 if d > 0 else 1 / 0.92)          # scroll up = closer (smaller frame)

    def keyPressEvent(self, e):
        step = 0.02 * max(self.W, self.H) * (5 if e.modifiers() & Qt.ShiftModifier else 1)
        k = e.key()
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if k in moves:
            self.r.translate(*moves[k])
            self._clamp()
            self.update()
            self.changed.emit()
        elif k in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(0.92)
        elif k == Qt.Key_Minus:
            self.zoom(1 / 0.92)
        else:
            super().keyPressEvent(e)

    # --- drawing
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        k, ox, oy = self._view()
        bg = color("bg")
        p.fillRect(self.rect(), bg)
        # the reachable area past the photo (open ground in the portrait)
        mw, mh = MARGIN * self.W, MARGIN * self.H
        reach = QRectF(self.to_w(-mw, -mh), self.to_w(self.W + mw, self.H + mh))
        p.fillRect(reach, color("panel"))
        photo = QRectF(self.to_w(0, 0), self.to_w(self.W, self.H))
        p.drawPixmap(photo, self.pix, QRectF(0, 0, self.W, self.H))
        wr = self._wrect()
        # dim everything outside the frame
        path = QPainterPath()
        path.addRect(QRectF(self.rect()))
        inner = QPainterPath()
        inner.addRect(wr)
        p.fillPath(path.subtracted(inner), QColor(0, 0, 0, 140))
        # frame, thirds, corner handles
        p.setPen(QPen(QColor(255, 255, 255, 230), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(wr)
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        for i in (1, 2):
            x = wr.left() + wr.width() * i / 3
            y = wr.top() + wr.height() * i / 3
            p.drawLine(QPointF(x, wr.top()), QPointF(x, wr.bottom()))
            p.drawLine(QPointF(wr.left(), y), QPointF(wr.right(), y))
        p.setPen(QPen(QColor(255, 255, 255), 4))
        L = 14
        for cx, cy, sx, sy in ((wr.left(), wr.top(), 1, 1), (wr.right(), wr.top(), -1, 1),
                               (wr.left(), wr.bottom(), 1, -1), (wr.right(), wr.bottom(), -1, -1)):
            p.drawLine(QPointF(cx, cy), QPointF(cx + sx * L, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + sy * L))
        p.end()


class ReframeDialog(QDialog):
    """Returns (via .result_rect) a manual source rectangle, or None for automatic framing."""

    def __init__(self, qimage, start_rect, auto_rect, aspect, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reframe the photo")
        self.setModal(True)
        self.auto_rect = list(auto_rect)
        self.result_rect = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        lay.addWidget(label("Reframe", "title"))
        lay.addWidget(label("The portrait shows exactly what is inside the frame. Drag the frame to move it, drag a "
                            "corner or scroll to make it larger or smaller (arrow keys and + / − work too). The frame "
                            "may reach past the photo; that part stays open ground.", "hint", wrap=True))
        self.canvas = FrameCanvas(qimage, start_rect, aspect, self)
        lay.addWidget(self.canvas, 1)
        self.info = label("", "hint")
        lay.addWidget(self.info)
        bar = QHBoxLayout()
        self.auto_btn = QPushButton("Automatic framing")
        self.auto_btn.setToolTip("Go back to the framing the app chooses itself (centred on the face)")
        self.auto_btn.clicked.connect(self._use_auto)
        self.show_auto_btn = QPushButton("Show automatic frame")
        self.show_auto_btn.setToolTip("Move the frame to where the automatic framing puts it, to adjust from there")
        self.show_auto_btn.clicked.connect(lambda: self.canvas.set_rect_fraction(self.auto_rect))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Use this framing")
        ok.setObjectName("Primary")
        ok.setDefault(True)
        ok.clicked.connect(self._use_manual)
        for b in (self.auto_btn, self.show_auto_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(cancel)
        bar.addWidget(ok)
        lay.addLayout(bar)
        self.canvas.changed.connect(self._info)
        self._info()
        self.resize(820, 720)
        self.canvas.setFocus()

    def _info(self):
        x0, y0, w, h = self.canvas.rect_fraction()
        aw = self.auto_rect[2]
        self.info.setText(f"Frame {w * 100:.0f} % of the photo's width · "
                          f"{'closer than' if w < aw * 0.995 else 'wider than' if w > aw * 1.005 else 'same size as'} "
                          f"the automatic framing")

    def _use_auto(self):
        self.result_rect = None
        self.accept()

    def _use_manual(self):
        r = self.canvas.rect_fraction()
        # a frame equal to the automatic one is simply automatic framing
        self.result_rect = None if max(abs(a - b) for a, b in zip(r, self.auto_rect)) < 1e-4 else [round(v, 5) for v in r]
        self.accept()
