"""Line icons drawn with QPainter (no image files, no network): 1.6 px strokes on a 20 px grid,
rounded caps, tinted with a theme colour. `icon(name, color)` returns a QIcon with 1x and 2x
pixmaps; an unknown name gives an empty icon.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _pen(c, w=1.6):
    p = QPen(c, w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _poly(p, pts, close=False):
    path = QPainterPath(QPointF(*pts[0]))
    for q in pts[1:]:
        path.lineTo(QPointF(*q))
    if close:
        path.closeSubpath()
    p.drawPath(path)


def _draw(name, p, c):
    p.setPen(_pen(c))
    p.setBrush(Qt.NoBrush)
    if name == "open":                     # folder
        _poly(p, [(2.5, 6), (2.5, 15.5), (17.5, 15.5), (17.5, 7.5), (9.5, 7.5), (8, 5), (2.5, 5), (2.5, 6)])
    elif name == "photo":                  # landscape in a frame
        p.drawRoundedRect(QRectF(2.5, 4, 15, 12), 2, 2)
        _poly(p, [(4.5, 14), (8.5, 9.5), (11.5, 12.5), (13.5, 10.5), (16, 13.5)])
        p.drawEllipse(QPointF(13, 7.6), 1.2, 1.2)
    elif name == "masks":                  # overlapping regions
        p.drawEllipse(QPointF(8, 10), 5, 5)
        p.drawEllipse(QPointF(12.5, 10), 5, 5)
    elif name == "artwork":                # framed portrait
        p.drawRect(QRectF(4, 2.5, 12, 15))
        p.drawEllipse(QPointF(10, 8.4), 2.4, 2.6)
        _poly(p, [(6, 17.5), (6.8, 14), (10, 12.6), (13.2, 14), (14, 17.5)])
    elif name == "film":
        p.drawRoundedRect(QRectF(2.5, 4, 15, 12), 2, 2)
        p.setBrush(c)
        _poly(p, [(8.5, 7.3), (13, 10), (8.5, 12.7)], close=True)
    elif name == "compare":                # split frame
        p.drawRoundedRect(QRectF(2.5, 3.5, 15, 13), 2, 2)
        p.drawLine(QPointF(10, 1.8), QPointF(10, 18.2))
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawRect(QRectF(2.5, 3.5, 7.5, 13))
    elif name == "zoom_in" or name == "zoom_out":
        p.drawEllipse(QPointF(8.5, 8.5), 5.5, 5.5)
        p.drawLine(QPointF(12.6, 12.6), QPointF(17, 17))
        p.drawLine(QPointF(6, 8.5), QPointF(11, 8.5))
        if name == "zoom_in":
            p.drawLine(QPointF(8.5, 6), QPointF(8.5, 11))
    elif name == "fit":                    # corners
        for (x, y, dx, dy) in ((3, 3, 1, 1), (17, 3, -1, 1), (3, 17, 1, -1), (17, 17, -1, -1)):
            _poly(p, [(x, y + 4.5 * dy), (x, y), (x + 4.5 * dx, y)])
    elif name == "actual":                 # 1:1
        f = QFont()
        f.setPixelSize(10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, 20, 20), Qt.AlignCenter, "1:1")
    elif name == "brush":                  # brush over a dotted area
        _poly(p, [(11.5, 3), (17, 8.5), (10.5, 15), (5, 9.5)], close=True)
        _poly(p, [(5, 9.5), (2.5, 17.5), (10.5, 15)])
    elif name == "undo" or name == "redo":
        p.save()
        if name == "redo":
            p.translate(20, 0)
            p.scale(-1, 1)
        path = QPainterPath(QPointF(5, 8))
        path.lineTo(12, 8)
        path.cubicTo(QPointF(17.5, 8), QPointF(17.5, 16), QPointF(12, 16))
        path.lineTo(8, 16)
        p.drawPath(path)
        _poly(p, [(8, 4.5), (4.5, 8), (8, 11.5)])
        p.restore()
    elif name == "sun":
        p.drawEllipse(QPointF(10, 10), 3.4, 3.4)
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(10 + 5.6 * math.cos(a), 10 + 5.6 * math.sin(a)),
                       QPointF(10 + 7.4 * math.cos(a), 10 + 7.4 * math.sin(a)))
    elif name == "moon":
        path = QPainterPath()
        path.addEllipse(QPointF(10, 10), 6.6, 6.6)
        cut = QPainterPath()
        cut.addEllipse(QPointF(13.6, 7), 5.6, 5.6)
        p.drawPath(path.subtracted(cut))
    elif name == "auto":                   # half-filled circle: follow the system
        p.drawEllipse(QPointF(10, 10), 6.8, 6.8)
        path = QPainterPath(QPointF(10, 3.2))
        path.arcTo(QRectF(3.2, 3.2, 13.6, 13.6), 90, 180)
        path.closeSubpath()
        p.setBrush(c)
        p.drawPath(path)
    elif name == "keyboard":
        p.drawRoundedRect(QRectF(2, 5, 16, 10.5), 2, 2)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        for row, y in enumerate((7.6, 10.2)):
            for k in range(5):
                p.drawRoundedRect(QRectF(4.1 + k * 2.6, y - 0.7, 1.5, 1.5), 0.4, 0.4)
        p.drawRoundedRect(QRectF(6.2, 12.4, 7.6, 1.5), 0.6, 0.6)
    elif name == "export":                 # tray with an arrow out
        _poly(p, [(3, 12), (3, 16.5), (17, 16.5), (17, 12)])
        p.drawLine(QPointF(10, 3), QPointF(10, 12.5))
        _poly(p, [(6.5, 6.5), (10, 3), (13.5, 6.5)])
    elif name == "save":
        _poly(p, [(3.5, 3.5), (13.5, 3.5), (16.5, 6.5), (16.5, 16.5), (3.5, 16.5)], close=True)
        p.drawRect(QRectF(6.5, 3.5, 6, 4))
        p.drawRect(QRectF(6, 11, 8, 5.5))
    elif name == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        path = QPainterPath(QPointF(6.5, 4.2))
        path.lineTo(16, 10)
        path.lineTo(6.5, 15.8)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(5.5, 4.5, 3, 11), 1, 1)
        p.drawRoundedRect(QRectF(11.5, 4.5, 3, 11), 1, 1)
    elif name == "replay":
        path = QPainterPath()
        path.arcMoveTo(QRectF(3.5, 3.5, 13, 13), 120)
        path.arcTo(QRectF(3.5, 3.5, 13, 13), 120, 280)
        p.drawPath(path)
        _poly(p, [(4.2, 3.6), (6.2, 5), (4.6, 7.4)])
    elif name == "shuffle":                # die
        p.drawRoundedRect(QRectF(3, 3, 14, 14), 3.2, 3.2)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        for x, y in ((6.8, 6.8), (10, 10), (13.2, 13.2), (13.2, 6.8), (6.8, 13.2)):
            p.drawEllipse(QPointF(x, y), 1.15, 1.15)
    elif name == "chev_down":
        _poly(p, [(6, 8), (10, 12), (14, 8)])
    elif name == "chev_right":
        _poly(p, [(8, 6), (12, 10), (8, 14)])
    elif name == "check":
        _poly(p, [(4.5, 10.5), (8.2, 14), (15.5, 6)])
    elif name == "close":
        p.drawLine(QPointF(5.5, 5.5), QPointF(14.5, 14.5))
        p.drawLine(QPointF(14.5, 5.5), QPointF(5.5, 14.5))
    elif name == "clear":                  # eraser
        _poly(p, [(8, 16), (3.5, 11.5), (11, 4), (17, 10), (11, 16)], close=True)
        p.drawLine(QPointF(7.5, 8), QPointF(13, 13.5))
        p.drawLine(QPointF(8, 16), QPointF(17, 16))
    elif name == "spark":                  # create
        path = QPainterPath(QPointF(10, 2.5))
        for a, b in (((10.8, 9.2), (17.5, 10)), ((10.8, 10.8), (10, 17.5)), ((9.2, 10.8), (2.5, 10)), ((9.2, 9.2), (10, 2.5))):
            path.quadTo(QPointF(*a), QPointF(*b))
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawPath(path)
    elif name == "stop":
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(5, 5, 10, 10), 2, 2)
    elif name == "info":
        p.drawEllipse(QPointF(10, 10), 7, 7)
        p.drawLine(QPointF(10, 9), QPointF(10, 14))
        p.setBrush(c)
        p.drawEllipse(QPointF(10, 6.4), 0.5, 0.5)


def pixmap(name, color, size=20, dpr=2.0):
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 20.0, size / 20.0)
    _draw(name, p, QColor(color))
    p.end()
    return pm


def icon(name, color, size=20, disabled_color=None):
    ic = QIcon()
    for dpr in (1.0, 2.0):
        ic.addPixmap(pixmap(name, color, size, dpr), QIcon.Normal, QIcon.Off)
        if disabled_color is not None:
            ic.addPixmap(pixmap(name, disabled_color, size, dpr), QIcon.Disabled, QIcon.Off)
    return ic
