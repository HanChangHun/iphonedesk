"""iPhone Desk palette, vector icons and Qt style sheet."""

from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from support import ROOT

ACCENT = "#c19afb"
SUBTLE = "#cec5df"
FG = "#e6e9ef"


def icon(symbol, color=FG):
    if symbol == "logo":
        return QIcon(str(ROOT / "iPhoneDesk.ico"))
    canvas = QPixmap(80, 80)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(80 / 24, 80 / 24)
    p.setPen(
        QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )

    def line(*points):
        for a, b in pairwise(points):
            p.drawLine(QPointF(*a), QPointF(*b))

    def box(x, y, w, h, r=2):
        p.drawRoundedRect(QRectF(x, y, w, h), r, r)

    if symbol == "home":
        line(
            (3, 10.5), (12, 3), (21, 10.5), (21, 20), (15, 20), (15, 14), (9, 14), (9, 20), (3, 20), (3, 10.5)
        )
    elif symbol == "back":
        line((15, 4), (7, 12), (15, 20))
    elif symbol == "apps":
        box(7, 3, 10, 18, 2.4)
        line((3, 6), (3, 18))
        line((21, 6), (21, 18))
    elif symbol == "text":
        box(1.5, 5, 21, 14, 2.6)
        for y in [9, 12.3]:
            for x in [5.8, 10, 14.1, 18.3]:
                p.drawPoint(QPointF(x, y))
        line((8.5, 15.8), (15.5, 15.8))
    elif symbol == "phone":
        box(5.5, 2, 13, 20, 3.5)
        line((10, 5), (14, 5))
        line((10, 19), (14, 19))
    elif symbol == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 92 * 16, 304 * 16)
        line((18.5, 3), (18.5, 8), (13.5, 8))
    elif symbol == "wifi":
        for radius in (5, 9, 13):
            p.drawArc(QRectF(12 - radius, 19 - radius, 2 * radius, 2 * radius), 43 * 16, 94 * 16)
        p.drawEllipse(QPointF(12, 19), 0.65, 0.65)
    elif symbol == "usb":
        box(5.5, 9, 13, 9, 2.5)
        line((8, 9), (8, 3), (16, 3), (16, 9))
        line((10.5, 5.5), (10.5, 6.3))
        line((13.5, 5.5), (13.5, 6.3))
        line((12, 18), (12, 22))
    elif symbol == "bell":
        bell = QPainterPath(QPointF(12, 3))
        bell.cubicTo(8.1, 3, 5.6, 5.9, 5.6, 10)
        bell.cubicTo(5.6, 14.4, 3.5, 14.9, 3.5, 16.3)
        bell.quadTo(3.5, 17.4, 5.2, 17.4)
        bell.lineTo(18.8, 17.4)
        bell.quadTo(20.5, 17.4, 20.5, 16.3)
        bell.cubicTo(20.5, 14.9, 18.4, 14.4, 18.4, 10)
        bell.cubicTo(18.4, 5.9, 15.9, 3, 12, 3)
        bell.closeSubpath()
        p.drawPath(bell)
        p.drawArc(QRectF(9.5, 16.4, 5, 5), 213 * 16, 114 * 16)
    elif symbol in ("full", "exitfull"):
        for sx in (-1, 1):
            for sy in (-1, 1):
                d, length = (8, -5.4) if symbol == "full" else (3, 5.4)
                x, y = 12 + sx * d, 12 + sy * d
                line((x + sx * length, y), (x, y), (x, y + sy * length))
    elif symbol == "minimize":
        line((5, 12), (19, 12))
    elif symbol == "maximize":
        box(5, 5, 14, 14, 2.0)
    elif symbol == "restore":
        box(4, 8, 12, 12, 1.6)
        line((8, 7), (8, 5), (9, 4), (19, 4), (20, 5), (20, 15), (19, 16), (17, 16))
    elif symbol == "close":
        line((5.5, 5.5), (18.5, 18.5))
        line((18.5, 5.5), (5.5, 18.5))
    elif symbol == "pin":
        line((8, 4), (20, 4), (17.5, 7), (17.5, 11), (21, 15), (7, 15), (10.5, 11), (10.5, 7), (8, 4))
        line((14, 15), (14, 21))
    elif symbol == "more":
        for x in [5, 12, 19]:
            p.drawEllipse(QPointF(x, 12), 0.65, 0.65)
    elif symbol == "enter":
        line((19, 5), (19, 14), (4, 14))
        line((9, 9), (4, 14), (9, 19))
    p.end()
    return QIcon(canvas)


