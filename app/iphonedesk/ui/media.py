"""Per-share media controls. Nothing records, buffers or plays sound at startup."""

import time
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLabel, QMessageBox

from iphonedesk.media import MEDIA_WAIT, STILL_VIEW, State
from iphonedesk.media.capture import REPORT_FAILED
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.movie import local_capture_folder
from iphonedesk.ui.language import CAPTURE_SUFFIX
from support import APP_NAME

PRIVACY = "공유 전에 영상에 개인 정보가 있는지 확인하세요."


def folder_for(action):
    if action == "png":
        location, name = QStandardPaths.StandardLocation.PicturesLocation, "Pictures"
    else:
        location, name = QStandardPaths.StandardLocation.MoviesLocation, "Videos"
    folder = Path(QStandardPaths.writableLocation(location))
    return (folder if folder.is_absolute() else Path.home() / name) / APP_NAME


def capture_folder(*, existing=False):
    try:
        folder = local_capture_folder()
        return folder if not existing or folder.is_dir() else None
    except (OSError, RuntimeError):
        # An unavailable LOCALAPPDATA must not disable normal saves or the menu.
        return None


def check(menu, text, checked, callback):
    entry = menu.addAction(text)
    entry.setCheckable(True)
    entry.setChecked(checked)
    entry.triggered.connect(callback)
    return entry


def title(commands, recording, buffering):
    return (
        APP_NAME
        + (" · MCP" if commands else "")
        + (" · REC" if recording else "")
        + (" · 30s" if buffering else "")
    )


