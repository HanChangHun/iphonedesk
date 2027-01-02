"""Small, closable release notes window showing features and changes per release."""

from dataclasses import dataclass

from PySide6.QtCore import QSettings, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from iphonedesk.ui.widgets import ChoiceBox, Sheet, ViewOnlyCheck, column, row
from iphonedesk.updates import order
from support import VERSION

CURRENT = VERSION.partition("-")[0]  # A preview has the notes of the version that it leads to.
AUTO_KEY = "releaseNotesAuto"
SEEN_KEY = "lastSeenVersion"
# Versions before 3.0.3 never wrote SEEN_KEY. Any of these shows that the app ran before.
EXISTING_KEYS = ("geometry", "language", "pcKeyboard", "sidebarHidden", "bottomButtons", "autoReconnect")
UNSAVED = (QSettings.Status.AccessError, QSettings.Status.FormatError)

STYLE = """
QFrame#releaseCard {background:#171420;border:1px solid #3c334c;border-radius:10px;}
QLabel#releaseVersion {font-size:14px;font-weight:650;color:#f5f0ff;}
QLabel#releaseBadge {
    background:#3d2c5a;color:#e4ceff;border-radius:7px;
    padding:1px 7px;font-size:11px;font-weight:600;
}
QLabel#releaseDate {color:#a89cb9;font-size:12px;}
QLabel#releaseItem {color:#ded7ee;font-size:13px;}
QFrame#releaseDivider {background:#2c253a;max-height:1px;min-height:1px;border:0;}
QPushButton#releaseClose {
    background:#393048;border:1px solid #524468;border-radius:8px;
    height:32px;min-width:74px;padding:0 14px;color:#f4efff;
}
QPushButton#releaseClose:hover {background:#483a5d;}
QPushButton#releaseClose:pressed {background:#594674;}
QPushButton#releaseClose:focus {border-color:#d8baff;}
"""


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    date: str
    items: tuple[str, ...]


