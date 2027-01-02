"""A detachable conversation beside the mirrored iPhone."""

import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from functools import wraps
from math import ceil
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QLocale,
    QMimeData,
    QPointF,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.attachments import (
    DOCUMENTS,
    MAX_COUNT,
    PICTURES,
    TEXTS,
    File,
    attachable,
    fits,
    pick,
)
from iphonedesk.chat import GONE, Chat
from iphonedesk.chat_context import recent
from iphonedesk.chat_history import History
from iphonedesk.chat_options import PROVIDERS, Options
from iphonedesk.claude import ClaudeChat
from iphonedesk.commands.chat import LEVELS
from iphonedesk.commands.files import Folder, Refused
from iphonedesk.commands.web import Web
from iphonedesk.ui import taskbar
from iphonedesk.ui.chat_files import Attached, Preparer, Sent, Strip, short
from iphonedesk.ui.chat_memory import MemoryDialog
from iphonedesk.ui.chat_review import InputReview
from iphonedesk.ui.chat_settings import ChatSettings, Dropdown
from iphonedesk.ui.chat_text import fill, has_links, selected, target
from iphonedesk.ui.style import ACCENT, SUBTLE, icon
from iphonedesk.ui.widgets import DeskDialog, OneLine, button, row

WIDTH = 364
MIN_DOCK_WIDTH = 254
MAX_WAITING = 10
ACTIVITY = {
    "starting": "AI 연결 중…",
    "thinking": "생각 중…",
    "writing": "답변 작성 중…",
    "review": "입력 확인을 기다리는 중…",
    "iphone_status": "iPhone 연결 확인 중…",
    "iphone_screen": "화면 확인 중…",
    "iphone_tap": "화면 탭 중…",
    "iphone_repeat_tap": "반복 탭 중…",
    "iphone_swipe": "화면 쓸기 중…",
    "iphone_type": "텍스트 입력 중…",
    "iphone_button": "버튼 입력 중…",
    "pc_list": "PC 폴더 확인 중…",
    "pc_search": "PC 폴더 검색 중…",
    "pc_read": "PC 파일 읽는 중…",
    "pc_write": "PC 파일 저장 중…",
    "pc_edit": "PC 파일 저장 중…",
    "web_search": "웹 검색 중…",
}
STATUS = {
    "paused": "작업을 일시 정지했습니다.",
    "stopped": "작업을 중단했습니다.",
    "unconfirmed": "입력을 허용하지 않아 AI 작업을 중단했습니다.",
    "review_timeout": "입력 확인 시간이 지나 AI 작업을 중단했습니다.",
    "review_changed": "화면이나 접근 권한이 바뀌어 AI 작업을 중단했습니다.",
    "missing": "이 PC에 {cli}를 설치하고 로그인해 주세요.",
    "no_cli": "이 PC에 Codex CLI 또는 Claude Code를 설치한 후 다시 찾아 주세요.",
    "fast_ready": "Fast를 사용할 수 있습니다. 켜기 전까지는 일반 속도를 사용합니다.",
    "fast_unavailable": "현재 모델이나 계정에서는 Fast를 사용할 수 없습니다.",
    "login": "터미널에서 {login}을 실행해 주세요.",
    "unsupported": "{cli}를 업데이트한 후 다시 시도해 주세요.",
    "failed": "{provider} 연결과 로그인 상태를 확인해 주세요.",
    "timeout": "{provider} 응답이 없어 작업을 중단했습니다.",
    "options": "모델이나 설정을 사용할 수 없습니다. 모델 목록을 새로 고치고 다시 선택해 주세요.",
    "storage": "대화를 저장할 수 없습니다. 저장 공간을 확인해 주세요.",
    "busy": "다른 도구가 iPhone을 사용 중입니다.",
    "offline": "iPhone을 조작할 수 있는 모드로 연결해 주세요.",
    "long": "메시지는 8,000자까지 보낼 수 있습니다.",
    "attach_off": "이 AI에는 파일을 첨부할 수 없습니다. 첨부를 취소하고 보내 주세요.",
    "attach_busy": "첨부 파일을 읽고 있습니다. 잠시 후 보내 주세요.",
    "attach_many": "파일은 한 번에 5개까지 첨부할 수 있습니다.",
    "attach_long": "첨부한 문서가 너무 깁니다. 나누어 보내 주세요.",
}
# Why the message in the box can't be sent as it is
REFUSED = ("long", "attach_off", "attach_busy", "attach_many", "attach_long")
FAILED = ("failed", "login", "timeout", "unsupported", "options")
ACCESS = {
    "off": "iPhone 접근 꺼짐",
    "screen": "화면만 허용",
    "control": "화면과 조작 허용",
    "full": "전체 허용",
}
REVIEWS = {"control": "입력 전 확인", "full": "묻지 않음"}
FILE_LEVELS = ("read", "write")
FILE_ACCESS = {"off": "PC 폴더 접근 꺼짐", "read": "읽기만 허용", "write": "읽기와 쓰기 허용"}
RUNNING = {"steer": "바로 끼어들기", "queue": "대기열에 넣기"}
RUNNING_HINTS = {"steer": "하던 작업에 반영", "queue": "작업이 끝나면 전송"}

STYLE = """
QWidget#chat {background:#17141f;border-left:1px solid #393045;}
QWidget#chatBar {background:#1e192a;border-bottom:1px solid #393045;}
QPushButton#chatTitle {font-size:15px;font-weight:650;color:#f5f1ff;padding:0 22px 0 5px;}
QPushButton#option, QPushButton#fast {padding:0 8px;font-size:12px;color:#c9bddc;border-radius:8px;}
QPushButton#option {text-align:left;padding-right:22px;}
QPushButton#fast[active="true"] {color:#f1deff;background:#4a3068;border:1px solid #8d61bd;}
QPushButton#option:disabled, QPushButton#fast:disabled {color:#a397b5;}
QLabel#chatHero {font-size:19px;font-weight:650;color:#faf6ff;}
QLabel#chatNote {font-size:12px;color:#b5abc9;}
QLabel#chatStatus {font-size:12px;color:#d5b8ff;}
QLabel#activity {font-size:13px;color:#d5b8ff;}
QLabel#messageTime {font-size:11px;color:#94899f;}
QPushButton#copyMessage {border-radius:7px;}
QPushButton#copyMessage:hover {background:#392a51;}
QWidget#chatBox {background:#282234;border:1px solid #554669;border-radius:15px;}
QWidget#chatBox[drop="true"] {background:#352b49;border-color:#c19afb;}
QPlainTextEdit {font:14px 'Segoe UI','Malgun Gothic';color:#faf7ff;
    background:transparent;selection-background-color:#764bb7;border:0;padding:0;}
QPushButton#suggestion {background:#231e2f;color:#e6dcf9;border:1px solid #3e3351;
    padding:8px 13px;text-align:left;border-radius:11px;}
QPushButton#suggestion:hover, QPushButton#access:hover {background:#392a51;border-color:#8865bd;}
QPushButton#access {color:#d9c9ed;text-align:left;padding:0 22px 0 8px;background:#352d44;border-radius:9px;}
QPushButton#access[granted="true"] {color:#ecdbff;background:#533883;}
QPushButton#folder {border-radius:9px;}
QPushButton#folder[granted="true"] {background:#533883;}
QWidget#waiting, QWidget#attachment {background:#352d44;border-radius:8px;}
QLabel#chatNote:disabled {color:#847a95;}
QPushButton#send {background:#8142dd;border-radius:12px;}
QPushButton#send:hover {background:#965af2;}
QPushButton#send:disabled {background:#4a405b;}
QPushButton#stop {background:#613248;border-radius:11px;}
QPushButton#stop:hover {background:#893854;}
QScrollArea, QWidget#transcript {background:transparent;border:none;}
QTextEdit {font:14px 'Segoe UI','Malgun Gothic';color:#f4f0fa;padding:9px 12px;
    border:none;border-radius:13px;selection-background-color:#8761c5;}
QTextEdit#user {background:#533884;}
QTextEdit#assistant {background:#262131;}
QListWidget::item {color:#eee8fa;padding:9px 7px;border-radius:8px;}
QListWidget::item:selected {background:#473164;}
QListWidget::item:hover:!selected {background:#30273e;}
QWidget#quickActions QPushButton:hover {background:#594474;}
QScrollBar:vertical {background:transparent;width:6px;margin:0;}
QScrollBar::handle:vertical {background:#524463;border-radius:3px;min-height:24px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
"""


def auto_title(text):
    """Name a chat after its first message until the AI suggests something better."""
    return " ".join(text.split())[:52].strip()


