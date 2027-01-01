"""Frameless windows, dialogs and accessible iPhone picker controls."""

import html
from collections import Counter

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from iphonedesk.ui.style import FG, icon


class NavigationButton(QPushButton):
    """Center a full-size target in each slot, letting it shrink only when the row is crowded."""

    def sizeHint(self):
        return QSize(48, 36)


def button(symbol, tip, fn, wide=False, color=FG):
    b = NavigationButton() if wide else QPushButton()
    b.setProperty("sourceTip", tip)
    b.setToolTip(tip)
    b.setAccessibleName(tip.split("  ")[0])
    b.setIcon(icon(symbol, color))
    b.setIconSize(QSize(22, 22) if wide else QSize(19, 19))
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(fn)
    if wide:
        b.setMinimumSize(36, 36)
        b.setMaximumSize(b.sizeHint())
    else:
        b.setFixedSize(34, 32)
    return b


def row(parent, margins=(0, 0, 0, 0), gap=4):
    r = QHBoxLayout(parent)
    r.setContentsMargins(*margins)
    r.setSpacing(gap)
    return r


def column(parent, margins=(0, 0, 0, 0), gap=0):
    c = QVBoxLayout(parent)
    c.setContentsMargins(*margins)
    c.setSpacing(gap)
    return c


class OneLine(QLabel):
    """Shorten to the available width. The full text never widens the window."""

    def __init__(self, text):
        super().__init__()
        self.source = " ".join(text.split())
        self.setObjectName("chatNote")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(self.source)
        self.setToolTip(self.source[:400].replace("<", "‹"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.source, Qt.TextElideMode.ElideRight, self.width()))


class TitleBar(QWidget):
    """A single compact caption row. Windows handles dragging and snapping."""

    def __init__(self, win):
        super().__init__(win)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("caption")
        self.setFixedHeight(44)

    def mousePressEvent(self, ev):
        win = self.window()
        if ev.button() == Qt.MouseButton.RightButton and hasattr(win, "menu"):
            win.menu()
            ev.accept()
            return
        if ev.button() == Qt.MouseButton.LeftButton and not win.isFullScreen() and win.windowHandle():
            win.windowHandle().startSystemMove()
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and hasattr(self.window(), "toggle_maximized"):
            self.window().toggle_maximized()
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)


def sheet_header(dialog, title, ui):
    bar = TitleBar(dialog)
    bar.setObjectName("sheetBar")
    bar.setFixedHeight(48)
    header = row(bar, (16, 6, 8, 6), 9)
    logo = QLabel()
    logo.setPixmap(icon("logo").pixmap(QSize(24, 24)))
    header.addWidget(logo)
    heading = QLabel(title)
    heading.setObjectName("sheetTitle")
    for label in (heading, logo):
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    header.addWidget(heading, 1)
    close = button("close", ui("닫기"), dialog.reject)
    close.setObjectName("close")
    close.setAutoDefault(False)
    header.addWidget(close)
    return bar


class Sheet(QDialog):
    """Use the app palette even when Windows' default dialog background is light."""

    def __init__(self, parent, title):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        hidden = Qt.WidgetAttribute.WA_DontShowOnScreen
        self.setAttribute(hidden, parent.window().testAttribute(hidden))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        sheet = QWidget()
        sheet.setObjectName("sheet")
        column(self).addWidget(sheet)
        self.stack = column(sheet, (1, 1, 1, 1))
        self.header = sheet_header(self, title, parent.ui)
        self.stack.addWidget(self.header)


