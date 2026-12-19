"""Review a local text snapshot or consent separately to future connection counts."""

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from iphonedesk.ui.widgets import DeskDialog
from support import EDITION

CONSENT = "connectionResultsV1/" + EDITION
BUG_FORM = "https://github.com/HanChangHun/iphonedesk/issues/new?template=bug.yml"


def restore(win):
    sharing = win.engine.sharing
    if sharing.scope and not sharing.local_port:
        saved = win.settings.value(CONSENT, "")
        sharing.enable(saved == sharing.scope and win.settings.status() == QSettings.Status.NoError)


def toggle(win, enabled):
    sharing = win.engine.sharing
    if not sharing.scope or win.closing:
        return
    if enabled:
        details = (
            "이 PC에서만 시험합니다. 앱을 닫으면 수신기가 멈추고 동의도 만료됩니다. 집계 파일은 직접 삭제할 수 있습니다."
            if sharing.local_port
            else "일별 합계만 30일간 보관합니다. 언제든 연결 설정에서 끌 수 있습니다. 동의하지 않아도 모든 기능을 쓸 수 있습니다."
        )
        prompt = DeskDialog(
            win,
            "연결 통계 공유",
            [
                "직접 연결을 시도하면 앱 버전, 연결 방식(USB 또는 Wi-Fi), 성공 또는 실패를 아래 서버로 보냅니다.",
                sharing.scope,
                "화면, 입력 내용, 진단 요약, 기기 식별자는 보내지 않습니다. 서버는 통신 중 IP 주소를 볼 수 있습니다.",
                details,
            ],
            accept="동의하고 켜기",
        )
        try:
            if prompt.exec() != QDialog.DialogCode.Accepted or win.closing:
                return
        finally:
            prompt.deleteLater()
        if sharing.local_port:
            sharing.enable(True)
            return
        win.settings.setValue(CONSENT, sharing.scope)
    else:
        sharing.enable(False)
        if sharing.local_port:
            return
        win.settings.remove(CONSENT)
    win.settings.sync()
    if win.settings.status() != QSettings.Status.NoError:
        win.settings.remove(CONSENT)
        sharing.enable(False)
        win.toast("설정을 저장하지 못했습니다. 이번 실행에서는 통계를 보내지 않습니다.")
        return
    if enabled:
        sharing.enable(True)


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
    sharing = win.engine.sharing
    menu.addSeparator()
    menu.addAction(win.ui("연결 진단 요약…"), lambda: review(win))
    if not sharing.scope:
        menu.addAction(win.ui("통계 전송 꺼짐 (서버 미설정)")).setEnabled(False)
        return
    entry = menu.addAction(win.ui("연결 통계 공유"))
    entry.setCheckable(True)
    entry.setChecked(sharing.permission is not None)

    def change(enabled):
        toggle(win, enabled)
        entry.setChecked(sharing.permission is not None)

    entry.triggered.connect(change)
