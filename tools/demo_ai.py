"""Render the AI chat examples with the real offline widgets and fictional phone screens.

Run on Windows with the project venv. Do not connect a device or start a provider.
"""

import argparse
import math
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import demo as d
else:
    import demo as d

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QImage, QScreen

from iphonedesk.chat_options import Model
from iphonedesk.commands.control import Commands
from iphonedesk.ui.chat_settings import ChatSettings

FPS = 20
DURATION = 7
ORANGE = "#ff9f0a"
GREEN = "#26b968"
PAPER = "#fffcf4"

# Each prompt is shown in the site picker as well as the desktop UI.
SCRIPTS = {
    "timer": {
        "ko": (
            "10분 타이머",
            "시계에서 10분 타이머를 시작해 줘.",
            "10분 타이머를 시작했어요.\n오전 9시 51분에 울려요.",
        ),
        "en": (
            "10-minute timer",
            "Start a 10-minute timer in Clock.",
            "Your 10-minute timer is running.\nIt will ring at 9:51 AM.",
        ),
    },
    "notes": {
        "ko": (
            "출시 회의",
            "열어 둔 회의 메모를 결정 사항과 할 일로 나눠 줘.",
            "결정 사항\n금요일 오전 10시에 공개해요.\n\n할 일\n• 수요일까지 소개 문구 다듬기\n• 목요일에 데모 녹화하기",
        ),
        "en": (
            "Launch meeting",
            "Summarize the open meeting note as decisions and next steps.",
            "Decision\nLaunch on Friday at 10 AM.\n\nNext steps\n• Polish the copy by Wednesday.\n• Record the demo on Thursday.",
        ),
    },
    "battery": {
        "ko": (
            "배터리 사용량",
            "설정에서 오늘 배터리를 가장 많이 쓴 앱을 찾아 줘.",
            "오늘 배터리를 가장 많이 쓴 앱은 지도예요. 전체 사용량의 32%를 차지했어요.",
        ),
        "en": (
            "Battery usage",
            "In Settings, find the app that used the most battery today.",
            "Maps used the most battery today. It accounted for 32% of total usage.",
        ),
    },
}


def touch(p, x, y, t):
    """A brief tap marker on the illustration, never on the chat controls."""
    if 0 <= t < 0.5:
        p.save()
        p.setOpacity(1 - d.smooth(0.1, 0.5, t))
        d.dot(p, x, y, 7 + 16 * d.smooth(0, 0.5, t), "#497d50eb", "#aa87ff", 2)
        d.dot(p, x, y, 4, "white")
        p.restore()


