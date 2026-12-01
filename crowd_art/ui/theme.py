"""Visual system of the desktop app: colour tokens, typography and the Qt style sheet.

Two themes share one set of token names:
  * "light" - paper / ivory, ink-black type and a warm sienna accent (a gallery wall in daylight)
  * "dark"  - deep charcoal with ivory type and a brass accent

The theme follows the macOS appearance ("system") unless the user picks one; the choice is
kept in QSettings. Everything is drawn locally: fonts are the system's own (SF via
.AppleSystemUIFont, New York loaded from /System/Library/Fonts when present), the few
bitmap indicators used by the style sheet (chevrons, switches, radio dots) are painted with
QPainter into a per-process temp folder.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPainterPath, QPalette, QPen

TOKENS = {
    "light": dict(
        bg="#F4F0E8", panel="#F9F6F0", raised="#FFFFFF", sunken="#EEE9DF", wall="#E6E0D5",
        line="#E4DDD1", line_strong="#CDC4B5", hover="#EFEAE1",
        text="#1C1A17", text2="#5A544B", text3="#716A5E",
        accent="#9A5631", accent_hover="#874A29", accent_soft="#F2E5D9", accent_text="#FFFFFF",
        primary="#1C1A17", primary_hover="#37322C", primary_text="#F8F4EC",
        focus="#2F6FDB", danger="#A8392A", ok="#3F7A4E",
        veil=(244, 240, 232, 214), shadow=(60, 44, 28), tooltip_bg="#1C1A17", tooltip_text="#F5F1E9",
        selection="#2F6BFF",
    ),
    "dark": dict(
        bg="#161618", panel="#1C1C1F", raised="#26262A", sunken="#131315", wall="#0E0E10",
        line="#2B2B30", line_strong="#3D3D44", hover="#2A2A2F",
        text="#EEE9E0", text2="#ABA59B", text3="#8A847B",
        accent="#D9A774", accent_hover="#E6B886", accent_soft="#3A2F25", accent_text="#1A1510",
        primary="#EEE7DA", primary_hover="#FFFFFF", primary_text="#161618",
        focus="#7FA6FF", danger="#E57A66", ok="#7FBF8E",
        veil=(18, 18, 20, 214), shadow=(0, 0, 0), tooltip_bg="#EEE9E0", tooltip_text="#161618",
        selection="#5B8CFF",
    ),
}

UI_FAMILIES = [".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Avenir Next", "Arial"]
SERIF_FAMILIES = [".New York", "New York", "Iowan Old Style", "Baskerville", "Georgia", "Times New Roman"]
MONO_FAMILIES = [".SF NS Mono", "SF Mono", "Menlo", "Monaco"]
_SYSTEM_FONT_FILES = ("/System/Library/Fonts/NewYork.ttf", "/System/Library/Fonts/NewYorkItalic.ttf")


def _pick(families):
    have = set(QFontDatabase.families())
    for f in families:
        if f in have:
            return f
    return families[-1]


class Fonts:
    ui = "Helvetica Neue"
    serif = "Georgia"
    mono = "Menlo"
    _loaded = False

    @classmethod
    def load(cls):
        if cls._loaded:
            return
        for p in _SYSTEM_FONT_FILES:                # local system fonts only; nothing is downloaded
            if Path(p).exists():
                QFontDatabase.addApplicationFont(p)
        cls.ui, cls.serif, cls.mono = _pick(UI_FAMILIES), _pick(SERIF_FAMILIES), _pick(MONO_FAMILIES)
        cls._loaded = True

    @classmethod
    def font(cls, kind="ui", size=13, weight=QFont.Normal, italic=False):
        f = QFont({"ui": cls.ui, "serif": cls.serif, "mono": cls.mono}[kind])
        f.setPixelSize(int(size))
        f.setWeight(weight)
        f.setItalic(italic)
        f.setStyleStrategy(QFont.PreferAntialias)
        return f


def _qss_family(name):
    return f'"{name}"'


# ------------------------------------------------------------------ indicator images
def _canvas(w, h, scale=2):
    img = QImage(int(w * scale), int(h * scale), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(scale, scale)
    return img, p


def _save(img, p, folder, name, scale):
    p.end()
    suffix = "" if scale == 1 else f"@{scale}x"
    img.setDevicePixelRatio(scale)
    img.save(str(Path(folder) / f"{name}{suffix}.png"))


def _make_indicators(t, folder):
    for scale in (1, 2):
        for name, col in (("chev", t["text2"]), ("chev_dis", t["text3"])):
            img, p = _canvas(10, 10, scale)
            pen = QPen(QColor(col), 1.5)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            path = QPainterPath(QPointF(2, 3.6))
            path.lineTo(5, 6.6)
            path.lineTo(8, 3.6)
            p.drawPath(path)
            _save(img, p, folder, name, scale)
        for name, on, dis in (("sw_off", False, False), ("sw_on", True, False),
                              ("sw_off_dis", False, True), ("sw_on_dis", True, True)):
            img, p = _canvas(34, 20, scale)
            track = QColor(t["accent"] if on else t["line_strong"])
            if dis:
                track.setAlphaF(0.45)
            p.setPen(Qt.NoPen)
            p.setBrush(track)
            p.drawRoundedRect(QRectF(1, 1, 32, 18), 9, 9)
            knob = QColor("#FFFFFF")
            if dis:
                knob.setAlphaF(0.8)
            p.setBrush(QColor(0, 0, 0, 40))
            cx = 24 if on else 10
            p.drawEllipse(QPointF(cx, 10.6), 7.2, 7.2)
            p.setBrush(knob)
            p.drawEllipse(QPointF(cx, 10), 7, 7)
            _save(img, p, folder, name, scale)
        for name, on in (("radio_off", False), ("radio_on", True)):
            img, p = _canvas(16, 16, scale)
            p.setPen(QPen(QColor(t["accent"] if on else t["line_strong"]), 1.3))
            p.setBrush(QColor(t["raised"]))
            p.drawEllipse(QPointF(8, 8), 6.6, 6.6)
            if on:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["accent"]))
                p.drawEllipse(QPointF(8, 8), 3.4, 3.4)
            _save(img, p, folder, name, scale)
        for name, on in (("check_off", False), ("check_on", True)):
            img, p = _canvas(16, 16, scale)
            p.setPen(QPen(QColor(t["accent"] if on else t["line_strong"]), 1.3))
            p.setBrush(QColor(t["accent"] if on else t["raised"]))
            p.drawRoundedRect(QRectF(1.5, 1.5, 13, 13), 3.5, 3.5)
            if on:
                pen = QPen(QColor(t["accent_text"]), 1.8)
                pen.setCapStyle(Qt.RoundCap)
                pen.setJoinStyle(Qt.RoundJoin)
                p.setPen(pen)
                path = QPainterPath(QPointF(4.6, 8.2))
                path.lineTo(7, 10.6)
                path.lineTo(11.4, 5.6)
                p.drawPath(path)
            _save(img, p, folder, name, scale)


# ------------------------------------------------------------------ style sheet
def stylesheet(t, img_dir):
    d = Path(img_dir).as_posix()
    ui, serif = _qss_family(Fonts.ui), _qss_family(Fonts.serif)
    return f"""