class DeskDialog(Sheet):
    """A short question or notice. The Enter key never chooses its action."""

    OTHER = 2

    def __init__(
        self,
        parent,
        title,
        paragraphs,
        *,
        device="",
        accept="",
        decline="취소",
        other="",
        destructive=False,
        details=(),
        shortcuts=(),
        address=None,
        saved=False,
        program=None,
        extra=None,
    ):
        ui = parent.ui
        title = ui(title)
        super().__init__(parent, title)
        self.setWindowTitle(title)
        screen = parent.screen().availableGeometry()
        self.setFixedWidth(min(422, max(280, screen.width() - 20)))
        area = self._body(ui, paragraphs, device, shortcuts, address, saved, program, extra)
        self.stack.addWidget(area)
        if details:
            self._add_details(area, ui, details)
        self.stack.addLayout(self._footer(ui, accept, decline, other, address, saved, destructive))
        self._fit_body(area, screen)
        self.adjustSize()

    def ask(self):
        """Show once and return whether the user chose the action."""
        try:
            return self.exec() == QDialog.DialogCode.Accepted
        finally:
            self.deleteLater()

    @staticmethod
    def _paragraph(text):
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)
        label.setWordWrap(True)
        label.setObjectName("description")
        return label

    def _body(self, ui, paragraphs, device, shortcuts, address, saved, program, extra):
        area = QScrollArea(self)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setObjectName("sheetScroll")
        contents = QWidget()
        contents.setObjectName("sheetBody")
        contents.setFixedWidth(self.width() - 12)
        body = column(contents, (19, 16, 9, 10), 11)
        if device:
            name = QLabel()
            name.setObjectName("phoneName")
            name.setTextFormat(Qt.TextFormat.PlainText)
            name.setText(device)
            name.setWordWrap(True)
            name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(name)
        if program is not None:
            # A long path must remain fully inspectable without widening the dialog.
            path = QLineEdit(program)
            path.setReadOnly(True)
            path.setAccessibleName(ui("요청 프로그램"))
            path.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            path.setMinimumHeight(36)
            body.addWidget(path)
        for command, binding in shortcuts:
            line = QHBoxLayout()
            label = QLabel(ui(command))
            label.setWordWrap(True)
            line.addWidget(label, 1)
            key = QLabel(ui(binding))
            key.setObjectName("binding")
            key.setMinimumWidth(key.sizeHint().width())
            line.addWidget(key)
            body.addLayout(line)
        for text in paragraphs:
            body.addWidget(self._paragraph(ui(text)))
        if extra is not None:
            body.addWidget(extra)
        if address is not None:
            self.address = QLineEdit(address)
            self.address.setAccessibleName(ui("iPhone의 IPv4 주소"))
            self.address.setPlaceholderText("IPv4" if saved else "192.168.1.25")
            self.address.setClearButtonEnabled(True)
            self.address.setMinimumHeight(38)
            body.addWidget(self.address)
        area.setWidget(contents)
        return area

    @staticmethod
    def _fit_body(area, screen):
        contents = area.widget()
        body = contents.layout()
        contents.ensurePolished()
        body.activate()
        # Measure wrapped labels at the final width. Only the viewport has a screen-height limit.
        contents.setFixedHeight(max(body.minimumSize().height(), body.totalHeightForWidth(contents.width())))
        area.setFixedHeight(min(contents.height(), max(88, screen.height() - 150)))

    def _add_details(self, area, ui, details):
        body = area.widget().layout()
        toggle = QPushButton(ui("자세히 보기"))
        toggle.setObjectName("detailsToggle")
        toggle.setCheckable(True)
        # Enter should expand a focused disclosure, not activate the dialog's cancel button.
        toggle.setAutoDefault(True)
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setIcon(icon("expand", "#d5baff"))
        toggle.setIconSize(QSize(15, 15))
        body.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
        labels = [self._paragraph(ui(text)) for text in details]
        for label in labels:
            body.addWidget(label)
            label.hide()

        def show_details(expanded):
            toggle.setText(ui("접기" if expanded else "자세히 보기"))
            toggle.setIcon(icon("collapse" if expanded else "expand", "#d5baff"))
            for label in labels:
                label.setVisible(expanded)
            screen = self.screen().availableGeometry()
            self._fit_body(area, screen)
            # Propagate the new scroll height through the sheet before resizing the dialog.
            area.parentWidget().layout().activate()
            self.layout().activate()
            self.adjustSize()
            # A dialog opened near the taskbar must keep both decisions on screen.
            if self.geometry().bottom() > screen.bottom():
                self.move(self.x(), max(screen.top(), screen.bottom() + 1 - self.height()))
            area.ensureWidgetVisible(toggle)

        toggle.toggled.connect(show_details)

    def _footer(self, ui, accept, decline, other, address, saved, destructive):
        footer = QHBoxLayout()
        footer.setContentsMargins(19, 8, 19, 16)
        footer.setSpacing(8)
        footer.addStretch()
        cancel = QPushButton(ui(decline if accept else "확인"))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        if other:
            second = QPushButton(ui(other))
            second.setCursor(Qt.CursorShape.PointingHandCursor)
            second.setAutoDefault(False)
            second.clicked.connect(lambda: self.done(self.OTHER))
            footer.addWidget(second)
        if accept:
            self.approve = QPushButton(ui(accept))
            self.approve.setObjectName("approve")
            self.approve.setProperty("destructive", destructive)
            self.approve.setCursor(Qt.CursorShape.PointingHandCursor)
            self.approve.setAutoDefault(False)
            self.approve.clicked.connect(self.accept)
            footer.addWidget(self.approve)
        if address is None:
            cancel.setDefault(True)
            cancel.setFocus()
        else:
            from iphonedesk.device import wifi_address

            def update_action(value):
                # Clearing requires an explicit click. Enter must never erase the preference.
                removing = saved and not value.strip()
                self.approve.setText(ui("주소 삭제" if removing else accept))
                if self.approve.property("destructive") != removing:
                    self.approve.setProperty("destructive", removing)
                    self.approve.style().unpolish(self.approve)
                    self.approve.style().polish(self.approve)
                self.approve.setEnabled(removing or bool(wifi_address.private_address(value.strip())))

            cancel.setAutoDefault(False)
            self.address.textChanged.connect(update_action)
            update_action(address)
            self.address.setFocus()
            self.address.selectAll()
        return footer