def timer(p, ko, t):
    d.rect(p, 0, 0, d.DW, d.DH, 0, "#070709")
    d.label(p, 16, 70, "타이머" if ko else "Timers", 24, "white", 700)
    d.line(p, [(222, 58), (236, 58)], ORANGE, 1.8)
    d.line(p, [(229, 51), (229, 65)], ORANGE, 1.8)
    running = t >= 2.95
    if running:
        left = 600 - int(t - 2.95)
        d.dot(p, 126, 205, 100, "transparent", "#3d2a0e", 6)
        p.setPen(d.pen(ORANGE, 6))
        p.drawArc(QRectF(26, 105, 200, 200), 90 * 16, -round(360 * 16 * left / 600))
        d.label(p, 126, 215, f"{left // 60:02}:{left % 60:02}", 56, "white", 300, "mid", -1.8)
        d.label(p, 126, 248, "오전 9:51" if ko else "9:51 AM", 14, "#b9b9c4", 500, "mid")
    else:
        d.rect(p, 12, 185, 228, 34, 9, "#29292b")
        p.save()
        d.clip(p, 12, 101, 228, 204, 4)
        for x, unit, value in zip(
            (41, 123, 196),
            (("시간", "분", "초") if ko else ("hr", "min", "sec")),
            (0, 5 + 5 * d.smooth(1.2, 2.12, t), 0),
            strict=True,
        ):
            for num in range(max(0, int(value) - 3), int(value) + 5):
                delta = num - value
                p.setOpacity(max(0.0, 1 - 0.34 * abs(delta)))
                d.label(p, x, 209 + delta * 31, str(num), 20, "white", 500, "right")
            p.setOpacity(1)
            d.label(p, x + 5, 207, unit, 12, "white", 600)
        p.restore()
    d.dot(p, 46, 360, 29, "#303033")
    d.label(p, 46, 365, "취소" if ko else "Cancel", 12, "white" if running else "#a2a3ac", 500, "mid")
    d.dot(p, 206, 360, 29, "#3e2b10" if running else "#10341e")
    action = ("일시 정지" if ko else "Pause") if running else ("시작" if ko else "Start")
    d.label(p, 206, 365, action, 11 if ko else 12, ORANGE if running else "#48db70", 600, "mid")
    d.rect(p, 13, 418, 226, 38, 10, "#1e1e20")
    d.label(p, 23, 442, "타이머 종료 시" if ko else "When Timer Ends", 12, "white")
    d.label(p, 225, 442, "방사형  ›" if ko else "Radar  ›", 12, "#aaaab1", 500, "right")
    for i, name in enumerate(
        ("세계 시계", "알람", "스톱워치", "타이머")
        if ko
        else ("World Clock", "Alarms", "Stopwatch", "Timers")
    ):
        x = 33 + 62 * i
        color = "#8e8e96" if i != 3 else ORANGE
        d.dot(p, x, 496, 8, "transparent", color, 1.5)
        if i == 0:
            d.line(p, [(x - 7, 496), (x + 7, 496)], color, 1.2)
            p.drawEllipse(QRectF(x - 3.5, 488, 7, 16))
        else:
            d.line(p, [(x, 491), (x, 496), (x + 3, 498)], color, 1.5)
            if i == 1:
                for side in (-1, 1):
                    d.line(p, [(x + 5 * side, 487), (x + 8 * side, 490)], color, 2)
            else:
                d.line(p, [(x - 2, 485), (x + 2, 485)], color, 1.8)
        d.label(p, x, 520, name, 9, color, 500, "mid")
    touch(p, 206, 360, t - 2.65)
    d.phone_bar(p, dark=True)


def notes(p, ko, t):
    d.rect(p, 0, 0, d.DW, d.DH, 0, PAPER)
    amber = "#a56609"
    d.line(p, [(20, 39), (14, 45), (20, 51)], amber, 2)
    d.label(p, 28, 49, "메모" if ko else "Notes", 13, amber, 600)
    for i in range(3):
        d.dot(p, 220 + i * 6, 46, 1.5, amber)
    d.skyline(p)
    d.label(p, 17, 242, "도시 산책 가이드" if ko else "CITY WALK GUIDE", 11, amber, 700, spacing=1)
    d.label(p, 16, 277, "출시 회의" if ko else "Launch meeting", 25, d.INK, 750, spacing=-0.7)
    body = (
        (
            "가이드는 금요일 오전 10시에",
            "공개하기로 했다. 소개 문구는",
            "수요일까지 다듬고 목요일에는",
            "데모를 녹화하기로 했다.",
        )
        if ko
        else (
            "We’ll launch the guide on Friday",
            "at 10 AM. We need to polish the",
            "copy by Wednesday and record",
            "the demo on Thursday.",
        )
    )
    for i, row in enumerate(body):
        d.label(p, 17, 313 + i * 25, row, 14, "#2d2b28", 500)
    d.line(p, [(17, 412), (235, 412)], "#e6dfcd", 1)
    d.label(p, 17, 440, "#출시준비" if ko else "#launch", 13, amber, 600)
    d.rect(p, 14, 477, 224, 39, 19, "#f2ead8")
    d.label(p, 32, 502, "Aa", 15, amber, 600)
    for y in [492, 498, 504]:
        d.dot(p, 87, y, 1.2, amber)
        d.line(p, [(91, y), (100, y)], amber, 1.2)
    d.rect(p, 137, 491, 17, 12, 2.5, "transparent", amber, 1.4)
    d.dot(p, 145, 497, 3.3, "transparent", amber, 1.2)
    d.line(p, [(197, 501), (199, 496), (207, 488), (210, 491), (202, 500), (197, 501)], amber, 1.5)
    d.phone_bar(p)