* {{ font-family: {ui}; }}
QWidget {{ color: {t['text']}; font-size: 13px; }}
QMainWindow, QWidget#Root {{ background: {t['bg']}; }}
QWidget#Header {{ background: {t['panel']}; border-bottom: 1px solid {t['line']}; }}
QWidget#SidePanel {{ background: {t['panel']}; }}
QWidget#SidePanel[side="left"] {{ border-right: 1px solid {t['line']}; }}
QWidget#SidePanel[side="right"] {{ border-left: 1px solid {t['line']}; }}
QWidget#PanelBody, QWidget#SectionBody, QWidget#Transparent {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QWidget#Footer {{ background: {t['panel']}; border-top: 1px solid {t['line']}; }}
QWidget#Canvas {{ background: {t['wall']}; }}
QWidget#Strip {{ background: {t['panel']}; border-top: 1px solid {t['line']}; }}
QWidget#Transport {{ background: {t['panel']}; border-top: 1px solid {t['line']}; }}

QLabel {{ background: transparent; }}
QLabel[role="wordmark"] {{ font-family: {serif}; font-size: 20px; color: {t['text']}; }}
QLabel[role="tag"] {{ font-size: 10px; font-weight: 600; color: {t['text3']}; letter-spacing: 1.2px; }}
QLabel[role="display"] {{ font-family: {serif}; font-size: 30px; color: {t['text']}; }}
QLabel[role="title"] {{ font-family: {serif}; font-size: 19px; color: {t['text']}; }}
QLabel[role="subtitle"] {{ font-size: 13px; color: {t['text2']}; }}
QLabel[role="label"] {{ font-size: 12.5px; color: {t['text2']}; }}
QLabel[role="value"] {{ font-size: 12.5px; color: {t['text']}; font-weight: 500; }}
QLabel[role="hint"] {{ font-size: 11.5px; color: {t['text3']}; }}
QLabel[role="caps"] {{ font-size: 10.5px; font-weight: 600; color: {t['text3']}; letter-spacing: 1.1px; }}
QLabel[role="status"] {{ font-size: 12px; color: {t['text2']}; }}
QLabel[role="stat"] {{ font-size: 12px; color: {t['text2']}; padding: 0 2px; }}
QLabel[role="kbd"] {{ font-size: 12px; color: {t['text']}; background: {t['raised']};
    border: 1px solid {t['line_strong']}; border-bottom-width: 2px; border-radius: 5px; padding: 1px 7px; }}
