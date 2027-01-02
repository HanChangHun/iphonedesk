"""Discover installed local clients and show options for the current conversation."""

import threading
from contextlib import suppress
from dataclasses import replace

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from iphonedesk.chat_options import PROVIDERS, Model, Options
from iphonedesk.chat_process import installed_providers
from iphonedesk.commands.reader import select_model
from iphonedesk.ui.style import ACCENT, SUBTLE, icon
from iphonedesk.ui.widgets import row
from support import APP_NAME


def _choice(menu, text, selected, callback):
    item = menu.addAction(text.replace("&", "&&"))
    item.setCheckable(True)
    item.setChecked(selected)
    item.triggered.connect(lambda: callback())
    return item


class Dropdown(QPushButton):
    """A trailing chevron that doesn't depend on a Windows symbol font."""

    def __init__(self):
        super().__init__()
        self.arrow = QLabel(self)
        self.arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.arrow.setFixedSize(14, 14)
        self.arrow.setPixmap(icon("expand", SUBTLE).pixmap(14, 14))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrow.move(self.width() - 19, (self.height() - 14) // 2)


class ChatSettings(QWidget):
    _scanned = Signal(int, object, bool)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.probe = self.menu = None
        self.catalogs = {}
        self.accounts = {}
        self.installed = None
        self.generation = 0
        self._scanned.connect(self._found, Qt.ConnectionType.QueuedConnection)
        controls = row(self, gap=4)
        self.model = self._button("model")
        self.model.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.effort = self._button("effort")
        self.fast = self._button("fast")
        self.fast.setIconSize(QSize(15, 15))
        self.fast.setObjectName("fast")
        controls.addWidget(self.model, 1)
        controls.addStretch()
        controls.addWidget(self.effort)
        controls.addWidget(self.fast)

    def _button(self, name):
        button = QPushButton() if name == "fast" else Dropdown()
        button.setObjectName("option")
        button.setFixedHeight(27)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self.popup(name))
        return button

    @property
    def options(self):
        """The user's latest choice. During a task it waits for the next one."""
        return self.panel.planned or self.panel.client.options

    @property
    def ready(self):
        """Whether the model list is here. Only then can the user choose during a task."""
        return self.options.provider in self.catalogs

    @property
    def selected(self):
        return self.catalogs.get(self.options.provider, {}).get(self.options.model, Model(""))

    @property
    def reader_key(self):
        return f"chatReader/{self.options.provider}"

    @property
    def reader_options(self):
        choice = self.panel.win.settings.value(self.reader_key)
        return select_model(self.options, self.catalogs.get(self.options.provider, {}), choice)

    def _reader_menu(self, menu, models):
        ui = self.panel.ui
        options = self.options
        settings, key = self.panel.win.settings, self.reader_key
        choice = settings.value(key) or "off"
        sub = menu.addMenu(ui("반복 탭 보조 모델"))
        sub.setEnabled(not self.panel.client.busy)
        auto = select_model(options, models, "auto")
        label = ui("자동 선택")
        if auto:
            label += "  ·  " + models[auto.model].name
        entries = [("off", ui("사용 안 함")), ("auto", label)]
        entries.extend((k, m.name) for k, m in models.items() if select_model(options, models, k))
        for value, name in entries:
            item = _choice(sub, name, value == choice, lambda v=value: settings.setValue(key, v))
            if value == "auto":
                item.setEnabled(bool(auto))
        sub.addSeparator()
        if choice != "off" and not self.reader_options:
            sub.addAction(ui("현재 모델에서 선택한 보조 모델을 사용할 수 없습니다.")).setEnabled(False)
        sub.addAction(ui("승인한 화면 영역만 보내며 AI 사용량이 발생합니다.")).setEnabled(False)

    @property
    def fast_running(self):
        """Fast works for this model right now, so the user can go back to it during a task."""
        running = self.panel.client.options
        return running.fast and self.panel.client.busy and running.model == self.options.model

    @property
    def problem(self):
        options = self.options
        if self.installed is not None and options.provider not in self.installed:
            return "missing" if self.installed else "no_cli"
        models = self.catalogs.get(options.provider)
        if models is not None and options != Options(options.provider):
            model = models.get(options.model)
            if not model or not model.supports(options, allow_check=True):
                return "options"
        return ""

    def scan(self, choose=False):
        self.cancel()
        self.installed = None
        self.catalogs.clear()
        self.update_labels()
        generation, signal = self.generation, self._scanned

        def run():
            found = installed_providers()
            with suppress(RuntimeError):  # The window may have closed during a PATH lookup.
                signal.emit(generation, found, choose)

        threading.Thread(target=run, name="Chat providers", daemon=True).start()

    def _found(self, generation, installed, choose):
        if generation != self.generation or not self.panel.isVisible() or self.panel.client.busy:
            return
        self.installed = installed
        self.activate(choose)
        self.panel.sync_send()
        self._redraw()

    def activate(self, choose=False):
        """Only an untouched new conversation may pick a different installed CLI."""
        panel = self.panel
        if not panel.pages.isEnabled() or panel.client.busy or not panel.isVisible():
            return
        if self.installed is None:
            self.scan(choose)
        elif self.options.provider not in self.installed:
            if (
                choose
                and self.installed
                and panel.key is None
                and not panel.granted
                and not panel.editor.toPlainText()
                and not panel.files
                and not panel.records
                and self.options == Options(self.options.provider)
            ):
                panel.choose_provider(self.installed[0])
                return
            panel.set_status(self.problem)
            self.update_labels()
        elif self.options.provider not in self.catalogs and not self.probe:
            self._discover()
        elif self.problem:
            panel.set_status(self.problem)

    def _discover(self, *, check_fast=False):
        self._stop_probe()
        provider = self.options.provider
        options = Options(provider, self.options.model, fast=True) if check_fast else Options(provider)
        if not check_fast:
            self.catalogs.pop(provider, None)
        # Discovery never receives a transcript or borrows the active client's grant.
        self.probe = type(self.panel.client)(self.panel.win.engine, self, options=options)
        self.probe.finished.connect(self._loaded)
        self.update_labels()
        self.probe.discover()

    def update_labels(self):
        ui, options = self.panel.ui, self.options
        provider = PROVIDERS[options.provider]
        button = self.panel.provider_btn
        button.setText(provider)
        button.setAccessibleName(ui("AI 제공자 선택") + " · " + provider)
        account = self.accounts.get(options.provider)
        details = " · ".join(filter(None, (account.email, account.plan))) if account else ""
        button.setToolTip(details or ui("AI 제공자 선택"))
        self.panel.setWindowTitle(f"{provider}  ·  {APP_NAME}")
        selected = self.selected
        # Keep saved choices visible while we verify them. Unavailable
        # settings block sending until the user resets them in the model menu.
        self.effort.setVisible(bool(selected.efforts or (options.effort and not self.problem)))
        self.fast.setVisible(selected.fast or self.fast_running or (options.fast and not self.problem))
        self.effort.setText(options.effort.capitalize() or "Effort")
        self.effort.setToolTip(ui("추론 강도") + " · " + (options.effort or ui("기본값")))
        self.effort.setAccessibleName(self.effort.toolTip())
        self.fast.setText("Fast")
        self.fast.setIcon(icon("bolt", ACCENT if options.fast else SUBTLE))
        self.fast.setProperty("active", options.fast)
        self.fast.style().polish(self.fast)
        state = ui("Fast 켜짐" if options.fast else "Fast 꺼짐")
        self.fast.setAccessibleName(state)
        self.fast.setToolTip(state + "\n" + ui("사용량이 늘거나 추가 요금이 발생할 수 있습니다."))
        self._model_label()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._model_label()

    def _model_label(self):
        options = self.options
        model = self.selected
        text = model.name or options.model or self.panel.ui("기본 모델")
        if self.probe:
            text = self.panel.ui("Fast 지원 확인 중…" if self.probe.options.fast else "모델 목록 확인 중…")
        self.model.setToolTip(text.replace("<", "‹"))
        self.model.setAccessibleName(self.panel.ui("모델 선택") + " · " + text)
        fm = self.model.fontMetrics()
        used = sum(b.sizeHint().width() + 4 for b in (self.fast, self.effort) if not b.isHidden())
        space = max(60, self.width() - used - 40)
        label = fm.elidedText(text, Qt.TextElideMode.ElideRight, space)
        self.model.setFixedWidth(fm.horizontalAdvance(label) + 35)
        self.model.setText(label.replace("&", "&&"))

    def cancel(self):
        self.generation += 1
        if self.menu:
            self.menu.close()
        self._stop_probe()

    def _stop_probe(self):
        if self.probe:
            probe, self.probe = self.probe, None
            probe.stop()
            probe.deleteLater()
            self._model_label()

    def _hidden(self):
        menu = self.sender()
        if self.menu is menu:
            self.menu = None
        menu.deleteLater()

    def popup(self, name, *, reload=False):
        if not self.panel.pages.isEnabled() or not self.panel.isVisible():
            return
        if self.panel.client.busy and (name == "provider" or reload or not self.ready):
            return
        if self.menu:
            self.menu.close()
        if reload:
            self._discover()
        elif name == "model" and not self.probe and self.options.provider not in self.catalogs:
            self.activate()
        self.field = name
        self.menu = menu = QMenu(self.panel)
        menu.aboutToHide.connect(self._hidden)
        self._populate()
        menu.popup(self._position())

    def _position(self):
        if self.field == "provider":
            button = self.panel.provider_btn
            return button.mapToGlobal(button.rect().bottomLeft())
        button = getattr(self, self.field)
        size = self.menu.sizeHint()
        area = button.screen().availableGeometry()
        x = min(0, self.width() - button.x() - size.width())
        point = button.mapToGlobal(QPoint(x, -size.height() - 4))
        point.setX(max(area.left(), min(point.x(), area.right() - size.width() + 1)))
        point.setY(max(area.top(), min(point.y(), area.bottom() - size.height() + 1)))
        return point

    def _loaded(self, text, reason):
        if not self.probe or self.sender() is not self.probe:
            return
        probe, self.probe = self.probe, None
        probe.deleteLater()
        if probe.options.fast:
            # A successful check applies only to this model, never to the whole account.
            if reason == "done" and probe.options.model == self.options.model:
                self.catalogs[probe.provider][self.options.model] = probe.models[self.options.model]
                self.panel.set_status("fast_ready")
            else:
                self.panel.set_status(reason)
        elif reason == "done":
            self.catalogs[probe.provider] = probe.models
            self.accounts[probe.provider] = probe.account
            if self.panel.status in (
                "options",
                "failed",
                "unsupported",
                "missing",
                "login",
                "no_cli",
                "timeout",
                "fast_unavailable",
                "fast_ready",
            ):
                self.panel.set_status("")
            if self.problem:
                self.panel.set_status(self.problem)
        else:
            self.panel.set_status(reason)
        self.update_labels()
        self.panel.sync_send()
        if self.menu and self.field == "model":
            self._redraw()

    def _redraw(self):
        if not self.menu:
            return
        self.menu.clear()
        self._populate()
        self.menu.adjustSize()
        self.menu.move(self._position())

    def _populate(self):
        ui, menu, options = self.panel.ui, self.menu, self.options
        models = self.catalogs.get(options.provider, {})
        current = self.selected
        busy = self.panel.client.busy
        if self.field == "provider":
            for key, label in PROVIDERS.items():
                missing = self.installed is not None and key not in self.installed
                if missing:
                    label += "  ·  " + ui("설치되지 않음")
                elif (account := self.accounts.get(key)) and account.plan:
                    label += "  ·  " + account.plan
                item = _choice(
                    menu, label, key == options.provider, lambda k=key: self.panel.choose_provider(k)
                )
                item.setEnabled(not missing)
            menu.addSeparator()
            menu.addAction(ui("설치된 AI 다시 찾기"), lambda: self.scan(choose=True))
            if self.panel.records:
                menu.addAction(ui("바꿀 때 이 대화를 이어 갈지 고릅니다.")).setEnabled(False)
            return
        if self.installed is not None and options.provider not in self.installed:
            menu.addAction(ui("설치된 AI 다시 찾기"), lambda: self.scan(choose=True))
            return
        if self.probe and self.field == "model":
            menu.addAction(self.model.toolTip()).setEnabled(False)
            return
        if self.field == "model":
            default = ui("기본 모델")
            if "" in models:
                default += "  ·  " + models[""].name
            _choice(menu, default, not options.model, lambda: self._model(""))
            for key, model in models.items():
                if key:
                    _choice(menu, model.name, key == options.model, lambda value=key: self._model(value))
            menu.addSeparator()
            self._reader_menu(menu, models)
            if current.check_fast and not options.fast and not busy:
                menu.addSeparator()
                menu.addAction(ui("Fast 지원 확인"), lambda: self._discover(check_fast=True))
            if options != Options(options.provider) and not busy:
                menu.addSeparator()
                menu.addAction(
                    ui("모델 설정 초기화"),
                    lambda: self.panel.configure(Options(options.provider), reset=True),
                )
        elif self.field == "effort":
            for value in ("", *current.efforts):
                _choice(
                    menu,
                    value.capitalize() or ui("기본값"),
                    value == options.effort,
                    lambda v=value: self.panel.configure(replace(options, effort=v)),
                )
            if not current.efforts:
                menu.addAction(ui("이 모델에서는 추론 강도를 선택할 수 없습니다.")).setEnabled(False)
        else:
            _choice(
                menu,
                ui("일반 속도"),
                not options.fast,
                lambda: self.panel.configure(replace(options, fast=False)),
            )
            fast = _choice(
                menu, "Fast", options.fast, lambda: self.panel.configure(replace(options, fast=True))
            )
            fast.setEnabled(current.fast or self.fast_running or (options.fast and current.check_fast))
            hint = ui(
                "사용량이 늘거나 추가 요금이 발생할 수 있습니다."
                if fast.isEnabled()
                else "이 모델에서는 Fast를 사용할 수 없습니다."
            )
            menu.addAction(hint).setEnabled(False)
        if busy:
            menu.addSeparator()
            menu.addAction(ui("지금 작업이 끝나면 적용됩니다.")).setEnabled(False)
        elif self.field == "model" or not models:
            menu.addSeparator()
            menu.addAction(ui("모델 목록 새로 고침"), lambda: self.popup(self.field, reload=True))

    def _model(self, key):
        options = self.options
        if key != options.model:
            model = self.catalogs.get(options.provider, {}).get(key, Model(""))
            effort = options.effort if options.effort in model.efforts else ""
            self.panel.choose_model(Options(options.provider, key, effort))