def settings(p, ko):
    d.label(p, 16, 73, "설정" if ko else "Settings", 27, d.INK, 750)
    d.rect(p, 13, 88, 226, 30, 11, "#e5e5eb")
    d.dot(p, 29, 102, 5, "transparent", "#71747f", 1.5)
    d.line(p, [(33, 106), (36, 109)], "#71747f", 1.5)
    d.label(p, 43, 108, "검색" if ko else "Search", 13, d.INK2)
    d.rect(p, 13, 134, 226, 215, 15, "white")
    d.rect(p, 13, 366, 226, 129, 15, "white")
    names = (
        ("Wi-Fi", "Bluetooth", "셀룰러", "개인용 핫스팟", "배터리", "일반", "손쉬운 사용", "카메라")
        if ko
        else (
            "Wi-Fi",
            "Bluetooth",
            "Cellular",
            "Personal Hotspot",
            "Battery",
            "General",
            "Accessibility",
            "Camera",
        )
    )
    for i, name in enumerate(names):
        y = 155 + i * 43 + (17 if i > 4 else 0)
        col = (d.BLUE, d.BLUE, GREEN, GREEN, GREEN, "#828a99", d.BLUE, "#626878")[i]
        d.rect(p, 23, y - 11, 22, 22, 5.5, col)
        if i == 0:
            for r in (4, 7, 10):
                p.setPen(d.pen("white", 1.6))
                p.drawArc(QRectF(34 - r, y + 5 - r, 2 * r, 2 * r), 47 * 16, 86 * 16)
            d.dot(p, 34, y + 5, 1.4, "white")
        elif i == 1:
            d.line(
                p,
                [(29, y - 4), (38, y + 4), (34, y + 7), (34, y - 7), (38, y - 4), (29, y + 4)],
                "white",
                1.4,
            )
        elif i == 2:
            for j in range(4):
                d.rect(p, 27 + j * 4, y + 2 - j * 3, 2, 4 + j * 3, 1, "white")
        elif i == 3:
            for j in (-3, 3):
                d.dot(p, 34 + j, y, 4, "transparent", "white", 1.3)
        elif i == 4:
            d.rect(p, 26, y - 4, 14, 8, 2, "white")
            d.rect(p, 41, y - 2, 1.5, 4, 1, "white")
        elif i == 6:
            d.dot(p, 34, y - 5, 2, "white")
            d.line(p, [(28, y - 1), (34, y), (40, y - 1)], "white")
            d.line(p, [(31, y + 6), (34, y), (37, y + 6)], "white")
        else:
            d.dot(p, 34, y, 6, "transparent", "white", 1.4)
            d.dot(p, 34, y, 2.5, "white")
            if i == 7:
                d.dot(p, 41, y - 7, 1, "white")
        d.label(p, 55, y + 5, name, 13, d.INK)
        d.line(p, [(222, y - 4), (226, y), (222, y + 4)], "#aaaeba")
        if i not in (4, 7):
            d.line(p, [(55, y + 21.5), (238, y + 21.5)], "#e7e9ef", 0.9)