QLabel[role="error"] {{ font-size: 12.5px; color: {t['danger']}; }}

QFrame#Card {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 14px; }}
QFrame#Pill {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 17px; }}
QFrame#Hairline {{ background: {t['line']}; border: none; max-height: 1px; min-height: 1px; }}
QFrame#VHairline {{ background: {t['line']}; border: none; max-width: 1px; min-width: 1px; }}
QFrame#Segmented {{ background: {t['sunken']}; border: 1px solid {t['line']}; border-radius: 9px; }}
QFrame#PhotoCard {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 12px; }}

QPushButton {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line_strong']};
    border-radius: 8px; padding: 6px 12px; min-height: 18px; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['sunken']}; }}
QPushButton:focus {{ border: 2px solid {t['focus']}; padding: 5px 11px; }}
QPushButton:disabled {{ color: {t['text3']}; background: transparent; border-color: {t['line']}; }}
QPushButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; color: {t['text']}; }}
QPushButton#Primary {{ background: {t['primary']}; color: {t['primary_text']}; border: none; border-radius: 11px;
    font-size: 14px; font-weight: 600; padding: 12px 16px; }}
QPushButton#Primary:hover {{ background: {t['primary_hover']}; }}
QPushButton#Primary:focus {{ border: 2px solid {t['focus']}; padding: 10px 14px; }}
QPushButton#Primary:disabled {{ background: {t['line_strong']}; color: {t['panel']}; }}
QPushButton#Accent {{ background: {t['accent']}; color: {t['accent_text']}; border: none; font-weight: 600; padding: 8px 14px; }}
QPushButton#Accent:hover {{ background: {t['accent_hover']}; }}
QPushButton#Accent:focus {{ border: 2px solid {t['focus']}; padding: 6px 12px; }}
QPushButton#Accent:disabled {{ background: {t['line']}; color: {t['text3']}; }}
QPushButton#Ghost, QPushButton#Link {{ background: transparent; border: 1px solid transparent; }}
QPushButton#Ghost:hover {{ background: {t['hover']}; }}
QPushButton#Ghost:focus, QPushButton#Link:focus {{ border: 2px solid {t['focus']}; }}
QPushButton#Link {{ color: {t['accent']}; padding: 2px 4px; font-weight: 500; }}
QPushButton#Link:hover {{ color: {t['accent_hover']}; text-decoration: underline; }}
QPushButton#Chip {{ background: {t['raised']}; border: 1px solid {t['line']}; border-radius: 8px; padding: 6px 8px;
    color: {t['text2']}; text-align: left; }}
QPushButton#Chip:hover {{ border-color: {t['line_strong']}; color: {t['text']}; }}
QPushButton#Chip:checked {{ background: {t['accent_soft']}; border: 1px solid {t['accent']}; color: {t['text']}; font-weight: 600; }}
QPushButton#Chip:focus {{ border: 2px solid {t['focus']}; padding: 5px 7px; }}
QPushButton#SectionHeader {{ background: transparent; border: 2px solid transparent; border-radius: 6px; padding: 2px 0px;
    font-size: 10.5px; font-weight: 700; color: {t['text2']}; letter-spacing: 1.2px; text-align: left; }}
QPushButton#SectionHeader:hover {{ color: {t['text']}; background: transparent; }}
QPushButton#SectionHeader:focus {{ border: 2px solid {t['focus']}; padding: 2px 0px; }}
QPushButton#Disclosure {{ background: transparent; border: 2px solid transparent; padding: 1px 0px; font-size: 12px;
    color: {t['text2']}; text-align: left; }}
QPushButton#Disclosure:hover {{ color: {t['text']}; background: transparent; }}
QPushButton#Disclosure:checked {{ background: transparent; color: {t['text']}; }}
QPushButton#Disclosure:focus {{ border: 2px solid {t['focus']}; padding: 1px 0px; }}
QFrame#Segmented QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px;
    padding: 4px 10px; color: {t['text2']}; font-weight: 500; min-height: 16px; }}
