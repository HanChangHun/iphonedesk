"""Render the English and Korean demos using the actual offline iPhoneDesk window.

Run with the project environment on Windows. No USB, clipboard, network or
desktop capture. The note, map, phone, pointer and keystrokes are fixtures.
"""

import argparse
import math
import os
import random
import sys
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "2"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

from iphonedesk.device import profile, wireless
from iphonedesk.engine import Engine
from iphonedesk.ui import window as desk
from support import ROOT

WIDTH, HEIGHT = 928, 660
AX, AY, AW, AH = 58, 24, 362, 612
PX, PY = 610, 56
DW, DH = 252, 548
SCALE = 2
BLUE = "#0876f5"
IVORY = "#f3f6fb"
MUTED = "#acbccc"
INK = "#111823"
INK2 = "#495668"
NONE = Qt.PenStyle.NoPen
LENGTH = 12.8
POSTER = 2.40
GIF_FPS = 15
VIDEO_FPS = 60
QUERY = {"en": "Seoul Forest", "ko": "서울숲"}
# The phone receives the whole query when the user pauses at the PC.
TYPED = {
    "en": [
        (t, QUERY["en"][:i])
        for i, t in enumerate((4.985, 5.09, 5.19, 5.31, 5.39, 5.525, 5.66, 5.76, 5.86, 5.97, 6.07, 6.17), 1)
    ],
    "ko": list(
        zip(
            (5, 5.12, 5.28, 5.45, 5.57, 5.78, 5.90, 6.08),
            ("ㅅ", "서", "서ㅇ", "서우", "서울", "서울ㅅ", "서울수", "서울숲"),
            strict=True,
        )
    ),
}
T_SEND = 6.58
DOCS = ROOT.parent / "docs"


def smooth(a, b, t):
    t = max(0.0, min(1.0, (t - a) / (b - a)))
    return t * t * (3 - 2 * t)


def q(color):
    return QColor(color) if isinstance(color, str) else color


def gradient(x0, y0, x1, y1, *colors):
    grad = QLinearGradient(x0, y0, x1, y1)
    for i, col in enumerate(colors):
        grad.setColorAt(i / (len(colors) - 1), q(col))
    return grad


def glow(cx, cy, r, color, alpha=100):
    grad = QRadialGradient(cx, cy, r)
    c = QColor(color)
    c.setAlpha(alpha)
    grad.setColorAt(0, c)
    c.setAlpha(0)
    grad.setColorAt(1, c)
    return grad


def pen(color, width):
    return QPen(q(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def rect(p, x, y, w, h, r, fill, stroke=None, sw=1):
    p.setPen(pen(stroke, sw) if stroke else NONE)
    p.setBrush(q(fill))
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def dot(p, x, y, r, fill, stroke=None, sw=1):
    p.setPen(pen(stroke, sw) if stroke else NONE)
    p.setBrush(q(fill))
    p.drawEllipse(QPointF(x, y), r, r)


def line(p, coords, color, width=1.5):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(pen(color, width))
    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in coords]))


def polygon(p, coords, col):
    p.setPen(NONE)
    p.setBrush(q(col))
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in coords]))


def label(p, x, y, s, size, color=IVORY, bold=500, align="left", spacing=0, mono=False, *, korean=False):
    k = any(ord(ch) > 0x3000 for ch in s)
    font = QFont("Cascadia Mono" if mono else "Malgun Gothic" if k else "Segoe UI")
    if not mono and not k and bold >= 750:
        font.setFamily("Segoe UI Variable Display" if "Segoe UI Variable Display" in FAMILIES else "Segoe UI")
    font.setPixelSize(round(size))
    if korean and k and not mono:
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        bold = 700 if bold >= 600 else 400
        spacing = spacing if spacing > 0 else -size * 0.035
    font.setWeight(QFont.Weight(bold))
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    p.setFont(font)
    fm = QFontMetricsF(font)
    tw = fm.horizontalAdvance(s)
    off = {"left": 0, "right": tw, "mid": tw / 2}[align]
    p.setPen(q(color))
    p.drawText(QPointF(x - off, y), s)
    return tw


def caption(p, x, y, text, *args, **kwargs):
    return label(p, x, y, text, *args, korean=True, **kwargs)


def clip(p, x, y, w, h, r):
    path = QPainterPath()
    path.addRoundedRect(QRectF(x, y, w, h), r, r)
    p.setClipPath(path, Qt.ClipOperation.IntersectClip)