def usage(p, ko):
    d.rect(p, 0, 0, d.DW, d.DH, 0, "#f1f2f7")
    d.line(p, [(21, 40), (15, 46), (21, 52)], d.BLUE, 2)
    d.label(p, 28, 51, "설정" if ko else "Settings", 13, d.BLUE)
    d.label(p, 126, 52, "배터리" if ko else "Battery", 15, d.INK, 650, "mid")
    d.rect(p, 13, 77, 226, 190, 15, "white")
    d.label(p, 26, 104, "오늘의 사용량" if ko else "Usage today", 14, d.INK, 650)
    d.label(p, 24, 146, "41%", 34, d.INK, 700, spacing=-1)
    for y in (166, 198, 230):
        d.line(p, [(26, y), (226, y)], "#e9e9ee", 1)
    for i, h in enumerate((11, 6, 5, 4, 7, 9, 17, 35, 55, 38)):
        d.rect(p, 26 + i * 8.5, 230 - h, 6, h, 2, GREEN)
    for i in range(4):
        d.label(p, 26 + i * 51, 250, str(i * 6).zfill(2), 10, d.INK2)
    d.label(p, 16, 301, "앱별 배터리 사용량" if ko else "Battery usage by app", 15, d.INK, 650)
    d.rect(p, 13, 315, 226, 168, 15, "white")
    for i, (name, pct) in enumerate(
        zip(("지도", "사진", "메모") if ko else ("Maps", "Photos", "Notes"), (32, 21, 14), strict=True)
    ):
        y = 343 + i * 56
        p.save()
        d.clip(p, 24, y - 14, 28, 28, 6)
        d.rect(p, 24, y - 14, 28, 28, 6, ("#9adf9c", "#f6f6f9", "#f7f7f5")[i])
        if i == 0:
            d.line(p, [(24, y - 12), (52, y + 6)], "#75bbff", 10)
            d.line(p, [(26, y + 16), (52, y - 13)], "white", 6)
            d.polygon(p, [(44, y - 8), (39, y + 8), (36, y + 1), (29, y - 1)], d.BLUE)
        elif i == 1:
            for k, color in enumerate(
                ("#f75c64", "#ff9436", "#ffc421", "#9cca4d", "#49b7b9", "#4e91ec", "#9e75d8", "#eb629a")
            ):
                a = k * math.pi / 4
                d.dot(p, 38 + math.sin(a) * 7, y - math.cos(a) * 7, 3.8, color)
        else:
            d.rect(p, 24, y - 14, 28, 9, 0, "#ffcd42")
            for k in (0, 5, 10):
                d.line(p, [(24, y + k), (52, y + k)], "#dddde0", 0.8)
        p.restore()
        d.label(p, 63, y + 1, name, 13, d.INK, 600)
        d.label(p, 224, y + 1, f"{pct}%", 13, d.INK, 600, "right")
        d.rect(p, 63, y + 9, 161, 4, 2, "#ebedf3")
        d.rect(p, 63, y + 9, 161 * pct / 100, 4, 2, GREEN)
        if i < 2:
            d.line(p, [(63, y + 28), (239, y + 28)], "#e7e9ef", 0.9)


def battery(p, ko, t):
    slide = d.smooth(2.15, 2.55, t)
    d.rect(p, 0, 0, d.DW, d.DH, 0, "#f1f2f7")
    if slide < 1:
        p.save()
        p.translate(-80 * slide, 0)
        settings(p, ko)
        touch(p, 174, 327, t - 1.82)
        p.restore()
    if slide:
        p.save()
        p.translate(d.DW * (1 - slide), 0)
        usage(p, ko)
        p.restore()
    d.phone_bar(p)


SCENES = {"timer": timer, "notes": notes, "battery": battery}


