"""Custom widgets of the desktop app: collapsible sections, value sliders, segmented and chip
choices (with a QComboBox-like API, so code and tests can drive them the same way), style
cards, the empty state, the rendering overlay, the session strip, a busy pill and the
keyboard-shortcuts sheet. All colours come from crowd_art.ui.theme at paint time, so a theme
switch only needs a repaint.
"""
from __future__ import annotations

import time

from PySide6.QtCore import (QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal,
                            Property)
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGraphicsOpacityEffect, QGridLayout,
                               QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from . import icons
from .theme import Fonts, color, manager


def label(text="", role=None, wrap=False, parent=None):
    lb = QLabel(text, parent)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def hairline(vertical=False):
    f = QFrame()
    f.setObjectName("VHairline" if vertical else "Hairline")
    return f


def tool_button(icon_name, tip, checkable=False, size=32, parent=None):
    b = QToolButton(parent)
    b.setProperty("icon_name", icon_name)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFixedSize(size, size)
    b.setIconSize(QSize(18, 18))
    b.setFocusPolicy(Qt.TabFocus)
    b.setCursor(Qt.PointingHandCursor)
    return b


def retint(root):
    """Re-colour every button that declares an `icon_name` property (after a theme switch)."""
    t3 = color("text3").name()
    for b in root.findChildren(QAbstractButton):
        name = b.property("icon_name")
        if not name:
            continue
        role = b.property("icon_role") or "text2"
        c = color(role).name()
        b.setIcon(icons.icon(name, c, 20, disabled_color=t3 if role != "primary_text" else None))


# ------------------------------------------------------------------ sections
class Section(QWidget):
    """A titled group with a small-caps header; collapsible with a chevron."""
    toggled = Signal(bool)

    def __init__(self, title, expanded=True, collapsible=True, trailing=None):
        super().__init__()
        self.setObjectName("Transparent")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        self.header = QPushButton(title.upper())
        self.header.setObjectName("SectionHeader")
        self.header.setIconSize(QSize(12, 12))
        self.header.setFocusPolicy(Qt.TabFocus if collapsible else Qt.NoFocus)
        self.header.setCursor(Qt.PointingHandCursor if collapsible else Qt.ArrowCursor)
        self.header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.collapsible = collapsible
        head.addWidget(self.header, 1)
        if trailing is not None:
            head.addWidget(trailing)
        v.addLayout(head)
        self.body = QWidget()
        self.body.setObjectName("SectionBody")
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(0, 0, 0, 2)
        self.lay.setSpacing(12)
        v.addWidget(self.body)
        self.header.clicked.connect(lambda: self.set_expanded(not self.expanded))
        self.expanded = True
        self.set_expanded(expanded)

    def set_expanded(self, on):
        if not self.collapsible:
            on = True
        self.expanded = bool(on)
        self.body.setVisible(self.expanded)
        if self.collapsible:
            self.header.setIcon(icons.icon("chev_down" if self.expanded else "chev_right", color("text3").name(), 12))
        self.header.setAccessibleName(f"{self.header.text().title()} section, {'expanded' if self.expanded else 'collapsed'}")
        self.toggled.emit(self.expanded)

    def add(self, w, stretch=0):
        self.lay.addWidget(w, stretch)
        return w

    def add_layout(self, lay):
        self.lay.addLayout(lay)
        return lay


def field(title, widget, hint=None, value_label=None):
    """Label above a control (optionally a right-aligned value), with an optional hint below."""
    w = QWidget()
    w.setObjectName("Transparent")
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(5)
    top = QHBoxLayout()
    top.setContentsMargins(0, 0, 0, 0)
    lb = label(title, "label")
    lb.setBuddy(widget)
    top.addWidget(lb, 1)
    if value_label is not None:
        top.addWidget(value_label)
    v.addLayout(top)
    v.addWidget(widget)
    if hint:
        v.addWidget(label(hint, "hint", wrap=True))
    return w


def row(*widgets, spacing=8, stretch_index=None):
    w = QWidget()
    w.setObjectName("Transparent")
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(spacing)
    for i, x in enumerate(widgets):
        if x is None:
            h.addStretch(1)
        else:
            h.addWidget(x, 1 if i == stretch_index else 0)
    return w


