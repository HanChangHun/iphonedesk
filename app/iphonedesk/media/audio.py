"""Output-only playback of the phone's system media. No Windows input or audio files."""

import asyncio
import contextlib
import ctypes as ct
from concurrent.futures import ThreadPoolExecutor

from pymobiledevice3.remote.core_device.display_service import DisplayService
from pymobiledevice3.remote.core_device.screen_stream import open_media_receiver

from iphonedesk.device.link import finish_cleanup, stream_uuid

AUDIO_FAILED = "재생 오디오를 사용할 수 없습니다. 화면 공유는 계속됩니다."
CHUNK = 4096
BUFFERS = 6


class Format(ct.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", ct.c_ushort),
        ("channels", ct.c_ushort),
        ("rate", ct.c_uint32),
        ("byte_rate", ct.c_uint32),
        ("alignment", ct.c_ushort),
        ("bits", ct.c_ushort),
        ("extra", ct.c_ushort),
    ]


class Header(ct.Structure):
    _fields_ = [
        ("data", ct.c_void_p),
        ("length", ct.c_uint32),
        ("recorded", ct.c_uint32),
        ("user", ct.c_size_t),
        ("flags", ct.c_uint32),
        ("loops", ct.c_uint32),
        ("next", ct.c_void_p),
        ("reserved", ct.c_size_t),
    ]


class WaveOut:
    """Keep prepared headers and their backing buffers alive until the driver returns them."""

    def __init__(self):
        self.device = ct.c_void_p()
        self.blocks = []

    def open(self):
        self.api = ct.WinDLL("winmm")
        # AAC-ELD is decoded by CoreDevice's PyAV receiver to 48 kHz stereo signed PCM.
        fmt = Format(1, 2, 48000, 192000, 4, 16, 0)
        if self.api.waveOutOpen(ct.byref(self.device), ct.c_uint(-1), ct.byref(fmt), 0, 0, 0):
            raise OSError("Audio output unavailable")
        for _ in range(BUFFERS):
            data = ct.create_string_buffer(CHUNK)
            header = Header(ct.addressof(data), CHUNK)
            if self.api.waveOutPrepareHeader(self.device, ct.byref(header), ct.sizeof(Header)):
                raise OSError("Audio buffer unavailable")
            self.blocks.append((header, data))

    def write(self, message):
        size = len(message) - 4
        if not 0 < size <= CHUNK or size % 4 or int.from_bytes(message[:4], "big") != size:
            raise ValueError("Invalid PCM block")
        for header, data in self.blocks:
            if header.flags & 0x10:  # WHDR_INQUEUE
                continue
            ct.memmove(data, message[4:], size)
            header.length = size
            if self.api.waveOutWrite(self.device, ct.byref(header), ct.sizeof(Header)):
                raise OSError("Playback failed")
            return
        # Do not build up delayed sound behind a busy Windows output device.

    def close(self):
        if self.device.value:
            self.api.waveOutReset(self.device)
            for header, _data in self.blocks:
                self.api.waveOutUnprepareHeader(self.device, ct.byref(header), ct.sizeof(Header))
            self.api.waveOutClose(self.device)
            self.device.value = None
            self.blocks.clear()


async def receive(mirror, valid):
    """Pair only with our current video UUID. Own resources even during a canceled negotiation."""
    stream = mirror.s
    service = stream._audio_service = DisplayService(stream._rsd)
    await service.connect()
    if not valid():
        return
    transport, address = open_media_receiver(service, (4 * 1024 * 1024, 1024 * 1024))
    stream._audio_sock = transport
    answer = await service.start_audio_stream(
        receiver_ip=address,
        receiver_port=transport.port,
        sender_ip=stream._sender_ip,
        client_session_id=stream._shared_session_id,
    )
    session = stream_uuid(answer)
    if session is None or session != stream._shared_session_id:
        raise ValueError("Unrelated audio session")
    mirror.audio_owned = True
    if not valid():
        return
    stream._audio_session_id = session
    config = answer["connection"]["streamConfig"]
    stream._audio_local_ssrc = int(config["RemoteSSRC"])
    stream._audio_remote_ssrc = int(config["LocalSSRC"])
    stream._audio_rtp_highest_seq = stream._audio_rtp_packets_received = 0
    stream._audio_rtcp_dest = (stream._sender_ip, int(config["SourcePort"]))
    stream._audio_recv_task = asyncio.create_task(stream._audio_udp_recv(transport))
    stream._audio_rtcp_task = asyncio.create_task(stream._audio_rtcp_send_loop(transport))


async def play(mirror, valid, started):
    """Run independently of the HEVC and input tasks. A silent phone is valid."""
    loop = asyncio.get_running_loop()
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Phone playback")
    sink = WaveOut()
    stream = mirror.s
    queue = asyncio.Queue(maxsize=BUFFERS)
    try:
        await loop.run_in_executor(worker, sink.open)
        if not valid():
            return
        stream._audio_subscribers[queue] = None
        await asyncio.wait_for(receive(mirror, valid), 6)
        if not valid():
            return
        started()
        while valid():
            if stream._audio_recv_task.done() or stream._audio_rtcp_task.done():
                raise OSError("Audio receiver ended")
            try:
                packet = await asyncio.wait_for(queue.get(), 0.25)
            except TimeoutError:
                continue
            if valid():
                await loop.run_in_executor(worker, sink.write, packet)
    finally:
        stream._audio_subscribers.pop(queue, None)

        async def stop():
            # Do not call the server-wide stop to turn sound off.
            try:
                await loop.run_in_executor(worker, sink.close)
            finally:
                worker.shutdown(wait=False)
                with contextlib.suppress(Exception):
                    await stream._stop_audio_stream()

        await finish_cleanup(stop())
