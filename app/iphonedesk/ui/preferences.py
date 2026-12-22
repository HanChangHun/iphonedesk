"""A modeless settings window beside the shared screen."""

from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.ui.widgets import ChoiceBox, row, sheet_header

STYLE = """
QTabWidget::pane {border:0;}
QTabBar::tab {
    font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#c4bcd3;
    padding:10px 9px;border-bottom:2px solid #3a314a;
}
QTabBar::tab:selected {color:#eadbff;border-color:#bf97ff;font-weight:600;}
QTabBar::tab:hover {background:#302640;}
QWidget#group {background:#2b2538;border:1px solid #40364f;border-radius:11px;}
QLabel#section {color:#d2b5fe;font-weight:600;padding:3px 2px 0;}
QLabel#path {color:#ccc4db;font-size:12px;padding:0 8px 4px;}
QPushButton#setting, QCheckBox#switch {text-align:left;padding:0 9px;height:36px;}
QPushButton#setting:hover, QCheckBox#switch:hover {background:#3b304f;}
QPushButton#setting:disabled, QCheckBox#switch:disabled {color:#a7a0b6;}
QCheckBox#switch {spacing:0;padding-right:48px;}
QCheckBox#switch::indicator {width:0;height:0;border:0;}
QComboBox {background:#211b2c;min-height:31px;padding-right:22px;}
"""


class Switch(QCheckBox):
    """Keep the native checkbox role, keyboard behavior and focus outline."""

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        x, y = self.width() - 44, (self.height() - 18) // 2
        painter.setBrush(QColor("#ad7aef" if self.isChecked() else "#635970"))
        painter.drawRoundedRect(x, y, 34, 18, 9, 9)
        painter.setBrush(QColor("#fffaff"))
        painter.drawEllipse(x + (19 if self.isChecked() else 3), y + 3, 12, 12)
        painter.end()


