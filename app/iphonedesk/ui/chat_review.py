"""One-shot confirmation of sensitive AI chat actions on the mirrored phone."""

import time
from math import ceil

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton

from iphonedesk.commands.chat import review_kind, top_edge_pull
from iphonedesk.ui.widgets import DeskDialog

ALWAYS = {
    "type": "이 대화에서 글 입력 계속 허용",
    "return": "이 대화에서 리턴 키 계속 허용",
    "touch": "이 대화에서 입력 후 탭·쓸기 계속 허용",
    "pull": "이 대화에서 상단 쓸어 내리기 계속 허용",
}


def _preview(text):
    # Qt must not interpret markup, direction overrides or invisible line separators.
    # The exact original text, never this display string, goes to the device.
    return "".join("↵\n" if c == "\n" else c if c.isprintable() else f"⟨U+{ord(c):04X}⟩" for c in text)


def _gesture(screen, view, args):
    """Mark the proposed contact on the local video. No desktop capture or extra screen request."""
    if not screen.history:
        return None
    img, _, _, _, angle = screen.history
    if angle != view.angle or img.isNull():
        return None
    start = args["x"], args["y"]
    end = args.get("to_x", start[0]), args.get("to_y", start[1])
    if any(not (0 <= x < view.width and 0 <= y < view.height) for x, y in (start, end)):
        return None
    oriented = img.transformed(QTransform().rotate(angle)) if angle else img
    image = QPixmap.fromImage(oriented).scaled(
        340, 248, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    points = [
        QPointF((x + 0.5) * image.width() / view.width, (y + 0.5) * image.height() / view.height)
        for x, y in (start, end)
    ]
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if watch := args.get("watch"):
        sx, sy = image.width() / view.width, image.height() / view.height
        region = QRectF(watch["x"] * sx, watch["y"] * sy, watch["width"] * sx, watch["height"] * sy)
        for color, width in (("#21162e", 4), ("#41e8ff", 2)):
            painter.setPen(QPen(QColor(color), width))
            painter.drawRect(region)
    for color, width in (("#21162e", 5), ("#ffdd68", 2)):
        painter.setPen(QPen(QColor(color), width))
        if start != end:
            painter.drawLine(*points)
            painter.drawEllipse(points[1], 3, 3)
        painter.drawEllipse(points[0], 8, 8)
    painter.end()
    label = QLabel()
    label.setPixmap(image)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


class InputReview(DeskDialog):
    remember = False

    @classmethod
    def create(cls, panel, op, args, view):
        ui = panel.ui
        extra = None
        if op == "type":
            title = "이 문구를 iPhone에 입력할까요?"
            accept = "한 번 입력"
            tip = ui(
                "입력 위치와 아래 문구({count}자)를 확인하세요. 요청하지 않은 비밀번호나 인증 코드가 있으면 중단하세요."
            ).format(count=f"{len(args['text']):,}")
            extra = QPlainTextEdit()
            extra.setReadOnly(True)
            extra.setAccessibleName(ui("입력할 문구"))
            preview = _preview(args["text"])
            extra.setPlainText(preview)
            extra.setFixedHeight(88 if len(preview) <= 44 and preview.count("\n") <= 1 else 148)
            extra.setStyleSheet(
                "QPlainTextEdit { background:#15121d; color:#faf7ff; border:1px solid #554669;"
                " border-radius:10px; padding:8px; font-size:14px; }"
            )
        elif op == "button":
            title = "iPhone에서 리턴 키를 누를까요?"
            accept = "한 번 누르기"
            tip = "리턴 키를 누르면 메시지가 전송되거나 양식이 제출될 수 있습니다. 입력한 내용을 확인하세요."
        elif op in ("tap", "swipe", "repeat_tap"):
            if op == "repeat_tap":
                title = "이 위치를 반복해서 탭할까요?"
                tip = ui(
                    "노란 원을 최소 {seconds}초 간격으로 최대 {count}번 탭합니다. "
                    "메시지가 여러 번 전송될 수 있으니 위치와 횟수를 확인하세요."
                ).format(seconds=f"{args['interval_ms'] / 1000:g}", count=args["count"])
                if watch := args.get("watch"):
                    tip += "\n" + ui(
                        "{every}회마다, 마지막 탭 후에도 하늘색 영역을 {model}에 보냅니다."
                    ).format(every=watch["every"], model=panel.client.access.reader_options.model)
                    if "at_least" in watch:
                        tip += " " + ui("{value} 이상이면 멈춥니다.").format(value=watch["at_least"])
                    elif "at_most" in watch:
                        tip += " " + ui("{value} 이하면 멈춥니다.").format(value=watch["at_most"])
                    elif watch["kind"] == "state":
                        tip += " " + ui("광고나 보상 등 다른 상태가 감지되면 멈춥니다.")
                    else:
                        tip += " " + ui("숫자는 마지막에 한꺼번에 읽습니다.")
            elif top_edge_pull(op, args, view):
                if panel.client.access._typed:
                    title = "입력 후 화면 상단에서 아래로 쓸어 내릴까요?"
                    tip = (
                        "노란 원에서 동작을 시작합니다. 메시지가 전송되거나 알림·제어 센터가 열릴 수 있으니 "
                        "위치와 내용을 확인하세요."
                    )
                else:
                    title = "화면 상단에서 아래로 쓸어 내릴까요?"
                    tip = "노란 원에서 동작을 시작합니다. 알림 센터나 제어 센터가 열릴 수 있으니 위치를 확인하세요."
            else:
                title = "입력 후 이 위치를 탭할까요?" if op == "tap" else "입력 후 화면을 쓸어 넘길까요?"
                tip = "노란 원에서 동작을 시작합니다. 메시지가 전송될 수 있으니 위치와 내용을 확인하세요."
            accept = "반복 시작" if op == "repeat_tap" else "한 번 허용"
            extra = _gesture(panel.win.view, view, args)
            if extra is None:
                return None
        else:
            return None
        dialog = cls(panel, title, [tip], accept=accept, decline="작업 중단", extra=extra)
        if op != "repeat_tap":
            dialog._add_always(ui(ALWAYS[review_kind(op, args, view)]))
        if op == "type":
            bar = extra.verticalScrollBar()

            def check_end():
                enabled = bar.value() == bar.maximum()
                dialog.approve.setEnabled(enabled)
                dialog.always.setEnabled(enabled)
                dialog.approve.setText(ui(accept if enabled else "끝까지 확인해 주세요"))

            bar.rangeChanged.connect(check_end)
            bar.valueChanged.connect(check_end)
            check_end()
        return dialog

    def _add_always(self, text):
        self.always = QPushButton(text)
        self.always.setAutoDefault(False)
        self.always.setCursor(Qt.CursorShape.PointingHandCursor)
        self.always.clicked.connect(self._accept_always)
        line = QHBoxLayout()
        line.setContentsMargins(19, 8, 19, 0)
        line.addWidget(self.always)
        self.stack.insertLayout(self.stack.count() - 1, line)

    def _accept_always(self):
        self.remember = True
        self.accept()

    def show_until(self, expires, active):
        self.expires = expires
        self.active = active
        self.remaining = QLabel()
        self.remaining.setObjectName("description")
        self.remaining.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.insertWidget(self.stack.count() - (2 if hasattr(self, "always") else 1), self.remaining)
        if self.refresh():
            self.adjustSize()
            self.open()

    def refresh(self):
        # Reuse the chat panel's access poll. Approval also checks freshness synchronously.
        seconds = ceil(self.expires - time.monotonic())
        if seconds <= 0 or not self.active():
            self.reject()
            return False
        self.remaining.setText(self.parent().ui("{seconds}초 후 자동 중단").format(seconds=seconds))
        return True
