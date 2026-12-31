"""iPhoneDesk palette, vector icons and Qt style sheet."""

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

    if symbol == "sparkles":
        for x, y, radius, tint in ((9, 14, 8, color), (18, 5.5, 4.5, "#f8ddff"), (20, 17, 2.8, "#a77cff")):
            star = QPainterPath(QPointF(x, y - radius))
            for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                star.quadTo(
                    x + (dx + dy) * radius * 0.12,
                    y + (dy - dx) * radius * 0.12,
                    x + dx * radius,
                    y + dy * radius,
                )
            p.fillPath(star, QColor(tint))
    elif symbol == "bolt":
        line((14, 2.5), (4.5, 13), (11, 13), (10, 21.5), (19.5, 11), (13, 11), (14, 2.5))
    elif symbol == "plus":
        line((5, 12), (19, 12))
        line((12, 5), (12, 19))
    elif symbol == "send":
        line((5, 11), (12, 4), (19, 11))
        line((12, 4), (12, 20))
    elif symbol == "copy":
        box(8.5, 8.5, 12, 12, 2.5)
        line((5.5, 15.5), (3.5, 15.5), (3.5, 3.5), (15.5, 3.5), (15.5, 5.5))
    elif symbol == "check":
        line((4.5, 12.5), (10, 18), (20, 6.5))
    elif symbol == "steer":
        line((4, 5), (4, 9), (6, 13), (10, 15), (19, 15))
        line((14, 10), (19, 15), (14, 20))
    elif symbol == "queue":
        line((4, 6), (20, 6))
        line((4, 12), (20, 12))
        line((4, 18), (13, 18))
    elif symbol == "attach":
        p.translate(12, 12)
        p.rotate(40)
        p.translate(-12, -12)
        clip = QPainterPath(QPointF(17, 9))
        clip.lineTo(17, 16)
        clip.arcTo(QRectF(7, 11, 10, 10), 0, -180)
        clip.lineTo(7, 6.5)
        clip.arcTo(QRectF(7, 3, 7, 7), 180, -180)
        clip.lineTo(14, 15.5)
        clip.arcTo(QRectF(10, 13.5, 4, 4), 0, -180)
        clip.lineTo(10, 8.5)
        p.drawPath(clip)
    elif symbol == "file":
        line((5, 3), (13.5, 3), (19, 8.5), (19, 21), (5, 21), (5, 3))
        line((13.5, 3), (13.5, 8.5), (19, 8.5))
        line((8.5, 13), (15.5, 13))
        line((8.5, 17), (13, 17))
    elif symbol == "image":
        box(3, 4, 18, 16, 2.5)
        p.drawEllipse(QPointF(8.5, 9.5), 1.6, 1.6)
        line((4, 17.5), (10, 13), (13, 15.5), (17, 11), (20.5, 14.5))
    elif symbol == "folder":
        line((3, 19), (3, 5), (9, 5), (11.5, 8), (21, 8), (21, 19), (3, 19))
    elif symbol == "memory":
        box(4, 3, 16, 18, 2.5)
        line((8, 3), (8, 21))
        line((12, 3), (12, 11), (14.5, 9), (17, 11), (17, 3))
    elif symbol == "edit":
        line((4, 20), (5, 15), (16.5, 3.5), (20.5, 7.5), (9, 19), (4, 20))
        line((14, 6), (18, 10))
    elif symbol == "trash":
        line((3, 6), (21, 6))
        line((9, 6), (9, 3), (15, 3), (15, 6))
        line((5, 6), (6.5, 21), (17.5, 21), (19, 6))
        line((10, 10), (10, 17))
        line((14, 10), (14, 17))
    elif symbol == "search":
        p.drawEllipse(QPointF(10.5, 10.5), 7.2, 7.2)
        line((16, 16), (21, 21))
    elif symbol == "history":
        p.drawArc(QRectF(3, 3, 18, 18), -152 * 16, 296 * 16)
        line((2, 4), (2, 9), (7, 9))
        line((12, 7), (12, 12), (15.5, 14))
    elif symbol == "detach":
        line((10, 5), (4, 5), (4, 20), (19, 20), (19, 14))
        line((13, 4), (20, 4), (20, 11))
        line((20, 4), (10, 14))
    elif symbol == "pause":
        for x in (8.5, 15.5):
            p.fillRect(QRectF(x - 1.6, 5, 3.2, 14), QColor(color))
    elif symbol == "stop":
        p.setBrush(QColor(color))
        box(6, 6, 12, 12, 2.2)
    elif symbol == "home":
        line(
            (3, 10.5), (12, 3), (21, 10.5), (21, 20), (15, 20), (15, 14), (9, 14), (9, 20), (3, 20), (3, 10.5)
        )
    elif symbol == "back":
        line((15, 4), (7, 12), (15, 20))
    elif symbol in ("full", "exitfull"):
        for sx in (-1, 1):
            for sy in (-1, 1):
                d, length = (8, -5.4) if symbol == "full" else (3, 5.4)
                x, y = 12 + sx * d, 12 + sy * d
                line((x + sx * length, y), (x, y), (x, y + sy * length))
    elif symbol == "rotate":
        p.drawArc(QRectF(3, 3, 18, 18), 135 * 16, 270 * 16)
        line((5.6, 1.5), (5.6, 5.7), (1.4, 5.7))
        box(9, 7, 6, 10, 1.2)
    elif symbol in ("expand", "collapse"):
        dy = 3 if symbol == "expand" else -3
        line((5, 12 - dy), (12, 12 + dy), (19, 12 - dy))
    elif symbol in ("hideSidebar", "showSidebar"):
        box(2, 3.5, 20, 17, 3)
        line((15.5, 4), (15.5, 20))
        dx = 1.6 if symbol == "hideSidebar" else -1.6
        line((9 - dx, 8.8), (9 + dx, 12), (9 - dx, 15.2))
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
    elif symbol == "camera":
        body = QPainterPath(QPointF(5, 6.5))
        body.lineTo(8, 6.5)
        body.lineTo(10, 3.5)
        body.lineTo(14, 3.5)
        body.lineTo(16, 6.5)
        body.lineTo(19, 6.5)
        body.quadTo(22, 6.5, 22, 9.5)
        body.lineTo(22, 17.5)
        body.quadTo(22, 20.5, 19, 20.5)
        body.lineTo(5, 20.5)
        body.quadTo(2, 20.5, 2, 17.5)
        body.lineTo(2, 9.5)
        body.quadTo(2, 6.5, 5, 6.5)
        p.drawPath(body)
        p.drawEllipse(QPointF(12, 13), 4, 4)
    elif symbol == "videoCamera":
        box(2, 6, 13, 12, 3)
        line((15, 10.5), (21.5, 7), (21.5, 17), (15, 13.5))
    elif symbol in ("record", "recordStop"):
        p.drawEllipse(QPointF(12, 12), 9.5, 9.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        if symbol == "record":
            p.drawEllipse(QPointF(12, 12), 4.8, 4.8)
        else:
            box(7.5, 7.5, 9, 9, 1.6)
    elif symbol == "stopSharing":
        box(2, 3.5, 20, 14, 2.5)
        line((12, 17.5), (12, 21))
        line((8, 21), (16, 21))
        line((9.5, 8), (14.5, 13))
        line((14.5, 8), (9.5, 13))
    elif symbol in ("volume_down", "volume_up"):
        line((2, 9), (6, 9), (12, 4), (12, 20), (6, 15), (2, 15), (2, 9))
        line((15.5, 12), (22.5, 12))
        if symbol == "volume_up":
            line((19, 8.5), (19, 15.5))
    elif symbol == "lock":
        p.drawArc(QRectF(7, 2.5, 10, 10), 0, 180 * 16)
        line((7, 7.5), (7, 10))
        line((17, 7.5), (17, 10))
        box(4, 10, 16, 11.5, 2.5)
        line((12, 14.5), (12, 17))
    elif symbol == "unlock":
        p.drawArc(QRectF(7, 1.8, 10, 10), 12 * 16, 168 * 16)
        line((7, 6.8), (7, 10))
        box(4, 10, 16, 11.5, 2.5)
        line((12, 14.5), (12, 17))
    elif symbol == "wake":
        p.translate(12, 12)
        p.drawEllipse(QPointF(0, 0), 4.6, 4.6)
        for _ in range(8):
            line((0, -7.8), (0, -10.3))
            p.rotate(45)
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
    elif symbol == "control_center":
        for y, x in ((3, 6), (14, 18)):
            box(2.5, y, 19, 7, 3.5)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(x, y + 3.5), 0.7, 0.7)
            p.setBrush(Qt.BrushStyle.NoBrush)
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
    elif symbol in ("archive", "unarchive"):
        box(2, 3, 20, 4.5, 1.4)
        line((4, 7.5), (4, 19), (5.5, 20.5), (18.5, 20.5), (20, 19), (20, 7.5))
        start, end = (10.5, 17) if symbol == "archive" else (17, 10.5)
        line((12, start), (12, end))
        line((8.8, 13.75), (12, end), (15.2, 13.75))
    elif symbol == "more":
        for x in [5, 12, 19]:
            p.drawEllipse(QPointF(x, 12), 0.65, 0.65)
    elif symbol == "enter":
        line((19, 5), (19, 14), (4, 14))
        line((9, 9), (4, 14), (9, 19))
    p.end()
    result = QIcon(canvas)
    if symbol in ("camera", "record", "recordStop", "volume_up", "volume_down", "lock", "unlock", "home"):
        p = QPainter(canvas)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(canvas.rect(), QColor("#797188"))
        p.end()
        result.addPixmap(canvas, QIcon.Mode.Disabled)
    return result