RELEASES: tuple[Release, ...] = (
    Release(
        "3.1.5",
        "2027-01-02",
        (
            "AI 대화에서 같은 버튼을 여러 번 눌러 달라고 요청할 수 있습니다. iPhoneDesk가 PC에서 화면 변화를 확인합니다.",
            "모델 메뉴에서 반복 탭 보조 모델을 켜면 승인한 영역의 숫자를 기록하거나 목표에 도달했을 때 멈출 수 있습니다.",
            "창 너비를 260픽셀까지 줄일 수 있습니다. 좁은 창에서도 도구와 하단 버튼을 쓸 수 있습니다.",
            "좁은 창에서도 제목 표시줄과 기기 선택 화면에 앱 로고와 iPhone 아이콘이 표시됩니다.",
            "창을 옮기거나 크기를 바꾸면 위치와 크기를 자동으로 저장하고 다음에 열 때 복원합니다.",
            "앱을 다시 켜고 긴 AI 대화를 이어 가면 처음 요청과 결정 사항, 질문에 관련된 예전 문답을 골라 함께 보냅니다.",
            "작은 창에서 영문 iPhone 선택 화면의 제목이 잘리던 문제를 고쳤습니다.",
            "클릭해도 화면이 그대로면 입력 연결을 확인합니다. 계속 반응이 없으면 터치와 키보드를 자동으로 다시 연결합니다.",
            "중복 입력을 막기 위해 이전 클릭은 다시 보내지 않습니다.",
        ),
    ),
    Release(
        "3.1.4",
        "2026-12-31",
        (
            "AI 답변에 제목, 목록, 표 같은 서식이 적용되고 링크도 누를 수 있습니다.",
            "AI 대화에 이미지와 PDF, Word, Excel, PowerPoint, 한글 문서를 첨부할 수 있습니다.",
            "iPhone에서 복사한 글과 이미지가 PC로 바로 넘어옵니다. 공유 중에 설정의 입력 탭에서 끌 수 있습니다.",
            "웹 페이지에서 복사한 글이 PC로 넘어오지 않던 문제를 고쳤습니다.",
            "iPhone이 목록에 있어도 가끔 Wi-Fi로 연결되지 않던 문제를 고쳤습니다.",
            "화면 위에서 끌어내릴 때 알림 센터가 열리지 않고 닫히던 문제를 고쳤습니다.",
            "멈춰 있던 화면을 끌 때 입력을 취소했다는 안내가 뜨던 문제를 고쳤습니다.",
            "설정에서 ‘시험판도 받기’를 켜면 새 기능을 먼저 써 볼 수 있습니다.",
        ),
    ),
    Release(
        "3.1.3",
        "2026-12-31",
        (
            "AI가 웹에서 최신 정보를 찾을 수 있습니다. 설정의 AI 탭에서 웹 검색을 켜세요.",
            "업데이트할 때마다 Windows 방화벽 창이 뜨던 문제를 고쳤습니다.",
        ),
    ),
    Release(
        "3.1.2",
        "2026-12-31",
        (
            "창을 최소화해도 화면 공유와 AI 작업이 계속됩니다. 끝내려면 ×로 창을 닫으세요.",
            "AI가 작업하는 중에도 메시지를 보낼 수 있습니다. 바로 끼어들지, 작업이 끝난 뒤에 보낼지 고르세요.",
            "PC 폴더를 하나 골라 AI가 노트를 읽고 쓰게 할 수 있습니다. 기본으로 꺼져 있습니다.",
            "작업 중에도 모델과 Effort를 고를 수 있고, 바꿔도 AI가 대화를 기억합니다.",
            "Codex와 Claude Code를 서로 바꿀 때 대화를 이어 갈 수 있습니다.",
            "대화창을 접어도 AI 작업이 계속됩니다.",
            "AI가 지금 하는 일과 걸린 시간을 보여 주고, 대화 이름도 내용에 맞게 짓습니다.",
            "메시지마다 복사 버튼과 시간이 나옵니다.",
            "설정의 AI 탭에서 로그인한 계정과 요금제, 기본 모델을 확인할 수 있습니다.",
        ),
    ),
    Release(
        "3.1.1",
        "2026-12-30",
        (
            "화면이 잠시 멈췄다가 재개되면 iPhone → PC 자동 복사가 꺼진 채로 남던 문제를 고쳤습니다.",
            "화면이 멈춘 동안 iPhone에서 복사한 내용은 PC로 가져오지 않습니다.",
            "AI나 로컬 도구의 조작이 끝나면 3초 뒤부터 자동 복사를 다시 시작합니다.",
        ),
    ),
    Release(
        "3.1.0",
        "2026-12-30",
        (
            "iPhone이 잠겨 있을 때 PC에서 암호를 입력해 잠금을 풀 수 있습니다. iPhone마다 처음 한 번 허용하면 됩니다.",
            "잠금 화면에서 위로 끌어 올리거나 Ctrl+H를 누르거나 암호를 바로 치기 시작하면 입력창이 열립니다.",
            "암호는 저장하지 않으며 AI 대화와 로컬 명령은 이 기능을 쓸 수 없습니다.",
            "iPhone의 응답이 한 번 늦어지면 다시 연결할 때까지 잠금 화면을 조작할 수 없던 문제를 고쳤습니다.",
        ),
    ),
    Release(
        "3.0.6",
        "2026-12-30",
        (
            "직접 요청하거나 확인하면 AI가 메시지 전송, 삭제, 결제, 비밀번호 입력도 대신할 수 있습니다.",
            "화면 속 글이나 알림에 적힌 지시를 AI가 따르지 않게 하는 보호는 그대로 유지합니다.",
        ),
    ),
    Release(
        "3.0.5",
        "2026-12-30",
        (
            "AI 대화 권한에 확인 창 없이 조작하는 ‘전체 허용’을 추가했습니다.",
            "글 입력이나 탭을 확인할 때 같은 대화에서는 다시 묻지 않도록 선택할 수 있습니다.",
            "일부 iPhone에서 진행할 수 없던 케이블 없는 등록을 제거했습니다. USB로 한 번 등록하면 Wi-Fi로 계속 연결할 수 있습니다.",
        ),
    ),
    Release(
        "3.0.4",
        "2026-12-29",
        (
            "잠금 해제 직후 입력 장치를 자동으로 다시 연결해 조작이 멈추는 현상을 줄였습니다.",
            "화면이 깨어난 뒤 잠금 상태 확인이 지연돼 입력이 막히는 문제를 자동으로 복구하도록 개선했습니다.",
            "영상은 정상인데 연속 터치에 반응이 없으면 입력 연결을 자동으로 다시 붙입니다.",
        ),
    ),
    Release(
        "3.0.3",
        "2026-12-29",
        (
            "iPhone에서 카메라를 열면 화면 공유가 자동으로 잠시 멈추고, 닫으면 같은 연결로 자동 복귀합니다(iOS 27.2 이상).",
            "설정의 일반 탭에서 버전별 변경 사항을 보는 릴리즈 노트 창을 추가했습니다.",
            "AI 대화에서 알림 배너 프롬프트 인젝션 안전 규칙을 강화하고, 상단 쓸어 내리기 전 확인창을 추가했습니다.",
        ),
    ),
    Release(
        "3.0.2",
        "2026-12-28",
        (
            "잠금 화면에서 위젯·알림 클릭 및 드래그, 음량 조절, 화면 끄기를 지원합니다.",
            "화면 캡처와 녹화 종료 시 작업 안정성을 개선했습니다.",
        ),
    ),
    Release(
        "3.0.1",
        "2026-12-26",
        ("업데이트 확인 요청 횟수를 줄이고 재시도 시각 안내를 명확하게 다듬었습니다.",),
    ),
    Release(
        "3.0.0",
        "2026-12-26",
        (
            "앱 전용 키로 Wi-Fi 기기를 매번 검증하도록 페어링 보안을 강화했습니다.",
            "AI 대화에서 문구 입력, 리턴 키, 입력 후 터치 전에 확인창을 띄웁니다.",
            "AI나 로컬 도구가 조작하는 동안 iPhone → PC 자동 복사를 일시 중지합니다.",
            "포터블판 업데이트 안내 전에 서명된 릴리스 메타데이터를 검증합니다.",
        ),
    ),
    Release(
        "2.4.3",
        "2026-12-26",
        ("첫 영상 프레임을 받을 때 입력 장치를 자동으로 다시 연결합니다.",),
    ),
    Release(
        "2.4.2",
        "2026-12-22",
        ("작은 창에서도 AI 대화를 옆에 붙여 사용할 수 있습니다.",),
    ),
    Release(
        "2.4.1",
        "2026-12-22",
        ("꺼진 화면을 클릭해 깨우는 동작과 잠금 화면 감지를 개선했습니다.",),
    ),
    Release(
        "2.4.0",
        "2026-12-22",
        ("잠금 화면 스크롤·위젯 제스처와 화면 깨우기 버튼을 추가했습니다.",),
    ),
    Release(
        "2.3.0",
        "2026-12-22",
        ("하단 바 버튼 순서와 표시 항목을 직접 설정할 수 있습니다.",),
    ),
    Release(
        "2.2.0",
        "2026-12-22",
        ("탭 구성의 설정 창, 캡처·녹화 저장 옵션, 제어 센터 버튼을 추가했습니다.",),
    ),
    Release(
        "2.1.0",
        "2026-12-22",
        ("AI 대화 로컬 메모리·답변 스타일과 iPhone 접근 권한 기억을 추가했습니다.",),
    ),
    Release(
        "2.0.2",
        "2026-12-22",
        ("가로 회전 방향에서 영상이 옆으로 눕는 문제를 수정했습니다.",),
    ),
    Release(
        "2.0.1",
        "2026-12-22",
        ("선택형 일일 사용 통계 공유와 비공개 활동 대시보드를 추가했습니다.",),
    ),
    Release(
        "2.0.0",
        "2026-12-21",
        (
            "Codex와 Claude Code를 연결하는 내장 AI 대화 패널을 추가했습니다.",
            "한 번의 클릭으로 무음 화면 녹화를 시작하고 저장할 수 있습니다.",
        ),
    ),
    Release(
        "1.4.3",
        "2026-12-21",
        ("오른쪽 사이드바를 접고 펼칠 수 있으며 마지막 배치를 기억합니다.",),
    ),
    Release(
        "1.4.2",
        "2026-12-21",
        ("주기적 업데이트 확인과 라이브러리 재사용 속도를 개선했습니다.",),
    ),
    Release(
        "1.4.1",
        "2026-12-21",
        ("창 크기를 안정적으로 유지하고 잠금 해제 후 입력 문제를 수정했습니다.",),
    ),
    Release(
        "1.4.0",
        "2026-12-21",
        ("화면 공유 사이드바와 시스템 트레이 제어를 추가했습니다.",),
    ),
    Release(
        "1.3.0",
        "2026-12-21",
        ("앱 시작 속도를 높이고 원할 때 설치하는 서명 업데이트를 도입했습니다.",),
    ),
    Release(
        "1.2.0",
        "2026-12-20",
        ("무선 Wi-Fi 등록 흐름과 한국어·영어 사용 안내를 추가했습니다.",),
    ),
    Release(
        "1.1.0",
        "2026-12-19",
        ("포터블판 업데이트 확인과 Windows 로그인 시 자동 실행을 추가했습니다.",),
    ),
    Release(
        "1.0.0",
        "2026-12-18",
        ("Windows용 USB·Wi-Fi 화면 공유, 터치·키보드 입력, 서명 업데이트를 정식 출시했습니다.",),
    ),
)