class ValueSlider(QWidget):
    """Label + live value on one line, a slider below. Double-click the value to reset.

    `slider` is a plain QSlider over integer steps (value * scale); value()/setValue() speak floats.
    """
    valueChanged = Signal(float)

    def __init__(self, title, lo, hi, value, scale=100, fmt="{:.2f}", default=None, tip=None, hint=None):
        super().__init__()
        self.setObjectName("Transparent")
        self.scale, self.fmt = scale, fmt
        self.default = value if default is None else default
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(int(round(lo * scale)), int(round(hi * scale)))
        self.slider.setValue(int(round(value * scale)))
        self.slider.setFocusPolicy(Qt.StrongFocus)
        self.slider.setPageStep(max(1, int((hi - lo) * scale / 10)))
        self.value_lbl = QLabel()
        self.value_lbl.setProperty("role", "value")
        self.value_lbl.setCursor(Qt.PointingHandCursor)
        self.value_lbl.setToolTip("Double-click to reset to " + fmt.format(self.default))
        self.value_lbl.mouseDoubleClickEvent = lambda e: self.reset()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.title_lbl = label(title, "label")
        self.title_lbl.setBuddy(self.slider)
        top.addWidget(self.title_lbl, 1)
        top.addWidget(self.value_lbl)
        v.addLayout(top)
        v.addWidget(self.slider)
        if hint:
            v.addWidget(label(hint, "hint", wrap=True))
        if tip:
            for w in (self, self.slider, self.title_lbl):
                w.setToolTip(tip)
        self.slider.setAccessibleName(title)
        self.slider.valueChanged.connect(self._changed)
        self._changed(self.slider.value())

    def _changed(self, iv):
        v = iv / self.scale
        self.value_lbl.setText(self.fmt.format(v))
        self.slider.setAccessibleDescription(self.fmt.format(v))
        self.valueChanged.emit(v)

    def value(self):
        return self.slider.value() / self.scale

    def setValue(self, v):
        self.slider.setValue(int(round(float(v) * self.scale)))

    def reset(self):
        self.setValue(self.default)