class Preferences(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.win = win
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, win.testAttribute(hidden))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        outside = QVBoxLayout(self)
        outside.setContentsMargins(0, 0, 0, 0)
        sheet = QWidget()
        sheet.setObjectName("sheet")
        outside.addWidget(sheet)
        stack = QVBoxLayout(sheet)
        stack.setContentsMargins(1, 1, 1, 1)
        stack.setSpacing(0)
        self.header = sheet_header(self, win.ui("설정"), win.ui)
        stack.addWidget(self.header)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setDrawBase(False)
        stack.addWidget(self.tabs)
        QShortcut(QKeySequence("F1"), self, win.guide)
        self.model = None
        self.snapshot = None
        self.reload = QTimer(self)
        self.reload.setSingleShot(True)
        self.reload.timeout.connect(self.populate)
        win.engine.media_changed.connect(self.sync)
        win.engine.video_changed.connect(self.sync)
        win.engine.file_result.connect(self.reload_if_open)
        if win.updater is not None:
            win.updater.finished.connect(self.reload_if_open)

    def present(self):
        if not self.isVisible():
            area = self.win.screen().availableGeometry()
            parent = self.win.frameGeometry()
            left = parent.left() - area.left()
            right = area.right() - parent.right()
            room = max(left, right) - 12
            width = min(480, max(360, room), area.width())
            self.setFixedSize(width, min(540, area.height()))
            x = parent.right() + 13 if right >= left else parent.left() - width - 12
            self.move(
                max(area.left(), min(x, area.right() + 1 - width)),
                max(area.top(), min(parent.top(), area.bottom() + 1 - self.height())),
            )
            self.populate()
            self.tabs.setCurrentIndex(0)
            self.show()
        if not self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            self.raise_()
            self.activateWindow()

    def state(self):
        w, e = self.win, self.win.engine
        return (
            w.ui.choice,
            w.state,
            e.generation,
            e.running,
            e.view_only,
            e.paused,
            w.media_ui.state.recording,
            w.chat_active,
            bool(e.control and e.control.enabled),
        )

    def sync(self):
        if self.isVisible() and self.state() != self.snapshot:
            self.reload_if_open()

    def reload_if_open(self):
        if self.isVisible():
            self.reload.start(0)

    def invoke(self, action):
        # Never apply a device-specific toggle to a different share.
        if self.isVisible() and self.snapshot == self.state() and action.isEnabled():
            action.trigger()
        self.reload_if_open()

    def page(self, title):
        area = QScrollArea()
        area.setObjectName("sheetScroll")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("sheetBody")
        area.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.tabs.addTab(area, title)
        return layout

    def group(self, layout, actions, title="", paths=()):
        if title:
            heading = QLabel(title)
            heading.setObjectName("section")
            layout.addWidget(heading)
        card = QWidget()
        card.setObjectName("group")
        rows = QVBoxLayout(card)
        rows.setContentsMargins(5, 5, 5, 5)
        rows.setSpacing(1)
        layout.addWidget(card)
        for path in paths:
            label = QLabel()
            label.setObjectName("path")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setToolTip(escape(str(path)))
            label.setText(
                label.fontMetrics().elidedText(str(path), Qt.TextElideMode.ElideMiddle, self.width() - 90)
            )
            rows.addWidget(label)
        for action in actions:
            if action.isSeparator():
                continue
            if choices := action.menu():
                bar = QWidget()
                line = row(bar, (10, 3, 6, 3))
                line.addWidget(QLabel(action.text()), 1)
                combo = ChoiceBox()
                combo.setAccessibleName(action.text())
                for option in choices.actions():
                    combo.addItem(option.text())
                    if option.isChecked():
                        combo.setCurrentIndex(combo.count() - 1)
                combo.activated.connect(lambda i, menu=choices: self.invoke(menu.actions()[i]))
                line.addWidget(combo)
                rows.addWidget(bar)
                continue
            caption, _, shortcut = action.text().partition("\t")
            if action.isCheckable():
                control = Switch(caption)
                control.setObjectName("switch")
                control.setChecked(action.isChecked())
            else:
                control = QPushButton(caption)
                control.setObjectName("setting")
                control.setAutoDefault(False)
                line = row(control, (0, 0, 12, 0))
                line.addStretch()
                hint = QLabel(shortcut or ("›" if action.isEnabled() else ""))
                hint.setObjectName("details")
                hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                line.addWidget(hint)
            control.setEnabled(action.isEnabled())
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.clicked.connect(lambda checked=False, a=action: self.invoke(a))
            rows.addWidget(control)

    def populate(self):
        self.reload.stop()
        ui = self.win.ui
        self.snapshot = self.state()
        self.setWindowTitle(ui("설정"))
        self.header.findChild(QLabel, "sheetTitle").setText(ui("설정"))
        close = self.header.findChild(QPushButton, "close")
        close.setToolTip(ui("닫기"))
        close.setAccessibleName(ui("닫기"))
        current = max(0, self.tabs.currentIndex())
        previous = self.tabs.currentWidget()
        scroll = previous.verticalScrollBar().value() if previous else 0
        while self.tabs.count():
            page = self.tabs.widget(0)
            self.tabs.removeTab(0)
            page.deleteLater()
        if self.model:
            self.model.deleteLater()
        self.model = model = self.win.settings_actions()
        groups = {a.text(): a.menu() for a in model.actions() if a.menu()}
        general = self.page(ui("일반"))
        self.group(
            general,
            [
                a
                for a in model.actions()
                if a not in model.input_actions and (not a.menu() or a.text() == ui("언어 / Language"))
            ],
        )
        if updates := groups.get(ui("업데이트")):
            self.group(general, updates.actions(), updates.title())
        media = groups[ui("캡처 및 녹화")]
        capture = self.page(media.title())
        sections = [[]]
        for action in media.actions():
            if action.isSeparator():
                sections.append([])
            else:
                sections[-1].append(action)
        self.group(capture, sections[0])
        paths = dict.fromkeys(self.win.media_ui.save_folder(kind) for kind in ("png", "record"))
        self.group(capture, sections[1], ui("저장 위치"), paths)
        if len(sections) > 2:
            self.group(capture, sections[2], ui("이번 공유의 녹화 옵션"))
        connection = groups[ui("연결 설정")]
        self.group(self.page(connection.title()), connection.actions())
        if model.input_actions:
            self.group(self.page(ui("입력")), model.input_actions)
        if current < self.tabs.count():
            self.tabs.setCurrentIndex(current)
            self.tabs.currentWidget().verticalScrollBar().setValue(scroll)