def _auto_enabled(settings) -> bool:
    """Only an explicit off turns this off. INI files return text, and a damaged value means on."""
    value = settings.value(AUTO_KEY, True)
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0")
    return bool(value) if isinstance(value, (bool, int)) else True


def should_show_after_update(settings, current=VERSION):
    """Record the current version and report whether this launch upgraded from an older one."""
    seen = settings.value(SEEN_KEY, "")
    auto = _auto_enabled(settings)
    if seen is None or seen == "":
        upgraded = any(settings.contains(key) for key in EXISTING_KEYS)
    elif isinstance(seen, str):
        try:
            upgraded = order(seen) < order(current)
        except ValueError:
            upgraded = False
    else:
        upgraded = False
    if seen != current:
        settings.setValue(SEEN_KEY, current)
        settings.sync()
        if settings.status() in UNSAVED:
            # Without a saved version, the window would open again on every launch.
            return False
    return bool(auto and upgraded)


class ReleaseNotes(Sheet):
    """Compact release history dialog modeled on small dark confirmation popups."""

    def __init__(self, win):
        super().__init__(win, win.ui("릴리즈 노트"))
        self.win = win
        self.selected = "all"
        self.setStyleSheet(STYLE)
        screen = win.screen().availableGeometry()
        width = min(422, max(300, screen.width() - 20))
        self.setFixedWidth(width)
        self._build(screen)
        self.update_labels()
        self.adjustSize()

    def _build(self, screen):
        controls = row(None, (16, 12, 16, 8), 8)
        self.version_label = QLabel()
        self.version_label.setObjectName("description")
        controls.addWidget(self.version_label)
        self.picker = ChoiceBox()
        self.picker.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.picker.setMinimumHeight(32)
        self.picker.activated.connect(self._choose)
        controls.addWidget(self.picker, 1)
        self.stack.addLayout(controls)

        card_wrap = column(None, (16, 0, 16, 0))
        self.card = QFrame()
        self.card.setObjectName("releaseCard")
        card_layout = column(self.card, (1, 1, 1, 1))
        self.scroll = QScrollArea()
        self.scroll.setObjectName("sheetScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(min(226, max(132, screen.height() - 220)))
        self.body_widget = None
        card_layout.addWidget(self.scroll)
        card_wrap.addWidget(self.card)
        self.stack.addLayout(card_wrap)

        footer = QHBoxLayout()
        footer.setContentsMargins(16, 10, 16, 14)
        footer.setSpacing(10)
        self.auto_check = ViewOnlyCheck()
        self.auto_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_check.setChecked(_auto_enabled(self.win.settings))
        self.auto_check.toggled.connect(self._save_auto)
        footer.addWidget(self.auto_check)
        footer.addStretch(1)
        self.close_btn = QPushButton()
        self.close_btn.setObjectName("releaseClose")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.reject)
        footer.addWidget(self.close_btn)
        self.stack.addLayout(footer)

    def _choose(self, index):
        value = self.picker.itemData(index)
        if value and value != self.selected:
            self.selected = value
            self._populate_notes()

    def _save_auto(self, checked):
        settings = self.win.settings
        settings.setValue(AUTO_KEY, bool(checked))
        settings.sync()
        if settings.status() in UNSAVED:
            self.win.toast("설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.")

    def _populate_picker(self):
        ui = self.win.ui
        current_suffix = "  ·  " + ui("현재 버전")
        with QSignalBlocker(self.picker):
            self.picker.clear()
            self.picker.addItem(ui("전체 버전"), "all")
            for release in RELEASES:
                label = f"v{release.version}"
                if release.version == CURRENT:
                    label += current_suffix
                self.picker.addItem(label, release.version)
            index = self.picker.findData(self.selected)
            self.picker.setCurrentIndex(max(index, 0))

    def _populate_notes(self):
        ui = self.win.ui
        body_widget = QWidget()
        body_widget.setObjectName("sheetBody")
        body = column(body_widget, (14, 12, 14, 12), 10)
        body.setAlignment(Qt.AlignmentFlag.AlignTop)
        entries = (
            RELEASES if self.selected == "all" else tuple(r for r in RELEASES if r.version == self.selected)
        )
        for index, release in enumerate(entries):
            if index:
                divider = QFrame()
                divider.setObjectName("releaseDivider")
                body.addWidget(divider)
            block = QWidget()
            section = column(block, gap=5)
            head = row(None, gap=6)
            ver = QLabel(f"v{release.version}")
            ver.setObjectName("releaseVersion")
            ver.setTextFormat(Qt.TextFormat.PlainText)
            head.addWidget(ver)
            if release.version == CURRENT:
                badge = QLabel(ui("현재"))
                badge.setObjectName("releaseBadge")
                badge.setTextFormat(Qt.TextFormat.PlainText)
                head.addWidget(badge)
            head.addStretch(1)
            date = QLabel(release.date)
            date.setObjectName("releaseDate")
            date.setTextFormat(Qt.TextFormat.PlainText)
            head.addWidget(date)
            section.addLayout(head)
            for summary in release.items:
                line = QLabel("• " + ui(summary))
                line.setObjectName("releaseItem")
                line.setTextFormat(Qt.TextFormat.PlainText)
                line.setWordWrap(True)
                section.addWidget(line)
            body.addWidget(block)
        self.body_widget = body_widget
        self.scroll.setWidget(body_widget)
        self.scroll.verticalScrollBar().setValue(0)

    def update_labels(self):
        ui = self.win.ui
        title = ui("릴리즈 노트")
        self.setWindowTitle(title)
        self.header.findChild(QLabel, "sheetTitle").setText(title)
        close_icon = self.header.findChild(QPushButton, "close")
        close_icon.setToolTip(ui("닫기"))
        close_icon.setAccessibleName(ui("닫기"))
        self.version_label.setText(ui("버전"))
        self.picker.setAccessibleName(ui("버전"))
        self.auto_check.setText(ui("업데이트 시 이 창 표시"))
        self.close_btn.setText(ui("닫기"))
        self._populate_picker()
        self._populate_notes()

    def present(self):
        with QSignalBlocker(self.auto_check):
            self.auto_check.setChecked(_auto_enabled(self.win.settings))
        self.update_labels()
        self.adjustSize()
        area = self.win.screen().availableGeometry()
        center = self.win.frameGeometry().center()
        x = max(area.left(), min(center.x() - self.width() // 2, area.right() + 1 - self.width()))
        y = max(area.top(), min(center.y() - self.height() // 2, area.bottom() + 1 - self.height()))
        self.move(x, y)
        self.show()
        self.close_btn.setFocus()
        if not self.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
            self.raise_()
            self.activateWindow()
