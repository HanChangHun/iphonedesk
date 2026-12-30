"""Qt video surface, viewport mapping and mouse, touch and key events."""

from av.error import FFmpegError
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from iphonedesk.device.picture import Picture, fit, output_size, scale_rgb
from iphonedesk.ui.keyboard import CTRL, SHIFT, K, key_usages, tab_usages
from iphonedesk.ui.style import ACCENT

LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
MIDDLE = Qt.MouseButton.MiddleButton


class Screen(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.engine = win.engine
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.history = None
        self.original = None
        self.engine.viewport = ((0, 0), 0)
        self.rect_on_screen = QRectF()
        self.pressed = False
        self.pos = None
        self.edge_origin = None
        self.edge_anchor = None
        self.edge_rest = QTimer(self)
        self.edge_rest.setSingleShot(True)
        self.edge_rest.setInterval(170)
        self.edge_rest.timeout.connect(self.arm_switcher)
        self.home_timer = QTimer(self)
        self.home_timer.setSingleShot(True)
        self.home_timer.timeout.connect(self.click_home)
        self.home_generation = None
        self.wake_click = False
        self.edge_mode = ""
        self.turn = 0
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def lost(self):
        self.home_timer.stop()
        self.clear_edge()
        self.pressed = False
        self.history = self.original = None
        self.rect_on_screen = QRectF()
        self.update()

    def frame(self, data):
        video, w, h, rotation = data
        self.original = video.original if isinstance(video, Picture) else None
        self.set_image(video.rgb if isinstance(video, Picture) else video, w, h, rotation)
        self.update()

    def set_image(self, video, w, h, rotation):
        plane = video.planes[0]
        img = QImage(
            memoryview(plane), video.width, video.height, plane.line_size, QImage.Format.Format_RGB32
        )
        self.history = (img, video, w, h, rotation)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#09090d"))
        dpr = self.devicePixelRatioF()
        box = (round(self.width() * dpr), round(self.height() * dpr))
        self.engine.viewport = box, self.win.offset
        if self.history and min(box) > 0:
            img, _keep, w, h, rotation = self.history
            self.turn = (rotation + self.win.offset) % 360
            tw, th = fit(w, h, box, self.turn)
            if self.original is not None:
                wanted = output_size(w, h, box, self.turn)
                if (img.width(), img.height()) != wanted:
                    # A resize, monitor move or manual rotation can happen with no
                    # new packets. Always refit the native frame, never a thumbnail.
                    try:
                        new_image = scale_rgb(self.original, wanted)
                    except (FFmpegError, ValueError, MemoryError):
                        pass  # Paint the previous image while waiting for the worker.
                    else:
                        self.set_image(new_image, w, h, rotation)
                        img = self.history[0]
            sw, sh = (th, tw) if self.turn % 180 else (tw, th)
            x, y = (box[0] - sw) // 2, (box[1] - sh) // 2
            cx, cy = (x + sw / 2) / dpr, (y + sh / 2) / dpr
            # Keep touch mapping in continuous phone coordinates. Only the
            # raster is rounded to physical pixels, never the aspect ratio.
            aw, ah = (h, w) if self.turn % 180 else (w, h)
            ratio = min(self.width() / aw, self.height() / ah)
            ww, hh = aw * ratio, ah * ratio
            self.rect_on_screen = QRectF(cx - ww / 2, cy - hh / 2, ww, hh)
            # Do not filter a second time when the worker already supplied one
            # image pixel per physical display pixel.
            p.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform, (img.width(), img.height()) != (tw, th)
            )
            p.translate(cx, cy)
            p.rotate(self.turn)
            p.drawImage(QRectF(-tw / (2 * dpr), -th / (2 * dpr), tw / dpr, th / dpr), img)
            if self.edge_mode:
                p.resetTransform()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                home = "잠금 해제" if self.engine.can_unlock() else "홈"
                label = {"pending": "위로 밀기", "home": home, "switcher": "앱 전환기", "cancel": "취소"}[
                    self.edge_mode
                ]
                label = self.win.ui(label)
                width = max(104, p.fontMetrics().horizontalAdvance(label) + 24)
                badge = QRectF(cx - width / 2, self.rect_on_screen.bottom() - 69, width, 35)
                p.setBrush(QColor("#251e36"))
                p.setPen(QPen(QColor(ACCENT), 1.3))
                p.drawRoundedRect(badge, 16, 16)
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        p.end()

    def norm(self, pos):
        r = self.rect_on_screen
        return (
            max(0.0, min(1.0, (pos.x() - r.x()) / max(1.0, r.width()))),
            max(0.0, min(1.0, (pos.y() - r.y()) / max(1.0, r.height()))),
        )

    def local(self, pos):
        from iphonedesk.device.link import hid

        return hid(*self.norm(pos), self.turn)

    def clear_edge(self):
        self.edge_rest.stop()
        self.edge_origin = self.edge_anchor = None
        self.edge_mode = ""
        self.update()

    def arm_switcher(self):
        # The Lock Screen has no app switcher. Holding still must not turn the swipe into something else.
        if self.pressed and self.edge_mode == "home" and not self.engine.can_unlock():
            self.edge_mode = "switcher"
            self.update()

    def track_edge(self, pos):
        r = self.rect_on_screen
        dx, dy = pos.x() - self.edge_origin.x(), self.edge_origin.y() - pos.y()
        threshold = min(85.0, max(38.0, r.height() * 0.105))
        if self.edge_mode == "pending" and abs(dx) > 10 and abs(dx) > max(0, dy) * 1.45:
            # Preserve horizontal swipes along the home indicator.
            self.engine.send("down", self.local(self.edge_origin))
            self.clear_edge()
            return
        if dy >= threshold and abs(dx) < max(r.width() * 0.30, dy):
            if self.edge_mode not in ("home", "switcher"):
                self.edge_mode = "home"
                self.edge_anchor = QPointF(pos)
                self.edge_rest.start()
            elif self.edge_mode == "home" and (pos - self.edge_anchor).manhattanLength() > 8:
                self.edge_anchor = QPointF(pos)
                self.edge_rest.start()
        elif self.edge_mode != "pending" and dy < threshold * 0.8:
            self.edge_mode = "cancel"
            self.edge_rest.stop()
        self.update()

    def click_home(self):
        if (
            self.home_generation == self.engine.generation
            and self.engine.running
            and not self.engine.paused
            and not self.pressed
        ):
            self.win.home()

    def over_home(self, pos):
        if not self.win.media_ui.home_bar or not self.rect_on_screen.contains(pos):
            return False
        x, y = self.norm(pos)
        return 0.30 <= x <= 0.70 and y >= 0.975

    def release(self, commit=False):
        if self.pressed and self.edge_mode:
            if commit:
                if self.edge_mode in ("home", "switcher"):
                    self.engine.send(self.edge_mode)
                elif self.edge_mode == "pending":
                    if self.over_home(self.edge_origin):
                        self.home_generation = self.engine.generation
                        self.home_timer.start(QApplication.doubleClickInterval())
                    else:
                        self.engine.send("down", self.local(self.edge_origin))
                        self.engine.send("up", self.pos)
            self.clear_edge()
        elif self.pressed:
            self.engine.send("up", self.pos)
        self.pressed = False

    def focusOutEvent(self, event):
        self.home_timer.stop()
        self.release()
        super().focusOutEvent(event)

    def mousePressEvent(self, ev):
        # A sleeping display has no current frame or touch rectangle. Consume
        # the entire click here, including a double-click across the first frame.
        if ev.button() == LEFT:
            self.wake_click = self.engine.can_wake()
            if self.wake_click:
                self.home_timer.stop()
                self.win.media_ui.side_button(self.engine.generation, "wake")
                return
        if (
            self.engine.view_only
            or self.engine.paused
            or not self.engine.running
            or not self.rect_on_screen.contains(ev.position())
        ):
            return
        if self.pressed:
            self.release()
        self.setFocus()
        if not self.win.flush_pc():
            return
        if ev.button() == LEFT:
            self.pressed = True
            self.pos = self.local(ev.position())
            x, y = self.norm(ev.position())
            rect = self.rect_on_screen
            edge = 0.19 <= x <= 0.81 and rect.bottom() - ev.position().y() <= min(
                32, max(14, rect.height() * 0.033)
            )
            # On the Lock Screen the space between the flashlight and the camera has no other use.
            if edge or (0.3 <= x <= 0.7 and y >= 0.88 and self.engine.can_unlock()):
                self.edge_origin = QPointF(ev.position())
                self.edge_mode = "pending"
                self.update()
            else:
                self.engine.send("down", self.pos)
        elif ev.button() in [RIGHT, Qt.MouseButton.BackButton]:
            self.win.back()
        elif ev.button() == MIDDLE:
            self.win.home()

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == LEFT and self.wake_click:
            self.wake_click = False
            return
        if (
            ev.button() == LEFT
            and self.home_timer.isActive()
            and self.home_generation == self.engine.generation
            and self.over_home(ev.position())
        ):
            self.home_timer.stop()
            self.win.switcher()
            return
        self.mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self.pressed:
            if not ev.buttons() & LEFT:
                self.release()
                return
            self.pos = self.local(ev.position())
            if self.edge_mode:
                self.track_edge(ev.position())
            if not self.edge_mode:
                self.engine.send("move", self.pos)

    def mouseReleaseEvent(self, ev):
        if self.pressed and ev.button() == LEFT:
            self.pos = self.local(ev.position())
            if self.edge_mode:
                self.track_edge(ev.position())
            self.release(commit=True)

    def gesture(self, paths, duration=0.23, scroll=False):
        if self.pressed:
            return
        from iphonedesk.device.link import hid

        coords = [(*hid(x, y, self.turn), *hid(a, b, self.turn)) for x, y, a, b in paths]
        self.engine.send("scroll" if scroll else "gesture", coords, duration)

    def wheelEvent(self, ev):
        if self.engine.view_only or self.engine.paused or not self.rect_on_screen.contains(ev.position()):
            return
        delta = ev.angleDelta()
        v = delta.y() or delta.x()
        if not v or not self.win.flush_pc():
            return
        sign = 1 if v > 0 else -1
        x, y = self.norm(ev.position())
        if ev.modifiers() & CTRL:
            x = min(0.74, max(0.26, x))
            y = min(0.89, max(0.11, y))
            a, b = (0.055, 0.235) if sign > 0 else (0.235, 0.055)
            self.gesture([(x - a, y, x - b, y), (x + a, y, x + b, y)], 0.22, True)
        elif ev.modifiers() & SHIFT or abs(delta.x()) > abs(delta.y()):
            self.gesture([(0.5 - sign * 0.31, y, 0.5 + sign * 0.31, y)], 0.21, True)
        else:
            y = min(0.76, max(0.24, y))
            x = min(0.92, max(0.08, x))
            d = min(0.2, 0.105 * abs(v) / 120) * sign
            self.gesture([(x, y - d, x, y + d)], 0.16, True)
        ev.accept()

    def event(self, ev):
        if ev.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.home_timer.stop()
        if ev.type() in (QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.release()
        if (
            ev.type() == QEvent.Type.KeyPress
            and ev.key() in (K.Key_Tab, K.Key_Backtab)
            and self.engine.running
            and not self.engine.paused
            and not self.win.isMinimized()
            and not self.engine.view_only
        ):
            self.engine.send("key", *tab_usages(ev.modifiers()))
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        if self.engine.paused and self.win.passcode.take(ev):
            return
        if self.engine.view_only or self.engine.paused or not self.engine.running or self.win.isMinimized():
            return
        if ev.key() == K.Key_V and ev.modifiers() == CTRL:
            if not ev.isAutoRepeat():
                self.win.paste()
            return
        if self.win.passcode.take(ev):
            return
        usages = key_usages(ev.key(), ev.modifiers(), ev.text())
        if usages:
            self.engine.send("key", *usages)
        elif ev.key() in (K.Key_Hangul, K.Key_Hangul_Hanja):
            self.win.compose()
        else:
            super().keyPressEvent(ev)
