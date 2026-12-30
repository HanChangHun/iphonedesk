"""Show which account, plan and model each local AI CLI uses."""

import threading
from contextlib import suppress
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from iphonedesk.chat import Chat
from iphonedesk.chat_options import PROVIDERS, Account, Options
from iphonedesk.chat_process import installed_providers
from iphonedesk.claude import ClaudeChat
from iphonedesk.ui.widgets import column, row

CLIENTS = {"codex": Chat, "claude": ClaudeChat}
LOGIN = {"codex": "codex login", "claude": "claude auth login"}


@dataclass(frozen=True)
class Entry:
    state: str = "loading"
    account: Account = field(default_factory=Account)
    model: str = ""


class Accounts(QObject):
    """Ask each installed CLI once. This sends no message, uses no quota and saves nothing."""

    changed = Signal()
    _scanned = Signal(object)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.entries = {}
        self.probes = {}
        self.scanning = False
        self._scanned.connect(self._found, Qt.ConnectionType.QueuedConnection)

    @property
    def busy(self):
        return self.scanning or bool(self.probes)

    def load(self):
        if self.busy or self.win.closing:
            return
        self.scanning = True
        self.entries = {provider: Entry() for provider in CLIENTS}
        self.changed.emit()
        signal = self._scanned

        def run():
            found = installed_providers()
            with suppress(RuntimeError):  # The window may have closed during a PATH lookup.
                signal.emit(found)

        threading.Thread(target=run, name="AI accounts", daemon=True).start()

    def _found(self, installed):
        if not self.scanning:
            return
        self.scanning = False
        for provider, client in CLIENTS.items():
            if provider not in installed:
                self.entries[provider] = Entry("missing")
                continue
            probe = self.probes[provider] = client(self.win.engine, self, options=Options(provider))
            probe.finished.connect(self._loaded)
            probe.discover()
        self.changed.emit()

    def _loaded(self, _text, reason):
        probe = self.sender()
        if self.probes.get(probe.provider) is not probe:
            return
        del self.probes[probe.provider]
        default = probe.models.get("")
        self.entries[probe.provider] = Entry(reason, probe.account, default.name if default else "")
        probe.deleteLater()
        self.changed.emit()

    def cancel(self):
        """Closing Settings must not leave a CLI running."""
        if not self.busy:
            return
        self.scanning = False
        self.entries = {}  # Ask again next time instead of showing half an answer.
        probes, self.probes = self.probes, {}
        for probe in probes.values():
            probe.stop()
            probe.deleteLater()


class AccountCards(QWidget):
    def __init__(self, accounts, ui):
        super().__init__()
        self.accounts, self.ui = accounts, ui
        self.body = column(self, gap=8)
        accounts.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        while self.body.count():
            old = self.body.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for provider, title in PROVIDERS.items():
            if provider not in CLIENTS:
                continue
            heading = QLabel(title)
            heading.setObjectName("section")
            self.body.addWidget(heading)
            self.body.addWidget(self._card(provider, self.accounts.entries.get(provider, Entry())))
        again = QPushButton(self.ui("다시 확인"))
        again.setObjectName("restoreBar")
        again.setAutoDefault(False)
        again.setCursor(Qt.CursorShape.PointingHandCursor)
        again.setEnabled(not self.accounts.busy)
        again.clicked.connect(self.accounts.load)
        self.body.addWidget(again, 0, Qt.AlignmentFlag.AlignRight)

    def _card(self, provider, entry):
        ui, account = self.ui, entry.account
        card = QWidget()
        card.setObjectName("group")
        lines = column(card, (12, 10, 12, 10), 7)
        if entry.state != "done":
            note = {
                "loading": ui("확인하는 중…"),
                "missing": ui("이 PC에 설치되어 있지 않습니다."),
                "login": ui("로그인이 필요합니다. 터미널에서 {login}을 실행하세요.").format(
                    login=LOGIN[provider]
                ),
            }.get(entry.state, ui("계정을 확인하지 못했습니다. CLI를 업데이트한 뒤 다시 확인해 주세요."))
            lines.addWidget(self._label(note))
            return card
        unknown = ui("확인할 수 없음")
        for name, value in (
            ("계정", account.email or unknown),
            ("요금제", account.plan or unknown),
            ("조직", account.organization),
            ("기본 모델", entry.model),
            ("CLI 버전", account.version),
        ):
            if not value:
                continue
            line = row(None, gap=10)
            caption = self._label(ui(name))
            caption.setFixedWidth(92)
            line.addWidget(caption, 0, Qt.AlignmentFlag.AlignTop)
            text = self._label(value)
            text.setObjectName("accountValue")
            text.setAccessibleName(f"{ui(name)}: {value}")
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            line.addWidget(text, 1)
            lines.addLayout(line)
        return card

    @staticmethod
    def _label(text):
        label = QLabel()
        label.setObjectName("description")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)
        label.setWordWrap(True)
        return label
