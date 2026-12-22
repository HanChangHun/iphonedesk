"""Manage local memories and response preferences without opening a model session."""

import re
import sqlite3
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.chat_options import PROVIDERS
from iphonedesk.memory_text import MAX_TEXT
from iphonedesk.ui.chat_settings import Dropdown
from iphonedesk.ui.style import ACCENT, SUBTLE, icon
from iphonedesk.ui.widgets import DeskDialog, TitleBar, button, row

STYLE = """
QWidget#memorySheet {background:#1b1724;border:1px solid #514361;border-radius:16px;}
QWidget#memoryHeader {background:transparent;}
QLabel#memoryTitle {font-size:18px;font-weight:650;color:#fbf8ff;}
QLabel#section {font-size:14px;font-weight:600;color:#ede5fa;}
QLabel#muted {font-size:12px;color:#b8aec9;}
QLabel#warning {font-size:12px;color:#ffabb9;}
QLabel#meta {font-size:12px;color:#aba1bc;}
QLabel#accent {font-size:12px;color:#d4b2ff;}
QWidget#tabs {background:#110f18;border-radius:10px;}
QPushButton#tab {color:#bcb2cf;border-radius:8px;font-weight:600;}
QPushButton#tab:checked {background:#403354;color:#f8f3ff;}
QPushButton#tab:hover:!checked {background:#2b2438;}
QPushButton#memoryAction, QPushButton#providerFilter {background:#31293f;padding:0 13px;}
QPushButton#providerFilter {padding:0 25px 0 11px;text-align:left;}
QPushButton#memoryAction:hover, QPushButton#providerFilter:hover {background:#423451;}
QPushButton#memoryPrimary {background:#7840ce;padding:0 15px;font-weight:600;color:white;}
QPushButton#memoryPrimary:hover {background:#8850df;}
QPushButton#memoryPrimary:disabled {background:#3a304b;color:#a79cba;}
QPushButton#deleteAll {color:#f6a1b4;padding:0 7px;}
QPushButton#deleteAll:hover, QPushButton#forget:hover {background:#452434;}
QPushButton#deleteAll:disabled {color:#897a91;}
QWidget#memorySheet QPushButton:focus {border:1px solid #c8a7ff;}
QWidget#memoryGroup {background:#25202f;border:1px solid #3a3149;border-radius:12px;}
QWidget#memoryLine {background:#3b3248;}
QWidget#memoryRows, QScrollArea#memoryScroll {background:transparent;border:none;}
QPlainTextEdit#memoryText {border:1px solid #514360;background:#231d2d;border-radius:10px;
    color:#f4f0fa;font:14px 'Segoe UI','Malgun Gothic';padding:9px;selection-background-color:#7251af;}
QPlainTextEdit#memoryText:focus {border-color:#b995f7;}
QLabel#memoryMark {background:#34264c;border-radius:19px;}
"""


def _label(text, name="", *, wrap=False):
    label = QLabel()
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setText(text)
    return label


def _wrappable(text):
    # QLabel wraps on word boundaries. Split long tokens only for display.
    return re.sub(r"(\S{12})(?=\S)", r"\1" + "\u200b", text)


def _column(widget, gap=0, margin=0):
    body = QVBoxLayout(widget)
    body.setContentsMargins(margin, margin, margin, margin)
    body.setSpacing(gap)
    return body


def _line():
    divider = QWidget()
    divider.setObjectName("memoryLine")
    divider.setFixedHeight(1)
    return divider


def _action(text, callback, style="memoryAction", symbol=""):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setObjectName(style)
    b.setFixedHeight(34)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        b.setIcon(icon(symbol, "#f6a1b4" if style == "deleteAll" else "#ffffff"))
        b.setIconSize(QSize(16, 16))
    b.clicked.connect(callback)
    return b


def _scroll():
    area = QScrollArea()
    area.setObjectName("memoryScroll")
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return area


