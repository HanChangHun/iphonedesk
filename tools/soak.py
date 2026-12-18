"""Exercise the complete video decoder offline. Generate a short synthetic GOP in RAM."""

import argparse
import asyncio
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import av
import psutil

if not sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from iphonedesk.device.link import VIDEO_QUEUE_SIZE
from iphonedesk.engine import Engine
from support import PORTABLE, VERSION


def generate(width, height, rate):
    codec = av.CodecContext.create("libx265", "w")
    codec.width, codec.height = width, height
    codec.time_base = Fraction(1, rate)
    codec.framerate = Fraction(rate, 1)
    codec.pix_fmt = "yuv420p"
    codec.thread_count = 1
    codec.options = {
        "preset": "ultrafast",
        "tune": "zerolatency",
        "x265-params": "log-level=error:pools=none:frame-threads=1:scenecut=0:repeat-headers=1",
    }
    frames = []
    for tick in range(12):
        frame = av.VideoFrame(width, height, "yuv420p")
        frame.pts = tick
        luma = frame.planes[0]
        data = bytearray([64]) * luma.buffer_size
        start = (tick + 1) * height // 16 * luma.line_size
        data[start : start + luma.line_size * 32] = bytes([196]) * (luma.line_size * 32)
        luma.update(data)
        for plane, value in zip(frame.planes[1:], (152, 80), strict=True):
            plane.update(bytes([value]) * plane.buffer_size)
        frames.extend(codec.encode(frame))
    frames.extend(codec.encode(None))
    if not frames or not frames[0].is_keyframe:
        raise ValueError("No initial keyframe")
    packets = []
    for packet in frames:
        units = re.split(rb"\x00\x00\x00?\x01", bytes(packet))
        payload = b"".join(len(u).to_bytes(4, "big") + u for u in units if u and u[0] >> 1 not in (39, 40))
        packets.append(b"\0\0\0\0" + bytes([0 if packet.is_keyframe else 1]) + payload)
    return packets


async def exercise(duration, rate):
    size = (1206, 2622)
    packets = generate(*size, rate)
    e = Engine()
    e.enabled = True
    e.viewport = ((885, 1925), 0)
    e.loop = asyncio.get_running_loop()
    recoveries = []
    queue = asyncio.Queue(maxsize=VIDEO_QUEUE_SIZE)
    peer = SimpleNamespace(
        _device_disconnected=asyncio.Event(),
        _device_silent=False,
        _active_recv_task=SimpleNamespace(done=lambda: False),
        _display_size=size,
        _display_rotation=0,
        _last_packet_t=e.loop.time(),
        _stream_started_t=e.loop.time(),
        _subscribers={queue: SimpleNamespace(needs_key=False)},
        _request_recovery_idr=lambda reason: recoveries.append(reason),
    )
    m = SimpleNamespace(q=queue, s=peer)
    # Use a scheduled pause long enough to trigger the stale input guard,
    # but shorter than the transport's hard disconnect threshold.
    count = duration * rate
    stale = False
    backlog = 0
    samples = []
    proc = psutil.Process()
    with ThreadPoolExecutor(max_workers=1) as e.pool:
        pump = asyncio.create_task(e.pump(m, e.generation, "synthetic"))
        before = time.monotonic()
        deadline = before
        try:
            for index in range(count):
                if pump.done():
                    await pump
                    raise RuntimeError("Pump exited unexpectedly")
                if index == count // 2:
                    await asyncio.sleep(2.6)
                    stale = not e.can_control(e.generation)
                    deadline += 2.6
                payload = packets[index % len(packets)]
                peer._last_packet_t = e.loop.time()
                await asyncio.wait_for(queue.put(payload), 2)
                backlog = max(backlog, queue.qsize())
                deadline += 1 / rate
                await asyncio.sleep(max(0, deadline - time.monotonic()))
                if index % rate == rate - 1:
                    samples.append(proc.memory_info().rss)
            async with asyncio.timeout(3):
                while not queue.empty():
                    if pump.done():
                        await pump
                        raise RuntimeError("Pump stopped draining")
                    await asyncio.sleep(0.02)
            if not e.can_control(e.generation) or not stale or not recoveries or not e.frames:
                raise RuntimeError("Recovery or stale-input check failed")
            picture, w, h, rotation = e.frames[-1]
            if (picture.rgb.width, picture.rgb.height) != (884, 1922):
                raise RuntimeError("Unexpected Windows presentation size")
            if (w, h, rotation) != (*size, 0):
                raise RuntimeError("Frame changed dimensions")
            result = {
                "version": VERSION,
                "portable": PORTABLE,
                "source": "synthetic",
                "size": size,
                "output_pixels": [picture.rgb.width, picture.rgb.height],
                "offered": count,
                "rendered": e.received,
                "requested_fps": rate,
                "elapsed_s": round(time.monotonic() - before, 2),
                "max_backlog": backlog,
                "memory_mib_after_warmup": round(samples[min(len(samples) - 1, 4)] / 2**20, 1),
                "memory_mib_final": round(samples[-1] / 2**20, 1),
                "memory_mib_peak": round(max(samples) / 2**20, 1),
                "freeze_guard": stale,
                "recovery_requests": len(recoveries),
            }
        finally:
            e.change(False)
            pump.cancel()
            await asyncio.gather(pump, return_exceptions=True)
    if e.frames or e.running:
        raise RuntimeError("Stale frames after shutdown")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seconds", type=int, default=60)
    cli.add_argument("--fps", type=int, choices=[30, 60], default=60)
    args = cli.parse_args()
    if not 6 <= args.seconds <= 120:
        cli.error("Use 6 to 120 seconds")
    print(json.dumps(asyncio.run(exercise(args.seconds, args.fps))))
