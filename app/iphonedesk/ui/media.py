"""Per-share media controls. Nothing records or plays sound at startup."""

import time
from dataclasses import replace
from pathlib import Path

import win32clipboard as winclip
from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox

from iphonedesk.media import MEDIA_WAIT, STILL_VIEW, State
from iphonedesk.media.capture import REPORT_FAILED
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.movie import local_capture_folder
from iphonedesk.ui.language import CAPTURE_SUFFIX
from support import APP_NAME

PRIVACY = "공유 전에 영상에 개인 정보가 있는지 확인하세요."
WAKE_TIP = "iPhone 화면 깨우기  ·  Ctrl+Shift+H"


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


def title(commands, recording):
    return APP_NAME + (" · MCP" if commands else "") + (" · REC" if recording else "")


class MediaControls(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.engine = win, win.engine
        self.engine.auto_reconnect = win.settings.value("autoReconnect", False, type=bool) is True
        self.home_bar = win.settings.value("homeBarClick", False, type=bool) is True
        saved = win.settings.value("copyScreenshots", False)
        self.copy_screenshots = saved is True or saved == "true"
        self.sync_capture_tip()
        self.options = Options()
        self.state = State()
        self.local_folders = {}
        self.folder_changed = False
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
        if path and path.parent == capture_folder():
            # A late export must not override an explicit folder change or reset.
            if not self.folder_changed and not self.custom_folder():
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
        win.setWindowTitle(title(active and not win.chat_active, state.recording))
        win.sync_record_button()
        parts = []
        if state.recording:
            parts.append("● REC")
        if state.sound != "off":
            parts.append(win.ui("오디오 연결 중" if state.sound == "starting" else "오디오 켜짐"))
        paused = self.engine.paused and win.state == "live"
        if win.state == "live" and self.engine.can_wake():
            parts = [win.ui(WAKE_TIP)]
        elif paused:
            parts = [win.ui(STILL_VIEW if self.preview else MEDIA_WAIT)]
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

    def sync_capture_tip(self):
        tip = (
            "화면 캡처  ·  원본 PNG 저장 및 클립보드 복사"
            if self.copy_screenshots
            else "화면 캡처  ·  원본 크기 PNG 저장"
        )
        for control in (self.win.capture_btn, self.win.bottom_buttons["capture"]):
            control.setProperty("sourceTip", tip)
            control.setToolTip(self.win.ui(tip))

    def set_copy_screenshots(self, enabled):
        self.copy_screenshots = enabled
        self.sync_capture_tip()
        self.win.settings.setValue("copyScreenshots", enabled)
        self.win.settings.sync()
        if self.win.settings.status() == QSettings.Status.AccessError:
            self.win.toast("캡처 복사 설정을 저장하지 못했습니다.")

    def custom_folder(self):
        value = self.win.settings.value("captureFolder")
        if isinstance(value, str) and Path(value).is_absolute():
            return Path(value)
        return None

    def save_folder(self, action):
        suffix = ".png" if action == "png" else ".mp4"
        return self.custom_folder() or self.local_folders.get(suffix) or folder_for(action)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self.win, self.win.ui("캡처 및 녹화 저장 폴더 선택"), str(self.custom_folder() or Path.home())
        )
        if folder:
            self.set_folder(Path(folder))

    def set_folder(self, folder):
        settings = self.win.settings
        if folder is None:
            settings.remove("captureFolder")
        else:
            settings.setValue("captureFolder", str(folder))
        settings.sync()
        self.local_folders.clear()
        self.folder_changed = True
        if settings.status() == QSettings.Status.AccessError:
            self.win.toast("저장 폴더 설정을 유지할 수 없습니다.")
        elif self.state.recording:
            self.win.toast("진행 중인 녹화는 이전 폴더에 저장됩니다.")
        elif folder is None:
            self.win.toast("기본 저장 폴더로 되돌렸습니다.")
        else:
            self.win.toast("캡처와 녹화의 저장 폴더를 변경했습니다.")

    def request(self, gen, action, enabled=True):
        if not self.engine.current(gen) or self.win.closing:
            return
        folder = self.save_folder(action) if enabled and action in ("png", "record") else None
        if enabled and action == "png" and self.copy_screenshots:
            # Snapshot the sequence on click, before waiting for the phone or decoding the image.
            try:
                sequence = winclip.GetClipboardSequenceNumber()
            except winclip.error:
                sequence = 0
            target = (int(self.win.winId()), sequence)
            self.engine.media_request(gen, action, enabled, folder, self.options, clipboard=target)
            return
        self.engine.media_request(gen, action, enabled, folder, self.options)
        if enabled and action == "record":
            self.win.toast(PRIVACY)

    def add_capture(self, menu):
        ui, gen, state = self.win.ui, self.engine.generation, self.state
        available = not self.engine.paused and not self.engine.can_wake()
        menu.addAction(ui("화면 캡처"), lambda: self.request(gen, "png")).setEnabled(available)
        menu.addAction(
            ui("녹화 중지 및 저장" if state.recording else "화면 녹화 시작"),
            lambda: self.request(gen, "record", not state.recording),
        ).setEnabled(available)
        check(
            menu, ui("iPhone 재생 오디오"), state.sound != "off", lambda on: self.request(gen, "audio", on)
        ).setEnabled(available)

    def open_folder(self, path):
        try:
            if (
                not path.exists()
                and not self.custom_folder()
                and path in (folder_for("png"), folder_for("record"))
            ):
                path.mkdir(parents=True, exist_ok=True)
            if path.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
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

    def side_button(self, gen, name, *, probe=False):
        w, e = self.win, self.engine
        if (
            not e.current(gen)
            or e.view_only
            or not e.running
            or w.state != "live"
            or w.isMinimized()
            or w.view.pressed
            or w.closing
        ):
            return
        if name == "wake":
            if not e.can_wake():
                # The shortcut can ask for a fresh reading even if the display
                # monitor missed sleep. Do not clear an active text editor.
                if probe:
                    e.send("wake")
                return
        elif e.paused or e.can_wake():
            return
        if name in ("lock", "wake"):
            w.pc.reset()
            w.hide_editor()
        e.send(name)

    def add_buttons(self, menu):
        ui, gen = self.win.ui, self.engine.generation
        for key, text in (
            ("volume_up", "iPhone 음량 높이기"),
            ("volume_down", "iPhone 음량 낮추기"),
            ("siri", "Siri 호출"),
            ("lock", "iPhone 잠그기"),
        ):
            menu.addAction(ui(text), lambda checked=False, name=key: self.side_button(gen, name))

    def add_connection_settings(self, settings, live):
        ui, gen = self.win.ui, self.engine.generation
        check(settings, ui("같은 iPhone에 자동 재연결"), self.engine.auto_reconnect, self.reconnect)
        if live:
            check(
                settings,
                ui("중단 시 대체 화면 허용"),
                self.engine.allow_stills,
                lambda on: self.stills(gen, on),
            )

    def add_capture_settings(self, settings, live):
        ui = self.win.ui
        box = settings.addMenu(ui("캡처 및 녹화"))
        check(box, ui("캡처 시 클립보드에 복사"), self.copy_screenshots, self.set_copy_screenshots)
        box.addSeparator()
        photo, video = self.save_folder("png"), self.save_folder("record")
        local = capture_folder(existing=True)
        if photo == video:
            if photo != local:
                box.addAction(ui("저장 폴더 열기"), lambda: self.open_folder(photo))
        else:
            if photo != local:
                box.addAction(ui("캡처 폴더 열기"), lambda: self.open_folder(photo))
            if video != local:
                box.addAction(ui("녹화 폴더 열기"), lambda: self.open_folder(video))
        if local:
            box.addAction(ui("Captures 폴더 열기"), lambda: self.open_folder(local))
        box.addAction(ui("저장 폴더 변경…"), self.choose_folder)
        if self.custom_folder():
            box.addAction(ui("기본 폴더로 되돌리기"), lambda: self.set_folder(None))
        if live and not self.engine.paused:
            box.addSeparator()
            for key, text in (
                ("touches", "터치와 드래그 표시"),
                ("metrics", "FPS와 디코딩 시간 표시"),
                ("report", "진단 ZIP 함께 저장"),
            ):
                check(
                    box,
                    ui(text),
                    getattr(self.options, key),
                    lambda on, name=key: self.toggle_option(name, on),
                ).setEnabled(not self.state.recording)