class Switch(QCheckBox):
    """Keep the native checkbox role and Space key for assistive technology."""

    def __init__(self, title):
        super().__init__()
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 28)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.4)
        p.setPen(QColor("#e2ceff") if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor("#975bea" if self.isChecked() else "#534a62"))
        p.drawRoundedRect(2, 3, 38, 22, 11, 11)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff" if self.isChecked() else "#ded8e7"))
        p.drawEllipse(21 if self.isChecked() else 5, 6, 16, 16)
        p.end()


class MemoryDialog(QDialog):
    changed = Signal()

    def __init__(self, parent, memory, provider, profile):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.ui = ui = parent.ui
        self.memory, self.provider = memory, provider
        self.profile = profile
        self.editing = None
        self.setWindowTitle(ui("메모리 및 맞춤 설정"))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, parent.window().testAttribute(hidden))
        self.setStyleSheet(STYLE)
        bounds = parent.screen().availableGeometry()
        self.setFixedSize(min(504, bounds.width() - 16), min(586, bounds.height() - 24))

        sheet = QWidget()
        sheet.setObjectName("memorySheet")
        _column(self).addWidget(sheet)
        body = _column(sheet, 12)
        body.setContentsMargins(20, 10, 20, 16)
        header = TitleBar(self)
        header.setObjectName("memoryHeader")
        bar = row(header, gap=9)
        logo = QLabel()
        logo.setPixmap(icon("memory", ACCENT).pixmap(23, 23))
        bar.addWidget(logo)
        bar.addWidget(_label(ui("메모리"), "memoryTitle"), 1)
        close = button("close", ui("닫기"), self.reject, color=SUBTLE)
        close.setAutoDefault(False)
        bar.addWidget(close)
        body.addWidget(header)

        self.tabs = QWidget()
        self.tabs.setObjectName("tabs")
        tabs = row(self.tabs, (4, 4, 4, 4))
        self.saved_tab = _action(ui("저장한 메모리"), self.show_notes, "tab")
        self.settings_tab = _action(ui("맞춤 설정"), self.show_settings, "tab")
        for tab in (self.saved_tab, self.settings_tab):
            tab.setCheckable(True)
            tabs.addWidget(tab, 1)
        body.addWidget(self.tabs)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        self.error = _label("", "warning", wrap=True)
        self.error.hide()
        body.addWidget(self.error)
        self._build_notes()
        self._build_settings()
        self._build_editor()
        self.show_notes()

    def _build_notes(self):
        ui = self.ui
        self.library = QWidget()
        self.pages.addWidget(self.library)
        body = _column(self.library, 12)
        tools = row(None, gap=8)
        self.provider_btn = Dropdown()
        self.provider_btn.setAutoDefault(False)
        self.provider_btn.setObjectName("providerFilter")
        self.provider_btn.setFixedHeight(35)
        self.provider_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.provider_btn.clicked.connect(self.provider_menu)
        tools.addWidget(self.provider_btn)
        self.search = QLineEdit()
        self.search.setAccessibleName(ui("메모리 검색"))
        self.search.setPlaceholderText(ui("메모리 검색"))
        self.search.addAction(icon("search", SUBTLE), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(35)
        self.search.textChanged.connect(self.filter_notes)
        tools.addWidget(self.search, 1)
        self.add_btn = _action(ui("추가"), lambda: self.edit_note(None), "memoryPrimary", "plus")
        tools.addWidget(self.add_btn)
        body.addLayout(tools)
        self.status = _label("", "muted", wrap=True)
        body.addWidget(self.status)
        self.list_area = _scroll()
        body.addWidget(self.list_area, 1)
        self.empty = QWidget()
        empty = _column(self.empty, 9)
        empty.addStretch()
        mark = _label("", "memoryMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(62, 62)
        mark.setPixmap(icon("memory", ACCENT).pixmap(32, 32))
        empty.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addSpacing(4)
        self.empty_title = _label("", "section")
        self.empty_hint = _label("", "muted", wrap=True)
        for label in (self.empty_title, self.empty_hint):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.addWidget(label)
        empty.addStretch()
        body.addWidget(self.empty, 1)
        body.addWidget(_line())
        footer = row(None)
        self.count = _label("", "muted")
        footer.addWidget(self.count, 1)
        self.clear_btn = _action(ui("전체 삭제"), lambda: self.forget(None), "deleteAll", "trash")
        footer.addWidget(self.clear_btn)
        body.addLayout(footer)

    def _build_settings(self):
        ui = self.ui
        self.options = _scroll()
        self.pages.addWidget(self.options)
        contents = QWidget()
        contents.setObjectName("memoryRows")
        body = _column(contents, 9)
        self.options.setWidget(contents)
        self.switches = {}
        body.addWidget(_label(ui("답변 스타일"), "section"))
        group = self._group(body)
        name_line = row(None)
        name_line.addWidget(_label(ui("나를 부를 호칭")), 1)
        self.name = QLineEdit(self.profile.name)
        self.name.setMaxLength(30)
        self.name.setClearButtonEnabled(True)
        self.name.setAccessibleName(ui("나를 부를 호칭"))
        self.name.setPlaceholderText(ui("호칭 입력 (선택)"))
        self.name.setMaximumWidth(202)
        self.name.editingFinished.connect(self.save_name)
        name_line.addWidget(self.name)
        group.addLayout(name_line)
        self._option(group, "polite", "한국어로 답할 때 존댓말 쓰기")
        self._option(group, "concise", "핵심부터 간결하게 답하기")
        self._option(group, "no_emoji", "이모지 쓰지 않기")
        body.addWidget(
            _label(ui("메모리를 꺼도 호칭과 답변 스타일은 두 AI에 공통으로 적용됩니다."), "muted", wrap=True)
        )
        body.addSpacing(4)
        body.addWidget(_label(ui("메모리 설정"), "section"))
        group = self._group(body)
        self._option(group, "enabled", "메모리 사용", "현재 질문과 관련 있는 항목만 AI에 보냅니다.")
        self._option(
            group, "auto", "대화에서 자동 저장", "내가 보낸 메시지에서 취향과 근황을 골라 저장합니다."
        )
        self._option(
            group, "shared", "Codex와 Claude Code 간 공유", "두 AI가 서로의 메모리도 참고할 수 있습니다."
        )
        body.addWidget(_label(ui("이 PC에 호칭과 메모리를 암호화하지 않고 저장합니다."), "muted", wrap=True))
        body.addStretch()
        self.sync_options()

    @staticmethod
    def _group(body):
        group = QWidget()
        group.setObjectName("memoryGroup")
        body.addWidget(group)
        layout = _column(group, 6)
        layout.setContentsMargins(14, 9, 12, 9)
        return layout

    def _option(self, group, field, title, description=""):
        if group.count():
            group.addWidget(_line())
        line = row(None, gap=10)
        labels = _column(None, 2)
        labels.addWidget(_label(self.ui(title), wrap=True))
        if description:
            labels.addWidget(_label(self.ui(description), "muted", wrap=True))
        line.addLayout(labels, 1)
        switch = self.switches[field] = Switch(self.ui(title))
        switch.clicked.connect(lambda value: self.configure(**{field: value}))
        line.addWidget(switch)
        group.addLayout(line)

    def _build_editor(self):
        ui = self.ui
        self.editor = QWidget()
        self.pages.addWidget(self.editor)
        body = _column(self.editor, 12)
        self.heading = _label("", "section")
        body.addWidget(self.heading)
        body.addWidget(
            _label(ui("자주 쓰는 앱이나 선호하는 설정을 한 가지씩 적어 주세요."), "muted", wrap=True)
        )
        self.text = QPlainTextEdit()
        self.text.setObjectName("memoryText")
        self.text.setAccessibleName(ui("메모리 내용"))
        self.text.setPlaceholderText(ui("예를 들어, 광고 알림만 끄고 주문이나 답글 알림은 받고 싶어요."))
        self.text.setTabChangesFocus(True)
        self.text.textChanged.connect(self.text_changed)
        body.addWidget(self.text, 1)
        hint = row(None)
        hint.addWidget(
            _label(ui("비밀번호나 인증번호 등 민감한 정보는 입력하지 마세요."), "muted", wrap=True), 1
        )
        self.length = _label("", "muted")
        hint.addWidget(self.length)
        body.addLayout(hint)
        temporary = row(None)
        temporary.addWidget(_label(ui("저장한 날부터 30일 뒤에 삭제")), 1)
        self.temporary = Switch(ui("저장한 날부터 30일 뒤에 삭제"))
        temporary.addWidget(self.temporary)
        body.addLayout(temporary)
        body.addWidget(_line())
        actions = row(None, gap=8)
        actions.addStretch()
        self.cancel = _action(ui("취소"), self.show_notes)
        self.save = _action(ui("저장"), self.save_note, "memoryPrimary")
        actions.addWidget(self.cancel)
        actions.addWidget(self.save)
        body.addLayout(actions)

    def _page(self, page):
        self.error.hide()
        self.tabs.setVisible(page is not self.editor)
        self.saved_tab.setChecked(page is self.library)
        self.settings_tab.setChecked(page is self.options)
        self.pages.setCurrentWidget(page)

    def show_settings(self):
        self._page(self.options)

    def reject(self):
        if self.pages.currentWidget() is self.options:
            self.save_name()
        for child in self.findChildren(QDialog):
            if child.isVisible():
                child.reject()
        super().reject()

    def sync_options(self):
        for field, switch in self.switches.items():
            switch.setChecked(getattr(self.profile, field))
            switch.setEnabled(field not in ("auto", "shared") or self.profile.enabled)

    def save_name(self):
        name = self.name.text().strip()
        if name != self.profile.name:
            self.configure(name=name)
        self.name.setText(self.profile.name)

    def configure(self, **fields):
        new = replace(self.profile, **fields)
        if self.write(lambda: self.memory.configure(new)):
            self.profile = new
        self.sync_options()

    def write(self, operation, *, failure="메모리를 저장하지 못했습니다."):
        try:
            operation()
        except ValueError:
            self.warn("저장할 수 없는 내용입니다. 민감한 정보를 빼고 다시 시도하세요.")
        except (sqlite3.Error, KeyError):
            self.warn(failure)
        else:
            self.error.hide()
            self.changed.emit()
            return True
        return False

    def warn(self, message):
        self.error.setText(self.ui(message))
        self.error.show()

    def provider_menu(self):
        menu = QMenu(self)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        menu.setAttribute(hidden, self.testAttribute(hidden))
        for key in ("codex", "claude"):
            entry = menu.addAction(PROVIDERS[key])
            entry.setCheckable(True)
            entry.setChecked(key == self.provider)
            entry.triggered.connect(lambda checked, p=key: self.show_notes(provider=p))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.provider_btn.mapToGlobal(self.provider_btn.rect().bottomLeft()))

    def show_notes(self, *, provider=None):
        if self.pages.currentWidget() is self.options:
            self.save_name()
        if provider:
            self.provider = provider
            self.search.clear()
        self.provider_btn.setText(PROVIDERS[self.provider])
        self._page(self.library)
        self.text.clear()
        self.editing = None
        profile = self.profile
        message = "이 PC에 저장하고, 질문과 관련된 메모리만 최대 4개까지 AI에 보냅니다."
        if not profile.enabled:
            message = "메모리 사용이 꺼져 있습니다. 맞춤 설정에서 켤 수 있습니다."
        elif profile.shared:
            message = "두 AI의 메모리에서 관련 항목을 최대 4개까지 골라 보냅니다."
        self.status.setText(self.ui(message))
        contents = QWidget()
        contents.setObjectName("memoryRows")
        body = _column(contents, 8)
        self.rows = []
        try:
            notes = self.memory.notes(self.provider)
        except sqlite3.Error:
            self.warn("메모리를 불러오지 못했습니다.")
            notes = []
        for note in notes:
            card = QWidget()
            card.setObjectName("memoryGroup")
            line = row(card, (13, 11, 7, 11), 2)
            info = _column(None, 6)
            info.addWidget(_label(_wrappable(note.text), wrap=True))
            source = self.ui("자동 저장" if note.automatic else "직접 저장")
            stamp = datetime.fromtimestamp(note.expires or note.updated).strftime("%Y.%m.%d")
            if note.expires:
                stamp = self.ui("{date} 삭제 예정").format(date=stamp)
            info.addWidget(_label(f"{source}  ·  {stamp}", "accent" if note.automatic else "meta"))
            line.addLayout(info, 1)
            for symbol, caption, callback in (
                ("edit", "메모리 수정", self.edit_note),
                ("trash", "메모리 삭제", self.forget),
            ):
                btn = button(
                    symbol, self.ui(caption), lambda checked, fn=callback, n=note: fn(n), color=SUBTLE
                )
                btn.setObjectName("forget" if symbol == "trash" else "modify")
                btn.setAutoDefault(False)
                btn.setAccessibleName(self.ui(caption) + " · " + note.text[:40])
                btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                btn.setIconSize(QSize(17, 17))
                line.addWidget(btn, 0, Qt.AlignmentFlag.AlignTop)
            body.addWidget(card)
            self.rows.append((note, card))
        body.addStretch()
        self.list_area.setWidget(contents)
        self.filter_notes()

    def filter_notes(self):
        query = self.search.text().strip().casefold()
        visible = 0
        for note, card in self.rows:
            matches = query in note.text.casefold()
            card.setVisible(matches)
            visible += matches
        self.count.setText(self.ui("총 {count}개").format(count=len(self.rows)))
        self.clear_btn.setEnabled(bool(self.rows) and not query)
        self.list_area.setVisible(bool(visible))
        self.empty.setVisible(not visible)
        self.empty_title.setText(
            self.ui("검색 결과가 없습니다." if query else "아직 저장한 메모리가 없습니다.")
        )
        hint = "추가 버튼을 눌러 취향이나 자주 쓰는 앱을 알려 주세요."
        if query:
            hint = "다른 단어로 검색해 보세요."
        elif self.profile.enabled and not self.profile.auto:
            hint = "직접 추가하거나 맞춤 설정에서 자동 저장을 켜세요."
        self.empty_hint.setText(self.ui(hint))

    def edit_note(self, note):
        self.editing = note
        self._page(self.editor)
        self.heading.setText(
            self.ui("메모리 수정" if note else "메모리 추가") + "  ·  " + PROVIDERS[self.provider]
        )
        self.text.setPlainText(note.text if note else "")
        self.temporary.setChecked(bool(note and note.expires))
        self.text_changed()
        self.text.setFocus()

    def text_changed(self):
        text = self.text.toPlainText()
        self.length.setText(f"{len(text)} / {MAX_TEXT}")
        self.length.setStyleSheet("color:#ffabb9" if len(text) > MAX_TEXT else "")
        self.save.setEnabled(bool(text.strip()) and len(text) <= MAX_TEXT)
        self.error.hide()

    def save_note(self):
        fn = self.memory.edit if self.editing else self.memory.add
        args = (self.editing.id,) if self.editing else ()
        if self.write(
            lambda: fn(self.provider, *args, self.text.toPlainText(), temporary=self.temporary.isChecked())
        ):
            self.search.clear()
            self.show_notes()

    def forget(self, note):
        ui = self.ui
        title = "이 메모리를 삭제할까요?" if note else "메모리를 모두 삭제할까요?"
        description = ui("대화 기록은 그대로 유지됩니다. 삭제한 메모리는 복구할 수 없습니다.")
        target = (
            _wrappable(note.text)
            if note
            else ui("{provider}에 저장한 메모리 {count}개").format(
                provider=PROVIDERS[self.provider], count=len(self.rows)
            )
        )
        dialog = DeskDialog(self, title, [description], device=target, accept="삭제", destructive=True)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or not self.isVisible():
                return
        finally:
            dialog.deleteLater()
        if self.write(
            lambda: self.memory.delete(self.provider, note.id) if note else self.memory.clear(self.provider),
            failure="메모리를 삭제하지 못했습니다.",
        ):
            self.show_notes()
