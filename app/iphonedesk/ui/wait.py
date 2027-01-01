"""Keep the video closed while the iPhone uses its own camera or microphone."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from iphonedesk.engine import STOP_UNCONFIRMED
from iphonedesk.ui.widgets import column, row

TITLES = {
    "busy": "카메라·마이크 사용 중",
    "stopping": "화면 공유 종료 중…",
    "manual": "화면 공유 일시 중지",
    "unconfirmed": "공유 종료를 확인하지 못했습니다",
    "reconnecting": "다시 연결 중…",
}
# Keyed by (Wi-Fi, view only).
WAITING = {
    (False, False): "USB · 자동 재연결 대기",
    (True, False): "Wi-Fi · 자동 재연결 대기",
    (False, True): "USB · 자동 재연결 대기 · 보기 전용",
    (True, True): "Wi-Fi · 자동 재연결 대기 · 보기 전용",
}
ROUTES = {
    (False, False): "USB",
    (True, False): "Wi-Fi",
    (False, True): "USB · 보기 전용",
    (True, True): "Wi-Fi · 보기 전용",
}


class MediaWait(QWidget):
    """As quiet as a sleeping phone: one status, one detail and two choices."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.kind = ""
        self.detail = ""
        self.path = None
        self.setObjectName("mediaWait")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        # Holding focus here keeps a Space typed at the phone from pressing Reconnect.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._build()

    def _build(self):
        body = column(self, (18, 8, 18, 8))
        body.addStretch(1)
        self.title = QLabel()
        self.title.setObjectName("waitTitle")
        self.status = QLabel()
        self.status.setObjectName("details")
        self.status.setWordWrap(True)
        for label in (self.title, self.status):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.title, 0, Qt.AlignmentFlag.AlignHCenter)
        body.addSpacing(8)
        body.addWidget(self.status)
        body.addSpacing(14)
        self.reconnect_btn = QPushButton()
        self.reconnect_btn.setObjectName("waitReconnect")
        self.reconnect_btn.clicked.connect(self.win.reconnect_wait)
        self.choose_btn = QPushButton()
        self.choose_btn.setObjectName("inspect")
        self.choose_btn.clicked.connect(self.win.leave_wait)
        actions = row(None, gap=6)
        actions.addStretch(1)
        for action in (self.reconnect_btn, self.choose_btn):
            action.setFixedHeight(34)
            action.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            actions.addWidget(action)
        actions.addStretch(1)
        body.addLayout(actions)
        body.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 256
        if compact == self.title.wordWrap():
            return
        margin = 8 if compact else 18
        self.layout().setContentsMargins(margin, 8, margin, 8)
        self.title.setWordWrap(compact)
        alignment = Qt.AlignmentFlag(0) if compact else Qt.AlignmentFlag.AlignHCenter
        self.layout().setAlignment(self.title, alignment)
        self.reconnect_btn.setStyleSheet("padding:0 9px;" if compact else "")

    def present(self, kind, path, detail=""):
        """Show one state. A detail, such as an error, replaces the connection route."""
        self.kind, self.path, self.detail = kind, path, detail
        enabled = kind in ("busy", "manual", "unconfirmed")
        if not enabled and self.win.focusWidget() is self.reconnect_btn:
            # Otherwise Qt hands the focus, and the next Space, to the other button.
            self.setFocus()
        self.reconnect_btn.setEnabled(enabled)
        self.update_labels(self.win.ui)

    def update_labels(self, ui):
        self.reconnect_btn.setText(ui("다시 연결"))
        self.choose_btn.setText(ui("기기 선택"))
        if self.path is None:
            return
        transport, _target, view_only = self.path
        route = (WAITING if self.kind == "busy" else ROUTES)[transport == "wifi", bool(view_only)]
        detail = STOP_UNCONFIRMED if self.kind == "unconfirmed" else self.detail or route
        self.title.setText(ui(TITLES[self.kind]))
        self.status.setText(ui(detail))
        # This widget has the focus, so screen readers announce each change of state.
        self.setAccessibleName(self.title.text())
        self.setAccessibleDescription(self.status.text())