class ChoiceGroup(QFrame):
    """Mutually exclusive buttons with a QComboBox-like API (currentIndex/currentData/findData...).

    mode "segmented": one row in a rounded track; mode "grid": chips in `columns` columns.
    """
    currentIndexChanged = Signal(int)

    def __init__(self, items, mode="segmented", columns=2, current=0):
        super().__init__()
        self.setObjectName("Segmented" if mode == "segmented" else "Transparent")
        self._data, self._text = [], []
        self.buttons = []
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        if mode == "segmented":
            lay = QHBoxLayout(self)
            lay.setContentsMargins(2, 2, 2, 2)
            lay.setSpacing(2)
        else:
            lay = QGridLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setHorizontalSpacing(6)
            lay.setVerticalSpacing(6)
        for i, it in enumerate(items):
            data, text = it[0], it[1]
            tip = it[2] if len(it) > 2 else None
            b = QPushButton(text)
            if mode != "segmented":
                b.setObjectName("Chip")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.TabFocus)
            b.setCursor(Qt.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if tip:
                b.setToolTip(tip)
            self.group.addButton(b, i)
            self.buttons.append(b)
            self._data.append(data)
            self._text.append(text)
            if mode == "segmented":
                lay.addWidget(b, 1)
            else:
                lay.addWidget(b, i // columns, i % columns)
        self.group.idToggled.connect(self._toggled)
        self.setCurrentIndex(current)

    def _toggled(self, i, on):
        if on:
            self.currentIndexChanged.emit(i)

    def count(self):
        return len(self.buttons)

    def currentIndex(self):
        return self.group.checkedId()

    def setCurrentIndex(self, i):
        if 0 <= i < len(self.buttons):
            self.buttons[i].setChecked(True)

    def currentData(self):
        i = self.currentIndex()
        return self._data[i] if i >= 0 else None

    def currentText(self):
        i = self.currentIndex()
        return self._text[i] if i >= 0 else ""

    def findData(self, data):
        try:
            return self._data.index(data)
        except ValueError:
            return -1

    def itemText(self, i):
        return self._text[i]

    def setItemEnabled(self, i, on):
        self.buttons[i].setEnabled(on)


# ------------------------------------------------------------------ style cards
class StyleCard(QAbstractButton):
    """A checkable card: portrait thumbnail (a motif close-up on hover), name and version."""

    def __init__(self, key, name, sub, thumb=None, detail=None, tip=None):
        super().__init__()
        self.key, self.name, self.sub = key, name, sub
        self.thumb = QImage(str(thumb)) if thumb else QImage()
        self.detail = QImage(str(detail)) if detail else QImage()
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(80, 148)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(f"{name} style")
        self._hover = 0.0
        self._anim = QPropertyAnimation(self, b"hover", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        if tip:
            self.setToolTip(tip)

    def get_hover(self):
        return self._hover

    def set_hover(self, v):
        self._hover = v
        self.update()

    hover = Property(float, get_hover, set_hover)

    def enterEvent(self, e):
        self._anim.stop()
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._anim.stop()
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(e)

    def sizeHint(self):
        return QSize(92, 150)

    @staticmethod
    def _cover(p, img, r, opacity=1.0):
        if img.isNull():
            return
        iw, ih = img.width(), img.height()
        s = max(r.width() / iw, r.height() / ih)
        sw, sh = r.width() / s, r.height() / s
        src = QRectF((iw - sw) / 2, (ih - sh) / 2, sw, sh)
        p.setOpacity(opacity)
        p.drawImage(r, img, src)
        p.setOpacity(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        on = self.isChecked()
        bg = color("raised")
        p.setPen(QPen(color("accent") if on else color("line"), 2.0 if on else 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(r, 12, 12)
        img_r = QRectF(r.left() + 6, r.top() + 6, r.width() - 12, r.height() - 52)
        path = QPainterPath()
        path.addRoundedRect(img_r, 8, 8)
        p.save()
        p.setClipPath(path)
        p.fillRect(img_r, color("sunken"))
        self._cover(p, self.thumb, img_r)
        if self._hover > 0.001 and not self.detail.isNull():
            self._cover(p, self.detail, img_r, self._hover)
        p.restore()
        if on:                                          # check badge
            c = QPointF(img_r.right() - 11, img_r.top() + 11)
            p.setPen(Qt.NoPen)
            p.setBrush(color("accent"))
            p.drawEllipse(c, 8.5, 8.5)
            pen = QPen(color("accent_text"), 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(c.x() - 3.6, c.y() + 0.2))
            path.lineTo(c.x() - 1.0, c.y() + 2.8)
            path.lineTo(c.x() + 3.8, c.y() - 2.6)
            p.drawPath(path)
        p.setPen(color("text"))
        p.setFont(Fonts.font("ui", 13, QFont.DemiBold))
        tr = QRectF(r.left() + 9, img_r.bottom() + 7, r.width() - 18, 18)
        p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, self.name)
        p.setPen(color("text3"))
        p.setFont(Fonts.font("ui", 11))
        p.drawText(tr.translated(0, 17), Qt.AlignLeft | Qt.AlignVCenter, self.sub)
        if self.hasFocus():
            p.setPen(QPen(color("focus"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 13, 13)
        p.end()


# ------------------------------------------------------------------ photo card (left panel header)
class Thumb(QWidget):
    """A rounded image (cover-cropped) with an optional placeholder glyph."""

    def __init__(self, w, h, radius=8):
        super().__init__()
        self.setFixedSize(w, h)
        self.radius = radius
        self.img = QImage()

    def set_image(self, img):
        self.img = img if img is not None else QImage()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, self.radius, self.radius)
        p.setClipPath(path)
        p.fillRect(r, color("sunken"))
        if not self.img.isNull():
            StyleCard._cover(p, self.img, r)
        else:
            p.setClipping(False)
            ic = icons.pixmap("photo", color("text3").name(), 22)
            p.drawPixmap(int(r.center().x() - 11), int(r.center().y() - 11), ic)
        p.setClipping(False)
        p.setPen(QPen(color("line"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.end()


# ------------------------------------------------------------------ overlays
class Overlay(QWidget):
    """Base for full-canvas overlays: paints a veil, fades in and out."""

    def __init__(self, parent, veil=True):
        super().__init__(parent)
        self.veil = veil
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(1.0)
        self.setGraphicsEffect(self._fx)
        self._fade = QPropertyAnimation(self._fx, b"opacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.finished.connect(self._faded)
        self.hide()

    def show_animated(self):
        if self.isVisible() and self._fade.endValue() == 1.0:
            return
        self._fade.stop()
        self._fx.setOpacity(0.0)
        self.show()
        self.raise_()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def hide_animated(self):
        if not self.isVisible():
            return
        self._fade.stop()
        self._fade.setStartValue(self._fx.opacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _faded(self):
        if self._fade.endValue() == 0.0:
            self.hide()
            self._fx.setOpacity(1.0)

    def paintEvent(self, e):
        if self.veil:
            p = QPainter(self)
            v = manager().tokens["veil"]
            p.fillRect(self.rect(), QColor(*v))
            p.end()


class EmptyState(QWidget):
    """'Drop a portrait here' - shown on the canvas until a photo is open."""
    open_clicked = Signal()
    sample_clicked = Signal()

    def __init__(self, parent=None, has_sample=False):
        super().__init__(parent)
        self.dragging = False
        v = QVBoxLayout(self)
        v.setAlignment(Qt.AlignCenter)
        v.setSpacing(0)
        v.addStretch(3)
        self.art = _EmptyArt()
        v.addWidget(self.art, 0, Qt.AlignHCenter)
        v.addSpacing(26)
        self.title = label("Drop a portrait here", "display")
        self.title.setAlignment(Qt.AlignCenter)
        v.addWidget(self.title)
        v.addSpacing(10)
        self.sub = label("A clear, front-facing photo works best. It never leaves this Mac.", "subtitle")
        self.sub.setAlignment(Qt.AlignCenter)
        v.addWidget(self.sub)
        v.addSpacing(26)
        self.btn = QPushButton("Choose a photo…")
        self.btn.setObjectName("Primary")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setMinimumWidth(220)
        self.btn.setToolTip("Open a photo from disk (⌘O)")
        self.btn.clicked.connect(self.open_clicked)
        v.addWidget(self.btn, 0, Qt.AlignHCenter)
        v.addSpacing(12)
        self.sample = QPushButton("or try the sample portrait")
        self.sample.setObjectName("Link")
        self.sample.setCursor(Qt.PointingHandCursor)
        self.sample.setToolTip("Open the reference photo that ships with the kit")
        self.sample.clicked.connect(self.sample_clicked)
        self.sample.setVisible(has_sample)
        v.addWidget(self.sample, 0, Qt.AlignHCenter)
        v.addSpacing(30)
        self.formats = label("JPEG · PNG · TIFF · WebP   ·   or a saved project.json", "hint")
        self.formats.setAlignment(Qt.AlignCenter)
        v.addWidget(self.formats)
        v.addStretch(4)

    def set_dragging(self, on):
        self.dragging = on
        self.title.setText("Release to open" if on else "Drop a portrait here")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), color("wall"))
        m = 28
        r = QRectF(self.rect()).adjusted(m, m, -m, -m)
        pen = QPen(color("accent") if self.dragging else color("line_strong"), 1.6 if self.dragging else 1.2)
        pen.setDashPattern([5, 5])
        p.setPen(pen)
        p.setBrush(color("accent_soft") if self.dragging else Qt.NoBrush)
        p.drawRoundedRect(r, 22, 22)
        p.end()


class _EmptyArt(QWidget):
    """A small framed 'crowd' portrait drawn with dots: the idea of the app in one glyph."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(132, 158)
        import numpy as np
        rng = np.random.default_rng(7)
        pts = []
        cx, cy = 66, 70
        while len(pts) < 230:
            x, y = rng.uniform(16, 116), rng.uniform(14, 146)
            head = ((x - cx) / 25) ** 2 + ((y - 62) / 31) ** 2 <= 1
            shoulders = y > 104 and abs(x - cx) < 18 + (y - 104) * 1.1
            if head or shoulders:
                pts.append((x, y, rng.uniform(1.2, 2.6), rng.random()))
        self.pts = pts

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        p.setPen(Qt.NoPen)
        sh = manager().tokens["shadow"]
        for i in range(8):
            p.setBrush(QColor(sh[0], sh[1], sh[2], 6))
            p.drawRoundedRect(r.adjusted(-i * 0.5, -i * 0.5 + 3, i * 0.5, i * 0.5 + 3), 3, 3)
        p.setBrush(QColor("#FBF8F2") if manager().name == "light" else QColor("#F1ECE2"))
        p.drawRect(r)
        ink, warm, acc = QColor("#2A2420"), QColor("#9B6A45"), color("accent")
        for x, y, s, k in self.pts:
            c = acc if k > 0.94 else warm if k > 0.62 else ink
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), s * 0.62, s * 0.62)
            p.drawRoundedRect(QRectF(x - s * 0.45, y + s * 0.5, s * 0.9, s * 1.5), s * 0.3, s * 0.3)
        p.end()


class StageSteps(QWidget):
    """Analysing → Composing → Refining → Finishing, with the current one highlighted."""

    def __init__(self, steps):
        super().__init__()
        self.steps = steps
        self.current = 0
        self.setFixedHeight(40)
        self.setMinimumWidth(300)

    def set_current(self, i):
        self.current = i
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self.steps)
        w = self.width()
        xs = [w * (i + 0.5) / n for i in range(n)]
        y = 10
        for i in range(n - 1):
            p.setPen(QPen(color("accent") if i < self.current else color("line_strong"), 1.4))
            p.drawLine(QPointF(xs[i] + 9, y), QPointF(xs[i + 1] - 9, y))
        for i, (x, name) in enumerate(zip(xs, self.steps)):
            done, cur = i < self.current, i == self.current
            if done:
                p.setPen(Qt.NoPen)
                p.setBrush(color("accent"))
                p.drawEllipse(QPointF(x, y), 6.5, 6.5)
                pen = QPen(color("accent_text"), 1.5)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                path = QPainterPath(QPointF(x - 2.8, y + 0.2))
                path.lineTo(x - 0.8, y + 2.2)
                path.lineTo(x + 3.0, y - 2.0)
                p.drawPath(path)
            elif cur:
                p.setPen(QPen(color("accent"), 1.6))
                p.setBrush(color("accent_soft"))
                p.drawEllipse(QPointF(x, y), 6.5, 6.5)
                p.setPen(Qt.NoPen)
                p.setBrush(color("accent"))
                p.drawEllipse(QPointF(x, y), 2.6, 2.6)
            else:
                p.setPen(QPen(color("line_strong"), 1.4))
                p.setBrush(color("raised"))
                p.drawEllipse(QPointF(x, y), 5.5, 5.5)
            p.setPen(color("text") if cur else color("text2") if done else color("text3"))
            p.setFont(Fonts.font("ui", 11.5, QFont.DemiBold if cur else QFont.Normal))
            p.drawText(QRectF(x - 50, y + 11, 100, 18), Qt.AlignCenter, name)
        p.end()


class RenderOverlay(Overlay):
    """Shown over the canvas while a portrait is being made: preview, stage, progress, time, Cancel."""
    cancel_clicked = Signal()
    STEPS = ("Analysing", "Composing", "Refining", "Finishing")

    def __init__(self, parent):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        self.card = QFrame()
        self.card.setObjectName("Card")
        self.card.setFixedWidth(392)
        v = QVBoxLayout(self.card)
        v.setContentsMargins(28, 28, 28, 22)
        v.setSpacing(0)
        self.preview = Thumb(232, 290, 10)
        v.addWidget(self.preview, 0, Qt.AlignHCenter)
        v.addSpacing(20)
        self.title = label("Reading the photo", "title")
        self.title.setAlignment(Qt.AlignCenter)
        v.addWidget(self.title)
        v.addSpacing(4)
        self.detail = label("", "subtitle")
        self.detail.setAlignment(Qt.AlignCenter)
        v.addWidget(self.detail)
        v.addSpacing(18)
        self.steps = StageSteps(self.STEPS)
        v.addWidget(self.steps)
        v.addSpacing(12)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        v.addSpacing(10)
        foot = QHBoxLayout()
        self.elapsed = label("0:00", "hint")
        foot.addWidget(self.elapsed)
        foot.addStretch(1)
        self.cancel = QPushButton("Cancel")
        self.cancel.setObjectName("Ghost")
        self.cancel.setToolTip("Stop making this portrait (⌘.). The artwork on display stays as it is.")
        self.cancel.setCursor(Qt.PointingHandCursor)
        self.cancel.clicked.connect(self.cancel_clicked)
        foot.addWidget(self.cancel)
        v.addLayout(foot)
        outer.addWidget(self.card, 0, Qt.AlignCenter)
        self.t0 = time.monotonic()

    def start(self, photo=None, style_name=""):
        self.t0 = time.monotonic()
        self.preview.set_image(photo)
        self.has_live = False
        self.set_stage(0, "Reading the photo", "Finding the outline, face and features")
        self.bar.setValue(0)
        self.show_animated()

    def set_stage(self, i, title, detail=""):
        self.steps.set_current(i)
        self.title.setText(title)
        self.detail.setText(detail)

    def set_progress(self, f):
        self.bar.setValue(int(round(1000 * max(0.0, min(1.0, f)))))

    def set_preview(self, img):
        self.has_live = True
        self.preview.set_image(img)

    def tick(self):
        s = int(time.monotonic() - self.t0)
        self.elapsed.setText(f"{s // 60}:{s % 60:02d} elapsed")


class Spinner(QWidget):
    def __init__(self, size=16):
        super().__init__()
        self.setFixedSize(size, size)
        self.a = 0
        self.t = QTimer(self)
        self.t.setInterval(16)
        self.t.timeout.connect(self._step)

    def _step(self):
        self.a = (self.a + 9) % 360
        self.update()

    def showEvent(self, e):
        self.t.start()

    def hideEvent(self, e):
        self.t.stop()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(color("line_strong"), 2))
        p.drawEllipse(r)
        pen = QPen(color("accent"), 2)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self.a * 16, 100 * 16)
        p.end()


class BusyPill(QFrame):
    """Small floating status at the top of the canvas: spinner + text (+ optional progress),
    or a check mark that fades out (flash)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Pill")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 7, 16, 7)
        h.setSpacing(10)
        self.spin = Spinner(16)
        self.ok = QLabel()
        self.ok.setFixedSize(16, 16)
        h.addWidget(self.spin)
        h.addWidget(self.ok)
        self.text = label("", "value")
        h.addWidget(self.text)
        self.bar = QProgressBar()
        self.bar.setFixedWidth(90)
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        h.addWidget(self.bar)
        self._hide = QTimer(self)
        self._hide.setSingleShot(True)
        self._hide.timeout.connect(self.hide)
        self.hide()

    def busy(self, text, progress=None):
        self._hide.stop()
        self.spin.show()
        self.ok.hide()
        self.text.setText(text)
        self.bar.setVisible(progress is not None)
        if progress is not None:
            self.bar.setValue(int(progress))
        self._place()

    def flash(self, text, ok=True, ms=3200):
        self.spin.hide()
        self.ok.setPixmap(icons.pixmap("check" if ok else "close", color("ok" if ok else "danger").name(), 16))
        self.ok.show()
        self.text.setText(text)
        self.bar.hide()
        self._place()
        self._hide.start(ms)

    def done(self):
        self._hide.stop()
        self.hide()

    def _place(self):
        self.adjustSize()
        par = self.parentWidget()
        if par is not None:
            self.move((par.width() - self.width()) // 2, 16)
        self.show()
        self.raise_()


class FloatingBar(QFrame):
    """Pill-shaped tool bar floating over the bottom of the canvas."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Pill")
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(6, 3, 6, 3)
        self.h.setSpacing(2)

    def add(self, w):
        self.h.addWidget(w)
        return w

    def sep(self):
        s = hairline(True)
        s.setFixedHeight(18)
        self.h.addSpacing(4)
        self.h.addWidget(s)
        self.h.addSpacing(4)

    bottom = 18

    def place(self):
        self.adjustSize()
        par = self.parentWidget()
        if par is not None:
            self.move((par.width() - self.width()) // 2, par.height() - self.height() - self.bottom)


# ------------------------------------------------------------------ session strip
class StripItem(QAbstractButton):
    def __init__(self, key, img, tip):
        super().__init__()
        self.key = key
        self.img = img
        self.setCheckable(True)
        self.setToolTip(tip)
        self.setFixedSize(58, 72)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.save()
        p.setClipPath(path)
        StyleCard._cover(p, self.img, r)
        p.restore()
        on = self.isChecked()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color("accent") if on else color("line"), 2 if on else 1))
        p.drawRoundedRect(r, 6, 6)
        if self.hasFocus():
            p.setPen(QPen(color("focus"), 2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        p.end()


class SessionStrip(QWidget):
    """Every portrait made (or opened) in this session; click one to bring it back."""
    activated = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("Strip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(92)
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 8, 12, 8)
        h.setSpacing(14)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addStretch(1)
        col.addWidget(label("THIS SESSION", "caps"))
        self.count = label("", "hint")
        col.addWidget(self.count)
        col.addStretch(1)
        h.addLayout(col)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("Transparent")
        self.row = QHBoxLayout(inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.addStretch(1)
        self.scroll.setWidget(inner)
        h.addWidget(self.scroll, 1)
        self.group = QButtonGroup(self)
        self.items = {}

    def add(self, key, img, tip):
        if key in self.items:
            self.update_item(key, img, tip)
        else:
            it = StripItem(key, img, tip)
            it.clicked.connect(lambda _=False, k=key: self.activated.emit(k))
            self.group.addButton(it)
            self.row.insertWidget(0, it)                # newest first
            self.items[key] = it
        self.set_current(key)
        n = len(self.items)
        self.count.setText(f"{n} portrait{'s' if n != 1 else ''}")
        self.setVisible(True)

    def update_item(self, key, img, tip=None):
        it = self.items.get(key)
        if it is not None:
            it.img = img
            if tip:
                it.setToolTip(tip)
            it.update()

    def set_current(self, key):
        it = self.items.get(key)
        if it is not None:
            it.setChecked(True)


# ------------------------------------------------------------------ shortcuts sheet
class ShortcutSheet(Overlay):
    """Keyboard shortcuts, grouped. Opens with ⌘/ or ?, closes with Esc or a click."""

    def __init__(self, parent, groups):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(34, 28, 34, 28)
        v.setSpacing(0)
        head = QHBoxLayout()
        head.addWidget(label("Keyboard shortcuts", "title"), 1)
        close = tool_button("close", "Close (Esc)", size=28)
        close.clicked.connect(self.hide_animated)
        head.addWidget(close)
        v.addLayout(head)
        v.addSpacing(18)
        cols = QHBoxLayout()
        cols.setSpacing(40)
        half = (len(groups) + 1) // 2
        for chunk in (groups[:half], groups[half:]):
            col = QVBoxLayout()
            col.setSpacing(6)
            for title, items in chunk:
                col.addWidget(label(title.upper(), "caps"))
                col.addSpacing(2)
                for keys, what in items:
                    r = QHBoxLayout()
                    r.setSpacing(4)
                    r.addWidget(label(what, "label"), 1)
                    for k in keys:
                        r.addWidget(label(k, "kbd"))
                    col.addLayout(r)
                col.addSpacing(14)
            col.addStretch(1)
            cols.addLayout(col)
        v.addLayout(cols)
        v.addWidget(label("Single-letter shortcuts work whenever you are not typing in a field.", "hint"))
        outer.addWidget(card, 0, Qt.AlignCenter)
        self.card = card

    def mousePressEvent(self, e):
        if not self.card.geometry().contains(e.position().toPoint()):
            self.hide_animated()

    def keyPressEvent(self, e):
        self.hide_animated()
