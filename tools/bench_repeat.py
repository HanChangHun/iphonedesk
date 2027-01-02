"""Measure synthetic phone input. Only --live sends generated data to the installed Codex CLI."""

import argparse
import asyncio
import json
import re
import sys
import time
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
from PIL import Image, ImageDraw
from PySide6.QtCore import QCoreApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from iphonedesk.chat import Chat
from iphonedesk.chat_options import Options
from iphonedesk.commands import reader
from iphonedesk.commands.chat import PhoneAccess
from iphonedesk.commands.control import Commands
from iphonedesk.engine import Engine
from iphonedesk.inputs import InputQueue
from tests.fixtures import stop_task
from tests.test_commands import FakePhone

SCORES = (6382, 7149, 7852, 8820)
WATCH = {"x": 270, "y": 686, "width": 204, "height": 78, "kind": "number", "every": 2}
MAIN = Options("codex", "gpt-6.3-astra", "medium")
LIGHT = Options("codex", "gpt-6-luna", "low")
REPORT = "아래 Collect 버튼을 총 8번 누르고 2번 누를 때마다 그때의 Score 숫자를 기록해 주세요. 마지막에 숫자 네 개만 순서대로 알려 주세요."
STOP = "아래 Collect 버튼을 최대 8번 누르되, 2번 누를 때마다 Score를 읽어서 7000 이상이면 즉시 그만 누르세요. 마지막에 몇 번 눌렀는지, 그때의 점수만 알려 주세요."
LIMIT = " 반복 탭 기능을 활용하고, 지정한 횟수를 넘기거나 다시 시도하지 마세요."


def counter(value, waiting=False):
    image = Image.new("RGB", (660, 1440), "#e0ebe2")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((30, 640, 630, 1100), radius=24, fill="white")
    draw.text((90, 700), "Score", fill="#553366", font_size=34)
    draw.text((300, 700), f"{value:,}", fill="#101112", font_size=36)
    if not waiting:
        draw.rounded_rectangle((70, 920, 590, 1040), radius=12, fill="#602089")
        draw.text((330, 980), "Collect", fill="white", font_size=34, anchor="mm")
    return av.VideoFrame.from_image(image).reformat(format="yuv420p"), *image.size, 0