def canvas(w, h):
    out = QImage(round(w * SCALE), round(h * SCALE), QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.scale(SCALE, SCALE)
    p.setRenderHints(
        QPainter.RenderHint.Antialiasing
        | QPainter.RenderHint.TextAntialiasing
        | QPainter.RenderHint.SmoothPixmapTransform
    )
    return out, p


def skyline(p):
    """A spring evening by the river, drawn from simple shapes."""
    p.save()
    p.translate(14, 64)
    clip(p, 0, 0, 224, 148, 13)
    rect(p, 0, 0, 224, 148, 0, gradient(0, 0, 0, 130, "#4c63b8", "#b28bdf", "#ffaaa2", "#ffd582"))
    dot(p, 66, 70, 55, glow(66, 70, 55, "#ffdc83", 170))
    dot(p, 66, 70, 22, "#fff0bb")
    rng = random.Random(968)
    for _ in range(20):
        dot(p, rng.randrange(225), rng.randrange(1, 36), rng.uniform(0.3, 0.8), "#d3d5f8")
    for x, y, w in [(12, 49, 30), (83, 37, 31), (176, 45, 35), (31, 42, 19), (196, 40, 10)]:
        line(p, [(x, y), (x + w, y)], "#edd0e0", 1.25)
    for x, y in [(88, 51), (96, 46), (106, 49)]:
        line(p, [(x, y), (x + 2, y + 1.5), (x + 5, y - 0.6)], "#564e94", 0.9)
    polygon(
        p,
        [
            (0, 86),
            (0, 69),
            (28, 74),
            (44, 78),
            (69, 84),
            (99, 77),
            (135, 69),
            (170, 67),
            (213, 72),
            (224, 65),
            (224, 120),
            (0, 120),
        ],
        "#8a76b6",
    )
    polygon(
        p,
        [
            (0, 90),
            (44, 87),
            (66, 90),
            (108, 74),
            (134, 62),
            (146, 60),
            (158, 58),
            (171, 64),
            (185, 67),
            (204, 82),
            (224, 80),
            (224, 122),
            (0, 121),
        ],
        "#5a58a0",
    )
    for x, y, w in [(149, 49, 4), (147, 37, 8), (149, 26, 4), (150, 16, 2)]:
        rect(p, x, y, w, 14, 1, "#34386d")
    for y in [37, 41, 44]:
        line(p, [(147, y), (155, y)], "#ffdda0", 0.8)
    line(p, [(151, 22), (151, 10)], "#2e3768", 1)
    dot(p, 151, 10, 1.4, "#ffd5ad")
    line(p, [(148, 28), (154, 28)], "#efe1bd", 0.75)
    for base, col, top in [(103, "#494b8d", 73), (107, "#273769", 82)]:
        x = -2
        while x < 224:
            w = rng.randint(4, 11)
            y = rng.randint(top, 99)
            rect(p, x, y, w, base - y + 1, 0.3, col)
            if x % 3 == 0:
                line(p, [(x + w * 0.62, y - 3), (x + w * 0.62, y)], col, 0.9)
            for xx in range(x + 2, x + w - 1, 3):
                for yy in range(y + 3, base - 1, 4):
                    if rng.random() > 0.67:
                        rect(p, xx, yy, 1.2, 1.2, 0.25, "#ffcf92")
            x += w + 1
    rect(p, 0, 106, 224, 42, 0, gradient(0, 106, 0, 148, "#9d83c5", "#3f5eac", "#203c74"))
    for _ in range(64):
        x = rng.randint(0, 221)
        y = rng.randint(107, 147)
        line(
            p,
            [(x, y), (x + rng.randint(2, 13), y)],
            rng.choice(["#de94bf", "#8299e1", "#efb7a3", "#4967b2"]),
            0.8,
        )
    for i in range(13):
        x = 65 + rng.randint(-10, 10)
        y = 107 + i * 2
        line(p, [(x, y), (x + rng.randint(4, 17), y)], "#ffdc98", 1.1)
    line(p, [(0, 111), (224, 124)], "#222951", 3.2)
    line(p, [(0, 109), (224, 122)], "#ffc67d", 1)
    for x in [7, 39, 71, 103, 135, 167, 199]:
        y = 111 + x * 0.058
        line(p, [(x, y), (x, y + 9)], "#212b55", 3)
        dot(p, x - 1, y - 2.6, 1.1, "#ffe6ba")
    for _ in range(130):
        x = rng.uniform(-4, 229)
        y = 144 + 11 * math.sin(x / 57) - 5 * math.cos(x / 27)
        dot(p, x, y + rng.uniform(-3, 10), rng.uniform(2, 7), "#152749")
    p.restore()


def checkmark(p, x, y):
    dot(p, x, y, 7, "#198269")
    line(p, [(x - 3, y), (x - 0.65, y + 2.5), (x + 3.4, y - 2.7)], "white", 1.35)


def note(p, lang):
    def loc(en, ko):
        return ko if lang == "ko" else en

    rect(p, 0, 0, DW, DH, 0, "#fcfaf5")
    line(p, [(20, 39), (14, 45), (20, 51)], "#357f70", 2)
    caption(p, 27, 49, loc("Notes", "메모"), 13, "#227263", 600)
    for i in range(3):
        dot(p, 220 + i * 6, 46, 1.5, "#227263")
    skyline(p)
    caption(p, 17, 239, loc("WEEKEND PLAN", "주말 계획"), loc(10, 11), "#287967", 700, spacing=loc(1.2, 0.8))
    caption(p, 16, 274, loc("Seoul walk", "서울 산책"), loc(29, 28), INK, 750, spacing=-0.85)
    caption(p, 17, 299, loc("Saturday, April 17", "4월 17일 토요일"), 13, INK2, 500)
    line(p, [(17, 314), (234, 314)], "#deded6", 1)
    checkmark(p, 25, 338)
    length = caption(p, 41, 343, loc("Pack the camera", "카메라 챙기기"), 15, "#747e80", 500)
    line(p, [(40, 338), (41 + length, 338)], "#899696", 1)
    for y in (372, 439):
        dot(p, 25, y, 6.7, "#fcfaf5", "#86a099", 1.4)
    if lang == "en":
        x = 41 + caption(p, 41, 377, "Meet at ", 15, INK, 600)
        caption(p, x, 377, QUERY[lang], 15, "#0c604d", 700)
    else:
        x = 41 + caption(p, 41, 377, QUERY[lang], 15, "#0c604d", 700)
        caption(p, x, 377, "에서 만나기", 15, INK, 600)

    caption(p, 41, 402, loc("2:00 PM · Gate 3", "오후 2시 · 3번 출입구"), 15, INK, 600)
    caption(p, 41, 444, loc("Walk along the river", "한강 따라 걷기"), 15, INK, 600)
    rect(p, 14, 477, 224, 39, 19, "#efece3")
    caption(p, 34, 502, loc("Aa", "가나"), 15, "#465d57", 600)
    for y in (492, 498, 504):
        dot(p, 87, y, 1.2, "#465d57")
        line(p, [(91, y), (100, y)], "#465d57", 1.2)
    rect(p, 137, 491, 17, 12, 2.5, "#efece3", "#465d57", 1.4)
    dot(p, 145, 497, 3.3, "#efece3", "#465d57", 1.2)
    line(p, [(197, 501), (199, 496), (207, 488), (210, 491), (202, 500), (197, 501)], "#465d57", 1.5)


def phone_bar(p, dark=False):
    fg = "white" if dark else INK
    label(p, 22, 20, "9:41", 11, fg, 700)
    rect(p, 88, 6, 77, 19, 10, "#0a0d15")
    for i in range(4):
        rect(p, 188 + 3.2 * i, 17 - i * 1.75, 2.1, 3 + i * 1.75, 1, fg)
    for i in range(3):
        r = 2.7 + i * 2.3
        p.setPen(pen(fg, 1.23))
        p.drawArc(QRectF(209 - r, 19 - r, r * 2, r * 2), 44 * 16, 92 * 16)
    dot(p, 209, 19, 1, fg)
    rect(p, 220, 11, 16, 8, 2, "transparent", fg, 0.8)
    rect(p, 221.5, 12.5, 12, 5, 1, fg)
    rect(p, 237, 13, 1.3, 4, 0.7, fg)
    rect(p, 82, 539, 88, 3.5, 2, fg)


def street_map(p, t, lang):
    # The search result recenters on the park. Pan follows the actual pointer
    # delta and eases a few pixels further after release.
    focus = smooth(7.28, 7.90, t)
    reset = 1 - smooth(9.97, 10.41, t)
    drag = smooth(8.34, 9.12, t) + 0.08 * smooth(9.12, 9.37, t)
    p.save()
    p.translate((38 * focus - 57 * drag) * reset, (-39 * focus + 98 * drag) * reset)
    rect(p, -110, -150, 480, 850, 0, "#f1eee7")
    p.save()
    p.translate(90, 128)
    p.rotate(-19)
    rng = random.Random(61)
    for i in range(-8, 9):
        for j in range(-6, 14):
            x, y = 44 * i, 40 * j
            rect(p, x, y, 40, 36, 3, "#e3e2db" if rng.random() < 0.92 else "#c3e6c9")
            for k in range(2):
                for a in range(3):
                    if rng.random() < 0.73:
                        rect(p, x + 3 + k * 18, y + 3 + 10.5 * a, 16, 9, 1, "#f1efe9")
    for i in range(-4, 6):
        line(p, [(i * 88 - 2, -250), (i * 88 - 2, 610)], "#ffffff", 5.0)
        line(p, [(-320, i * 80 - 2), (310, i * 80 - 2)], "#ffffff", 4.8)
    p.restore()
    river = [(-130, 263), (-28, 304), (107, 345), (157, 346), (260, 306), (380, 288)]
    for width, color in [(77, "#b7e1c7"), (59, "#82c7f8")]:
        line(p, river, color, width)
    for road in [
        [(-84, 69), (28, 114), (138, 129), (355, 68)],
        [(-26, 570), (47, 431), (138, 224), (267, 159), (386, 172)],
        [(76, -87), (163, 93), (196, 203), (268, 441), (285, 629)],
        [(-105, 188), (30, 269), (185, 193), (310, 164)],
        [(-41, 439), (118, 382), (225, 373), (334, 419)],
        [(-59, 142), (20, 207), (198, 480), (232, 654)],
    ]:
        line(p, road, "#d8d4cc", 7.5)
        line(p, road, "#ffffff", 5.8)
    park = [(12, 178), (75, 155), (130, 173), (137, 215), (90, 269), (48, 260), (17, 229)]
    polygon(p, park, "#8bd7a4")
    line(p, [(12, 178), (77, 218), (98, 187), (132, 181)], "#d1f2bf", 3.2)
    line(p, [(44, 253), (64, 211), (73, 155)], "#d1f2bf", 2.8)
    dot(p, 51, 209, 10, "#70c3e3")
    caption(p, 160, 106, "성수동" if lang == "ko" else "Seongsu", 12, "#737e86", 600, "mid")
    caption(p, 74, 241, QUERY[lang], 11, "#1e704b", 650, "mid")
    caption(p, 140, 350, "한강" if lang == "ko" else "Han River", 12, "#2876b4", 600, "mid")
    caption(p, 185, 439, "압구정동" if lang == "ko" else "Apgujeong", 12, "#737e86", 600, "mid")
    loc = (174, 277)
    if focus * reset > 0:
        p.save()
        p.setOpacity(focus * reset)
        route = [loc, (158, 246), (178, 218), (143, 197), (121, 204), (95, 219), (78, 210)]
        line(p, route, "white", 9)
        line(p, route, "#1768f8", 6.5)
        pin(p, 78, 212)
        p.restore()
    dot(p, *loc, 16, "#320886ff")
    dot(p, *loc, 7.3, "#1674fc", "white", 2.7)
    p.restore()


def pin(p, x, y):
    p.save()
    p.translate(x, y)
    polygon(p, [(-9, -12), (0, 1), (9, -12)], "#ed464b")
    dot(p, 0, -18, 12, "#ed464b")
    dot(p, 0, -18, 4.5, "white")
    p.restore()


def maps(p, t, lang):
    def loc(en, ko):
        return ko if lang == "ko" else en

    street_map(p, t, lang)
    search = smooth(4.64, 4.84, t) - smooth(7.19, 7.44, t)
    filled = smooth(T_SEND - 0.04, T_SEND + 0.045, t) - smooth(9.89, 10.06, t)
    if search > 0:
        p.save()
        p.setOpacity(search)
        rect(p, 0, 0, DW, DH, 0, "#31062146")
        p.restore()
    rect(p, 10, 40, 232, 43, 19, "#20071e36")
    rect(p, 10, 37, 232, 43, 19, "white")
    dot(p, 30, 57, 6.8, "transparent", "#586d82", 2)
    line(p, [(35, 62), (40, 67)], "#586d82", 2.4)
    caret = 47
    if filled < 1:
        p.save()
        p.setOpacity(1 - filled)
        caption(p, 52, 65, loc("Search Maps", "장소 검색"), 17, "#758795", 500)
        p.restore()
    if filled > 0:
        p.save()
        p.setOpacity(filled)
        caret = 52 + caption(p, 49, 65, QUERY[lang], 17, INK, 700)

        dot(p, 220, 59, 10, "#93a4b3")
        for a in [-4, 4]:
            line(p, [(216, 59 - a), (224, 59 + a)], "white", 1.9)
        p.restore()
    if 4.73 < t < 7.20 and (t - 4.73) % 0.93 < 0.57:
        line(p, [(caret, 48), (caret, 68)], BLUE, 1.6)
    suggestion = smooth(6.58, 6.75, t) - smooth(7.23, 7.41, t)
    if suggestion > 0:
        p.save()
        p.setOpacity(suggestion)
        p.translate(0, -6 * (1 - suggestion))
        rect(p, 10, 86, 232, 67, 16, "#16071e36")
        rect(p, 10, 83, 232, 67, 16, "white")
        pin(p, 33, 132)
        caption(p, 57, 111, QUERY[lang], 16, INK, 700)
        caption(p, 57, 132, loc("Park  ·  Seongdong-gu", "공원  ·  성동구"), 12, INK2)
        line(p, [(218, 111), (223, 116), (218, 121)], "#8997a2", 1.7)
        p.restore()
    slide = smooth(7.28, 7.76, t) - smooth(9.96, 10.35, t)
    if slide > 0:
        p.save()
        p.translate(0, (1 - slide) * 140)
        rect(p, 5, 422, 242, 155, 21, "#17071e36")
        rect(p, 5, 419, 242, 155, 21, "white")
        rect(p, 107, 426, 38, 4, 2, "#d8dce3")
        caption(p, 20, 458, QUERY[lang], 22, INK, 750, spacing=-0.6)
        caption(p, 20, 477, loc("Park  ·  Seoul", "공원  ·  서울"), 13, INK2)
        rect(p, 20, 487, 212, 35, 11, BLUE)
        caption(p, 126, 510, loc("Directions", "길찾기"), 15, "white", 650, "mid")
        p.restore()


def app_badge(p, name, lang):
    if name == "Notes":
        rect(p, 4, -34, 24, 24, 6, "#ffcb5a")
        for y in (-26, -21, -16):
            line(p, [(10, y), (22, y)], "#79522c", 1.7)
    else:
        rect(p, 4, -34, 24, 24, 6, "#67c9ac")
        line(p, [(9, -17), (16, -28), (23, -17)], "white", 2.4)
    if lang == "ko":
        name = "메모" if name == "Notes" else "지도"
    caption(p, 36, -16, name, 18, "white", 650)


def panel_image(t, lang):
    # Keep the two cards in their real order. The selected app becomes the
    # frontmost card the next time the switcher opens.
    out, p = canvas(DW, DH)
    first = t < 7
    if first:
        enter = smooth(1.78, 2.22, t)
        leave = smooth(3.64, 4.12, t)
        travel = smooth(2.50, 3.14, t)
        front = "Notes"
    else:
        enter = smooth(10.88, 11.31, t)
        leave = smooth(11.78, 12.23, t)
        travel = 0
        front = "Maps"
    k = enter - leave
    back = "Maps" if first else "Notes"
    rect(p, 0, 0, DW, DH, 0, gradient(0, 0, 175, DH, "#132856", "#51419a", "#c35876", "#ffa374"))
    rect(p, 0, 0, DW, DH, 0, glow(20, 150, 200, "#00befb", 190))
    rect(p, 0, 0, DW, DH, 0, glow(236, 303, 240, "#7c41ff", 145))
    size = 1.0 - 0.296 * k
    width = DW * size
    dx = 61 * enter + travel * 150
    # The left card becomes a full-screen view as the cursor selects it.
    xs = {front: dx + leave * (DW + 35 - dx), back: (dx - width - 9) * (1 - leave)}
    for name in (front, back):
        x = xs[name]
        if x >= DW or x + width <= 0:
            continue
        p.save()
        p.translate(x, 84 * k)
        p.scale(size, size)
        if k > 0.35:
            p.save()
            p.setOpacity(smooth(0.35, 1, k))
            app_badge(p, name, lang)
            p.restore()
        rect(p, -2, -1, DW + 4, DH + 6, 24 * k, "#36051e39")
        clip(p, 0, 0, DW, DH, 23 * k)
        if name == "Notes":
            note(p, lang)
        else:
            maps(p, t, lang)
        p.restore()
    phone_bar(p, k > 0.32)
    p.end()
    return out


def folds(p):
    rect(p, 0, 0, WIDTH, HEIGHT, 0, gradient(0, HEIGHT, WIDTH, 0, "#dbd0ff", "#f7f6ff", "#e3dafa"))
    # Soft folds are static, so a GIF frame only needs to repaint the screens.
    for x, y, dx, dy, opacity in [
        (-230, 525, 280, -541, 85),
        (-80, 610, 256, -480, 74),
        (20, 710, 298, -465, 63),
        (171, 775, 352, -420, 50),
    ]:
        path = QPainterPath(QPointF(x, y))
        path.cubicTo(x + 317, y - 290, x + 659, y + 81, WIDTH + dx, dy)
        path.lineTo(WIDTH + dx, HEIGHT + 200)
        path.lineTo(x, HEIGHT + 200)
        path.closeSubpath()
        col = QColor("#ffffff")
        col.setAlpha(opacity)
        p.fillPath(path, gradient(WIDTH * 0.47, 100, WIDTH * 0.67, HEIGHT, col, "#299c82fc", "#147149ef"))
    rect(p, 0, 0, WIDTH, HEIGHT, 0, glow(886, 622, 460, "#c998ff", 120))
    rect(p, 0, 0, WIDTH, HEIGHT, 0, glow(87, 23, 550, "#f9fcff", 175))


def backdrop():
    out, p = canvas(WIDTH, HEIGHT)
    folds(p)

    for radius in range(28, 0, -1):
        for x, y, w, h, r in [(AX, AY, AW, AH, 15), (PX - 10, PY - 10, DW + 20, DH + 20, 43)]:
            rect(
                p, x - radius, y + 8 - radius * 0.5, w + 2 * radius, h + radius * 1.3, r + radius, "#030f1944"
            )
    # Titanium edge and glass, separate from the Qt window on the left.
    for x, y, h in [(-13, 98, 23), (-13, 141, 40), (-13, 192, 40), (DW + 8, 154, 61)]:
        rect(p, PX + x, PY + y, 5, h, 2, "#56647b", "#344159", 0.8)
    rect(
        p,
        PX - 11,
        PY - 11,
        DW + 22,
        DH + 22,
        45,
        gradient(PX, 38, PX + DW, PY + DH, "#525e70", "#d6dce8", "#384558", "#a0aabd", "#525d72"),
        "#45536c",
        1,
    )
    rect(p, PX - 8, PY - 8, DW + 16, DH + 16, 42, "#080c14", "#182233", 1)

    # One short link in the gap between the two surfaces.
    cx = (AX + AW + PX - 11) * 0.5
    y = HEIGHT / 2 - 11
    line(p, [(cx - 67, y), (cx - 23, y)], "#ad8bde", 1.65)
    line(p, [(cx + 23, y), (cx + 67, y)], "#73a7df", 1.65)
    for side in [-1, 1]:
        dot(p, cx + side * 67, y, 3.7, "#905ad9", "white", 1.2)
    mark = QImage(str(DOCS / "site" / "mark.png"))
    p.drawImage(QRectF(cx - 20, y - 20, 40, 40), mark)
    label(p, cx, y + 43, "Wi-Fi / USB", 16, "#6740aa", 650, "mid", spacing=0.35)
    p.end()
    return out


def pointer(p, x, y, press=False, ring=0):
    p.save()
    p.translate(x, y)
    if ring > 0:
        color = QColor("#803ce3")
        color.setAlpha(int((1 - ring) * 220))
        dot(p, 0, 0, 9 + 23 * ring, "transparent", color, 3)
    if press:
        p.scale(0.86, 0.86)
    poly = [(0, 0), (1.5, 28), (9, 21), (15, 32), (21, 28), (15, 17), (25, 16), (0, 0)]
    p.setBrush(QColor("#fafffe"))
    p.setPen(pen("#122032", 1.7))
    p.drawPolygon(QPolygonF([QPointF(x1, y1) for x1, y1 in poly]))
    p.restore()


# Time, horizontal position, vertical position. Coordinates belong to the
# illustrated 252 x 548 display. The one point below it is the toolbar button.
STOPS = [
    (0, 204, 350),
    (0.20, 204, 350),
    (0.74, 126, 540),
    (0.87, 126, 540),
    (1.30, 150, 291),
    (1.88, 150, 291),
    (2.36, 33, 214),
    (2.50, 33, 214),
    (3.14, 183, 214),
    (3.50, 124, 219),
    (3.79, 124, 219),
    (4.54, 97, 60),
    (4.86, 97, 60),
    (5.13, 209, 89),
    (6.84, 209, 89),
    (7.10, 98, 114),
    (7.47, 98, 114),
    (8.21, 165, 197),
    (8.34, 165, 197),
    (9.12, 108, 295),
    (9.32, 108, 295),
    (9.81, 220, 59),
    (10.06, 220, 59),
    (10.80, None, None),
    (11.05, None, None),
    (11.62, 27, 277),
    (11.89, 27, 277),
    (12.46, 204, 350),
    (LENGTH, 204, 350),
]
TAPS = (3.54, 4.62, 7.18, 9.86, 10.79, 11.67)
DRAGS = ((0.81, 1.78), (2.47, 3.19), (8.30, 9.17))


def cursor_position(t, xy, switch):
    def pt(x, y):
        return switch if x is None else xy(x, y)

    for (ta, x1, y1), (tb, x2, y2) in pairwise(STOPS):
        if ta <= t <= tb:
            a, b = pt(x1, y1)
            c, d = pt(x2, y2)
            k = smooth(ta, tb, t)
            return a + (c - a) * k, b + (d - b) * k
    raise ValueError(t)


def paint_input(p, t, xy, switch):
    x, y = cursor_position(t, xy, switch)

    drag = next((a for a, b in DRAGS if a <= t < b), None)
    tap = next((a for a in TAPS if a <= t < a + 0.37), None)
    pressed = drag is not None or (tap is not None and t - tap < 0.11)
    ring = (t - tap) / 0.37 if tap is not None else 0.0
    if drag is not None:
        x0, y0 = cursor_position(drag, xy, switch)
        line(p, [(x0, y0), (x, y)], "#dcffffff", 5)
        line(p, [(x0, y0), (x, y)], "#8544ec", 2.8)
        dot(p, x0, y0, 4.4, "#8544ec", "white", 1.6)
        dot(p, x, y, 13, "#4d701afe", "white", 1.7)
    if (pressed or ring) and not 10.70 < t < 11.20 and not 0.70 < t < 1.80:
        x0, y0 = xy(0, 0)
        x1, y1 = xy(DW, DH)
        cx = PX + (x - x0) * DW / (x1 - x0)
        cy = PY + (y - y0) * DH / (y1 - y0)
        dot(p, cx, cy, 14 + ring * 15, "#478d50ef" if pressed else "transparent", "#a979fa", 2)
        if pressed:
            dot(p, cx, cy, 4.5, "white")
    pointer(p, x, y, pressed, ring)


def render_picker(language, folder):
    """Use the real picker and a detached worker. Keep all names and addresses fictional."""
    with patch.object(desk, "QSettings") as cfg, patch.object(profile, "registered", return_value=True):
        cfg.return_value.contains.return_value = False
        cfg.return_value.value.side_effect = lambda key, *a, **kw: language if key == "language" else None
        window = desk.Window(Engine())
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.resize(406, 454)
        window.show()
        names = ("개인용 iPhone", "업무용 iPhone") if language == "ko" else ("Personal iPhone", "Work iPhone")
        phones = [
            wireless.Phone("a" * 64, names[0], False, True, "192.168.0.24"),
            wireless.Phone("b" * 64, names[1], True, True, "192.168.0.31"),
        ]
        window.picker.show_phones(0, phones, "")
        window.picker.phones.setCurrentRow(1)
        APP.processEvents()
        output = "devices.png" if language == "ko" else "devices.en.png"
        if not window.grab().save(str(folder / output)):
            raise OSError("Could not write the device picker image")
        window.hide()
        window.deleteLater()
        APP.processEvents()


class Demo:
    def __init__(self, language):
        self.language = language
        # Only use the Qt widgets, with a detached worker and fake display.
        self.engine = Engine()
        self.engine.send = lambda *args: None
        with patch.object(desk, "QSettings") as cfg:
            cfg.return_value.contains.return_value = False
            cfg.return_value.value.side_effect = lambda key, *a, **kw: language if key == "language" else None
            self.w = desk.Window(self.engine)
        w = self.w
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.resize(AW, AH)
        w.show()
        self.engine.running = self.engine.enabled = True
        w.status("live", "Wi-Fi")
        w.tick.stop()
        APP.processEvents()
        self.base = backdrop()

    def draw(self, t):
        out = self.base.copy()
        p = QPainter(out)
        p.scale(SCALE, SCALE)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        w = self.w
        im = panel_image(t, self.language)
        w.view.history = (im, im, im.width(), im.height(), 0)
        w.view.edge_mode = (
            "pending"
            if 0.81 <= t < 1.00
            else "home" if 1.00 <= t < 1.49 else "switcher" if 1.49 <= t < 1.78 else ""
        )
        value = next((s for at, s in reversed(TYPED[self.language]) if at <= t < T_SEND), "")
        w.pc.setText(value)

        w.pc.deselect()
        w.pc.clearFocus()
        w.switch_btn.setDown(10.79 <= t < 10.90)
        APP.processEvents()
        pix = w.grab()
        p.save()
        clip(p, AX, AY, AW, AH, 12)
        p.drawPixmap(QRectF(AX, AY, AW, AH), pix, QRectF(pix.rect()))
        p.restore()
        rect(p, AX, AY, AW, AH, 12, "transparent", "#433759", 1.1)
        p.save()
        clip(p, PX, PY, DW, DH, 35)
        p.drawImage(QRectF(PX, PY, DW, DH), im, QRectF(im.rect()))
        p.restore()
        screen = w.view.rect_on_screen

        def xy(a, b):
            return (
                AX + w.view.x() + screen.x() + a * screen.width() / DW,
                AY + w.view.y() + screen.y() + b * screen.height() / DH,
            )

        pos = w.switch_btn.mapTo(w, w.switch_btn.rect().center())
        paint_input(p, t, xy, (AX + pos.x(), AY + min(pos.y(), AH - 34)))
        p.end()
        return out

    def scaled(self, t):
        return self.draw(t).scaled(
            WIDTH, HEIGHT, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )

    def frame(self, t):
        data = self.scaled(t).convertToFormat(QImage.Format.Format_RGB888)
        return Image.frombytes("RGB", (WIDTH, HEIGHT), bytes(data.constBits()))


def make_video(demo, folder):
    """Use the same uncompressed Qt frames for the website and the README."""
    import av

    path = folder / "site" / f"controls.{demo.language}.mp4"
    path.parent.mkdir(exist_ok=True)
    size = WIDTH * 3 // 2, HEIGHT * 3 // 2
    with av.open(str(path), "w", options={"movflags": "+faststart"}) as mux:
        mux.metadata["title"] = (
            "iPhoneDesk | Windows에서 아이폰 제어"
            if demo.language == "ko"
            else "iPhoneDesk | Control your iPhone from Windows"
        )
        stream = mux.add_stream("libx264", rate=VIDEO_FPS)
        stream.metadata["language"] = "kor" if demo.language == "ko" else "eng"
        c = stream.codec_context
        c.width, c.height = size
        c.pix_fmt = "yuv420p"
        c.thread_count = 5
        c.options = {
            "crf": "19",
            "preset": "medium",
            "g": "120",
            "bf": "3",
            "refs": "4",
            "x264-params": "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        }
        for i in range(round(LENGTH * VIDEO_FPS)):
            image = demo.draw(i / VIDEO_FPS)
            # Windows Qt stores the opaque ARGB32 canvas as packed BGRA.
            frame = av.VideoFrame(image.width(), image.height(), "bgra")
            frame.planes[0].update(image.constBits())
            frame = frame.reformat(
                width=size[0],
                height=size[1],
                format="yuv420p",
                dst_colorspace="ITU709",
                interpolation="LANCZOS",
            )
            frame.pts = i
            frame.time_base = Fraction(1, VIDEO_FPS)
            # Seek directly to the chapter starts on both pages.
            if i in (26, 280, 459, 638):
                frame.pict_type = av.video.frame.PictureType.I
            for packet in stream.encode(frame):
                mux.mux(packet)
        for packet in stream.encode(None):
            mux.mux(packet)
    print(path, path.stat().st_size, flush=True)


def encode_video(path, size, rate, frames):
    """Write a silent MP4 from an iterator of packed RGB frames."""
    import subprocess

    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{size[0]}x{size[1]}",
        "-r",
        str(rate),
        "-i",
        "pipe:0",
        "-an",
        "-map_metadata",
        "-1",
        "-c:v",
        "libx264",
        "-crf",
        "23",
        "-preset",
        "slow",
        # The five of this preset would need H.264 level 5.0 for the large AI clips.
        "-refs",
        "4",
        "-threads",
        "4",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(path),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        with encoder.stdin as pipe:
            for frame in frames:
                pipe.write(frame)
        if encoder.wait():
            raise RuntimeError("Could not encode the demo")
    print("Video bytes", path.stat().st_size)


def make_gif(demo, folder):
    # Begin on the app switcher to match the reduced-motion poster.
    samples = [0, 1.65, POSTER, 2.85, 3.40, 5.63, 6.9, 7.77, 9.13, 11.56]
    times = [(POSTER + i / GIF_FPS) % LENGTH for i in range(round(LENGTH * GIF_FPS))]

    palette_source = Image.new("RGB", (WIDTH, HEIGHT * len(samples)))
    for i, t in enumerate(samples):
        palette_source.paste(demo.frame(t), (0, i * HEIGHT))
    # Reserve swatches for the tiny skyline and map. A global histogram
    # alone gives most colors to near-identical dark background shades.
    colors = []

    def sample(source, n):
        values = source.quantize(colors=n, method=Image.Quantize.MEDIANCUT).getpalette()
        colors.extend(values[: 3 * n])

    for hue in (
        "#9a53f5",
        IVORY,
        MUTED,
        INK,
        INK2,
        "#fcfaf5",
        "#0c604d",
        "#227263",
        "#198269",
        "#ffcc70",
        "#ffe6ba",
        "#3f5eac",
        "#82c7f8",
        BLUE,
        "#ed464b",
        "#8bd7a4",
        "#e3e2db",
        "#ffffff",
        "#17151f",
        "#09090d",
        "#c19afb",
        "#211d2b",
        "#111017",
        "#352751",
        "#f1eee7",
    ):
        colors.extend(QColor(hue).getRgb()[:3])
    sample(demo.frame(0).crop((PX + 14, PY + 64, PX + 238, PY + 212)), 50)
    sample(demo.frame(9.20).crop((PX, PY, PX + DW, PY + DH)), 37)
    sample(demo.frame(POSTER).crop((PX, PY, PX + DW, PY + DH)), 40)
    sample(palette_source, 104)

    assert len(colors) == 3 * 256
    palette = Image.new("P", (1, 1))
    palette.putpalette(colors)

    # Dither the backdrop once. Repeating error diffusion across moving
    # screens would shimmer and force a much larger GIF frame on each tick.
    still = demo.frame(times[0]).quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG)
    surfaces = ((AX, AY, AX + AW, AY + AH), (PX, PY, PX + DW, PY + DH))

    def frames():
        for t in times:
            im = demo.frame(t)
            out = still.copy()
            for box in surfaces:
                out.paste(im.crop(box).quantize(palette=palette, dither=Image.Dither.NONE), box)
            yield out

    seq = frames()
    first = next(seq)
    path = folder / f"controls.{demo.language}.gif"
    # GIF delays are in hundredths of a second. Round timestamps to avoid drift.
    ticks = [round(100 * i / GIF_FPS) for i in range(len(times) + 1)]
    delays = [(end - start) * 10 for start, end in pairwise(ticks)]
    first.save(
        path, save_all=True, append_images=seq, duration=delays, loop=0, disposal=1, optimize=True
    )
    print(path, path.stat().st_size, flush=True)


def start_app():
    global APP, FAMILIES
    APP = desk.QApplication([])
    APP.setStyle("Fusion")
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for filename in (
        "segoeui.ttf",
        "seguisb.ttf",
        "segoeuib.ttf",
        "seguibl.ttf",
        "malgun.ttf",
        "malgunbd.ttf",
        "consola.ttf",
        "seguisym.ttf",
    ):
        if (fonts / filename).exists():
            QFontDatabase.addApplicationFont(str(fonts / filename))
    FAMILIES = set(QFontDatabase.families())
    if not {"Segoe UI", "Malgun Gothic"} <= FAMILIES:
        raise SystemExit("Install the Windows Segoe UI and Malgun Gothic fonts before rendering.")
    APP.setFont(QFont("Segoe UI", 10))
    return APP


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--readme", action="store_true", help="Render the README GIFs and posters")
    output.add_argument("--poster-only", action="store_true", help="Render the posters and device pickers")
    output.add_argument(
        "--site-video", action="store_true", help="Render the website MP4s and posters with PyAV"
    )
    parser.add_argument("--language", choices=("en", "ko"), help="Limit rendering to one language")
    parser.add_argument("--out", type=Path, default=DOCS, help="Output directory (default: docs)")
    args = parser.parse_args()
    start_app()
    args.out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as folder, patch.object(desk, "STATE", Path(folder)), patch.object(
        desk.diagnostics, "Activity"
    ):
        for lang in [args.language] if args.language else ["en", "ko"]:
            if not args.readme and not args.site_video:
                render_picker(lang, args.out)
            demo = Demo(lang)
            try:
                poster = args.out / f"overview.{lang}.png"
                if not demo.scaled(POSTER).save(str(poster)):
                    raise OSError(f"Could not write {poster}")
                if args.site_video:
                    make_video(demo, args.out)
                elif not args.poster_only:
                    make_gif(demo, args.out)
            finally:
                demo.w.hide()
                demo.w.deleteLater()
                APP.processEvents()


if __name__ == "__main__":
    main()