def border_hit(x, y, width, height, edge):
    """WM_NCHITTEST result at the outer resize border, in physical pixels."""
    if not (0 <= x < width and 0 <= y < height):
        return None
    # Extend the diagonal target along both edges, leaving the caption
    # buttons and the rest of the client area available for normal clicks.
    dx, dy = min(x, width - 1 - x), min(y, height - 1 - y)
    reach = 3 * edge
    if min(dx, dy) >= edge and dx + dy >= reach:
        return None
    col = 0 if x < reach else 2 if x >= width - reach else 1
    row_id = 0 if y < reach else 2 if y >= height - reach else 1
    return ((13, 12, 14), (10, None, 11), (16, 15, 17))[row_id][col]


class SetupSteps(QWidget):
    """Offer setup help only before the first phone is known."""

    def __init__(self):
        super().__init__()
        self.setObjectName("intro")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        first = column(self, (14, 14, 14, 14), 12)
        self.steps = []
        for n in range(1, 4):
            step_row = QHBoxLayout()
            step_row.setSpacing(10)
            number = QLabel(str(n))
            number.setObjectName("number")
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            number.setFixedSize(22, 22)
            step_row.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
            label = QLabel()
            label.setObjectName("step")
            label.setWordWrap(True)
            label.setMinimumHeight(22)
            label.setTextFormat(Qt.TextFormat.PlainText)
            step_row.addWidget(label, 1)
            first.addLayout(step_row)
            self.steps.append(label)
        self.usb_help = QLabel()
        self.usb_help.setTextFormat(Qt.TextFormat.RichText)
        self.usb_help.setOpenExternalLinks(True)
        self.usb_help.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.usb_help.setWordWrap(True)
        self.usb_help.setObjectName("step")
        first.addWidget(self.usb_help)

    def update_labels(self, ui):
        # Only the bundled Store URL is a link. All phone-provided text stays plain.
        self.steps[0].setText(ui("잠금을 풀고 USB로 연결하세요."))
        self.steps[1].setText(ui("Apple 기기 앱을 확인하세요."))
        self.steps[2].setText(ui("USB 찾기를 누르세요."))
        self.usb_help.setText(
            '<a style="color:#d9bcff" href="https://apps.microsoft.com/detail/9np83lwlpz9k">'
            + ui("USB 연결용 Apple 기기 설치")
            + "</a>"
        )