QFrame#Segmented QPushButton:hover {{ color: {t['text']}; }}
QFrame#Segmented QPushButton:checked {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line_strong']}; }}
QFrame#Segmented QPushButton:focus {{ border: 2px solid {t['focus']}; padding: 3px 9px; }}
QFrame#Segmented QPushButton:disabled {{ color: {t['text3']}; }}

QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 5px; color: {t['text2']}; }}
QToolButton:hover {{ background: {t['hover']}; color: {t['text']}; }}
QToolButton:pressed {{ background: {t['sunken']}; }}
QToolButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; color: {t['text']}; }}
QToolButton:focus {{ border: 2px solid {t['focus']}; padding: 4px; }}
QToolButton:disabled {{ color: {t['text3']}; }}
QToolButton#Play {{ background: {t['primary']}; border: none; border-radius: 19px; }}
QToolButton#Play:hover {{ background: {t['primary_hover']}; }}
QToolButton#Play:focus {{ border: 2px solid {t['focus']}; }}
QToolButton#Play:disabled {{ background: {t['line_strong']}; }}

QComboBox {{ background: {t['raised']}; border: 1px solid {t['line_strong']}; border-radius: 8px; padding: 5px 28px 5px 10px;
    min-height: 18px; color: {t['text']}; }}
QComboBox:hover {{ border-color: {t['text3']}; }}
QComboBox:focus {{ border: 2px solid {t['focus']}; padding: 4px 27px 4px 9px; }}
QComboBox:disabled {{ color: {t['text3']}; background: transparent; border-color: {t['line']}; }}
QComboBox::drop-down {{ border: none; width: 24px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: url({d}/chev.png); width: 10px; height: 10px; }}
QComboBox::down-arrow:disabled {{ image: url({d}/chev_dis.png); }}
QComboBox QAbstractItemView {{ background: {t['raised']}; color: {t['text']}; border: 1px solid {t['line_strong']};
    border-radius: 8px; padding: 4px; outline: 0; selection-background-color: {t['accent_soft']}; selection-color: {t['text']}; }}
QComboBox QAbstractItemView::item {{ min-height: 24px; padding: 2px 8px; border-radius: 5px; }}

QAbstractSpinBox, QLineEdit {{ background: {t['raised']}; border: 1px solid {t['line_strong']}; border-radius: 8px; padding: 5px 10px;
    min-height: 18px; color: {t['text']}; selection-background-color: {t['accent_soft']}; selection-color: {t['text']}; }}
QAbstractSpinBox:hover, QLineEdit:hover {{ border-color: {t['text3']}; }}
QAbstractSpinBox:focus, QLineEdit:focus {{ border: 2px solid {t['focus']}; padding: 4px 9px; }}
QAbstractSpinBox:disabled, QLineEdit:disabled {{ color: {t['text3']}; background: transparent; border-color: {t['line']}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0px; border: none; }}

QCheckBox {{ spacing: 10px; color: {t['text']}; padding: 3px 0; }}
QCheckBox:disabled {{ color: {t['text3']}; }}
QCheckBox::indicator {{ width: 34px; height: 20px; }}
QCheckBox::indicator:unchecked {{ image: url({d}/sw_off.png); }}
QCheckBox::indicator:checked {{ image: url({d}/sw_on.png); }}
QCheckBox::indicator:unchecked:disabled {{ image: url({d}/sw_off_dis.png); }}
QCheckBox::indicator:checked:disabled {{ image: url({d}/sw_on_dis.png); }}
QCheckBox:focus {{ color: {t['focus']}; }}
QRadioButton {{ spacing: 9px; color: {t['text']}; padding: 3px 0; }}
QRadioButton::indicator {{ width: 16px; height: 16px; }}
QRadioButton::indicator:unchecked {{ image: url({d}/radio_off.png); }}
QRadioButton::indicator:checked {{ image: url({d}/radio_on.png); }}
QRadioButton:focus {{ color: {t['focus']}; }}

