"""Review a local text snapshot or consent separately to daily activity counts."""

import re
import tempfile
import time
from pathlib import Path
from stat import S_ISREG
from uuid import uuid4

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from iphonedesk.metrics import ActiveDays, Sharing, utc_day
from iphonedesk.ui.widgets import DeskDialog
from support import EDITION

CONSENT = "activityResumeV4/" + EDITION
PROMPTED = "activityPrompted/" + EDITION
BUG_FORM = "https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml"


def _resume_file(token):
    # An empty, single-use file independent of the INI. Losing the temp file turns sharing off.
    return Path(tempfile.gettempdir()) / f"iPhoneDesk-activity-{token}.once"


def _consume(grant):
    """Consume once even when the profile is read-only. Never trust a path from the INI."""
    if not isinstance(grant, list) or len(grant) != 2:
        return None
    scope, token = grant
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{32}", token):
        return None
    try:
        marker = _resume_file(token)
        info = marker.lstat()
        if not S_ISREG(info.st_mode) or info.st_size:
            return None
        marker.unlink()
    except OSError:
        return None
    return scope


class Activity(QObject):
    """Sample only visible, healthy video after opt-in. Never inspect a frame or an input."""

    def __init__(self, win, local_port):
        super().__init__(win)
        self.win = win
        self.sharing = Sharing(local_port=local_port)
        self.key = ("trialActivityV1/" if local_port else "activityV1/") + EDITION
        self.history = None
        self.prompt = None
        self.offer_timer = None
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        win.engine.video_changed.connect(self.interrupt)
        if self.sharing.scope and not local_port:
            grant = win.settings.value(CONSENT, "")
            if grant:
                # Consume both independently. A failed INI write must not re-arm a later launch.
                scope = _consume(grant)
                win.settings.remove(CONSENT)
                if self.sync_settings() and scope == self.sharing.scope:
                    self.start()
            if not win.settings.contains(PROMPTED):
                self.offer_timer = QTimer(self)
                self.offer_timer.setInterval(1000)
                self.offer_timer.timeout.connect(self.offer)
                win.engine.status.connect(self.connection_changed)

    @Slot(int, str, str)
    def connection_changed(self, generation, state, _message):
        if self.offer_timer is None or generation != self.win.engine.generation:
            return
        if state == "live" and not self.win.closing and self.sharing.permission is None:
            self.offer_timer.start()
        else:
            self.offer_timer.stop()

    def offer(self):
        win = self.win
        if self.offer_timer is None or not self.offer_timer.isActive():
            return
        if win.closing or win.state != "live" or self.sharing.permission is not None:
            self.offer_timer.stop()
            return
        # Wait for a displayed, unlocked frame and keep other dialogs and input uninterrupted.
        if (
            not win.wts
            or not win.isActiveWindow()
            or QApplication.activeModalWidget() is not None
            or QApplication.activePopupWidget() is not None
            or QApplication.mouseButtons()
            or win.view.history is None
        ):
            return
        view = self.view()
        if view is not None:
            self.toggle(True, live_view=view)

    def mark_prompted(self):
        # A manual decision also suppresses the invitation. This flag can never grant consent.
        if self.offer_timer is not None:
            self.offer_timer.stop()
            self.offer_timer.deleteLater()
            self.offer_timer = None
            self.win.settings.setValue(PROMPTED, True)

    def start(self):
        settings = self.win.settings
        saved = settings.value(self.key, "")
        if not self.sharing.scope or settings.status() != QSettings.Status.NoError:
            return
        self.history = ActiveDays(utc_day(), saved)
        self.sharing.enable(True)
        self.timer.start()

    def stop(self):
        self.sharing.enable(False)
        self.timer.stop()
        self.history = None
        if self.prompt is not None:
            self.prompt.reject()
            self.prompt = None

    def close(self):
        if self.offer_timer is not None:
            self.offer_timer.stop()
        if self.history is None:
            self.stop()
            return
        grant = None
        if not self.sharing.local_port and self.sharing.permission is not None:
            token = uuid4().hex
            try:
                _resume_file(token).touch(exist_ok=False)
            except OSError:
                # No one-use marker, no automatic sharing on restart.
                self.win.settings.remove(CONSENT)
            else:
                grant = [self.sharing.scope, token]
                self.win.settings.setValue(CONSENT, grant)
        if not self.save_progress() and grant:
            _consume(grant)
        self.stop()

    @Slot()
    def interrupt(self):
        if self.history is not None:
            self.history.previous = None

    def view(self):
        win, engine = self.win, self.win.engine
        if win.closing or win.state != "live" or not win.isVisible() or win.isMinimized() or engine.minimized:
            return None
        media = engine.media
        if media is None or not media.ready() or media is not engine.media:
            return None
        # Changing sessions or locking between ticks breaks the interval.
        return media.gen, media.mirror.cover.revision

    def tick(self):
        self.observe(utc_day(), time.monotonic_ns() // 1_000_000)

    def observe(self, today, now_ms):
        history = self.history
        permission = self.sharing.permission
        if history is None or permission is None or (history.day == today and history.days & 1):
            return
        checkpoint = history.day, history.elapsed // 30000
        regular = history.sample(today, now_ms, self.view())
        if regular is None and checkpoint == (history.day, history.elapsed // 30000):
            return
        # Save the daily marker before sending. A restart or lost response must not repeat it.
        if self.save_progress() and regular is not None:
            self.sharing.submit(permission, regular)

    def save_progress(self):
        if self.history.elapsed or self.history.days:
            self.win.settings.setValue(self.key, self.history.saved())
        else:
            self.win.settings.remove(self.key)
        return self.sync_settings()

    def sync_settings(self):
        settings = self.win.settings
        settings.sync()
        if settings.status() == QSettings.Status.NoError:
            return True
        self.stop()
        if not self.sharing.local_port:
            settings.remove(CONSENT)
        self.win.toast("설정을 저장하지 못했습니다. 통계 공유를 중지했습니다.")
        return False

    def toggle(self, enabled, *, live_view=None):
        win, sharing = self.win, self.sharing
        if not sharing.scope or win.closing:
            return
        if not enabled:
            self.stop()
            self.mark_prompted()
            win.settings.remove(self.key)
            if not sharing.local_port:
                win.settings.remove(CONSENT)
            self.sync_settings()
            return
        if self.prompt is not None or sharing.permission is not None or not win.require_session_monitor():
            return
        if self.offer_timer is not None:
            self.mark_prompted()
            if not self.sync_settings():
                return
        local = bool(sharing.local_port)
        session = win.session_change
        media = win.engine.media
        self.prompt = prompt = DeskDialog(
            win,
            "사용 통계 공유",
            [
                "이 PC에서만 사용 통계를 집계할까요?"
                if local
                else "iPhoneDesk 개선을 위해 사용 통계를 공유하시겠어요?",
                "화면, 입력 내용, 기기 식별자는 포함되지 않습니다. 동의하지 않아도 모든 기능을 쓸 수 있습니다."
                if local
                else "앱 버전과 사용 빈도만 보냅니다. 화면, 입력 내용, 기기 식별자는 보내지 않습니다. "
                "동의하지 않아도 모든 기능을 쓸 수 있습니다.",
            ],
            details=[
                "iPhone 화면이 5분 이상 표시된 날만 한 번 집계합니다(UTC 기준).",
                "앱 버전과 최근 7일 중 3일 이상 이 기준을 채웠는지만 보냅니다. 클립보드와 진단 요약은 제외합니다.",
                "이 PC의 시험용 수신기로만 보냅니다." if local else "전송 주소",
                sharing.scope,
                "앱을 종료하면 집계가 멈추고 동의가 만료됩니다. 집계 파일은 직접 삭제할 수 있습니다."
                if local
                else "Cloudflare가 요청을 처리하며 서버는 접속 IP 주소를 볼 수 있습니다. "
                "일별 합계만 30일간 보관합니다. Cloudflare 무료 요금제에서는 삭제한 합계가 백업에 최대 7일간 남을 수 있습니다.",
                "오늘의 누적 시간과 최근 7일의 사용 여부는 이 PC에만 저장합니다. 연결 설정에서 공유를 끄면 지워집니다.",
            ],
            decline="동의 안함",
            accept="동의함",
        )
        try:
            if (
                prompt.exec() != QDialog.DialogCode.Accepted
                or self.prompt is not prompt
                or win.closing
                or not win.wts
                or session != win.session_change
                or (live_view is not None and (media is not win.engine.media or live_view != self.view()))
            ):
                return
        finally:
            self.prompt = None
            prompt.deleteLater()
        if not sharing.local_port:
            # A different receiver or consent version cannot inherit the previous history.
            win.settings.remove(self.key)
            win.settings.remove(CONSENT)
        if self.sync_settings():
            self.start()


class ReportPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        ui = win.ui
        self.text = win.engine.connection_report()
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        preview = QLabel()
        preview.setObjectName("connectionReport")
        preview.setTextFormat(Qt.TextFormat.PlainText)
        preview.setText(self.text)
        preview.setAccessibleName(ui("연결 진단 요약"))
        preview.setWordWrap(True)
        preview.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByKeyboard | Qt.TextInteractionFlag.TextSelectableByMouse
        )
        body.addWidget(preview)
        row = QHBoxLayout()
        body.addLayout(row)
        self.copy = QPushButton(ui("요약 복사"))
        self.bug = QPushButton(ui("GitHub 공개 제보"))
        for button in (self.copy, self.bug):
            button.setAutoDefault(True)
            button.setObjectName("reportAction")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(button)

        def copy():
            QGuiApplication.clipboard().setText(self.text)
            self.copy.setText(ui("복사 완료"))

        def open_form():
            if not QDesktopServices.openUrl(QUrl(BUG_FORM)):
                self.bug.setText(ui("브라우저 열기 실패"))

        self.copy.clicked.connect(copy)
        self.bug.clicked.connect(open_form)


def review(win):
    dialog = DeskDialog(
        win,
        "연결 진단 요약",
        ["자동으로 전송되지 않습니다. 공개 제보에는 영상이나 진단 ZIP을 첨부하지 마세요."],
        extra=ReportPanel(win),
        details=[
            "앱을 연 뒤 기기를 검색하고 직접 연결한 결과입니다. 첫 화면이 나오면 연결 성공으로 셉니다.",
            "요약을 복사한 뒤 필요한 부분만 GitHub에 붙여넣으세요.",
        ],
    )
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()


def add_actions(win, menu):
    sharing = win.activity.sharing
    menu.addSeparator()
    menu.addAction(win.ui("연결 진단 요약…"), lambda: review(win))
    if not sharing.scope:
        menu.addAction(win.ui("사용 통계 공유 꺼짐")).setEnabled(False)
        return
    entry = menu.addAction(win.ui("사용 통계 공유"))
    entry.setCheckable(True)
    entry.setChecked(sharing.permission is not None)

    def change(enabled):
        win.activity.toggle(enabled)
        entry.setChecked(sharing.permission is not None)

    entry.triggered.connect(change)