WINDOW_STYLE = """
QWidget#Desk, QWidget#bottom {background:#17151f;}
QWidget#caption {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2e2242,stop:0.6 #201b2d,stop:1 #1b1824);
    border-bottom:1px solid #393045;
}
QWidget#bottom {border-top:1px solid #302a3d;}
QLabel, QLineEdit, QPushButton, QMenu {
    font-family:'Segoe UI','Malgun Gothic'; font-size:13px; color:#eeeaf7;
}
QLabel#brand {font-family:'Segoe UI Variable Display','Segoe UI'; font-weight:620; font-size:14px; color:#f7f5ff;}
QLabel#divider {background:#443b53;}
QPushButton {border:0; background:transparent; border-radius:8px; padding:0;}
QPushButton:hover, QPushButton:checked {background:#393049;}
QPushButton:pressed {background:#483960;}
QPushButton#close:hover {background:#c93757;}
QPushButton#close:pressed {background:#ac2541;}
QPushButton#pin:checked {background:#51387a;}
QPushButton#home {background:#352751; border-radius:16px;}
QPushButton#home:hover {background:#513679;}
QPushButton#home:pressed {background:#654594;}
QLineEdit {
    border-radius:9px; background:#262131; border:1px solid #423953; padding:6px 10px;
    selection-background-color:#7251af;
}
QLineEdit:focus {border:1px solid #b995f7;}
QWidget#inputOverlay {
    background:#241e32;border:1px solid #b28bf2;border-radius:11px;
}
QLineEdit#PCKeyboard, QLineEdit#draft {
    background:transparent;border:0;color:#f5efff;font-size:14px;padding:4px 10px;
}
QMenu {background:#211d2b;border:1px solid #443952;border-radius:9px;padding:5px;}
QMenu::item {padding:7px 20px;border-radius:5px;}
QMenu::item:selected {background:#433257;}
QMenu::item:disabled {color:#a89cb9;}
QMenu::separator {height:1px;background:#3c334c;margin:4px 8px;}
QToolTip {background:#292336;color:#f3f4f7;border:1px solid #524565;padding:5px;}
QWidget#ready {background:qradialgradient(cx:0.5,cy:0.31,radius:0.69,fx:0.5,fy:0.31,stop:0 #241a36,stop:0.68 #15121e,stop:1 #111017);}
QLabel#hero {font-size:20px;font-weight:650;color:#faf7ff;}
QListWidget {background:transparent;border:0;outline:none;}
QListWidget QScrollBar:vertical {background:transparent;width:6px;}
QListWidget QScrollBar::handle:vertical {background:#5d4c7f;border-radius:3px;min-height:22px;}
QListWidget QScrollBar::add-line:vertical, QListWidget QScrollBar::sub-line:vertical {height:0;}
QCheckBox {font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#ded7ee;spacing:7px;}
QCheckBox::indicator {width:13px;height:13px;background:#211c2d;border-radius:4px;border:1px solid #837497;}
QCheckBox::indicator:checked {background:#cfacff;border:1px solid #cfacff;}
QCheckBox:focus {color:#fefaff;}
QPushButton#inspect {color:#c4a2fa;padding:6px 8px;font-size:12px;}
QPushButton:focus {border:1px solid #bd92fa;}
QLabel#description {color:#ccc5da;font-size:13px;}
QLabel#pairValue, QLineEdit#pairName {color:#f6eeff;background:#302145;border:1px solid #63458d;border-radius:12px;padding:12px;font-size:17px;font-weight:600;}
QLabel#pairValue[code="true"] {font-family:Consolas;font-size:32px;letter-spacing:4px;}
QWidget#sheet QComboBox {background:#2a233b;border:1px solid #675388;color:#faf7ff;padding:0 8px;border-radius:8px;}
QWidget#sheet QComboBox QAbstractItemView {background:#2a233b;color:#faf7ff;selection-background-color:#7240bd;}
QWidget#intro {background:#251e34;border-radius:14px;}
QLabel#step {color:#ded7ed;font-size:13px;}
QLabel#number {color:#e0c3ff;font-weight:bold;font-size:12px;background:#47345f;border-radius:11px;}
QLabel#details {color:#aba2bc;font-size:12px;}
QPushButton#connect {
    border-radius:12px;color:#faf7ff;font-weight:bold;padding:0 6px;font-size:14px;
    background:#2a233b;border:1px solid #504065;
}
QPushButton#connect:hover {background:#403453;}
QPushButton#connect:pressed {background:#513b6c;}
QPushButton#connect[primary="true"] {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9457ed,stop:1 #7135d6);border:0;
}
QPushButton#connect[primary="true"]:hover {background:#9a67e6;}
QPushButton#connect[primary="true"]:pressed {background:#6632c0;}
QPushButton#connect:disabled, QPushButton#connect[primary="true"]:disabled {background:#322b42;color:#b7aaca;}
QPushButton#connect[searching="true"]:disabled {background:#463467;color:#e3d5fa;}
QWidget#sheet {background:#201b2b;border:1px solid #524267;border-radius:15px;}
QWidget#sheetBar {background:#2c233d;border-top-left-radius:14px;border-top-right-radius:14px;}
QLabel#sheetTitle {font-size:15px;font-weight:620;color:#faf6ff;}
QScrollArea#sheetScroll, QWidget#sheetBody, QWidget#qt_scrollarea_viewport {border:none;background:transparent;}
QScrollBar:vertical {width:7px;background:transparent;margin:0;}
QScrollBar::handle:vertical {background:#6d5591;border-radius:3px;min-height:25px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}
QWidget#sheet QLabel#phoneName {font-size:15px;font-weight:600;color:#e4d5ff;}
QWidget#sheet QLabel#binding {color:#d5baff;font-weight:600;}
QLabel#connectionReport {
    background:#16121e;border-radius:8px;padding:10px;color:#e4d5ff;
    font-family:'Consolas',monospace;font-size:13px;
}
QPushButton#reportAction {height:34px;padding:0 10px;background:#393048;border-radius:8px;}
QPushButton#reportAction:hover {background:#483a5d;}
QWidget#sheet > QPushButton {min-width:92px;height:34px;background:#393048;border-radius:9px;}
QWidget#sheet > QPushButton:hover {background:#483a5d;}
QWidget#sheet > QPushButton#approve {background:#783ad7;font-weight:600;padding:0 12px;}
QWidget#sheet > QPushButton#approve:disabled {background:#373045;color:#b8aec9;}
QWidget#sheet > QPushButton#approve:hover {background:#945bec;}
QLabel#toast {background:rgba(39,32,53,246);border-radius:10px;padding:10px 12px;color:#f2ebff;border:1px solid #54456c;}
"""
