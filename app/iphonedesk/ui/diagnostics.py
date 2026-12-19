"""Review a local text snapshot or consent separately to daily activity counts."""

import time

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from iphonedesk.metrics import ActiveDays, Sharing, utc_day
from iphonedesk.ui.widgets import DeskDialog
from support import EDITION

CONSENT = "activityResumeV2/" + EDITION
BUG_FORM = "https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml"


class Activity(QObject):
    """Sample only visible, healthy video after opt-in. Never inspect a frame or an input."""

    def __init__(self, win, local_port):
        super().__init__(win)
        self.win = win
        self.sharing = Sharing(local_port=local_port)
        self.key = ("trialActivityV1/" if local_port else "activityV1/") + EDITION
        self.history = None
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        win.engine.video_changed.connect(self.interrupt)
        if self.sharing.scope and not local_port:
            # Consume the previous clean exit's permission before counting. While sharing
            # is active, a failed write during opt-out cannot leave a reusable grant.
            resume = win.settings.value(CONSENT, "")
            if resume:
                win.settings.remove(CONSENT)
                if self.sync_settings() and resume == self.sharing.scope:
                    self.start()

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

    def close(self):
        if self.history is not None:
            if not self.sharing.local_port and self.sharing.permission is not None:
                self.win.settings.setValue(CONSENT, self.sharing.scope)
            self.save_progress()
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
        self.win.toast("설정을 저장하지 못했습니다. 이번 실행에서는 통계를 보내지 않습니다.")
        return False

    def toggle(self, enabled):
        win, sharing = self.win, self.sharing
        if not sharing.scope or win.closing:
            return
        if not enabled:
            self.stop()
            win.settings.remove(self.key)
            if not sharing.local_port:
                win.settings.remove(CONSENT)
            self.sync_settings()
            return
        if sharing.permission is not None:
            return
        details = (
            "이 PC에서만 시험합니다. 앱을 닫으면 수신기가 멈추고 동의도 만료됩니다. 집계 파일은 직접 삭제할 수 있습니다."
            if sharing.local_port
            else "서버는 접속 IP를 볼 수 있으며 일별 합계만 30일간 보관합니다. 동의하지 않아도 모든 기능을 쓸 수 있습니다."
        )
        session = win.session_change
        prompt = DeskDialog(
            win,
            "사용 통계 공유",
            [
                "하루에 iPhone 화면을 5분 이상 표시하면 앱 버전과 최근 7일 중 3일 이상 이 기준을 채웠는지만 하루 한 번 보냅니다. 날짜는 UTC 기준입니다.",
                sharing.scope,
                "화면, 입력, 기기 식별자와 진단 요약은 보내지 않습니다. 오늘의 누적 시간과 최근 7일의 사용 여부는 이 PC에만 저장합니다. 연결 설정에서 공유를 끄면 지웁니다.",
                details,
            ],
            accept="동의하고 켜기",
        )
        try:
            if prompt.exec() != QDialog.DialogCode.Accepted or win.closing or session != win.session_change:
                return
        finally:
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
            button.setAutoDefault(False)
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
        [
            "이번 실행 중 기기 검색 결과와 직접 시도한 연결을 표시합니다. 첫 화면을 받으면 성공으로 셉니다.",
            "요약은 자동으로 보내지 않습니다. 내용을 확인하고 필요한 부분만 제보 양식에 붙여넣으세요. 영상이나 진단 ZIP은 제외하세요.",
        ],
        extra=ReportPanel(win),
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
        menu.addAction(win.ui("통계 전송 꺼짐 (서버 미설정)")).setEnabled(False)
        return
    entry = menu.addAction(win.ui("사용 통계 공유"))
    entry.setCheckable(True)
    entry.setChecked(sharing.permission is not None)

    def change(enabled):
        win.activity.toggle(enabled)
        entry.setChecked(sharing.permission is not None)

    entry.triggered.connect(change)