def stored(fn):
    @wraps(fn)
    def guarded(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            self.client.stop()
            self.set_status("storage")
            self.pages.setEnabled(False)

    return guarded


@dataclass(eq=False)
class Waiting:
    """A message the AI hasn't read. It joins the conversation only when the AI does."""

    text: str
    steer: bool = False
    ident: str = ""  # Set once the provider has it. It can't be taken back after that.
    files: tuple = ()


class Composer(QPlainTextEdit):
    submitted = Signal(bool)
    picked = Signal(list)

    def __init__(self, takes=lambda: False):
        super().__init__()
        self.takes = takes  # Whether the chat accepts attachments now

    def canInsertFromMimeData(self, mime):
        return (self.takes() and attachable(mime)) or super().canInsertFromMimeData(mime)

    def insertFromMimeData(self, mime):
        if self.takes() and (sources := pick(mime)):
            self.picked.emit(sources)
        else:
            super().insertFromMimeData(mime)

    def dragEnterEvent(self, event):
        # Qt then asks the panel, which takes files anywhere over the chat.
        if attachable(event.mimeData()):
            event.ignore()
        else:
            super().dragEnterEvent(event)

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            if not event.isAutoRepeat():
                QGuiApplication.inputMethod().commit()
                self.submitted.emit(bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            event.accept()
        else:
            super().keyPressEvent(event)


class Bubble(QTextBrowser):
    """A message to read and select. Only a reply is formatted. Size to the wrapped document."""

    def __init__(self, parent, role, text, panel):
        super().__init__(parent)
        self.panel = panel
        self.setObjectName(role)
        self.setReadOnly(True)
        self.installEventFilter(panel)
        self.formatted = role == "assistant"
        flags = Qt.TextInteractionFlag.TextSelectableByKeyboard | Qt.TextInteractionFlag.TextSelectableByMouse
        if self.formatted:
            flags = Qt.TextInteractionFlag.TextBrowserInteraction | flags
        self.setTextInteractionFlags(flags)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self.open_link)
        self.late = QTimer(self)  # A long reply takes too long to format again for every word.
        self.late.setSingleShot(True)
        self.late.timeout.connect(lambda: self.source != self.shown and self._render(final=False))
        self.document().setUndoRedoEnabled(False)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(ceil(size.height()) + 20)
        )
        self.ensurePolished()
        self.display(text)

    def sizeHint(self):
        # Prefer the full bubble width, but let the transcript wrap it on a narrow desktop.
        return QSize(self.maximumWidth(), self.height())

    def loadResource(self, kind, url):
        """A reply can't make the app read a file or an address."""

    def display(self, text, *, final=True):
        """Show the text so far. The last call of a reply has to be final, so that nothing stays half done."""
        self.source = text
        if final or not self.late.isActive():
            self._render(final=final)

    def _render(self, *, final):
        began = time.perf_counter()
        self.shown = text = self.source
        selection = self.textCursor()
        anchor, position = selection.anchor(), selection.position()
        self.setMaximumWidth(self._fill(text, final) + 24)
        if final:
            self.late.stop()
            # Only links make a message worth a stop for the Tab key.
            strong = self.formatted and has_links(self.document())
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if strong else Qt.FocusPolicy.ClickFocus)
        else:
            self.late.start(max(50, int(4000 * (time.perf_counter() - began))))
        if anchor != position:
            cursor = self.textCursor()
            end = self.document().characterCount() - 1
            cursor.setPosition(min(anchor, end))
            cursor.setPosition(min(position, end), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)

    def _fill(self, text, final):
        """Return the width that the text needs."""
        if self.formatted:
            try:
                return fill(self.document(), text, WIDTH - 96, final=final)
            except Exception:  # noqa: BLE001 - the reply is untrusted, and its text matters more than its looks
                self.clear()
        self.setPlainText(text)
        fm = self.fontMetrics()
        return min(WIDTH - 96, max(fm.horizontalAdvance(line) for line in text.split("\n")) + 4)

    def focusNextPrevChild(self, forward):
        """Tab moves between the links of a reply. Scroll the chat, because the bubble itself never scrolls."""
        moved = super().focusNextPrevChild(forward)
        if moved and self.window().focusWidget() is self:
            area = self.panel.scroll
            spot = self.viewport().mapTo(area.widget(), self.cursorRect().center())
            area.ensureVisible(spot.x(), spot.y(), 0, 40)
        return moved

    def open_link(self, url):
        if href := target(url.toString(QUrl.ComponentFormattingOption.FullyEncoded)):
            QDesktopServices.openUrl(QUrl(href))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            event.accept()
        else:
            super().keyPressEvent(event)

    def copy_selection(self):
        if self.textCursor().hasSelection():
            QGuiApplication.clipboard().setText(selected(self.textCursor()))

    def createMimeDataFromSelection(self):
        data = QMimeData()
        data.setText(selected(self.textCursor()))
        return data

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        if href := target(self.anchorAt(event.pos())):
            menu.addAction(self.panel.ui("링크 열기"), lambda: self.open_link(QUrl(href)))
            menu.addAction(self.panel.ui("링크 주소 복사"), lambda: QGuiApplication.clipboard().setText(href))
            menu.addSeparator()
        if self.textCursor().hasSelection():
            menu.addAction(self.panel.ui("선택한 내용 복사"), self.copy_selection)
        menu.addAction(
            self.panel.ui("메시지 전체 복사"), lambda: QGuiApplication.clipboard().setText(self.source)
        )
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(event.globalPos())


class MessageFooter(QWidget):
    """Copy a whole message in one click and see when it was sent. Hidden until the message is complete."""

    def __init__(self, panel, bubble):
        super().__init__()
        self.panel, self.bubble = panel, bubble
        self.when = 0
        self.copy = button("copy", "메시지 복사", self._copy)
        self.copy.setObjectName("copyMessage")
        self.copy.setFixedSize(26, 22)
        self.copy.setIconSize(QSize(15, 15))
        self.time = label("messageTime")
        self.reset = QTimer(self)
        self.reset.setSingleShot(True)
        self.reset.setInterval(1500)
        self.reset.timeout.connect(self.refresh)
        layout = row(self, (4, 0, 4, 7), 4)
        mine = bubble.objectName() == "user"
        for widget in (self.time, self.copy) if mine else (self.copy, self.time):
            layout.addWidget(widget)
        self.hide()

    def finish(self, when):
        self.when = when
        self.refresh()
        self.show()

    def refresh(self):
        ui = self.panel.ui
        self.copy.setIcon(icon("copy", "#94899f"))
        self.copy.setToolTip(ui("메시지 복사"))
        self.copy.setAccessibleName(ui("메시지 복사"))
        self.time.setVisible(bool(self.when))
        self.date()

    def date(self):
        ui = self.panel.ui
        if self.when:
            sent, korean = datetime.fromtimestamp(self.when), ui.code == "ko"
            style = "ap h:mm" if korean else "h:mm AP"
            if sent.date() != datetime.now().date():
                style = ui("M월 d일 ap h:mm")
            locale = QLocale(QLocale.Language.Korean if korean else QLocale.Language.English)
            self.time.setText(locale.toString(sent, style))
            self.time.setToolTip(f"{sent:%Y-%m-%d %H:%M}")

    def _copy(self):
        QGuiApplication.clipboard().setText(self.bubble.source)
        self.copy.setIcon(icon("check", ACCENT))
        self.copy.setToolTip(self.panel.ui("복사했습니다."))
        self.copy.setAccessibleName(self.copy.toolTip())
        self.reset.start()


class Activity(QWidget):
    """What the AI is doing now, right below the last message."""

    HOLD = 0.8  # Many actions take a few milliseconds. Keep each one readable.
    WRITING = 1.5

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.code = self.shown = ""
        self.began = self.changed = 0.0
        layout = row(self, (12, 6, 8, 3), 8)
        layout.addSpacing(31)  # The dots are painted here.
        self.text, self.time = label("activity"), label("chatNote")
        self.text.setMinimumWidth(1)  # Never wider than a narrow chat.
        layout.addWidget(self.text)
        layout.addWidget(self.time)
        layout.addStretch()
        self.timer = QTimer(self)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.refresh)
        self.hide()

    def start(self):
        self.began = time.monotonic()
        self.shown = ""

    def display(self, code):
        """Follow the task. Anything but a known activity means that it ended."""
        self.code = code if code in ACTIVITY else ""
        if not self.code:
            self.timer.stop()
            self.shown = ""
            self.hide()
            return
        self.show()
        self.timer.start()
        self.refresh()

    def refresh(self):
        now = time.monotonic()
        if self.code != self.shown:
            # Thinking follows every action at once, so let the action stay for a moment.
            held = self.shown not in ("", "starting", "thinking") and now - self.changed < self.HOLD
            if self.code != "thinking" or not held:
                self.shown, self.changed = self.code, now
                self.text.setText(self.panel.ui(ACTIVITY[self.shown]))
        elif self.shown == "writing" and now - self.changed > self.WRITING:
            self.code = "thinking"
        if self.shown == "iphone_repeat_tap" and (repeat := self.panel.client.access.repeat):
            label = "보조 모델 판독 중…" if repeat.reading else ACTIVITY[self.shown]
            self.text.setText(f"{self.panel.ui(label)} {repeat.sent}/{repeat.count}")
        seconds = int(now - self.began)
        self.time.setText(f"{seconds // 60}:{seconds % 60:02}" if seconds >= 3 else "")
        self.update()

    def wrote(self):
        self.display("writing")
        self.changed = time.monotonic()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        step = time.monotonic() * 2.5
        for index in range(3):
            color = QColor(ACCENT)
            color.setAlphaF(0.3 + 0.7 * max(0.0, 1 - abs((step - index * 0.45) % 3 - 1)))
            painter.setBrush(color)
            painter.drawEllipse(QPointF(17 + index * 8, self.text.geometry().center().y() + 1), 2.6, 2.6)


class WaitingList(QScrollArea):
    """Messages sent during a task. A few rows at most, so the conversation stays visible."""

    ROW = 28

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.hide()

    def display(self, items):
        if old := self.takeWidget():
            old.hide()
            old.deleteLater()  # A click on one of its buttons may have brought us here.
        self.setVisible(bool(items))
        if not items:
            return
        rows = QWidget()
        rows.setObjectName("transcript")
        layout = column(rows, 0, 2)
        for item in items:
            layout.addWidget(self._row(item))
        self.setWidget(rows)
        self.fit()

    def fit(self):
        rows = self.widget().layout().count() if self.widget() else 0
        self.setFixedHeight(min(rows, 3 if self.panel.height() >= 520 else 1) * (self.ROW + 2))

    def _row(self, item):
        panel = self.panel
        line = QWidget()
        line.setObjectName("waiting")
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        line.setFixedHeight(self.ROW)
        layout = row(line, (8, 0, 3, 0), 4)
        mark = QLabel()
        mark.setPixmap(icon("steer" if item.steer else "queue", SUBTLE).pixmap(14, 14))
        layout.addWidget(mark)
        layout.addWidget(OneLine(" · ".join([item.text, *(file.name for file in item.files)])), 1)
        if item.ident:
            state = label("chatNote")
            state.setText(panel.ui("전달 중"))
            layout.addWidget(state)
            return line
        buttons = [button("edit", "입력란으로 되돌리기", lambda: panel.take_back(item), color=SUBTLE)]
        if panel.client.can_steer and not item.steer:
            buttons.insert(0, button("steer", "바로 끼어들기", lambda: panel.steer_now(item), color=SUBTLE))
        for b in buttons:
            b.setFixedSize(26, 24)
            b.setIconSize(QSize(15, 15))
            b.setToolTip(panel.ui(b.property("sourceTip")))
            b.setAccessibleName(b.toolTip())
            layout.addWidget(b)
        return line


def label(name, *, wrap=False):
    item = QLabel()
    item.setObjectName(name)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return item


def action(callback, name=""):
    b = Dropdown() if name in ("chatTitle", "access") else QPushButton()
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMinimumHeight(30)
    b.clicked.connect(callback)
    return b


def column(widget, margin=0, spacing=0):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