class Example:
    def __init__(self, scene, lang):
        self.scene, self.lang = scene, lang
        self.title, self.prompt, self.answer = SCRIPTS[scene][lang]
        self.engine = e = d.Engine()
        e.send = lambda *args: None
        with patch.object(d.desk, "QSettings") as cfg:
            cfg.return_value.contains.return_value = False
            cfg.return_value.value.return_value = None
            self.win = w = d.desk.Window(e)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.resize(328, 660)
        w.show()
        w.set_language(lang)
        e.enabled = e.running = True
        e.control = Commands(e, SimpleNamespace(view_only=False, closed=False), e.generation)
        w.status("live", "Wi-Fi")
        w.tick.stop()
        d.APP.processEvents()
        w.toggle_chat()
        panel = w.chat
        panel.poll.stop()
        reading = scene == "notes"
        panel.choose_provider("claude" if reading else "codex")
        panel.settings.catalogs[panel.client.provider] = {"": Model("", ("high",), fast=not reading)}
        panel.granted = panel.client.access.grant("screen" if reading else "control")
        if not panel.granted or panel.isWindow():
            raise RuntimeError("Cannot stage the docked chat example")
        panel.update_labels()
        panel.sync_access()
        w.update_brand()
        w.command_timer.stop()
        panel.title = self.title
        panel._caption()
        panel.bubble("user", self.prompt)
        d.APP.processEvents()

    def frame(self, t):
        w = self.win
        image, p = d.canvas(d.DW, d.DH)
        try:
            SCENES[self.scene](p, self.lang == "ko", t)
        finally:
            p.end()
        w.view.history = (image, image, image.width(), image.height(), 0)
        panel = w.chat
        start = {"timer": 3.45, "notes": 1.10, "battery": 3.05}[self.scene]
        progress = min(1, max(0, (t - start) / (1.95 if self.scene == "notes" else 1.4)))
        panel.client.busy = progress < 1
        status = "iphone_screen"
        if self.scene == "timer" and 1.2 <= t < 2.12:
            status = "iphone_swipe"
        if (self.scene == "timer" and 2.5 <= t < 2.95) or (self.scene == "battery" and 1.75 <= t < 2.55):
            status = "iphone_tap"
        if progress:
            panel.stream(self.answer[: math.ceil(len(self.answer) * progress)])
            status = "thinking" if panel.client.busy else ""
        panel.set_status(status)
        d.APP.processEvents()
        d.APP.processEvents()
        return w.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)

    def close(self):
        self.win.chat.client.busy = False
        self.win.chat.shutdown()
        self.engine.control.close()
        self.win.hide()
        self.win.deleteLater()
        d.APP.processEvents()

    def render(self, folder, posters_only):
        target = folder / f"{self.scene}.{self.lang}"
        if not posters_only:

            def frames():
                for frame in range(FPS * DURATION):
                    im = self.frame(frame / FPS)
                    yield im.constBits()

            im = self.frame(0)
            if im.bytesPerLine() != im.width() * 3:
                raise RuntimeError("Frame contains unexpected padding")
            d.encode_video(Path(str(target) + ".mp4"), (im.width(), im.height()), FPS, frames())
        final = self.frame(DURATION - 1 / FPS)
        if not final.save(str(target) + ".png"):
            raise OSError(f"Cannot write {target}")


def make_preview(folder, lang):
    """Cut straight from prompt to result in the smaller README loop."""
    inputs = []
    parts = []
    for index, scene in enumerate(SCENES):
        inputs.extend(["-i", str(folder / f"{scene}.{lang}.mp4")])
        start = (1.0, 0.5, 1.0)[index]
        parts.append(f"[{index}:v]trim=start={start}:duration=5.4,setpts=PTS-STARTPTS[v{index}]")
    parts += [
        "[v0][v1][v2]concat=n=3:v=1:a=0,fps=10,scale=692:-2:flags=lanczos,split[p][v]",
        "[p]palettegen[palette]",
        "[v][palette]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
    ]
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(parts),
            "-loop",
            "0",
            str(folder / f"preview.{lang}.gif"),
        ],
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=d.DOCS / "site" / "ai")
    parser.add_argument("--posters-only", action="store_true")
    parser.add_argument("--language", choices=["en", "ko"])
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    d.start_app()
    with (
        TemporaryDirectory(prefix="iphonedesk-demo-") as folder,
        patch.object(d.desk, "STATE", Path(folder)),
        patch.object(ChatSettings, "scan"),
        patch.object(ChatSettings, "_discover"),
        patch.object(QScreen, "availableGeometry", return_value=QRect(0, 0, 1920, 1080)),
    ):
        for lang in [args.language] if args.language else ["en", "ko"]:
            for scene in SCENES:
                example = Example(scene, lang)
                try:
                    example.render(args.out, args.posters_only)
                finally:
                    example.close()
            if not args.posters_only:
                make_preview(args.out, lang)


if __name__ == "__main__":
    main()