QSlider {{ min-height: 22px; }}
QSlider::groove:horizontal {{ height: 4px; background: {t['line_strong']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
QSlider::add-page:horizontal {{ background: {t['line_strong']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #FFFFFF; border: 1px solid {t['line_strong']}; width: 16px; height: 16px;
    margin: -7px 0; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ border-color: {t['accent']}; }}
QSlider::handle:horizontal:focus {{ border: 2px solid {t['focus']}; }}
QSlider::sub-page:horizontal:disabled {{ background: {t['line_strong']}; }}
QSlider::handle:horizontal:disabled {{ background: {t['line']}; border-color: {t['line']}; }}

QProgressBar {{ background: {t['line']}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px; text-align: center; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 2px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['line_strong']}; border-radius: 3px; min-height: 30px; margin: 0 2px; }}
QScrollBar::handle:vertical:hover {{ background: {t['text3']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['line_strong']}; border-radius: 3px; min-width: 30px; margin: 2px 0; }}
QScrollBar::handle:horizontal:hover {{ background: {t['text3']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QGraphicsView {{ border: none; background: {t['wall']}; }}
QTabWidget::pane {{ border: none; }}
QStatusBar {{ background: {t['panel']}; border-top: 1px solid {t['line']}; color: {t['text2']}; min-height: 26px; }}
QStatusBar::item {{ border: none; }}
QToolTip {{ background: {t['tooltip_bg']}; color: {t['tooltip_text']}; border: none; border-radius: 6px;
    padding: 6px 9px; font-size: 12px; }}
QMenu {{ background: {t['raised']}; border: 1px solid {t['line_strong']}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 5px 22px 5px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent_soft']}; }}
QMenu::separator {{ height: 1px; background: {t['line']}; margin: 4px 6px; }}
QMenuBar {{ background: {t['panel']}; }}
QMenuBar::item:selected {{ background: {t['hover']}; }}
"""


def palette(t):
    p = QPalette()
    c = QColor
    p.setColor(QPalette.Window, c(t["bg"]))
    p.setColor(QPalette.WindowText, c(t["text"]))
    p.setColor(QPalette.Base, c(t["raised"]))
    p.setColor(QPalette.AlternateBase, c(t["panel"]))
    p.setColor(QPalette.Text, c(t["text"]))
    p.setColor(QPalette.Button, c(t["raised"]))
    p.setColor(QPalette.ButtonText, c(t["text"]))
    p.setColor(QPalette.Highlight, c(t["accent"]))
    p.setColor(QPalette.HighlightedText, c(t["accent_text"]))
    p.setColor(QPalette.ToolTipBase, c(t["tooltip_bg"]))
    p.setColor(QPalette.ToolTipText, c(t["tooltip_text"]))
    p.setColor(QPalette.PlaceholderText, c(t["text3"]))
    p.setColor(QPalette.Link, c(t["accent"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c(t["text3"]))
    return p


class ThemeManager(QObject):
    """Owns the active theme; emits `changed(name)` after a switch (light / dark)."""
    changed = Signal(str)
    MODES = ("system", "light", "dark")

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        Fonts.load()
        self.settings = QSettings("CrowdArt", "CrowdArtDesktop")
        m = self.settings.value("theme_mode", "system")
        self.mode = m if m in self.MODES else "system"
        self.name = None
        self.tokens = TOKENS["light"]
        self._dir = Path(tempfile.mkdtemp(prefix="crowd_art_theme_"))
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(lambda *_: self.mode == "system" and self.apply())

    def resolved(self):
        if self.mode != "system":
            return self.mode
        try:
            return "dark" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else "light"
        except Exception:
            return "light"

    def set_mode(self, mode):
        self.mode = mode if mode in self.MODES else "system"
        self.settings.setValue("theme_mode", self.mode)
        self.apply()

    def cycle(self):
        """system -> the opposite of what the system shows -> the other one -> system."""
        if self.mode == "system":
            self.set_mode("dark" if self.resolved() == "light" else "light")
        elif self.mode == "light":
            self.set_mode("dark")
        else:
            self.set_mode("light")

    def apply(self, force=None):
        name = force or self.resolved()
        self.name, self.tokens = name, TOKENS[name]
        folder = self._dir / name
        folder.mkdir(exist_ok=True)
        _make_indicators(self.tokens, folder)
        self.app.setStyle("Fusion")
        self.app.setPalette(palette(self.tokens))
        self.app.setFont(Fonts.font("ui", 13))
        self.app.setStyleSheet(stylesheet(self.tokens, folder))
        self.changed.emit(name)

    def color(self, key, alpha=None):
        v = self.tokens[key]
        c = QColor(*v) if isinstance(v, tuple) else QColor(v)
        if alpha is not None:
            c.setAlphaF(alpha)
        return c


_MANAGER = None


def manager(app=None):
    """The process-wide ThemeManager (created on first use with the QApplication)."""
    global _MANAGER
    if _MANAGER is None:
        from PySide6.QtWidgets import QApplication
        _MANAGER = ThemeManager(app or QApplication.instance())
        _MANAGER.apply()
    return _MANAGER


def color(key, alpha=None):
    return manager().color(key, alpha)