class SessionDelegate(QStyledItemDelegate):
    """Leave room for the two quick actions only on the row showing them."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        view = self.parent()
        if option.rect.isValid() and view.hot is view.item(index.row()):
            space = option.rect.width() - view.tools.width() - 28
            if not option.icon.isNull():
                space -= option.decorationSize.width() + 6
            option.text = option.fontMetrics.elidedText(option.text, Qt.TextElideMode.ElideRight, space)


class SessionList(QListWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.hot = None
        self.pointer = None
        self.single_press = False
        self.setMouseTracking(True)
        self.setIconSize(QSize(16, 16))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setItemDelegate(SessionDelegate(self))
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.timeout.connect(panel.open_selected)
        self.itemClicked.connect(self._clicked)
        self.currentItemChanged.connect(self._selection_changed)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

        # Share one pair of buttons across all rows, including large search results.
        self.tools = QWidget(self.viewport())
        self.tools.setObjectName("quickActions")
        self.tools.hide()
        layout = row(self.tools, gap=2)
        self.pin = button("pin", "", lambda: self._quick(panel.pin_selected))
        self.archive = button("archive", "", lambda: self._quick(panel.archive_selected))
        for b in (self.pin, self.archive):
            b.pressed.connect(self.open_timer.stop)
            b.setFixedSize(28, 28)
            b.setIconSize(QSize(17, 17))
            layout.addWidget(b)
        self.tools.setFixedSize(layout.sizeHint())

    def _quick(self, callback):
        if self.hot:
            self.open_timer.stop()
            self.setCurrentItem(self.hot)
            callback()

    def _selection_changed(self, item):
        self.open_timer.stop()
        if self.hasFocus() and self.pointer is None:
            self.show_tools(item)

    def _scrolled(self):
        self.open_timer.stop()
        if self.pointer is not None:
            self.show_tools(self.itemAt(self.pointer))
        else:
            self.show_tools(self.currentItem() if self.hasFocus() else None)

    def _clicked(self, item):
        # A double click renames the row without switching the active chat.
        if self.single_press and not item.data(Qt.ItemDataRole.UserRole).archived:
            self.open_timer.start(QApplication.doubleClickInterval())

    def hide_tools(self):
        self.pointer = None
        self.show_tools(None)

    def show_tools(self, item):
        self.hot = item
        self.viewport().update()
        if not item:
            self.tools.hide()
            return
        session = item.data(Qt.ItemDataRole.UserRole)
        self.pin.setIcon(icon("pin", ACCENT if session.pinned else SUBTLE))
        self.archive.setIcon(icon("unarchive" if session.archived else "archive", SUBTLE))
        for b, name in (
            (self.pin, "고정 해제" if session.pinned else "고정"),
            (self.archive, "복원" if session.archived else "보관"),
        ):
            b.setToolTip(self.panel.ui(name))
            b.setAccessibleName(b.toolTip())
        rect = self.visualItemRect(item)
        self.tools.move(
            self.viewport().width() - self.tools.width() - 5, rect.center().y() - self.tools.height() // 2
        )
        self.tools.setVisible(self.viewport().rect().contains(self.tools.geometry()))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.show_tools(self.currentItem())

    def focusOutEvent(self, event):
        self.open_timer.stop()
        super().focusOutEvent(event)
        self.hide_tools()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.hide_tools()

    def hideEvent(self, event):
        self.open_timer.stop()
        self.panel.session_menu.close()
        self.hide_tools()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.show_tools(self.hot)

    def mousePressEvent(self, event):
        self.open_timer.stop()
        self.single_press = event.button() == Qt.MouseButton.LeftButton
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self.pointer = event.position().toPoint()
        item = self.itemAt(self.pointer)
        if item is not self.hot:
            self.show_tools(item)

    def mouseDoubleClickEvent(self, event):
        self.open_timer.stop()
        # Qt may still emit itemClicked on release after a canceled rename.
        self.single_press = False
        if event.button() == Qt.MouseButton.LeftButton and (item := self.itemAt(event.position().toPoint())):
            self.setCurrentItem(item)
            self.panel.rename_selected()
        else:
            super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        if event.reason() == QContextMenuEvent.Reason.Keyboard:
            self.show_menu()
        elif item := self.itemAt(event.pos()):
            self.setCurrentItem(item)
            self.show_menu(event.globalPos())

    def show_menu(self, point=None):
        self.open_timer.stop()
        if item := self.currentItem():
            if point is None:
                visible = self.visualItemRect(item).intersected(self.viewport().rect())
                point = self.viewport().mapToGlobal(visible.center())
            self.panel.session_menu.popup(point)

    def keyPressEvent(self, event):
        self.open_timer.stop()
        self.pointer = None
        key = event.key()
        if key == Qt.Key.Key_Menu or (
            key == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
        ):
            self.show_menu()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.panel.open_selected()
        elif key == Qt.Key.Key_F2 and not event.isAutoRepeat():
            self.panel.rename_selected()
        elif key == Qt.Key.Key_Delete and not event.isAutoRepeat():
            self.panel.delete_selected()
        else:
            super().keyPressEvent(event)
            self.show_tools(self.currentItem())


class ChatPanel(QWidget):
    def __init__(self, win, directory):
        super().__init__(win)
        self.hide()
        self.win, self.directory = win, directory
        self.setObjectName("chat")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.input_review = None
        self.memory_dialog = None
        self.client = self._client(Options())
        self.db = None
        self.key = None
        self.title = ""
        self.named = False
        self.planned = None  # Options chosen during a task, for the next one.
        self.drafts = {}
        self.follow = True
        self.records = []
        self.context_start = 0
        self.times = []
        self.attached = []  # For each record, what it carried
        self.files = []  # For the next message
        self.problems = []  # What to tell about them, as (name, text)
        self.turn_files = []  # Of the running task, which loses them when it is paused
        self.preparer = Preparer(self)
        self.preparer.done.connect(self._prepared)
        self.status = ""
        self.reply = None
        self.pending = ""
        self.pending_files = ()
        self.waiting = []
        self.granted = False
        self.phone_minimum = win.minimumWidth()
        self.compact = False
        self.docked = False
        self.dock_geometry = None
        self.floating = False
        self.poll = QTimer(self)
        self.poll.setInterval(250)
        self.poll.timeout.connect(self.sync_access)
        self._build()
        self.update_labels()

    @property
    def ui(self):
        return self.win.ui

    def _client(self, options):
        cls = {"codex": Chat, "claude": ClaudeChat}[options.provider]
        client = cls(self.win.engine, self, options=options)
        client.access.review = self._review_input
        client.folder = self._open_folder(client)
        client.web = self._open_web(client)
        client.progress.connect(self.set_status)
        client.delivered.connect(self.delivered)
        client.declined.connect(self.declined)
        client.saved.connect(self._file_saved)
        client.titled.connect(self.titled)
        client.accepted.connect(self.accepted)
        client.answer.connect(self.stream)
        client.finished.connect(self.complete)
        return client

    def _build(self):
        body = column(self)
        header = QWidget()
        header.setObjectName("chatBar")
        bar = self.header = row(header, (15, 8, 9, 8), 2)
        self.logo = QLabel()
        self.logo.setPixmap(icon("sparkles", ACCENT).pixmap(23, 23))
        bar.addWidget(self.logo)
        self.provider_btn = action(lambda: self.settings.popup("provider"), "chatTitle")
        bar.addWidget(self.provider_btn)
        bar.addStretch()
        self.memory_btn = button("memory", "메모리 및 맞춤 설정", self.open_memory, color=SUBTLE)
        self.memory_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.history_btn = button("history", "대화 목록", self.toggle_list, color=SUBTLE)
        self.new_btn = button("plus", "새 대화", self.new_chat, color=SUBTLE)
        self.float_btn = button("detach", "", self.toggle_float, color=SUBTLE)
        self.close_btn = button("close", "대화창 닫기", self.dismiss, color=SUBTLE)
        self.header_buttons = (
            self.memory_btn,
            self.history_btn,
            self.new_btn,
            self.float_btn,
            self.close_btn,
        )
        for b in self.header_buttons:
            b.setFixedWidth(30)
            bar.addWidget(b)
        body.addWidget(header)
        self.pages = QStackedWidget()
        self.conversation, self.library = QWidget(), QWidget()
        self.pages.addWidget(self.conversation)
        self.pages.addWidget(self.library)
        body.addWidget(self.pages, 1)
        self._build_conversation()
        self._build_library()
        self.notice = label("chatStatus", wrap=True)
        self.notice.setContentsMargins(12, 0, 12, 9)
        body.addWidget(self.notice)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)

    def _build_conversation(self):
        body = column(self.conversation, 13, 9)
        self.caption = label("chatNote")
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        body.addWidget(self.caption)
        self.feed = QStackedWidget()
        # The welcome page must not set the minimum height of a conversation.
        self.feed.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        body.addWidget(self.feed, 1)
        self.welcome = QWidget()
        intro = column(self.welcome, 6, 9)
        intro.addStretch()
        self.star = label("star")
        self.star.setPixmap(icon("sparkles", "#c49bff").pixmap(44, 44))
        intro.addWidget(self.star)
        self.hero = label("chatHero")
        intro.addWidget(self.hero)
        # Both translations have explicit line breaks. Word wrapping here would
        # propagate the welcome page's height-for-width to the main window.
        self.note = label("chatNote")
        intro.addWidget(self.note)
        intro.addSpacing(9)
        self.read_example = action(self.fill_example, "suggestion")
        self.act_example = action(self.fill_example, "suggestion")
        for b in (self.read_example, self.act_example):
            intro.addWidget(b)
        intro.addStretch()
        self.feed.addWidget(self.welcome)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._range_changed)
        bar.valueChanged.connect(self._scrolled)
        self.feed.addWidget(self.scroll)
        self.settings = ChatSettings(self)
        body.addWidget(self.settings)
        self.box = QWidget()
        self.box.setObjectName("chatBox")
        box = column(self.box, 9, 4)
        self.waiting_list = WaitingList(self)
        box.addWidget(self.waiting_list)
        self.strip = Strip(self)
        box.addWidget(self.strip)
        self.editor = Composer(lambda: self.attaches)
        self.editor.picked.connect(self.attach)
        self.editor.setFixedHeight(48)
        self.editor.setTabChangesFocus(True)
        self.editor.submitted.connect(self.submit)
        self.editor.textChanged.connect(self.sync_send)
        box.addWidget(self.editor)
        controls = self.controls = row(None, gap=5)
        self.access_btn = action(self.access_menu, "access")
        self.access_btn.setIcon(icon("phone", ACCENT))
        controls.addWidget(self.access_btn)
        self.attach_btn = button("attach", "파일 첨부", self.choose_files, color=SUBTLE)
        self.attach_btn.setObjectName("folder")
        self.attach_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        controls.addWidget(self.attach_btn)
        self.folder_btn = button("folder", "PC 폴더 접근", self.folder_menu, color=SUBTLE)
        self.folder_btn.setObjectName("folder")
        controls.addWidget(self.folder_btn)
        controls.addStretch()
        self.resume_btn = action(self.resume)
        controls.addWidget(self.resume_btn)
        self.running_btn = button("steer", "작업 중 보내는 방식", self.running_menu, color=SUBTLE)
        controls.addWidget(self.running_btn)
        self.pause_btn = button("pause", "작업 일시 정지", self.pause, color=SUBTLE)
        self.stop_btn = button("stop", "작업 중단", self.stop, color="#ffb0bc")
        self.stop_btn.setObjectName("stop")
        self.send_btn = button("send", "메시지 보내기", self.submit, color="#ffffff")
        self.send_btn.setObjectName("send")
        for b in (self.pause_btn, self.stop_btn, self.send_btn):
            controls.addWidget(b)
        self.tools = (
            self.attach_btn,
            self.folder_btn,
            self.running_btn,
            self.pause_btn,
            self.stop_btn,
            self.send_btn,
        )
        for b in self.tools:
            b.setFixedWidth(30)
        box.addLayout(controls)
        body.addWidget(self.box)
        self.disclosure = label("chatNote", wrap=True)
        body.addWidget(self.disclosure)
        self._reset_feed()

    def _build_library(self):
        layout = column(self.library, 14, 8)
        tabs = row(None)
        self.recent = action(lambda: self.set_archive_tab(False))
        self.archived = action(lambda: self.set_archive_tab(True))
        for b in (self.recent, self.archived):
            b.setCheckable(True)
            tabs.addWidget(b)
        self.recent.setChecked(True)
        layout.addLayout(tabs)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda: self.refresh_list())
        layout.addWidget(self.search)
        self.sessions = SessionList(self)
        layout.addWidget(self.sessions, 1)
        self.empty = label("chatNote")
        layout.addWidget(self.empty)
        self.session_menu = menu = QMenu(self.sessions)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        menu.setAttribute(hidden, self.win.testAttribute(hidden))
        self.choose = menu.addAction("", self.open_selected)
        self.rename = menu.addAction("", self.rename_selected)
        self.pin = menu.addAction("", self.pin_selected)
        self.archive = menu.addAction("", self.archive_selected)
        menu.addSeparator()
        self.delete = menu.addAction("", self.delete_selected)
        for entry, key in ((self.rename, Qt.Key.Key_F2), (self.delete, Qt.Key.Key_Delete)):
            entry.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            entry.setShortcut(QKeySequence(key))
        self.sessions.currentItemChanged.connect(self.update_actions)

    def update_labels(self):
        ui = self.ui
        for b in self.findChildren(QPushButton):
            if source := b.property("sourceTip"):
                b.setAccessibleName(ui(source))
                b.setToolTip(ui(source))
        self.hero.setText(ui("무엇을 도와드릴까요?"))
        self.read_example.setText(ui("지금 화면에 보이는 내용을 요약해 줘"))
        self.act_example.setText(ui("설정에서 배터리 사용량을 찾아 줘"))
        placeholder = ui("{provider}에 메시지 보내기").format(provider=PROVIDERS[self.client.provider])
        self.editor.setPlaceholderText(placeholder)
        self.editor.setAccessibleName(placeholder)
        self.settings.update_labels()
        self._update_disclosure()
        self.recent.setText(ui("대화 목록"))
        self.archived.setText(ui("보관함"))
        self.sessions.setAccessibleName(ui("대화 목록"))
        self.sessions.show_tools(self.sessions.hot)
        self.search.setPlaceholderText(ui("제목과 메시지 검색"))
        self.empty.setText(ui("대화가 없습니다."))
        self.rename.setText(ui("이름 변경"))
        self.choose.setText(ui("열기"))
        self.delete.setText(ui("삭제"))
        self.resume_btn.setText(ui("이어 하기"))
        self.update_actions()
        self._caption()
        self._sync_folder()
        self.sync_running()
        self.waiting_list.display(self.waiting)
        self.strip.display(self.files)
        self.sync_access()
        self.activity.shown = ""
        for footer in self.scroll.findChildren(MessageFooter):
            footer.refresh()
        self.set_status(self.status)
        tip = ui("창에 붙이기" if self.isWindow() else "새 창으로 분리")
        self.float_btn.setIcon(icon("showSidebar" if self.isWindow() else "detach", SUBTLE))
        self.float_btn.setToolTip(tip)
        self.float_btn.setAccessibleName(tip)

    def _caption(self):
        self.caption.setVisible(bool(self.title))
        self.caption.setText(
            self.caption.fontMetrics().elidedText(
                self.title, Qt.TextElideMode.ElideRight, max(200, self.width() - 38)
            )
        )
        self.caption.setToolTip(self.title.replace("<", "‹"))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and obj is self.feed:
            # Leave room for the editor, disclosure and any status message.
            height = event.size().height()
            self.star.setVisible(height >= 235)
            self.act_example.setVisible(height >= 180)
            self.note.setVisible(height >= 135)
            self.hero.setVisible(height >= 90)
        # Prevent phone shortcuts (including paste) from escaping the chat editor.
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._caption()
        for b in self.tools:  # All six fit beside the access button only when they are smaller.
            b.setFixedWidth(24 if self.width() < 300 else 26 if self.width() < 340 else 30)
        self._fit_access()
        self.waiting_list.fit()
        self._show_notice()
        self.logo.setVisible(self.width() >= 336)
        compact = self.width() < 300
        if compact == self.compact:
            return
        self.compact = compact
        self.header.setContentsMargins(5 if compact else 15, 8, 3 if compact else 9, 8)
        for b in self.header_buttons:
            b.setFixedWidth(24 if compact else 30)
        for widget, normal, narrow in ((self.conversation, 13, 4), (self.welcome, 6, 0), (self.box, 9, 4)):
            side = narrow if compact else normal
            widget.layout().setContentsMargins(side, normal, side, normal)
        self.controls.setSpacing(2 if compact else 5)
        self._fit_access()

    def sizeHint(self):
        return QSize(WIDTH, super().sizeHint().height())

    @property
    def docked_width(self):
        return self.width() if self.docked else 0

    @property
    def expanded(self):
        return self.dock_geometry is not None

    def has_focus(self):
        focus = QApplication.focusWidget()
        return focus is not None and self.isAncestorOf(focus)

    @stored
    def open_panel(self):
        self.place(self.floating)
        if self.db is None or not self.pages.isEnabled():
            if self.db:
                self.db.close()
            self.db = History(self.directory)
            self.pages.setEnabled(True)
            self.select(self.db.last(), restoring=True)
        elif not self.client.busy:
            self.settings.scan(choose=True)
        self.poll.start()

    def place(self, floating):
        win = self.win
        area = win.screen().availableGeometry()
        self.hide()
        self.setParent(win, Qt.WindowType.Window if floating else Qt.WindowType.Widget)
        # A detached panel has its own native window. A docked panel uses the main window again.
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, floating and win.testAttribute(hidden))
        if floating:
            self.setMinimumSize(336, 410)
            self.setMaximumWidth(16777215)
            self.resize(WIDTH, max(410, min(win.height(), area.height() - 64)))
            x = win.x() + win.width() + 10
            if x + WIDTH > area.right():
                x = win.x() - WIDTH - 10
            self.move(max(area.left(), x), max(area.top(), win.y()))
        else:
            self.setMinimumSize(MIN_DOCK_WIDTH, 0)
            self.setMaximumWidth(WIDTH)
            self.docked = True
            win.content.setColumnMinimumWidth(0, self.phone_minimum - win.sidebar.width())
            win.content.addWidget(self, 0, 2, 2, 1)
            self.fit_window()
        win.ai_btn.setChecked(True)
        self.update_labels()
        self.show()
        if floating and not self.testAttribute(hidden):
            self.raise_()
            self.activateWindow()
        self._focus(self.editor)

    def _focus(self, widget):
        if not self.win.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            widget.setFocus()

    def fit_window(self):
        # Windows restores the last normal size after a maximize or full-screen transition.
        win = self.win
        if win.isMaximized() or win.isFullScreen() or win.isMinimized():
            return
        if self.expanded == self.docked:
            return
        area = win.screen().availableGeometry()
        if self.docked:
            # Share the existing width when the desktop cannot fit a full extension.
            before = win.geometry()
            width = min(area.width(), win.width() + WIDTH)
            x = max(area.left(), min(win.x(), area.right() + 1 - width))
            win.setGeometry(x, win.y(), width, win.height())
            win.setMinimumWidth(self.phone_minimum + MIN_DOCK_WIDTH)
            self.dock_geometry = before, win.geometry()
        else:
            # Undo automatic changes, but preserve the phone size after a manual resize.
            before, after = self.dock_geometry
            self.dock_geometry = None
            win.setMinimumWidth(self.phone_minimum)
            resized = win.width() != after.width()
            width = win.width() - WIDTH if resized else before.width()
            width = max(self.phone_minimum, min(area.width(), width))
            x = win.x() if resized or win.x() != after.x() else before.x()
            x = max(area.left(), min(x, area.right() + 1 - width))
            win.setGeometry(x, win.y(), width, win.height())

    def _remove(self):
        self.hide()
        if self.docked:
            win = self.win
            win.content.removeWidget(self)
            win.content.setColumnMinimumWidth(0, 0)
            self.docked = False
            self.fit_window()

    @property
    def on_screen(self):
        """Whether the user can see this chat. A detached one stays when the main window is minimized."""
        win = self.win
        return (
            self.isVisible()
            and not self.isMinimized()
            and win.isVisible()
            and (self.isWindow() or not win.isMinimized())
        )

    def follow_window(self):
        """Keep a detached chat open while the main window is minimized, so the user can go on giving tasks."""
        if (
            self.isWindow()
            and self.isVisible()
            and not self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        ):
            taskbar.set_owner(int(self.winId()), None if self.win.isMinimized() else int(self.win.winId()))

    def toggle_float(self):
        self.floating = not self.isWindow()
        if not self.floating and self.win.isMinimized():
            self.win.restore_window()
        self._remove()
        self.place(self.floating)

    def dismiss(self, *, stop=False):
        """Fold the chat. A running task goes on, unless the window itself is going away."""
        if self.memory_dialog:
            self.memory_dialog.reject()
        if stop or self.input_review or not self.client.busy:
            self._rest()  # Closing the chat instead of confirming an action declines it.
        self._remove()
        self.win.ai_btn.setChecked(False)
        if self.win.state == "live":
            self._focus(self.win.view)

    def _rest(self):
        """End the provider session and phone access. Nothing runs behind a folded chat after this."""
        self.suspend()
        self.settings.installed = None
        self.settings.catalogs.clear()
        self.poll.stop()

    def _surface(self):
        """Only the user can confirm an action, so bring back a folded chat or minimized window."""
        win = self.win
        if win.closing or win.engine.minimized:
            return
        if win.isMinimized():
            win.setWindowState(win.windowState() & ~Qt.WindowState.WindowMinimized)
        if self.isHidden():
            self.place(self.floating)
        elif self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self._flash()

    def _flash(self):
        """Blink the taskbar button. Windows ignores this while the app is in front."""
        if not self.win.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            QApplication.alert(self.win)

    def closeEvent(self, event):
        self.dismiss()
        event.accept()

    def suspend(self):
        if self.memory_dialog:
            self.memory_dialog.reject()
        self.settings.cancel()
        self.client.stop()
        self.sync_access()

    def disconnected(self):
        if self.granted:
            self.suspend()

    def shutdown(self):
        self.dismiss(stop=True)
        if self.db:
            self.db.close()
            self.db = None

    def set_status(self, code):
        if code in REFUSED and self.status not in REFUSED:
            self.before = self.status
        self.status = code
        self._caption()
        if not self.client.busy or code in ACTIVITY:
            self.activity.display(code if self.client.busy else "")
        self._show_notice()
        self.sync_send()

    def _show_notice(self):
        """The status and what is wrong with the attachments. The AI's next step must not hide that."""
        provider = self.client.provider
        text = self.ui(STATUS.get(self.status, "")).format(
            provider=PROVIDERS[provider],
            cli="Codex CLI" if provider == "codex" else "Claude Code",
            login="codex login" if provider == "codex" else "claude auth login",
        )
        found = {}
        for name, problem in self.problems:
            found.setdefault(self.ui(problem), []).append(name)
        lines = [": ".join(filter(None, (", ".join(names), problem))) for problem, names in found.items()]
        shown = lines if self.height() >= 520 else lines[-1:]  # Leave room for the conversation.
        self.notice.setText("\n".join(dict.fromkeys(filter(None, (text, *shown)))))
        self.notice.setToolTip("\n".join(lines).replace("<", "‹") if len(lines) > len(shown) else "")
        self.notice.setVisible(bool(self.notice.text()))

    def _tell(self, text):
        """Say it in the chat when the main window, which shows short notices, is minimized."""
        if self.isWindow() and self.win.isMinimized():
            self.notice.setText(self.ui(text))
            self.notice.show()
        else:
            self.win.toast(text)

    def sync_send(self):
        busy = self.client.busy
        available = busy or not self.settings.problem  # A running task takes messages either way.
        self.memory_btn.setVisible(self.client.provider in ("codex", "claude"))
        self.memory_btn.setEnabled(not busy and self.pages.isEnabled())
        self.history_btn.setEnabled(not busy)
        self.provider_btn.setEnabled(not busy and self.pages.isEnabled())
        self.settings.setEnabled(not busy or self.settings.ready)
        self.new_btn.setEnabled(not busy)
        written = bool(self.editor.toPlainText().strip() or self.files)
        self.send_btn.setEnabled(available and written)
        self.send_btn.setVisible(not busy or written)
        self.running_btn.setVisible(busy and self.client.can_steer)
        self.pause_btn.setVisible(busy)
        self.stop_btn.setVisible(busy)
        status = self.before if self.status in REFUSED else self.status
        self.resume_btn.setVisible(status == "paused" and not busy)
        self.attach_btn.setVisible(self.client.can_attach)
        self.attach_btn.setEnabled(self.pages.isEnabled())
        self.folder_btn.setVisible(self.client.can_use_files)
        self.folder_btn.setEnabled(self.pages.isEnabled())
        self._fit_access()

    def _update_disclosure(self):
        files = self.client.folder is not None
        message = "대화와 허용한 화면은 AI 모델에 전송됩니다."
        if files:
            message = "대화와 첨부 파일, 허용한 화면, PC 폴더의 파일을 AI에 보냅니다."
        elif self.client.can_attach:
            message = "대화와 첨부 파일, 허용한 화면을 AI에 보냅니다."
        saving = ""
        if self.db and self.client.provider in ("codex", "claude"):
            try:
                profile = self.db.memory.profile()
            except sqlite3.Error:
                profile = None
            if profile and profile.enabled:
                message = (
                    "대화와 첨부 파일, 허용한 화면, 메모리, PC 폴더의 파일을 AI에 보냅니다."
                    if files
                    else "대화와 첨부 파일, 허용한 화면, 관련 메모리를 AI에 보냅니다."
                )
                if profile.auto:
                    saving = self.ui("이 PC에 메모리를 자동 저장합니다.") + "\n"
        self.disclosure.setText(saving + self.ui(message))

    def open_memory(self):
        client = self.client
        if not self.db or self.memory_dialog or client.busy or not self.pages.isEnabled():
            return
        if client.provider not in ("codex", "claude"):
            return
        try:
            profile = self.db.memory.profile()
        except sqlite3.Error:
            self.win.toast("메모리를 불러오지 못했습니다.")
            return
        dialog = self.memory_dialog = MemoryDialog(self, self.db.memory, client.provider, profile)

        def closed():
            self.memory_dialog = None
            dialog.deleteLater()
            self._focus(self.editor)

        dialog.changed.connect(client.reset_context)
        dialog.changed.connect(self._update_disclosure)
        dialog.finished.connect(closed)
        dialog.open()

    def _access_key(self):
        # Old chatShareNotice values recorded a dismissed notice, not ongoing consent.
        target = self.win.engine.target
        return f"chatPhoneAccess/{target}/{self.client.provider}" if target else None

    def _agreed(self, key, mode):
        """A confirmed choice also covers every narrower one, never a broader one."""
        notice = self.win.settings.value(key + "/notice")
        return notice in LEVELS and LEVELS.index(notice) >= LEVELS.index(mode)

    def _save_access(self, mode):
        key = self._access_key()
        if not key:
            return
        settings = self.win.settings
        settings.setValue(key + "/mode", mode)
        if mode != "off" and not self._agreed(key, mode):
            settings.setValue(key + "/notice", mode)
        self._sync_settings()

    def _sync_settings(self):
        settings = self.win.settings
        settings.sync()
        if settings.status() in (QSettings.Status.AccessError, QSettings.Status.FormatError):
            self.win.toast("설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.")

    def _selected_access(self):
        mode = self.client.access.choice
        if mode != "off" or self.win.state != "live" or self.win.engine.view_only:
            return mode
        key = self._access_key()
        if not key:
            return "off"
        saved = self.win.settings.value(key + "/mode")
        return saved if saved in LEVELS and self._agreed(key, saved) else "off"

    def sync_access(self):
        if self.input_review:
            self.input_review.refresh()
        mode = self.client.access.choice
        if self.granted and mode == "off":
            self.granted = False
            self.client.stop()
            self.win.update_brand()
        granted = mode != "off"
        if self.access_btn.property("granted") != granted:
            self.access_btn.setProperty("granted", granted)
            self.access_btn.style().polish(self.access_btn)
        selected = self._selected_access()
        self._fit_access(selected)
        self.access_btn.setToolTip(
            self.ui("다음 메시지를 보내면 저장한 권한을 적용합니다.") if selected != mode else ""
        )
        self.note.setText(
            self.ui("아래에서 iPhone 접근을 허용하면\n화면을 함께 보며 도와드릴 수 있어요.")
            if selected == "off"
            else self.ui("iPhone 화면을 보며 도와드릴 수 있어요.")
        )

    def _fit_access(self, selected=None):
        """Shorten the label while a task adds more buttons to the same row."""
        text = self.ui(ACCESS[selected or self._selected_access()])
        spacing = self.controls.spacing()
        side = 16 if self.compact else 44
        used = sum(b.width() + spacing for b in self.tools if not b.isHidden())
        if not self.resume_btn.isHidden():
            used += self.resume_btn.sizeHint().width() + spacing
        # The icon, chevron and padding take 56 pixels. Allow for the stretch between the buttons too.
        room = self.width() - side - used - spacing - 56
        fm = self.access_btn.fontMetrics()
        self.access_btn.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, room) if room > 24 else "")
        self.access_btn.setAccessibleName(text)

    @property
    def running_mode(self):
        return "queue" if self.win.settings.value("chatRunning") == "queue" else "steer"

    def sync_running(self):
        mode = self.running_mode
        self.running_btn.setIcon(icon(mode, SUBTLE))
        tip = self.ui("작업 중 보내는 방식") + " · " + self.ui(RUNNING[mode])
        self.running_btn.setToolTip(tip)
        self.running_btn.setAccessibleName(tip)

    def running_menu(self):
        menu = QMenu(self)

        def choose(mode):
            self.win.settings.setValue("chatRunning", mode)
            self._sync_settings()
            self.sync_running()

        for mode, source in RUNNING.items():
            item = menu.addAction(self.ui(source) + " · " + self.ui(RUNNING_HINTS[mode]))
            item.setCheckable(True)
            item.setChecked(mode == self.running_mode)
            item.triggered.connect(lambda checked, m=mode: choose(m))
        menu.addSeparator()
        menu.addAction(self.ui("Ctrl + Enter: 이번만 다른 방식으로 보내기")).setEnabled(False)
        self._popup_above(menu, self.running_btn)

    @staticmethod
    def _popup_above(menu, anchor):
        menu.aboutToHide.connect(menu.deleteLater)
        point = anchor.mapToGlobal(anchor.rect().topLeft())
        point.setY(point.y() - menu.sizeHint().height() - 4)
        menu.popup(point)

    def _open_web(self, client):
        return Web() if client.can_search and self.win.web_search else None

    def sync_web(self):
        """The switch is in Settings. Turning it off also ends a search that is running."""
        client = self.client
        if (client.web is not None) != (client.can_search and self.win.web_search):
            if client.web:
                client.web.close()
            client.web = self._open_web(client)

    def _saved_folder(self, provider):
        """The folder kept for this provider, and what the user confirmed for that exact folder."""
        settings, key = self.win.settings, f"chatFolder/{provider}"
        path, mode = settings.value(key + "/path"), settings.value(key + "/mode")
        if not isinstance(path, str) or not path:
            return "", "off"
        return path, mode if mode in FILE_LEVELS and self._folder_agreed(provider, path, mode) else "off"

    def _folder_agreed(self, provider, path, mode):
        """Writing covers reading. Another folder or AI always needs its own confirmation."""
        level, _, agreed = str(self.win.settings.value(f"chatFolder/{provider}/notice") or "").partition("|")
        return agreed == path and level in FILE_LEVELS and FILE_LEVELS.index(level) >= FILE_LEVELS.index(mode)

    def _open_folder(self, client):
        path, mode = self._saved_folder(client.provider) if client.can_use_files else ("", "off")
        return Folder(path, write=mode == "write") if mode != "off" else None

    def _sync_folder(self):
        folder = self.client.folder
        self.folder_btn.setIcon(icon("folder", ACCENT if folder else SUBTLE))
        self.folder_btn.setProperty("granted", folder is not None)
        self.folder_btn.style().polish(self.folder_btn)
        tip = self.ui("PC 폴더 접근 꺼짐")
        if folder:
            tip = self.ui(FILE_ACCESS["write" if folder.write else "read"]) + " · " + folder.path
        self.folder_btn.setToolTip(tip)
        self.folder_btn.setAccessibleName(self.ui("PC 폴더 접근") + " · " + tip)

    def folder_menu(self):
        menu = QMenu(self)
        client = self.client
        path, mode = self._saved_folder(client.provider)

        def choose(mode, *, pick=False):
            if client is self.client:
                self.choose_folder(mode, pick=pick)

        for value, source in FILE_ACCESS.items():
            text = self.ui(source)
            if value != "off":
                text += " · " + Folder(path).name if path else "…"
            item = menu.addAction(text.replace("&", "&&"))
            item.setCheckable(True)
            item.setChecked(value == mode)
            item.triggered.connect(lambda checked, v=value: choose(v))
        if path:
            menu.addSeparator()
            menu.addAction(
                self.ui("다른 폴더 선택…"), lambda: choose("read" if mode == "off" else mode, pick=True)
            )
        self._popup_above(menu, self.folder_btn)

    def choose_folder(self, mode, *, pick=False):
        client, settings = self.client, self.win.settings
        key = f"chatFolder/{client.provider}"
        if mode != "off":
            path = self._saved_folder(client.provider)[0]
            if pick or not path:
                start = path or QStandardPaths.writableLocation(
                    QStandardPaths.StandardLocation.DocumentsLocation
                )
                path = QFileDialog.getExistingDirectory(self, self.ui("AI가 사용할 폴더 선택"), start)
                # The dialogs can outlast this chat.
                if not path or client is not self.client or not self.isVisible() or self.win.closing:
                    return
                path = os.path.normpath(path)
            try:
                Folder(path).root()
            except (OSError, Refused):
                self._tell(
                    "Windows와 앱 설정 폴더는 선택할 수 없습니다."
                    if os.path.isdir(path)
                    else "폴더를 찾을 수 없습니다. 다른 폴더를 선택해 주세요."
                )
                return
            if not self._folder_agreed(client.provider, path, mode):
                if not self._confirm_folder(path, mode):
                    return
                settings.setValue(key + "/notice", f"{mode}|{path}")
            if client is not self.client or not self.isVisible() or self.win.closing:
                return
            settings.setValue(key + "/path", path)
        settings.setValue(key + "/mode", mode)
        self._sync_settings()
        if client.folder:
            client.folder.close()
        client.folder = self._open_folder(client)
        self._sync_folder()
        self._update_disclosure()

    def _confirm_folder(self, path, mode):
        provider = PROVIDERS[self.client.provider]
        return DeskDialog(
            self,
            "AI가 이 PC 폴더를 사용하도록 허용할까요?",
            [
                {
                    "read": "AI가 이 폴더와 하위 폴더에서 텍스트 파일(.md, .txt 등)을 찾아 읽을 수 있습니다.",
                    "write": (
                        "AI가 이 폴더와 하위 폴더의 텍스트 파일(.md, .txt 등)을 읽고, 만들고, 고칠 수 있습니다. "
                        "저장할 때마다 묻지 않고 되돌리기도 없으니, 중요한 노트는 먼저 백업하세요."
                    ),
                }[mode],
                self.ui(
                    "읽은 내용은 {provider} 모델에 전송됩니다. 비밀번호나 개인 정보가 든 폴더는 고르지 마세요."
                ).format(provider=provider),
                {
                    "read": "iPhone 조작까지 허용하면 AI가 화면의 글에 속아 파일 내용을 메시지로 보낼 수도 있습니다.",
                    "write": (
                        "AI가 iPhone 화면의 글에 속아 노트를 잘못 고치거나, "
                        "조작까지 허용했다면 파일 내용을 메시지로 보낼 수도 있습니다."
                    ),
                }[mode],
                "새 대화를 열거나 앱을 다시 켜도 유지됩니다. 입력란 아래에서 언제든지 끌 수 있습니다.",
            ],
            device=path.replace("\\", "\\\u200b"),  # Let a long path wrap instead of losing its end.
            accept=FILE_ACCESS[mode],
        ).ask()

    def _file_saved(self, name):
        self.win.toast(self.ui("PC에 저장했습니다: {name}").format(name=Path(name).name))

    def access_menu(self):
        menu = QMenu(self)
        selected = self._selected_access()
        client, control = self.client, self.win.engine.control
        key = self._access_key()

        def choose(mode):
            if client is self.client and control is self.win.engine.control and key == self._access_key():
                self.authorize(mode)

        for mode, source in ACCESS.items():
            label = self.ui(source)
            if mode in REVIEWS:
                label += " · " + self.ui(REVIEWS[mode])
            item = menu.addAction(label)
            item.setCheckable(True)
            item.setChecked(selected == mode)
            item.triggered.connect(lambda checked, m=mode: choose(m))
        self._popup_above(menu, self.access_btn)

    def _screen_notice(self, provider):
        return self.ui(
            "요청한 화면은 {provider} 모델에 전송됩니다. 민감한 정보가 보이면 허용하지 마세요."
        ).format(provider=provider)

    def _confirm_access(self, mode):
        key = self._access_key()
        if key and self._agreed(key, mode):
            return True
        provider = PROVIDERS[self.client.provider]
        dialog = DeskDialog(
            self,
            "이 iPhone에 대한 권한을 기억할까요?",
            [
                {
                    "screen": "공유 중에 이 도구가 화면을 볼 수 있습니다. 터치와 글 입력은 차단됩니다.",
                    "control": "공유 중에 이 도구가 화면을 보고 터치와 글 입력을 할 수 있습니다.",
                    "full": "공유 중에 이 도구가 묻지 않고 화면을 보며 터치와 글 입력을 합니다. 메시지가 바로 전송될 수 있습니다.",
                }[mode],
                self._screen_notice(provider),
                self.ui("이 PC에서 {provider}로 이 iPhone을 사용할 때 선택한 권한을 기억합니다.").format(
                    provider=provider
                ),
                "다시 연결하거나 앱을 다시 열어도 메시지를 보내면 적용됩니다. 입력란 아래에서 언제든지 끌 수 있습니다.",
            ],
            accept=ACCESS[mode],
        )
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()

    def _review_input(self, op, args, view, expires, approve):
        """A decision belongs to just this call, share, provider and visible conversation."""
        self._surface()
        win, client = self.win, self.client
        session, generation = win.session_change, win.engine.generation
        control, grant = win.engine.control, client.access.active_grant

        def active():
            return (
                client is self.client
                and client.busy
                and grant is not None
                and grant.control
                and client.access.active_grant is grant
                and control is not None
                and win.engine.control is control
                and control.view is view
                and control.current(view)
                and self.isVisible()
                and not self.isMinimized()
                and win.isVisible()
                and not win.isMinimized()
                and not win.closing
                and win.wts
                and win.state == "live"
                and not win.engine.paused
                and not win.engine.view_only
                and win.session_change == session
                and win.engine.generation == generation
                and time.monotonic() < expires
            )

        dialog = InputReview.create(self, op, args, view) if active() and not self.input_review else None
        if dialog is None:
            client.stop("unconfirmed")
            return
        self.input_review = dialog
        self.activity.display("review")

        def finished(result):
            dialog.deleteLater()
            if self.input_review is not dialog:
                return
            self.input_review = None
            if result == QDialog.DialogCode.Accepted and dialog.approve.isEnabled() and active():
                self.activity.display(self.status)
                approve(remember=dialog.remember)
            elif client is self.client and client.busy:
                if time.monotonic() >= expires:
                    client.stop("review_timeout")
                else:
                    client.stop("unconfirmed" if active() else "review_changed")

        dialog.finished.connect(finished)
        dialog.show_until(expires, active)

    def authorize(self, mode):
        self.client.access.forget()  # Picking any menu item, even the current one, starts over.
        if mode == "off":
            self._save_access("off")
            self.suspend()
            self.win.update_brand()
            return
        if self.client.access.choice != mode:
            self._grant_access(mode, remember=True)

    def _grant_access(self, mode, *, remember):
        win = self.win
        control = win.engine.control
        key = self._access_key()
        if (
            mode not in LEVELS
            or win.state != "live"
            or not control
            or win.engine.view_only
            or win.engine.paused
            or win.engine.minimized
            or not win.require_session_monitor()
        ):
            self.set_status("offline")
            return False
        if control.enabled and self.client.access.mode == "off":
            self.set_status("busy")
            return False
        session, generation, client = win.session_change, win.engine.generation, self.client
        if remember and not self._confirm_access(mode):
            return False
        # The dialog can outlast this chat. A queued message can start while the chat is folded.
        if remember and (
            not self.on_screen
            or client is not self.client
            or win.closing
            or not win.wts
            or win.state != "live"
            or win.engine.view_only
            or win.engine.paused
            or win.session_change != session
            or win.engine.control is not control
            or win.engine.generation != generation
            or self._access_key() != key
        ):
            return False
        self.granted = self.client.access.grant(mode)
        if not self.granted:
            self.set_status("busy")
        else:
            if remember:
                self._save_access(mode)
            if self.status in ("busy", "offline"):
                self.set_status("")
        self.sync_access()
        win.update_brand()
        return self.granted

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() and not self.client.busy:
            self.suspend()

    def fill_example(self):
        self.editor.setPlainText(self.sender().text())
        self._focus(self.editor)

    def _reset_feed(self):
        self.follow = True
        self.reply = None
        transcript = QWidget()
        transcript.setObjectName("transcript")
        self.bubbles = column(transcript, 2, 4)
        self.activity = Activity(self)
        self.bubbles.addWidget(self.activity)
        self.bubbles.addStretch()
        self.scroll.setWidget(transcript)
        self.feed.setCurrentWidget(self.welcome)
        for (role, body), when, files in zip(self.records, self.times, self.attached, strict=True):
            self.bubble(role, body, files).footer.finish(when)
        self.scroll_down()

    def bubble(self, role, text, files=()):
        self.feed.setCurrentWidget(self.scroll)
        item = Bubble(self.scroll.widget(), role, text, self)
        align = Qt.AlignmentFlag.AlignRight if role == "user" else Qt.AlignmentFlag.AlignLeft
        item.footer = MessageFooter(self, item)
        above = [Sent(files, MIN_DOCK_WIDTH - 18)] if files else []  # It can't shrink with the chat.
        for widget in (*above, item, item.footer):
            self.bubbles.insertWidget(self.bubbles.count() - 2, widget, 0, align)
        return item

    def _record(self, role, text, files=()):
        self.db.append(self.key, role, text, tuple(item.name for item in files))
        self.records.append((role, text))
        self.times.append(time.time())
        self.attached.append(files)
        for footer in self.scroll.findChildren(MessageFooter):
            footer.date()  # After midnight, older messages need their date.

    def _scrolled(self, value):
        self.follow = self.scroll.verticalScrollBar().maximum() - value <= 8

    def _range_changed(self, minimum, maximum):
        # Qt can finish laying out the document several events after a send or a delta.
        if self.follow:
            self.scroll.verticalScrollBar().setValue(maximum)

    def scroll_down(self):
        self.follow = True
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def stream(self, text):
        if self.client.busy:
            self.activity.wrote()
        if self.reply is None:
            self.reply = self.bubble("assistant", "")
        self.reply.display(text, final=not self.client.busy)

    @stored
    def complete(self, text, reason):
        if self.input_review:
            dialog, self.input_review = self.input_review, None
            dialog.reject()
        # An added message the AI never read goes before the queue.
        items, self.waiting = sorted(self.waiting, key=lambda item: not item.steer), []
        if self.pending:
            # Startup failed or was canceled. Never include unsent messages in future context.
            items.insert(0, Waiting(self.pending, files=self.pending_files))
            self.editor.setReadOnly(False)
            self.pending, self.pending_files, self.turn_files = "", (), []
            self._reset_feed()
            if reason == "paused":
                reason = "stopped"
        self.set_status(reason)
        if reason in FAILED and self.turn_files:  # Trying again needs a new AI session, which has only names.
            self._keep_files([*self.turn_files, *self.files], self.problems)
        if reason != "paused":
            self.turn_files = []
        planned, self.planned = self.planned, None
        try:
            self._keep_reply(text)
            if planned:
                self._apply(planned)
                if reason == "done" and self.settings.problem:
                    self.set_status(self.settings.problem)
        except (OSError, sqlite3.Error):
            # Never let these run later, in another task or chat.
            self._return(items)
            self.waiting_list.display([])
            raise
        self.sync_access()
        if not (reason == "done" and items and self._send_next(items)):
            self._return(items)
            if reason == "done" and self.client.provider not in self.settings.catalogs:
                self.settings.activate()
            self._finished_away(reason)
        self.waiting_list.display(self.waiting)
        self.win.update_brand()
        if self.pages.currentWidget() is self.library:
            self.refresh_list()

    def _keep_reply(self, text):
        if text:
            self.stream(text)
            self.reply.display(text)
            self._record("assistant", text)
            self.reply.footer.finish(self.times[-1])
        self.reply = None

    def _finished_away(self, reason):
        """Tell the user how a task ended behind a folded chat or minimized window."""
        folded = self.isHidden()
        if self.win.closing or self.on_screen:
            return
        if folded:
            self._rest()
        elif self.isMinimized():
            self.suspend()
        text = (
            "AI 작업이 끝났습니다." if reason == "done" else "AI 작업이 멈췄습니다. 대화창을 확인해 주세요."
        )
        # The end of a share also ends the task, then hides any message on the picture.
        QTimer.singleShot(0, self, lambda: self.win.toast(text))
        self._flash()

    def _send_next(self, items):
        """Only a finished task moves on to the next message. A stopped or failed one never does."""
        self.waiting = items[1:]
        for item in self.waiting:
            item.ident = ""
        if self._send(items[0].text, items[0].files, queued=True):
            return True
        self.waiting = []
        return False

    def _return(self, items):
        """Give unread messages back for editing, before anything typed since."""
        if items:
            draft = self.editor.toPlainText()
            self.editor.setPlainText("\n\n".join([*(item.text for item in items), *filter(None, [draft])]))
            self.editor.moveCursor(QTextCursor.MoveOperation.End)
            self._keep_files([file for item in items for file in item.files] + self.files, self.problems)

    def take_back(self, item):
        if item in self.waiting and not item.ident:
            self.waiting.remove(item)
            self._return([item])
            self.waiting_list.display(self.waiting)
            self._focus(self.editor)

    def steer_now(self, item):
        if item in self.waiting and not item.ident:
            item.steer = True
            self._flush()

    def _flush(self):
        """Hand over added messages as soon as the running turn can take them."""
        mode = self._selected_access()
        joining = self.client.steerable and any(item.steer and not item.ident for item in self.waiting)
        if joining and mode != "off" and self.client.access.mode == "off":
            # The iPhone connected during this task. Saved access applies to a message that joins it.
            self._grant_access(mode, remember=False)
        for item in list(self.waiting):
            if item.steer and not item.ident and self.client.steerable:
                item.ident = self.client.steer(item.text, *self._payload(item.files))
        self.waiting_list.display(self.waiting)

    @stored
    def delivered(self, ident, text):
        item = next((item for item in self.waiting if item.ident == ident), None)
        if item is None:
            return
        self._keep_reply(text)
        self.bubble("user", item.text, item.files).footer.finish(time.time())
        self._keep_request(item.text, item.files)
        self.turn_files.extend(item.files)
        self.waiting.remove(item)
        self.waiting_list.display(self.waiting)

    def declined(self, ident):
        for item in self.waiting:
            if item.ident == ident:
                item.ident, item.steer = "", False
        self.waiting_list.display(self.waiting)

    def stop(self):
        self.client.stop()
        self.sync_access()

    def pause(self):
        self.client.stop("paused")

    def resume(self):
        # Pausing ends the AI session, and a new one hasn't seen the attachments.
        files, left = [], []
        for item in self.turn_files:  # Messages added to the task can bring more than fits one.
            (left if self._files_problem([*files, item]) else files).append(item)
        if self._send(self.ui("확인된 부분부터 이어서 진행해 줘. 이미 한 동작은 반복하지 마."), tuple(files)):
            self.problems += [
                (short(item.name), "다시 보내지 못했습니다. 필요하면 다시 첨부해 주세요.") for item in left
            ]
            self._show_notice()

    @property
    def attaches(self):
        """Whether files can be added now."""
        return (
            self.client.can_attach
            and self.pages.isEnabled()
            and self.pages.currentWidget() is self.conversation
            and not self.memory_dialog
            and not self.win.closing
        )

    def choose_files(self):
        client = self.client
        if not self.attaches:
            return
        kinds = " ".join("*" + kind for kind in (*PICTURES, *DOCUMENTS, *TEXTS))
        start = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            self.ui("첨부할 파일 선택"),
            start,
            f"{self.ui('이미지와 문서')} ({kinds});;{self.ui('모든 파일')} (*)",
        )
        # The dialog can outlast this chat.
        if paths and client is self.client and self.isVisible():
            self.attach(paths)

    def attach(self, sources):
        """Add paths, (name, bytes) pairs or pictures to the next message. They are read on another thread."""
        if not self.attaches:
            return
        room = max(0, MAX_COUNT - len(self.files))
        added = []
        for source in sources[:room]:
            if isinstance(source, QImage):
                name = self.ui("붙여 넣은 이미지") + ".png"
            else:
                name = source[0] if isinstance(source, tuple) else Path(source).name
            added.append((Attached(" ".join(name.split()) or self.ui("파일")), source))
        self._keep_files(
            [*self.files, *(item for item, _ in added)],
            [("", STATUS["attach_many"])] if len(sources) > room else (),
        )
        for item, source in added:
            self.preparer.start(item, source)
        self._focus(self.editor)

    def detach(self, item):
        item.discard()
        self._keep_files([file for file in self.files if file is not item])

    def _keep_files(self, files, problems=()):
        self.files, self.problems = files, list(problems)
        self.strip.display(files)
        if self.status.startswith("attach_"):
            self.status = self.before if self.before == "paused" or self.client.busy else ""
        self._show_notice()
        self.sync_send()

    def _prepared(self, item, result):
        """A file was read, or can't be used. By now it can also be in the draft of another chat, or gone."""
        places = [(self.files, self.problems), *(draft[1:] for draft in self.drafts.values())]
        files, problems = next((place for place in places if item in place[0]), (None, None))
        if files is None:
            return
        if isinstance(result, File):
            item.file, problem = result, result.warning
        else:
            files.remove(item)
            problem = result
        if problem:
            problems.append((short(item.name), problem))
        if files is self.files:
            self._keep_files(files, problems)

    def _files_problem(self, files):
        if not files:
            return ""
        if not self.client.can_attach:
            return "attach_off"
        if not all(item.file for item in files):
            return "attach_busy"
        if not fits([item.file for item in files]):
            return "attach_many" if len(files) > MAX_COUNT else "attach_long"
        return ""

    @staticmethod
    def _payload(files):
        """The extra argument for a client. One that takes no attachments never gets any."""
        return ([item.file for item in files],) if files else ()

    def dragEnterEvent(self, event):
        if self.attaches and not QApplication.activeModalWidget() and attachable(event.mimeData()):
            # Never the proposed action. After a move, Explorer deletes the original file.
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()
        self._mark_drop(event.isAccepted())

    dragMoveEvent = dragEnterEvent

    def dragLeaveEvent(self, event):
        self._mark_drop(False)

    def dropEvent(self, event):
        self.dragEnterEvent(event)
        self._mark_drop(False)
        if event.isAccepted():
            self.attach(pick(event.mimeData()))

    def _mark_drop(self, over):
        if self.box.property("drop") != over:
            self.box.setProperty("drop", over)
            self.box.style().polish(self.box)

    def submit(self, other=False):
        text, files = self.editor.toPlainText().strip(), tuple(self.files)
        if files and not text:
            text = self.ui("첨부한 파일을 확인해 줘.")
        if not self.client.busy:
            self._send(text, files, clear=True)
        elif self._sendable(text, files):
            if len(self.waiting) >= MAX_WAITING:
                self._tell("대기 중인 메시지는 10개까지 넣을 수 있습니다.")
                return
            steer = self.client.can_steer and (self.running_mode == "steer") != other
            self.editor.clear()
            self._keep_files([])
            self.waiting.append(Waiting(text, steer, files=files))
            self._flush()

    def _sendable(self, text, files=(), *, queued=False):
        if (
            not text
            or self.memory_dialog
            or not (self.on_screen or queued)
            or self.win.closing
            or not self.pages.isEnabled()
        ):
            return False
        if len(text) > 8000 or "\x00" in text:
            self.set_status("long")
            return False
        if problem := self._files_problem(files):
            self.set_status(problem)
            return False
        return True

    def _send(self, text, files=(), *, clear=False, queued=False):
        """Start a turn. Return whether the message was taken, even if the turn then fails."""
        if self.client.busy or not self._sendable(text, files, queued=queued):
            return False
        if problem := self.settings.problem:
            self.set_status(problem)
            return False
        # Only sending or resuming a request can reactivate a saved choice.
        # Rotate even a live token so a new turn gets a full deadline and no old view.
        mode = self._selected_access()
        if mode != "off" and not self._grant_access(mode, remember=False):
            return False
        self.settings.cancel()
        reader = self.settings.reader_options if self.client.access.mode == "control" else None
        if bool(self.client.access.reader_options) != bool(reader):
            # A live provider session keeps the tool schema it received at startup.
            self.client.reset_context()
        self.client.access.reader_options = reader
        self.pending, self.pending_files, self.turn_files = text, files, list(files)
        if clear:
            self.editor.clear()
            self._keep_files([])
        # The user may be typing when a queued message starts. Never drop those keys.
        self.editor.setReadOnly(not queued)
        self.bubble("user", text, files).footer.finish(time.time())
        if not queued:  # The user may be reading something further up.
            self.scroll_down()
        self.activity.start()
        self.client.titling = self._untitled()
        if self.client.provider in ("codex", "claude"):
            self.client.memory = self.db.memory
        history = self._history() if self.client.needs_history else ()
        self.client.ask(text, history, *self._payload(files))
        self.sync_send()
        self.win.update_brand()
        return True

    def _history(self):
        """What a new AI session gets to know. Say where a message carried something that it can't see."""
        start = self.context_start
        return [
            (role, "\n".join([body, GONE.format(", ".join(item.name for item in files))]) if files else body)
            for (role, body), files in zip(self.records[start:], self.attached[start:], strict=True)
        ]

    @stored
    def accepted(self):
        text, files = self.pending, self.pending_files
        if self.key is None:
            self.title, self.named = auto_title(text), False
            self.key = self.db.create(self.title, self.client.options)
            self.db.select(self.key)
            self._caption()
        self._keep_request(text, files)
        self.pending, self.pending_files = "", ()
        self.editor.setReadOnly(False)
        self._flush()

    def _untitled(self):
        """Whether the chat still has its automatic name. Never replace one the user typed."""
        if self.named:
            return False
        # An older version didn't mark the names that the user typed.
        first = next((body for role, body in self.records if role == "user"), None)
        return first is None or self.title == auto_title(first)

    @stored
    def titled(self, title):
        if self.key and self._untitled():
            self.db.rename(self.key, title)
            self.title, self.named = title, True
            self._caption()

    def _keep_request(self, text, files):
        self._record("user", text, files)
        # Learn only from accepted user text, never from drafts, screens or model replies.
        if self.client.provider in ("codex", "claude"):
            try:
                note = self.db.memory.remember(self.client.provider, text)
            except (sqlite3.Error, ValueError):
                self.win.toast("메모리를 저장하지 못했습니다.")
            else:
                if note:
                    self.win.toast("메모리를 저장했습니다. 대화창 위의 메모리에서 확인하세요.")

    def new_chat(self):
        if self.db and self.pages.isEnabled():
            self.select(None, keep_access=True)

    def choose_provider(self, provider):
        client = self.client
        if provider == client.provider or client.busy or not self.pages.isEnabled():
            return
        choice = self._ask_provider(provider) if self.records else DeskDialog.OTHER
        if choice == QDialog.DialogCode.Rejected or client is not self.client or client.busy:
            return
        if choice == DeskDialog.OTHER:
            self.select(None, provider=provider)
        else:
            self.hand_over(provider)

    def _ask_provider(self, provider):
        """Another company would get this chat, so that is never automatic."""
        name = PROVIDERS[provider]
        dialog = DeskDialog(
            self,
            self.ui("{}에서 이어 갈까요?").format(name),
            [
                self.ui("이어 가면 이 대화의 최근 메시지와 답변이 {}에 전송됩니다.").format(name),
                (
                    "AI가 본 iPhone 화면과 PC 파일은 보내지 않고, 첨부 파일은 이름만 보냅니다. "
                    "답변에 옮겨 적은 내용은 함께 전송됩니다."
                ),
            ],
            accept="이어 가기",
            other="새 대화",
        )
        try:
            return dialog.exec()
        finally:
            dialog.deleteLater()

    @stored
    def hand_over(self, provider):
        start, _ = recent(self._history())
        options = self.db.preferred(provider) or Options(provider)
        self.db.move(self.key, options, context_start=self.context_start + start)
        self.select(self.key)

    @stored
    def choose_model(self, options):
        # Fast is an explicit choice for this provider and model only.
        self.configure(self.db.preferred(options.provider, options.model) or options)

    def _apply(self, options, *, forget_model=None):
        self.db.configure(self.key, options, forget_model=forget_model)
        self.client.configure(options, self.settings.catalogs.get(options.provider))
        self.settings.update_labels()

    @stored
    def configure(self, options, *, reset=False):
        if options.provider != self.client.provider:
            return
        if self.client.busy:
            self.planned = options if options != self.client.options else None
            self.settings.update_labels()
            return
        self._apply(options, forget_model=self.client.options.model if reset else None)
        if self.settings.problem:
            self.set_status(self.settings.problem)
        elif self.status in (
            "options",
            "failed",
            "unsupported",
            "missing",
            "login",
            "fast_ready",
            "fast_unavailable",
        ):
            self.set_status("")
        else:
            self.sync_send()

    @stored
    def select(self, key, *, provider=None, keep_access=False, restoring=False):
        previous = self.client
        if previous.busy:
            return
        self.settings.cancel()
        session = self.db.get(key) if key else None
        records, times = (self.db.messages(key), self.db.times(key)) if key else ([], [])
        names = self.db.files(key) if key else []
        if session:
            options = session.options
        else:
            source = None if restoring else provider or previous.provider
            options = self.db.preferred(source) or Options(source or "codex")
        self.db.select(key, defaults=options if not session and not restoring else None)
        if self.key is not None:
            self.drafts[self.key] = self.editor.toPlainText(), self.files, self.problems
        elif key or provider:
            self.drafts[previous.provider] = self.editor.toPlainText(), self.files, self.problems
        else:
            for item in self.files:
                item.discard()
        client = self._client(options)
        win = self.win
        # Only a deliberate chat switch can carry a still-live grant. Opening the
        # panel, deleting or archiving a chat must never grant phone access.
        self.granted = (
            keep_access
            and self.granted
            and previous.provider == client.provider
            and win.state == "live"
            and win.wts
            and not win.closing
            and self.on_screen
            and previous.access.transfer_to(client.access)
        )
        previous.stop()
        previous.deleteLater()
        self.client = client
        self.key = key
        self.title = session.title if session else ""
        self.named = bool(session and session.named)
        self.records, self.times = records, times
        self.context_start = session.context_start if session else 0
        self.attached = [tuple(map(Attached, group)) for group in names]
        self.turn_files = []
        self._reset_feed()
        draft, files, problems = self.drafts.pop(key or options.provider, ("", [], []))
        self.editor.setPlainText(draft)
        self._keep_files(files, problems)
        self.set_status("")
        self.update_labels()
        win.update_brand()
        self.show_chat()
        self.settings.activate(choose=not key and not provider)

    def show_chat(self):
        self.pages.setCurrentWidget(self.conversation)
        self._focus(self.editor)

    def toggle_list(self):
        if self.client.busy or not self.db or not self.pages.isEnabled():
            return
        if self.pages.currentWidget() is self.library:
            self.show_chat()
        else:
            self.pages.setCurrentWidget(self.library)
            self.refresh_list()
            self._focus(self.search)

    def set_archive_tab(self, archived):
        self.archived.setChecked(archived)
        self.recent.setChecked(not archived)
        self.refresh_list()

    @stored
    def refresh_list(self):
        selected = self.current()
        target = selected.id if selected else self.key
        self.sessions.open_timer.stop()
        self.sessions.hide_tools()
        self.sessions.clear()
        sessions = self.db.list_sessions(self.search.text(), self.archived.isChecked())
        chosen = 0
        for index, session in enumerate(sessions):
            name = PROVIDERS[session.options.provider]
            item = QListWidgetItem(f"{name}  ·  {session.title}")
            if session.pinned:
                item.setIcon(icon("pin", ACCENT))
            item.setData(Qt.ItemDataRole.UserRole, session)
            self.sessions.addItem(item)
            if session.id == target:
                chosen = index
        self.sessions.setCurrentRow(chosen)
        self.empty.setVisible(not sessions)
        self.update_actions()

    def current(self):
        item = self.sessions.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def update_actions(self):
        selected = self.current()
        self.pin.setText(self.ui("고정 해제" if selected and selected.pinned else "고정"))
        self.archive.setText(self.ui("복원" if self.archived.isChecked() else "보관"))
        self.choose.setVisible(not self.archived.isChecked())
        for b in (self.pin, self.rename, self.choose, self.archive, self.delete):
            b.setEnabled(selected is not None)

    def open_selected(self):
        if (session := self.current()) and not session.archived:
            if self.key == session.id:
                self.show_chat()
            else:
                self.select(session.id, keep_access=True)

    @stored
    def pin_selected(self):
        if session := self.current():
            self.db.pin(session.id, not session.pinned)
            self.refresh_list()

    @stored
    def archive_selected(self):
        if session := self.current():
            if session.id == self.key:
                self.select(None)
                self.pages.setCurrentWidget(self.library)
            self.db.archive(session.id, not session.archived)
            self.refresh_list()

    @stored
    def delete_selected(self):
        if self.client.busy or not (session := self.current()):
            return
        dialog = DeskDialog(
            self,
            "이 대화를 삭제할까요?",
            ["이 PC에 저장된 대화와 메시지가 삭제됩니다. 이 작업은 되돌릴 수 없습니다."],
            device=session.title,
            accept="삭제",
            destructive=True,
        )
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            if not self.db or self.client.busy or not self.isVisible() or self.current() != session:
                return
            self.db.delete(session.id)
            if session.id == self.key:
                self.select(None)
                self.pages.setCurrentWidget(self.library)
            for item in self.drafts.pop(session.id, ("", [], []))[1]:
                item.discard()
            self.refresh_list()
        finally:
            dialog.deleteLater()

    @stored
    def rename_selected(self):
        if not (session := self.current()):
            return
        editor = QLineEdit(session.title)
        editor.setAccessibleName(self.ui("대화 이름 변경"))
        editor.setMaxLength(100)
        dialog = DeskDialog(self, "대화 이름 변경", [], extra=editor, accept="저장")
        dialog.approve.setDefault(True)
        editor.setFocus()
        editor.selectAll()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or not editor.text().strip():
                return
            self.db.rename(session.id, editor.text())
            if self.key == session.id:
                self.title, self.named = editor.text().strip(), True
                self._caption()
            self.refresh_list()
        finally:
            dialog.deleteLater()