WINDOW_STYLE = """
QWidget#Desk {background:#111017;}
SaveNotice {background:#201b2b;}
SaveNotice QProgressBar {min-height:6px;max-height:6px;border:0;border-radius:3px;background:#493b61;}
SaveNotice QProgressBar::chunk {background:#c6a2ff;width:16px;}
QWidget#caption {
    background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2e2242,stop:0.6 #201b2d,stop:1 #1b1824);
    border-bottom:1px solid #393045;
}
QWidget#bottom {background:#17151f;border-top:1px solid #302a3d;}
QWidget#updateBanner {background:#302441;border-bottom:1px solid #513969;}
QWidget#updateBanner QLabel {color:#e5d4ff;font-weight:600;}
QPushButton#dismissUpdate {font-size:19px;color:#dfd0f5;}
QLabel, QLineEdit, QPushButton, QComboBox, QMenu {
    font-family:'Segoe UI','Malgun Gothic'; font-size:13px; color:#eeeaf7;
}
QLabel#brand {font-family:'Segoe UI Variable Display','Segoe UI'; font-weight:620; font-size:14px; color:#f7f5ff;}
QLabel#divider {background:#443b53;}
QPushButton {border:1px solid transparent; background:transparent; border-radius:8px; padding:0;}
QPushButton:hover, QPushButton:checked {background:#393049;}
QPushButton:pressed {background:#483960;}
QPushButton#close:hover {background:#c93757;}
QPushButton#close:pressed {background:#ac2541;}
QPushButton#pin:checked {background:#51387a;}
QWidget#sidebar {background:#1c1827;border-left:1px solid #393045;}
QWidget#sidebar QPushButton {border-radius:11px;}
QWidget#sidebar QPushButton#chatToggle {background:#34254b;border:1px solid #594175;}
QWidget#sidebar QPushButton#chatToggle:hover {background:#463265;}
QWidget#sidebar QPushButton#chatToggle:checked {background:#6039a0;border-color:#b584ff;}
QPushButton#showSidebar {margin:7px;border-radius:11px;}
QPushButton#stopSharing {background:#40212f;}
QPushButton#stopSharing:hover {background:#61283f;}
QPushButton#stopSharing:pressed {background:#7c2f4b;}
QPushButton#home {background:#352751; border-radius:16px;}
QPushButton#home:hover {background:#513679;}
QPushButton#home:pressed {background:#654594;}
QPushButton#home:disabled {background:#262131;}
QPushButton#unlock {background:#352751;border-radius:15px;padding:0 10px;font-size:12px;font-weight:600;color:#ece1ff;}
QPushButton#sideUnlock {background:#352751;}
QPushButton#unlock:hover, QPushButton#sideUnlock:hover {background:#513679;}
QPushButton#unlock:pressed, QPushButton#sideUnlock:pressed {background:#654594;}
QPushButton#unlock:disabled {background:#262131;color:#b8aec9;font-weight:400;}
QPushButton#sideUnlock:disabled {background:#262131;}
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
QCheckBox {
    font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#ded7ee;spacing:7px;
    padding:4px;border-radius:6px;border:1px solid transparent;
}
QCheckBox::indicator {width:13px;height:13px;background:#211c2d;border-radius:4px;border:1px solid #837497;}
QCheckBox::indicator:checked {background:#cfacff;border:1px solid #cfacff;}
QCheckBox:focus {border-color:#d8baff;}
QPushButton#inspect {color:#c4a2fa;padding:6px 8px;font-size:12px;}
QPushButton:focus {border-color:#d8baff;}
QPushButton#installUpdate {background:#c8a5ff;color:#20152e;font-weight:600;padding:5px 10px;}
QPushButton#installUpdate:hover {background:#dbc4ff;}
QPushButton#installUpdate:pressed {background:#b88bf3;}
QPushButton#installUpdate:disabled {background:#493660;color:#ebdfff;}
QLabel#description {color:#ccc5da;font-size:13px;}
QComboBox {background:#262131;border:1px solid #675388;color:#faf7ff;padding:0 10px;border-radius:8px;}
QComboBox:focus {border-color:#d8baff;}
QComboBox::drop-down {border:0;width:32px;}
QComboBox::down-arrow {width:0;height:0;}
QComboBox QAbstractItemView {
    background:#2a233b;color:#faf7ff;border:1px solid #675388;
    selection-background-color:#7240bd;selection-color:#ffffff;outline:none;
}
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
    background:#783ad7;border-color:transparent;
}
QPushButton#connect[primary="true"]:hover {background:#8545df;}
QPushButton#connect[primary="true"]:pressed {background:#632cb8;}
QPushButton#connect:focus, QPushButton#connect[primary="true"]:focus {border-color:#f2e7ff;}
QPushButton#connect:disabled, QPushButton#connect[primary="true"]:disabled {background:#322b42;color:#b7aaca;}
QPushButton#connect[searching="true"]:disabled {background:#463467;color:#e3d5fa;}
QWidget#mediaWait {background:#09090d;}
QLabel#waitTitle {
    background:#211d2b;color:#e1d9ef;border:1px solid #443952;border-radius:14px;
    padding:5px 12px;font-weight:600;
}
QPushButton#waitReconnect {background:#2a233b;border:1px solid #504065;border-radius:10px;padding:0 18px;}
QPushButton#waitReconnect:hover {background:#403453;}
QPushButton#waitReconnect:pressed {background:#513b6c;}
QPushButton#waitReconnect:focus {border-color:#f2e7ff;}
QPushButton#waitReconnect:disabled {background:#1b1824;border-color:#2f2939;color:#837a92;}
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
QPushButton#detailsToggle {color:#d5baff;text-align:left;height:28px;padding:0 6px 0 2px;}
QPushButton#detailsToggle:checked {background:transparent;}
QPushButton#detailsToggle:hover {background:#393049;}
QLabel#connectionReport {
    background:#16121e;border-radius:8px;padding:10px;color:#e4d5ff;
    font-family:'Consolas',monospace;font-size:13px;
}
QPushButton#reportAction, QWidget#sheet > QPushButton {height:34px;padding:0 12px;background:#393048;}
QPushButton#reportAction:hover, QWidget#sheet > QPushButton:hover {background:#483a5d;}
QWidget#sheet > QPushButton {min-width:70px;}
QWidget#sheet > QPushButton:disabled {background:#2a2437;color:#837a92;}
QWidget#sheet > QPushButton#approve {background:#783ad7;font-weight:600;}
QWidget#sheet > QPushButton#approve:hover {background:#8545df;}
QWidget#sheet > QPushButton#approve:pressed {background:#632cb8;}
QWidget#sheet > QPushButton#approve[destructive="true"] {background:#b42b49;}
QWidget#sheet > QPushButton#approve[destructive="true"]:hover {background:#c33252;}
QWidget#sheet > QPushButton#approve[destructive="true"]:pressed {background:#96243f;}
QWidget#sheet > QPushButton#approve:disabled {background:#373045;color:#b8aec9;}
QLineEdit#passcode {font-size:16px;}
QLineEdit#passcode:disabled {color:#837a92;background:#211c2b;border-color:#332b41;}
QLabel#passcodeStatus {color:#ccc5da;}
QLabel#passcodeStatus[failed="true"] {color:#ffabb9;}
QLabel#toast {background:rgba(39,32,53,246);border-radius:10px;padding:10px 12px;color:#f2ebff;border:1px solid #54456c;}
"""