class ChoiceBox(QComboBox):
    """Keep the native combo box behavior with a chevron matching the other controls."""

    def __init__(self):
        super().__init__()
        self.chevron = icon("expand", "#d5baff")

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            self.chevron.paint(painter, self.width() - 25, (self.height() - 16) // 2, 16, 16)


class ViewOnlyCheck(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(
            QPen(
                QColor("#321952"),
                2.0,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        option = QStyleOptionButton()
        self.initStyleOption(option)
        indicator = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        p.translate(indicator.topLeft())
        y = indicator.height() / 2
        p.drawLine(QPointF(3.5, y), QPointF(6.5, y + 3))
        p.drawLine(QPointF(6.5, y + 3), QPointF(11.6, y - 3))
        p.end()


class PhoneList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(PhoneDelegate(self))
        self.setMinimumHeight(PhoneDelegate.HEIGHT)
        self.setMaximumHeight(PhoneDelegate.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def update_labels(self, ui):
        for index in range(self.count()):
            item = self.item(index)
            self.describe_phone(item, item.text().splitlines()[0], ui)

    @staticmethod
    def describe_phone(item, name, ui):
        # Translate connection labels only. The name may contain arbitrary user text.
        phone = item.data(Qt.ItemDataRole.UserRole)
        details = ui(phone.details)
        label = name + "  ·  " + details
        item.setText(name + "\n" + details)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, label)
        item.setToolTip(html.escape(label))

    def selected_name(self):
        return self.selectedItems()[0].text().splitlines()[0]

    def populate(self, phones, names, previous, ui):
        """Restore only the previous phone or a single, already approved device."""
        counts = Counter(names)
        pick = -1
        with QSignalBlocker(self):
            self.clear()
            for index, (phone, name) in enumerate(zip(phones, names, strict=True)):
                if counts[name] > 1:
                    name = phone.digest[:4].upper() + "  ·  " + name
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, phone)
                self.describe_phone(item, name, ui)
                self.addItem(item)
                if phone.digest == previous or (not previous and len(phones) == 1 and phone.allowed):
                    pick = index
            self.setCurrentRow(pick)
        self.setMaximumHeight(min(3, max(1, len(phones))) * PhoneDelegate.HEIGHT)
        self.setVisible(bool(phones))
        return pick

    def sizeHint(self):
        return QSize(280, self.maximumHeight())


class PhoneDelegate(QStyledItemDelegate):
    """Draw untrusted, single-line labels as plain text and retain native list navigation."""

    HEIGHT = 72

    def __init__(self, parent):
        super().__init__(parent)
        self.phone_icon = icon("phone", "#d6b8ff")

    def sizeHint(self, option, index):
        return QSize(0, self.HEIGHT)

    def paint(self, p, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        title, _, details = index.data().partition("\n")
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(option.rect).adjusted(1, 3, -1, -3)
        border = "#ae83f5" if selected else "#4c405f" if hovered else "#393245"
        p.setPen(QPen(QColor("#f2e7ff" if focused else border), 2 if focused else 1.2))
        p.setBrush(QColor("#302449" if selected else "#292237" if hovered else "#211d2c"))
        p.drawRoundedRect(box, 13, 13)
        x, y = int(box.x()), int(box.center().y())
        compact = box.width() < 240
        pad, side, glyph, radius = (7, 24, 18, 7) if compact else (13, 36, 24, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#4b346d" if selected else "#372b4b"))
        p.drawRoundedRect(QRectF(x + pad, y - side // 2, side, side), radius, radius)
        self.phone_icon.paint(p, x + pad + (side - glyph) // 2, y - glyph // 2, glyph, glyph)
        inset = pad + side + (5 if compact else 11)
        cx = int(box.right()) - (15 if compact else 22)
        font = option.font
        width = max(1, cx - (x + inset) - (14 if compact else 19))
        if compact:
            details = " ".join(details.split())
        for text, size, bold, color, top, elide in (
            (title, 13 if compact else 14, True, "#faf7ff", y - 22, Qt.TextElideMode.ElideRight),
            (details, 11 if compact else 12, False, "#c6bad8", y, Qt.TextElideMode.ElideMiddle),
        ):
            font.setPixelSize(size)
            font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(
                x + inset,
                top,
                width,
                22,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                p.fontMetrics().elidedText(text, elide, width),
            )
        p.setPen(QPen(QColor("#ceadff" if selected else "#716682"), 1.3))
        p.setBrush(QColor("#cca7ff") if selected else Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, y), 8, 8)
        if selected:
            p.setPen(QPen(QColor("#2d1749"), 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(cx - 4, y, cx - 1, y + 3)
            p.drawLine(cx - 1, y + 3, cx + 4, y - 3)
        p.restore()
