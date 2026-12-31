"""A modeless settings window beside the shared screen."""

from html import escape

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QWidget,
)

from iphonedesk.ui.accounts import AccountCards, Accounts
from iphonedesk.ui.style import icon
from iphonedesk.ui.widgets import ChoiceBox, Sheet, column, row

DEFAULT_BOTTOM = ("notifications", "control_center", "home", "switcher", "compose")

STYLE = """
QTabWidget::pane {border:0;}
QTabBar::tab {
    font-family:'Segoe UI','Malgun Gothic';font-size:13px;color:#c4bcd3;
    padding:10px 5px;border-bottom:2px solid #3a314a;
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
QLabel#accountValue {color:#f2ecfb;font-size:13px;}
QWidget#barPreview {background:#17151f;border:1px solid #40364f;border-radius:11px;}
QLabel#homePreview {background:#352751;border-radius:15px;}
QPushButton#restoreBar {background:#393048;height:34px;padding:0 12px;color:#e2ceff;}
QPushButton#restoreBar:hover {background:#483a5d;}
QPushButton#restoreBar:disabled {color:#938aa4;background:#2b2538;}
"""


class BottomBarEditor(QWidget):
    """Edit five positions without sending any of their actions to the phone."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        ui = win.ui
        body = column(self, gap=12)
        preview = QWidget()
        preview.setObjectName("barPreview")
        preview.setFixedHeight(58)
        self.preview = row(preview, (10, 0, 10, 0))
        body.addWidget(preview)
        hint = QLabel(ui("왼쪽부터 버튼을 선택하세요. 이미 있는 버튼을 고르면 두 버튼의 위치가 바뀝니다."))
        hint.setObjectName("description")
        hint.setWordWrap(True)
        body.addWidget(hint)
        card = QWidget()
        card.setObjectName("group")
        body.addWidget(card)
        rows = column(card, (12, 10, 10, 10), 8)
        self.choices = []
        titles = {
            "record": ui("화면 녹화"),
            "fullscreen": ui("전체 화면"),
            "camera_wait": ui("카메라·마이크 사용"),
        }
        for i in range(len(DEFAULT_BOTTOM)):
            line = row(None, gap=6)
            rows.addLayout(line)
            number = QLabel(str(i + 1))
            number.setFixedSize(22, 22)
            number.setObjectName("number")
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.addWidget(number)
            combo = ChoiceBox()
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.setAccessibleName(ui("하단 버튼 {n}").format(n=i + 1))
            combo.setIconSize(QSize(18, 18))
            for key, control in win.bottom_buttons.items():
                combo.addItem(control.icon(), titles.get(key, control.accessibleName()), key)
            combo.addItem(ui("숨김"), "hidden")
            combo.activated.connect(lambda index, pos=i, box=combo: self.choose(pos, box.itemData(index)))
            self.choices.append(combo)
            line.addWidget(combo, 1)
            for step, symbol, name in ((-1, "collapse", "위로 이동"), (1, "expand", "아래로 이동")):
                move = QPushButton(icon(symbol, "#d5baff"), "")
                move.setFixedSize(28, 32)
                move.setAutoDefault(False)
                move.setCursor(Qt.CursorShape.PointingHandCursor)
                move.setToolTip(ui(name))
                move.setAccessibleName(combo.accessibleName() + " · " + ui(name))
                move.setEnabled(0 <= i + step < len(DEFAULT_BOTTOM))
                move.clicked.connect(lambda checked=False, a=i, b=i + step: self.swap(a, b))
                line.addWidget(move)
        self.reset = QPushButton(ui("기본 배치로 되돌리기"))
        self.reset.setObjectName("restoreBar")
        self.reset.setAutoDefault(False)
        self.reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset.clicked.connect(lambda: self.apply(DEFAULT_BOTTOM))
        body.addWidget(self.reset, 0, Qt.AlignmentFlag.AlignRight)
        self.refresh()

    def choose(self, pos, key):
        order = list(self.win.bottom_order)
        if key != "hidden" and key in order:
            self.swap(pos, order.index(key))
        else:
            order[pos] = key
            self.apply(tuple(order))

    def swap(self, a, b):
        order = list(self.win.bottom_order)
        order[a], order[b] = order[b], order[a]
        self.apply(tuple(order))

    def apply(self, order):
        if order != self.win.bottom_order:
            self.win.set_bottom_order(order)
            self.refresh()

    def refresh(self):
        while self.preview.count():
            old = self.preview.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for combo, key in zip(self.choices, self.win.bottom_order, strict=True):
            combo.setCurrentIndex(combo.findData(key))
            if key == "hidden":
                continue
            label = QLabel()
            label.setFixedSize(42, 32)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if key == "home":
                label.setObjectName("homePreview")
            label.setPixmap(combo.itemIcon(combo.currentIndex()).pixmap(22, 22))
            label.setToolTip(combo.currentText())
            self.preview.addWidget(label, 1, Qt.AlignmentFlag.AlignCenter)
        if not self.preview.count():
            self.preview.addWidget(
                QLabel(self.win.ui("하단 버튼이 모두 숨겨졌습니다.")), 0, Qt.AlignmentFlag.AlignCenter
            )
        self.reset.setEnabled(self.win.bottom_order != DEFAULT_BOTTOM)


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


class Preferences(Sheet):
    def __init__(self, win):
        super().__init__(win, win.ui("설정"))
        self.win = win
        self.setStyleSheet(STYLE)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.tabBar().setDrawBase(False)
        self.stack.addWidget(self.tabs)
        QShortcut(QKeySequence("F1"), self, win.guide)
        self.model = None
        self.snapshot = None
        self.accounts = Accounts(win)
        self.ai_page = None
        self.tabs.currentChanged.connect(self._load_accounts)
        self.finished.connect(self.accounts.cancel)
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

    def _load_accounts(self):
        """Start the CLIs only when the user opens the AI page, and once unless they ask again."""
        shown = self.isVisible() and self.ai_page is not None and self.tabs.currentWidget() is self.ai_page
        if shown and not self.accounts.entries:
            self.accounts.load()

    def state(self):
        w, e = self.win, self.win.engine
        control = e.control
        return (
            w.ui.choice,
            w.state,
            e.generation,
            e.running,
            e.view_only,
            e.paused,
            w.media_ui.state.recording,
            w.chat_active,
            bool(control and control.enabled),
            bool(control and control.controlling),
            e.receive_token is not None,
            w.passcode.allowed,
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
        layout = column(body, (16, 15, 16, 15), 8)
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
        rows = column(card, (5, 5, 5, 5), 1)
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
        on_ai, self.ai_page = previous is not None and previous is self.ai_page, None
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
                if a not in (*model.input_actions, model.web)
                and (not a.menu() or a.text() == ui("언어 / Language"))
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
        self.page(ui("하단 바")).addWidget(BottomBarEditor(self.win))
        if model.input_actions:
            self.group(self.page(ui("입력")), model.input_actions)
        ai = self.page("AI")
        self.ai_page = self.tabs.widget(self.tabs.count() - 1)
        self.group(ai, [model.running, model.web], ui("AI 대화"))
        note = QLabel(
            ui(
                "AI가 최신 정보를 웹에서 찾습니다. 검색할 때마다 AI 사용량이 더 들고, "
                "화면이나 노트의 내용이 검색어에 섞일 수 있습니다."
            )
        )
        note.setObjectName("description")
        note.setWordWrap(True)
        ai.addWidget(note)
        ai.addWidget(AccountCards(self.accounts, ui))
        if self.tabs.tabBar().sizeHint().width() > self.width() - 2:
            for index, title in ((1, ui("캡처")), (2, ui("연결"))):
                self.tabs.setTabToolTip(index, self.tabs.tabText(index))
                self.tabs.setTabText(index, title)
        if on_ai:  # The Input page before it comes and goes with the share.
            current = self.tabs.count() - 1
        if current < self.tabs.count():
            self.tabs.setCurrentIndex(current)
            self.tabs.currentWidget().verticalScrollBar().setValue(scroll)