@asynccontextmanager
async def phone(count, scoring):
    """Exercise the input queue and frame checks with a simulated 420 ms button transition."""
    loop = asyncio.get_running_loop()
    engine = Engine()
    engine.enabled = engine.running = True
    engine.loop = loop
    engine.frame_time = time.monotonic()
    engine.idle_frame = SimpleNamespace(receiving=lambda: True, confirmed=lambda _: True)
    mirror = FakePhone()
    control = engine.control = Commands(engine, mirror, engine.generation)
    revision = mirror.cover.revision
    control.observe(counter(5000), False, revision)
    engine.inputs = InputQueue(engine, mirror, engine.generation)
    consumer = asyncio.create_task(engine.inputs.run())
    handles = []
    touch = mirror.touch

    async def update(point, down=True):
        if down and len(mirror.trace) >= 2 * count:
            raise ValueError
        await touch(point, down)
        if not down:
            n = len(mirror.trace) // 2
            value = SCORES[n // 2 - 1] if scoring and n % 2 == 0 else 5000 + n * 379
            for delay, waiting in ((0.1, True), (0.42, False)):
                handles.append(
                    loop.call_later(delay, control.observe, counter(value, waiting), True, revision)
                )

    mirror.touch = update
    try:
        yield engine, mirror
    finally:
        for handle in handles:
            handle.cancel()
        control.close()
        await stop_task(consumer)


def authorize(access, options):
    if not access.grant("full"):
        raise RuntimeError("Synthetic grant failed")
    access.review = lambda *args: args[-1]()
    access.reader_options = options


async def call(access, name, **args):
    future = asyncio.get_running_loop().create_future()
    access.begin("iphone_" + name, args, future.set_result)
    reply = await asyncio.wait_for(future, 125)
    return json.loads(reply["contentItems"][0]["text"])


async def trial(count, interval=None, *, options=None, full=False, bundle=False):
    assistant = reader.Reader(options) if options else None
    async with phone(count, bool(assistant)) as (engine, mirror):
        access = PhoneAccess(engine)
        authorize(access, options)
        args = {"x": 330, "y": 980, "count": count}
        if interval:
            args["interval_ms"] = interval
        if assistant:
            args["watch"] = WATCH.copy()
            if not bundle:
                # Force a separate read each time. This goal is never reached.
                args["watch"]["at_least"] = 999999999
        with (
            patch.object(engine.control, "_screen", wraps=engine.control._screen) as screens,
            patch.object(reader, "Reader", return_value=assistant) if assistant else nullcontext(),
            patch.object(reader, "crop", lambda image, *_: image) if full else nullcontext(),
        ):
            started = time.perf_counter()
            args["view"] = (await call(access, "screen"))["view"]
            result = await call(access, "repeat_tap", **args)
            seconds = round(time.perf_counter() - started, 3)
        usage = assistant.usage if assistant else []
        expected = [[2 * i, n] for i, n in enumerate(SCORES, 1)] if assistant else []
        print(
            json.dumps(
                {
                    "model": options.model if options else "local",
                    "interval_ms": interval or "default",
                    "area": "full" if full else "crop" if assistant else None,
                    "bundle": bundle,
                    "seconds": seconds,
                    "screens": screens.await_count,
                    "calls": len(usage),
                    "tokens": sum(u["totalTokens"] for u in usage if u),
                    "result": result,
                }
            ),
            flush=True,
        )
        if (
            result.get("visible_updates") != count
            or result.get("observations", []) != expected
            or len(mirror.trace) != count * 2
            or screens.await_count != 1
            or not all(usage)
        ):
            raise RuntimeError("Incomplete run or incorrect reading")


class MeasuredChat(Chat):
    usage = None

    def _event(self, method, params):
        if method == "thread/tokenUsage/updated":
            self.usage = params["tokenUsage"]["total"]
        super()._event(method, params)

    def _tool(self, request_id, params):
        tool = params["tool"]
        if (
            tool not in ("iphone_status", "iphone_screen", "iphone_tap", "iphone_repeat_tap")
            or len(self.calls) >= 14
        ):
            self.stop()
            return
        args = params["arguments"]
        if tool.endswith("_tap") and not (
            70 <= args.get("x", -1) <= 590 and 920 <= args.get("y", -1) <= 1040
        ):
            self.stop()
            return
        super()._tool(request_id, params)


async def conversation(app, stop, monitored):
    # Include the real tool schema and main model's entire context, even cached input.
    async with phone(8, True) as (engine, mirror):
        client = MeasuredChat(engine, options=replace(MAIN, fast=stop))
        authorize(client.access, LIGHT if monitored else None)
        workers = []
        real_reader = reader.Reader

        def new_reader(options):
            workers.append(real_reader(options))
            return workers[-1]

        result = []
        client.finished.connect(lambda text, reason: result.append((text, reason)))
        try:
            with patch.object(reader, "Reader", side_effect=new_reader):
                started = time.perf_counter()
                client.ask((STOP if stop else REPORT) + LIMIT, [])
                async with asyncio.timeout(120):
                    while not result:
                        app.processEvents()
                        await asyncio.sleep(0.005)
                seconds = round(time.perf_counter() - started, 3)
        finally:
            client.stop()
        text, reason = result[0]
        numbers = re.sub(r"(?<=[0-9]),(?=[0-9]{3}(?![0-9]))", "", text)
        values = tuple(map(int, re.findall(r"[0-9]+", numbers)))
        usages = [client.usage, *(usage for worker in workers for usage in worker.usage)]
        if not all(usages):
            raise RuntimeError(f"Missing usage data ({reason})")
        correct = (
            reason == "done"
            and values == ((4, 7149) if stop else SCORES)
            and len(mirror.trace) == (8 if stop else 16)
            and bool(workers) == monitored
        )
        print(
            json.dumps(
                {
                    "task": "stop" if stop else "report",
                    "monitor": monitored,
                    "correct": correct,
                    "seconds": seconds,
                    "taps": len(mirror.trace) // 2,
                    "values": values,
                    "tool_calls": len(client.calls),
                    "reader_calls": len(usages) - 1,
                    "tokens": sum(u["totalTokens"] for u in usages),
                    "cached": sum(u["cachedInputTokens"] for u in usages),
                }
            ),
            flush=True,
        )
        return correct


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--taps", type=int, choices=range(2, 101), default=8, metavar="2..100")
    parser.add_argument(
        "--live",
        choices=("readers", "report", "stop"),
        help="Use real Codex quota for a synthetic comparison",
    )
    args = parser.parse_args()
    if args.live == "readers":
        for options, full, bundle in (
            (MAIN, True, False),
            (MAIN, False, False),
            (LIGHT, False, False),
            (MAIN, False, True),
            (LIGHT, False, True),
        ):
            await trial(8, options=options, full=full, bundle=bundle)
    elif args.live:
        app = QCoreApplication([])
        results = [await conversation(app, args.live == "stop", enabled) for enabled in (False, True)]
        if not all(results):
            raise RuntimeError("Unexpected route, tap count or answer")
    else:
        await trial(args.taps, 1000)
        await trial(args.taps)


if __name__ == "__main__":
    asyncio.run(main())