class MediaControls(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.engine = win, win.engine
        self.engine.auto_reconnect = win.settings.value("autoReconnect", False, type=bool) is True
        self.home_bar = win.settings.value("homeBarClick", False, type=bool) is True
        self.options = Options()
        self.state = State()
        self.last = None
        self.local_folders = {}
        self.preview = None
        self.badge = QLabel(win.view)
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.hide()
        self.engine.media_changed.connect(self.changed)
        self.engine.media_notice.connect(self.notice)
        self.engine.video_changed.connect(self.interrupted)
        self.engine.file_result.connect(self.saved)

    def reset(self):
        self.preview = None
        self.options = Options()
        self.state = State()
        self.update()

    def changed(self, gen, state):
        if self.engine.current(gen) and not self.win.closing and self.win.state == "live":
            self.state = state
            self.update()

    def notice(self, gen, message):
        if self.engine.current(gen) and not self.win.closing:
            self.win.toast(message)

    def saved(self, message, path):
        warn = not path or message == REPORT_FAILED
        if path:
            self.last = path
            if path.parent == capture_folder():
                self.local_folders[path.suffix.lower()] = path.parent
                message += CAPTURE_SUFFIX
        if not self.win.closing:
            self.win.toast(message)
        elif warn:
            QMessageBox.warning(None, APP_NAME, self.win.ui(message))

    def update(self):
        state, win = self.state, self.win
        control = self.engine.control
        active = win.state == "live" and control is not None and control.enabled
        win.setWindowTitle(title(active and not win.chat_active, state.recording, state.buffering))
        win.sync_record_button()
        parts = []
        if state.recording:
            parts.append("● REC")
        if state.buffering:
            parts.append(win.ui("이전 영상만 보관 · F9" if state.frozen else "최근 30초 보관 중"))
        if state.sound != "off":
            parts.append(win.ui("오디오 연결 중" if state.sound == "starting" else "오디오 켜짐"))
        paused = self.engine.paused and win.state == "live"
        if paused:
            parts = [win.ui(STILL_VIEW if self.preview else MEDIA_WAIT)]
            if state.frozen:
                parts.append("F9")
        if not parts:
            self.badge.hide()
            return
        if paused:
            style = "background:#211d2b;color:#e1d9ef;border:1px solid #443952;border-radius:14px;"
        else:
            color = "#8c1f3d" if state.recording else "#432b72"
            style = f"background:{color};color:white;border-radius:9px;"
        self.badge.setStyleSheet(style + "padding:5px 10px;font-weight:600;font-size:12px;")
        text = "   ".join(parts)
        self.badge.setText(text)
        self.badge.setAccessibleName(text)
        self.badge.adjustSize()
        self.position_badge()
        self.badge.show()
        self.badge.raise_()
        if not win.message.isHidden():
            win.position_toast()

    def position_badge(self):
        if self.engine.paused and not self.preview:
            self.badge.move(self.win.view.rect().center() - self.badge.rect().center())
        else:
            self.badge.move(9, 9)

    def interrupted(self, gen, paused):
        w = self.win
        if not self.engine.current(gen) or w.state != "live" or w.closing:
            return
        w.close_menu()
        self.preview = None
        w.view.lost()
        w.pc.reset()
        w.field.clear()
        w.field.setReadOnly(False)
        w.transferring = False
        w.hide_editor()
        w.update_controls()
        w.update_brand()
        self.update()
        if not paused:
            w.toast("화면 공유를 재개했습니다.")

    def refresh_preview(self):
        e = self.engine
        preview = e.preview
        if preview and (
            e.media is None
            or not e.allow_stills
            or not e.current(e.media.gen)
            or e.media.mirror.cover.revision != preview[1]
            or time.monotonic() - preview[0] > 2.5
        ):
            preview = None
        if preview is self.preview:
            return
        self.preview = preview
        if preview:
            self.win.view.frame(preview[2])
        else:
            self.win.view.lost()
        self.update()

    def toggle_option(self, key, enabled):
        self.options = replace(self.options, **{key: enabled})
        if enabled and key == "report":
            self.win.toast(PRIVACY)

    def request(self, gen, action, enabled=True):
        if not self.engine.current(gen) or self.win.closing:
            return
        folder = None
        if enabled and action in ("png", "record", "replay", "save"):
            folder = self.local_folders.get(".png" if action == "png" else ".mp4")
            if folder is None and action != "save":
                folder = folder_for(action)
        self.engine.media_request(gen, action, enabled, folder, self.options)
        if enabled and action in ("record", "replay"):
            self.win.toast(PRIVACY)

    def save_recent(self):
        if self.state.buffering and self.win.state == "live":
            self.request(self.engine.generation, "save")
        elif self.win.state == "live":
            self.win.toast("녹화 메뉴에서 ‘최근 30초 보관’을 켜세요.")

    def add_capture(self, menu):
        ui, gen, state = self.win.ui, self.engine.generation, self.state
        box = menu.addMenu(ui("녹화 및 스크린샷"))
        box.addAction(ui("원본 크기 PNG 저장"), lambda: self.request(gen, "png")).setEnabled(
            not self.engine.paused
        )
        box.addAction(
            ui("녹화 중지 및 저장" if state.recording else "화면 녹화 시작"),
            lambda: self.request(gen, "record", not state.recording),
        ).setEnabled(not self.engine.paused)
        box.addSeparator()
        if state.frozen:
            box.addAction(ui("미저장 기록 지우기"), lambda: self.request(gen, "replay", False))
        else:
            check(box, ui("최근 30초 보관"), state.buffering, lambda on: self.request(gen, "replay", on))
        box.addAction(ui("최근 30초 저장\tF9"), lambda: self.request(gen, "save")).setEnabled(state.buffering)
        opts = box.addMenu(ui("진단 옵션"))
        for key, text in (
            ("touches", "터치와 드래그 표시"),
            ("metrics", "FPS와 디코딩 시간 표시"),
            ("report", "진단 ZIP 함께 저장"),
        ):
            check(
                opts, ui(text), getattr(self.options, key), lambda on, name=key: self.toggle_option(name, on)
            )
        opts.setEnabled(not state.recording and not state.buffering)
        box.setEnabled(not self.engine.paused or state.frozen)
        check(
            menu, ui("iPhone 재생 오디오"), state.sound != "off", lambda on: self.request(gen, "audio", on)
        ).setEnabled(not self.engine.paused)

    def review(self, path):
        try:
            if path.exists() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                return
        except OSError:
            pass
        self.win.toast("저장 위치를 열지 못했습니다.")

    def reconnect(self, enabled):
        self.engine.auto_reconnect = enabled
        self.win.settings.setValue("autoReconnect", enabled)
        if not enabled and self.engine.retry:
            self.win.deactivate()

    def stills(self, gen, enabled):
        if self.engine.current(gen):
            self.engine.allow_stills = enabled
            if not enabled:
                self.engine.preview = None
            else:
                self.win.toast("영상이 멈추면 임시 화면만 보이고 입력과 저장은 중지됩니다.")

    def set_home_bar(self, enabled):
        self.win.view.home_timer.stop()
        self.home_bar = enabled
        self.win.settings.setValue("homeBarClick", enabled)

    def side_button(self, gen, name):
        w, e = self.win, self.engine
        if (
            not e.current(gen)
            or e.view_only
            or e.paused
            or not e.running
            or w.isMinimized()
            or w.view.pressed
            or w.closing
        ):
            return
        if name == "lock":
            w.pc.reset()
            w.hide_editor()
        e.send(name)

    def add_buttons(self, menu):
        ui, gen = self.win.ui, self.engine.generation
        box = menu.addMenu(ui("iPhone 버튼"))
        for key, text in (
            ("volume_up", "음량 높이기"),
            ("volume_down", "음량 낮추기"),
            ("siri", "Siri 호출"),
            ("lock", "iPhone 잠그기"),
        ):
            box.addAction(ui(text), lambda checked=False, name=key: self.side_button(gen, name))
        box.addSeparator()
        check(box, ui("홈 바 클릭과 더블클릭"), self.home_bar, self.set_home_bar)

    def add_menu(self, menu, live):
        ui, gen = self.win.ui, self.engine.generation
        if live:
            self.add_capture(menu)
            size = menu.addMenu(ui("창 크기"))
            size.addAction(ui("작게\tF7"), lambda: self.win.scale_window(1 / 1.15))
            size.addAction(ui("크게\tF8"), lambda: self.win.scale_window(1.15))
            size.setEnabled(not self.win.isFullScreen() and not self.win.isMaximized())
        last, local = self.last, capture_folder(existing=True)
        if last or local:
            files = menu.addMenu(ui("저장한 파일"))
            if last:
                files.addAction(ui("마지막 파일 확인"), lambda: self.review(last))
                if last.parent != local:
                    files.addAction(ui("저장 폴더 열기"), lambda: self.review(last.parent))
            if local:
                files.addAction(ui("Captures 폴더 열기"), lambda: self.review(local))
        if live or last or local:
            menu.addSeparator()
        settings = menu.addMenu(ui("연결 설정"))
        check(settings, ui("같은 iPhone에 자동 재연결"), self.engine.auto_reconnect, self.reconnect)
        if live:
            check(
                settings,
                ui("중단 시 대체 화면 허용"),
                self.engine.allow_stills,
                lambda on: self.stills(gen, on),
            )
        return settings
