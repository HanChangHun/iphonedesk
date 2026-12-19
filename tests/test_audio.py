"""Phone system output only. All Windows driver calls and device requests are fakes."""

import asyncio
import ctypes as ct
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from iphonedesk.device import link
from iphonedesk.engine import Engine
from iphonedesk.media import audio
from iphonedesk.media.diagnostics import Options
from iphonedesk.media.session import MediaSession
from tests.fixtures import app_screen, service_context, stop_task, video_frame


def row(session, *, sound=False):
    return {
        "connection": {
            "options": {"avcMediaStreamOptionClientSessionID": {"uuid": session}},
            "streamConfig": {"AudioStreamMode": 8, "RemoteSSRC": 2, "LocalSSRC": 3, "SourcePort": 4000}
            if sound
            else {"VideoStreamMode": 1},
        }
    }


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()

        def open_device(handle, _mapper, fmt, *_):
            self.assertEqual((fmt._obj.channels, fmt._obj.bits, fmt._obj.rate), (2, 16, 48000))
            handle._obj.value = 4
            return 0

        self.api.waveOutOpen.side_effect = open_device
        self.api.waveOutPrepareHeader.return_value = 0

        def write(_device, pointer, _size):
            pointer._obj.flags |= 0x10
            return 0

        self.api.waveOutWrite.side_effect = write
        self.enterContext(patch.object(audio.ct, "WinDLL", return_value=self.api))
        self.sink = audio.WaveOut()
        self.addCleanup(self.sink.close)

    def test_windows_struct_sizes_and_bounded_reuse(self):
        self.assertEqual(ct.sizeof(audio.Format), 18)
        self.assertEqual(ct.sizeof(audio.Header), 48)
        self.sink.open()
        chunk = (1920).to_bytes(4, "big") + b"\x1c" * 1920
        for _ in range(audio.BUFFERS + 10):
            self.sink.write(chunk)
        self.assertEqual(self.api.waveOutWrite.call_count, audio.BUFFERS)
        block, pcm = self.sink.blocks[0]
        self.assertEqual(bytes(pcm[: block.length]), chunk[4:])
        block.flags = 3
        self.sink.write(chunk)
        self.assertEqual(self.api.waveOutWrite.call_count, audio.BUFFERS + 1)
        self.sink.close()
        self.api.waveOutReset.assert_called_once()
        self.api.waveOutClose.assert_called_once()
        self.assertEqual(self.api.waveOutUnprepareHeader.call_count, audio.BUFFERS)
        self.api.waveInOpen.assert_not_called()

    def test_bad_pcm_and_partial_open_are_cleaned_up(self):
        self.api.waveOutPrepareHeader.side_effect = [0, 1]
        with self.assertRaises(OSError):
            self.sink.open()
        for frame in (b"", b"\0\0\0\4bad", b"\0\0\0\3abc", b"\0\0\0\0"):
            with self.assertRaises(ValueError):
                self.sink.write(frame)
        self.sink.close()
        self.api.waveOutUnprepareHeader.assert_called_once()
        self.api.waveOutClose.assert_called_once()


class PhoneOutputTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = Engine()
        self.engine.loop = asyncio.get_running_loop()
        self.engine.change(True, "usb", "phone")
        self.engine.running = True
        self.mirror = link.Mirror(NS(service=NS(address=("::1", 1234))))
        self.mirror.cover = app_screen()
        self.s = self.mirror.s
        self.s._sender_ip = "::1"
        self.s._shared_session_id = uuid4()
        self.ready = asyncio.Event()
        self.service = AsyncMock()
        self.service.start_audio_stream.return_value = row(self.s._shared_session_id, sound=True)
        self.socket = Mock(port=9000)
        self.output = Mock()
        self.enterContext(patch.object(audio, "WaveOut", return_value=self.output))
        self.enterContext(patch.object(audio, "DisplayService", return_value=self.service))
        self.enterContext(patch.object(audio, "open_media_receiver", return_value=(self.socket, "::2")))
        self.s._stop_active_stream = AsyncMock()
        self.s._audio_udp_recv = self.produce
        self.s._audio_rtcp_send_loop = self.waiting
        self.media = self.engine.media = MediaSession(self.engine, self.mirror, self.engine.generation)
        self.media.observe(video_frame(), self.mirror.cover.revision, 0, False)
        self.addAsyncCleanup(self.media.close)
        self.addCleanup(self.engine.saves.close)

    async def waiting(self, transport):
        await asyncio.Event().wait()

    async def produce(self, transport):
        for queue in self.s._audio_subscribers:
            queue.put_nowait(b"\0\0\0\4abcd")
        self.ready.set()
        await self.waiting(transport)

    def toggle(self, on):
        self.media.request("audio", on, None, Options(), self.mirror.cover.revision)

    async def test_only_system_output_with_same_uuid_stops_locally(self):
        self.assertEqual(self.media.sound, "off")
        self.assertFalse(self.s._audio_subscribers)
        self.toggle(True)
        task = self.media.playback
        async with asyncio.timeout(2):
            await self.ready.wait()
            while not self.output.write.called:
                await asyncio.sleep(0.01)
        self.assertEqual(self.media.sound, "on")
        self.service.start_audio_stream.assert_awaited_once_with(
            receiver_ip="::2",
            receiver_port=9000,
            sender_ip="::1",
            client_session_id=self.s._shared_session_id,
        )
        self.output.write.assert_called_once_with(b"\0\0\0\4abcd")
        self.toggle(False)
        await asyncio.gather(task, return_exceptions=True)
        self.output.close.assert_called_once()
        self.assertEqual(self.media.sound, "off")
        self.assertFalse(self.s._audio_subscribers)
        self.service.stop_media_stream.assert_not_awaited()
        self.s._stop_active_stream.assert_not_awaited()
        self.socket.close.assert_called_once()
        self.assertTrue(self.engine.can_control(self.engine.generation))

    async def test_initialization_failure_never_touches_video_or_input(self):
        notices = []
        self.engine.media_notice.connect(lambda _, text: notices.append(text))
        self.output.open.side_effect = OSError("personal path")
        self.toggle(True)
        await self.media.playback
        await asyncio.sleep(0)
        self.assertEqual(notices, [audio.AUDIO_FAILED])
        self.assertEqual(self.media.sound, "off")
        self.service.connect.assert_not_awaited()
        self.assertTrue(self.engine.can_control(self.engine.generation))
        self.s._stop_active_stream.assert_not_awaited()

    async def test_wrong_audio_session_is_not_claimed(self):
        self.service.start_audio_stream.return_value = row(uuid4(), sound=True)
        self.toggle(True)
        await self.media.playback
        self.assertFalse(self.mirror.audio_owned)
        self.socket.close.assert_called_once()
        self.service.close.assert_awaited_once()
        self.output.write.assert_not_called()
        self.s._stop_active_stream.assert_not_awaited()

    async def test_canceled_setup_cleans_receiver_before_any_playback(self):
        async def block(**kwargs):
            self.ready.set()
            await asyncio.Event().wait()

        self.service.start_audio_stream.side_effect = block
        self.toggle(True)
        task = self.media.playback
        await asyncio.wait_for(self.ready.wait(), 1)
        self.mirror.cover.display({"backlightState": "off"})
        await asyncio.gather(task, return_exceptions=True)
        self.output.write.assert_not_called()
        self.socket.close.assert_called_once()
        self.assertFalse(self.s._audio_subscribers)
        self.assertIsNone(self.media.playback)
        self.assertEqual(self.media.sound, "off")

    async def test_cancel_before_task_starts_does_not_prevent_reenabling(self):
        self.toggle(True)
        self.toggle(False)
        await asyncio.gather(self.media.playback, return_exceptions=True)
        self.assertIsNone(self.media.playback)
        self.toggle(True)
        await asyncio.wait_for(self.ready.wait(), 1)
        await stop_task(self.media.playback)

    async def test_server_wide_stop_requires_sole_owner_and_exact_verified_audio_pair(self):
        ident = self.s._shared_session_id
        pair = [row(ident), row(ident, sound=True)]
        for rows, enabled, can_stop in (
            (pair, True, True),
            (pair, False, False),
            (pair * 2, True, False),
            ([row(ident), row(uuid4(), sound=True)], True, False),
            ([row(ident)] * 2, True, False),
            ([{}, row(ident)], True, False),
        ):
            ctx, device = service_context()
            device.get_media_stream_server_status.side_effect = [{"sessions": rows}, {"sessions": []}]
            with (
                self.subTest(rows=rows, enabled=enabled),
                patch.object(link, "DisplayService", return_value=ctx),
            ):
                self.assertEqual(await link.release_owned_stream(None, ident, audio=enabled), can_stop)
                self.assertEqual(device.stop_media_stream.await_count, int(can_stop))
