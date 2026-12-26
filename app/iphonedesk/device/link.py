"""In-process CoreDevice video and HID. No HTTP listener."""

import asyncio
import contextlib
import hashlib
import time
import uuid

from pymobiledevice3.exceptions import (
    ChannelClosedError,
    ConnectionFailedError,
    ConnectionTerminatedError,
    DeviceNotFoundError,
    NoDeviceConnectedError,
    NotConnectedError,
    NotPairedError,
    NotTrustedError,
    PairingDialogResponsePendingError,
    PairingError,
    PasscodeRequiredError,
    PasswordRequiredError,
    PyMobileDevice3Exception,
    UserDeniedPairingError,
)
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.remote.core_device.device_info import DeviceInfoService
from pymobiledevice3.remote.core_device.display_service import DisplayService
from pymobiledevice3.remote.core_device.hid_service import (
    DIGITIZER_EDGE_BOTTOM,
    DIGITIZER_EDGE_LEFT,
    DIGITIZER_EDGE_RIGHT,
    DIGITIZER_EDGE_TOP,
    HID_BUTTON_STATE_DOWN,
    HID_BUTTON_STATE_UP,
    TOUCHSCREEN_STATE_CONTACT,
    TOUCHSCREEN_STATE_RELEASE,
)
from pymobiledevice3.remote.core_device.pasteboard_service import (
    POLICY_ALL_PROMISED,
    POLICY_PROMISE_SECONDARY,
    PasteboardService,
    _change_id,
    data_item,
    snapshot_image,
    snapshot_text,
)
from pymobiledevice3.remote.core_device.screen_stream import (
    ScreenStreamServer,
    _SubState,
)
from pymobiledevice3.remote.tunnel_service import CoreDeviceTunnelProxy
from pymobiledevice3.usbmux import list_devices

from iphonedesk.device.profile import NO_WIFI, PIN_REQUIRED, TARGET, NotReady, read_hashes
from iphonedesk.diagnostics import Code

MAX_TEXT = 512 * 1024
MAX_IMAGE = 8 * 1024 * 1024
VIDEO_QUEUE_SIZE = 96
TRANSPORT_ERRORS = (
    ConnectionError,
    asyncio.IncompleteReadError,
    ChannelClosedError,
    ConnectionFailedError,
    ConnectionTerminatedError,
    DeviceNotFoundError,
    NoDeviceConnectedError,
    NotConnectedError,
)
SIDE_BUTTONS = {
    "volume_up": (0xE9, 0.05),
    "volume_down": (0xEA, 0.05),
    "lock": (0x30, 0.05),
    "siri": (0xCF, 1.0),
}
COVER_BUTTONS = ("home", "switcher", "notifications")
UNLOCK_HINT = "iPhone에서 잠금을 푼 뒤 PC에서 Ctrl+H를 누르세요."
UNKNOWN_LOCK = "잠금 상태를 확인하지 못했습니다. iPhone에서 화면을 확인해 주세요."
WAKE_FAILED = "화면을 깨울 수 없습니다. iPhone에서 화면을 켜 주세요."
SLEEP_STATES = ("off", "alwaysOn")


class LinkLost(NotReady):
    """The selected transport was lost or is not reachable yet."""


def device_hash(serial):
    return hashlib.sha256(serial.encode()).hexdigest()


def allowed_phones():
    if TARGET.exists():
        return read_hashes(TARGET)
    if PIN_REQUIRED:
        raise NotReady("이 PC에 등록된 iPhone 정보가 없습니다.")
    return None


def write_hashes(path, pins, *, wifi=False):
    if not pins and not wifi:
        raise NotReady("기기 허용 목록을 비울 수 없습니다.")
    payload = "".join(p + "\n" for p in sorted(pins)) if pins else NO_WIFI + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".sha256.tmp")
        pending.write_text(payload, encoding="ascii")
        pending.replace(path)
    except OSError:
        raise NotReady("설정을 저장할 수 없습니다. 폴더 쓰기 권한을 확인하세요.") from None


def remember(path, digest, *, wifi=False):
    pins = read_hashes(path, wifi=wifi) if path.is_file() else set()
    if digest not in pins:
        write_hashes(path, pins | {digest}, wifi=wifi)


async def usb_devices():
    return {device_hash(d.serial): d.serial for d in await list_devices() if d.connection_type == "USB"}


def choose(devices, target, missing):
    if target is not None:
        if target not in devices:
            raise NotReady(missing)
        return devices[target]
    if not devices:
        raise NotReady(missing)
    if len(devices) != 1:
        raise NotReady("iPhoneDesk에서 연결할 iPhone을 선택해 주세요.")
    return next(iter(devices.values()))


async def find_phone(target=None):
    devices = await usb_devices()
    pins = allowed_phones()
    if pins is not None:
        devices = {digest: serial for digest, serial in devices.items() if digest in pins}
    if target is not None and target not in devices:
        raise LinkLost("선택한 iPhone의 잠금을 풀고 USB로 연결해 주세요.")
    return choose(devices, target, "선택한 iPhone의 잠금을 풀고 USB로 연결해 주세요.")


def tunnel(serial):
    from pymobiledevice3.remote.userspace_tunnel import TunnelProvider, UserspaceRsdTunnel

    async def usb_only():
        ld = await create_using_usbmux(serial=serial, connection_type="USB", autopair=False)
        try:
            return TunnelProvider(await CoreDeviceTunnelProxy.create(ld), ld)
        except BaseException:
            await ld.close()
            raise

    return UserspaceRsdTunnel(
        serial=serial, autopair=False, remotepairing_fallback=False, provider_factory=usb_only
    )


def supported_version(value):
    try:
        major = int(str(value).split(".", 1)[0])
    except (TypeError, ValueError):
        raise NotReady(
            "iOS 버전을 확인하지 못했습니다. iPhone을 다시 연결하세요.", code=Code.VERSION
        ) from None
    if major < 27:
        raise NotReady("화면 공유에는 iOS 27 이상이 필요합니다.", code=Code.UNSUPPORTED)
    return str(value)


def pairing_issue(error):
    """Classify the library's explicit conditions, never arbitrary text from a device."""
    if isinstance(error, (PasscodeRequiredError, PasswordRequiredError)):
        return Code.LOCKED
    if isinstance(
        error, (NotPairedError, NotTrustedError, PairingDialogResponsePendingError, UserDeniedPairingError)
    ):
        return Code.TRUST
    if isinstance(error, PairingError):
        return Code.PAIRING
    return None


def verify_usb(ld, serial):
    if ld.paired is False:
        # Lockdown can return False after the phone rejects a saved host record.
        # In that case there may be no new trust dialog for the user to accept.
        if getattr(ld, "pair_record", None) is not None:
            raise NotReady("USB 페어링 오류입니다. Apple 기기 앱에서 연결을 확인하세요.", code=Code.PAIRING)
        raise NotReady("iPhone에서 이 컴퓨터를 신뢰해 주세요.", code=Code.TRUST)
    if not ld.paired or not ld.udid or not ld.product_type:
        raise NotReady("USB 정보를 읽지 못했습니다. Apple 기기 앱을 확인하세요.", code=Code.USB_READ)
    if ld.udid != serial:
        raise NotReady("USB 기기가 바뀌었습니다. 다시 연결하고 새로고침하세요.", code=Code.IDENTITY)
    if not str(ld.product_type or "").startswith("iPhone"):
        raise NotReady("USB에 연결한 기기가 iPhone인지 확인해 주세요.", code=Code.DEVICE_TYPE)


async def check_phone(serial):
    async with await create_using_usbmux(serial=serial, autopair=False, connection_type="USB") as ld:
        verify_usb(ld, serial)
        if not await ld.get_developer_mode_status():
            raise NotReady(
                "iPhone의 설정 → 개인정보 보호 및 보안에서 개발자 모드를 켜 주세요.", code=Code.DEVELOPER_MODE
            )
        return supported_version(ld.product_version)


def panel_point(x, y, rotation):
    """Map upright coordinates to the physical display in its native orientation."""
    if rotation % 360 == 90:
        x, y = y, 1 - x
    elif rotation % 360 == 180:
        x, y = 1 - x, 1 - y
    elif rotation % 360 == 270:
        x, y = 1 - y, x
    return x, y


def hid(x, y, rotation=0):
    return tuple(round(min(1.0, max(0.0, p)) * 65535) for p in panel_point(x, y, rotation))


async def finish_cleanup(coro):
    """Drain one bounded cleanup even if its caller is cancelled mid-close."""
    cleanup = asyncio.create_task(coro)
    try:
        return await asyncio.shield(cleanup)
    except asyncio.CancelledError:
        await asyncio.gather(cleanup, return_exceptions=True)
        raise


async def close_tunnel(conn):
    with contextlib.suppress(Exception):
        await finish_cleanup(asyncio.wait_for(conn.aclose(), 4))


async def quietly(task, timeout=2):
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await asyncio.wait_for(task, timeout)


class CoverState:
    """The iOS cover sheet is shared by Notification Center and the Lock Screen."""

    def __init__(self):
        self.visible = None
        self.standby = False
        self.from_app = False
        self.revision = 0
        self.changed_at = 0.0
        self.on_change = None
        self.on_media = None
        self.on_sleep = None
        self.refresh_pending = False
        # Older developer images omit backlight events. Keep normal app
        # input working, but require an observed wake for a new cover.
        self.awake = True
        self.wake_confirmed = False
        self.backlight = None
        self.slept = False

    @property
    def can_check_wake(self):
        return self.visible is not None and not self.standby

    def sleeping_panel(self, state):
        # Some iPhones report inactiveOn for a dark Lock Screen. Dimming
        # in an app must never be enough to send the power toggle.
        return state in SLEEP_STATES or (state == "inactiveOn" and self.visible is True)

    @property
    def can_wake(self):
        return self.can_check_wake and self.sleeping_panel(self.backlight)

    def changed(self):
        self.revision += 1
        self.changed_at = time.monotonic()
        if self.can_wake and self.on_sleep:
            self.on_sleep()
        if self.on_media:
            self.on_media()
        if self.on_change:
            self.on_change()

    def update(self, state):
        self.refresh_pending = False
        old, standby = self.visible, self.standby
        value = state.get("lockScreenVisible")
        self.visible = value if isinstance(value, bool) else None
        self.standby = bool(state.get("standByVisible"))
        if old is not self.visible or standby != self.standby:
            self.changed()
        if self.visible is False and not self.standby and self.awake:
            self.from_app = True
        elif self.standby or self.visible is None or old is None:
            self.from_app = False

    def display(self, display):
        # Ignore transient brightness changes. A screen-off event invalidates
        # continuity with the previously interactive foreground app.
        state = display.get("backlightState")
        previous, self.backlight = self.backlight, state
        if state == "activeOn":
            self.wake_confirmed = True
            if not self.awake:
                # Display and lock notifications are independent. Never carry a
                # pre-sleep foreground app into a potentially locked new frame.
                if self.visible is False:
                    self.visible = None
                    self.refresh_pending = True
                self.awake = True
                self.changed()
            if self.visible is False and not self.standby:
                self.from_app = True
        elif state in ("off", "alwaysOn", "inactive", "inactiveOn"):
            self.awake = False
            self.wake_confirmed = False
            self.slept = True
            self.from_app = False
            if previous != state:
                self.changed()

    def allow_text(self):
        if self.visible is not False or self.standby or not self.awake:
            raise NotReady("알림 센터를 닫고 잠금이 해제된 앱에서 입력해 주세요.")

    async def check(self, rsd, action):
        if self.visible is None:
            raise NotReady("iPhone 화면 상태를 확인하지 못했습니다. 다시 연결해 주세요.")
        if not self.awake or self.standby:
            raise NotReady("iPhone 화면을 켜고 잠금을 풀어 주세요.")
        if not self.visible:
            return
        # A visible cover can be locked, authenticated, or Notification Center.
        # Only the manual input queue requests cover_touch and cover_scroll.
        if action in COVER_BUTTONS or action in ("down", "scroll", "gesture", "cover_touch", "cover_scroll"):
            if not self.from_app and not self.wake_confirmed:
                raise NotReady(UNKNOWN_LOCK)
        else:
            self.allow_text()
        # Notification Center also sets lockScreenVisible. Always read
        # protection from the device for this action, even after a denial.
        revision = self.revision
        try:
            protected = await asyncio.wait_for(rsd.get_value(key="PasswordProtected"), 0.8)
        except (PyMobileDevice3Exception, OSError, asyncio.IncompleteReadError, KeyError, ValueError):
            protected = None
        if revision != self.revision:
            raise NotReady("화면이 바뀌었습니다. 다시 시도해 주세요.")
        if protected is True:
            self.from_app = False
            self.slept = True
            if self.wake_confirmed:
                if action == "cover_touch":
                    return
                if action == "cover_scroll":
                    return "browse"
            raise NotReady(UNLOCK_HINT)
        if protected is not False:
            raise NotReady(UNKNOWN_LOCK)


class VideoReports:
    """Observe only RTCP Sender Report counters on the existing video transport."""

    def __init__(self, transport, source):
        self.transport = transport
        self.source = source
        self.timestamp = 0
        self.count = None
        self.seen = 0.0

    async def recv(self, size):
        packet = await self.transport.recv(size)
        if len(packet) >= 2 and packet[1] == 200:
            self.observe(packet, time.monotonic())
        return packet

    def observe(self, packet, now):
        # RFC 3550 §6.4.1. Never use an arbitrary UDP packet as evidence
        # that the last decoded picture still matches the iPhone.
        self.count = None
        if not self.source or len(packet) < 28 or packet[0] >> 6 != 2 or packet[1] != 200:
            return
        length = (int.from_bytes(packet[2:4], "big") + 1) * 4
        if not 28 + 24 * (packet[0] & 31) <= length <= len(packet):
            return
        if int.from_bytes(packet[4:8], "big") != self.source:
            return
        ntp = int.from_bytes(packet[8:16], "big")
        if ntp <= self.timestamp:
            return
        self.timestamp = ntp
        self.count = int.from_bytes(packet[20:24], "big")
        self.seen = now


class DeskStream(ScreenStreamServer):
    def __init__(self, rsd, cover):
        self.cover = cover
        super().__init__(rsd, audio_default_on=False, rctl_enabled=True, motion_idr=False)

    async def _udp_recv_and_depacketize(self, transport):
        self.reports = VideoReports(transport, self._remote_ssrc)
        await super()._udp_recv_and_depacketize(self.reports)

    def _apply_display(self, display):
        self.cover.display(display)
        return super()._apply_display(display)


def stream_uuid(session):
    """Only a client UUID from CoreDevice can identify this app's video session."""
    try:
        value = session["connection"]["options"]["avcMediaStreamOptionClientSessionID"]["uuid"]
        return uuid.UUID(str(value))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def owned_sessions(rows, expected, audio):
    """Only accept a single UUID or its explicitly negotiated video/audio pair."""
    if not isinstance(expected, uuid.UUID) or not isinstance(rows, list):
        return False
    ids = [stream_uuid(row) for row in rows]
    if ids == [expected]:
        return True
    if not audio or ids != [expected, expected]:
        return False

    def system_audio(row):
        connection = row["connection"]
        source = connection.get("source")
        config = connection.get("streamConfig")
        return (isinstance(source, dict) and "audioSystemOutput" in source) or (
            isinstance(config, dict) and "AudioStreamMode" in config
        )

    return sum(system_audio(row) for row in rows) == 1


async def release_owned_stream(rsd, expected, *, audio=False):
    """Some devices supply zero stream tokens. Never stop an ambiguous set of sessions."""
    if not isinstance(expected, uuid.UUID):
        return False

    async def sessions(ds):
        reply = await ds.get_media_stream_server_status()
        rows = reply.get("sessions") if isinstance(reply, dict) else None
        if not isinstance(rows, list):
            return None
        return rows

    def released(active):
        return active is not None and all(stream_uuid(row) not in (None, expected) for row in active)

    requested = False
    try:
        async with DisplayService(rsd) as ds:
            active = await sessions(ds)
            if not owned_sessions(active, expected, audio):
                return released(active)
            # The check and server-wide stop are separate service calls. Do
            # not issue a second stop if the response is lost.
            requested = True
            await ds.stop_media_stream(stop_all=True)
            for delay in (0, 0.10, 0.25):
                if delay:
                    await asyncio.sleep(delay)
                if released(await sessions(ds)):
                    return True
    except (PyMobileDevice3Exception, OSError, asyncio.IncompleteReadError):
        if requested:
            async with DisplayService(rsd) as fresh:
                return released(await sessions(fresh))
    return False


def clip_revision(snapshot):
    revision = _change_id(snapshot) if isinstance(snapshot, dict) else None
    if revision is None or None in revision:
        return None
    return revision


class Mirror:
    point = None
    widget_swipe = None
    receiver = None
    on_open = None
    on_sent = None
    audio_owned = False
    previous_stream = None
    session_valid = None
    input_valid = None
    input_revision = None
    view_only = False
    closed = False

    def __init__(self, rsd):
        self.cover = CoverState()
        self.s = DeskStream(rsd, self.cover)
        self.q = asyncio.Queue(maxsize=VIDEO_QUEUE_SIZE)
        self.jobs = []
        self.point = None
        self.owned = False
        self.released = True
        self.need_refresh = False
        self.last_input = 0.0

    def ensure_session(self):
        if self.closed or (self.session_valid is not None and not self.session_valid()):
            raise NotReady("화면 공유 상태가 바뀌어 입력을 취소했습니다.")

    def ensure_current(self):
        """Recheck after awaiting HID or clipboard I/O. Releases are always allowed."""
        self.ensure_session()
        if self.view_only or (self.input_valid is not None and not self.input_valid()):
            raise NotReady("화면 공유 상태가 바뀌어 입력을 취소했습니다.")
        if self.input_revision is not None and self.cover.revision != self.input_revision:
            raise NotReady("화면이 바뀌어 입력을 취소했습니다. 다시 시도하세요.")

    async def start(self):
        s = self.s
        self.ensure_session()
        async with DisplayService(s._rsd) as ds:
            self.ensure_session()
            status = await ds.get_media_stream_server_status()
            sessions = status.get("sessions")
            if not isinstance(sessions, list):
                raise NotReady("기존 화면 공유 상태를 확인할 수 없습니다.")
            if sessions:
                if self.previous_stream and owned_sessions(sessions, *self.previous_stream):
                    raise LinkLost("이전 공유가 끝난 뒤 다시 연결하세요.")
                raise NotReady("다른 화면 공유 세션을 종료해 주세요.")
        self.ensure_session()
        await s._resolve_display()
        self.ensure_session()
        s._subscribers[self.q] = _SubState()
        if self.on_open:
            self.on_open()
        self.owned = True  # A cancelled start can still create a device-side session.
        starting = asyncio.create_task(s._ensure_fresh_stream())
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            # If the window closes in the middle of stream negotiation, wait for
            # the reply so that close() can release the session on the phone.
            await quietly(starting, 3)
            raise
        self.ensure_session()
        self.jobs = [
            asyncio.create_task(job())
            for job in (
                s._rctl_feedback_loop,
                # Engine.pump schedules a single refinement after motion settles.
                s._display_monitor_loop,
                self.watch_lock,
            )
        ]
        await asyncio.wait_for(s._stream_ready.wait(), 8)
        self.ensure_session()
        if not self.view_only:
            await self.attach_input()
            # HID can open before iOS authorises touch and silently drop reports.
            # Reopen once before the first action. A manual reset also clears this flag.
            self.need_refresh = True

    async def watch_lock(self):
        # Cover visibility is a UI event, not an authentication event.
        while True:
            try:
                async with DeviceInfoService(self.s._rsd) as info:
                    async for state in info.standby_state_updates():
                        self.cover.update(state)
            except Exception:  # noqa: BLE001 - fail closed, even for malformed events
                self.need_refresh = True
            finally:
                self.cover.update({})
            await asyncio.sleep(1.0)

    async def refresh_cover(self):
        """Request the current cover again if our monitor saw no change while asleep."""
        revision = self.cover.revision
        self.cover.refresh_pending = False
        try:
            async with (
                asyncio.timeout(1),
                DeviceInfoService(self.s._rsd) as info,
                contextlib.aclosing(info.standby_state_updates()) as states,
            ):
                state = await anext(states)
                if (
                    state.get("lockScreenVisible") is False
                    and await self.s._rsd.get_value(key="PasswordProtected") is not False
                ):
                    return
                if revision == self.cover.revision and self.cover.visible is None:
                    self.cover.update(state)
        except Exception:  # noqa: BLE001 - stay unavailable until the regular monitor reports
            return

    async def attach_input(self):
        if self.view_only or self.closed:
            raise NotReady("현재 연결은 입력 장치를 사용할 수 없습니다.")
        s = self.s
        loop = asyncio.get_running_loop()
        self.ensure_session()
        await asyncio.sleep(max(0, s._stream_started_t + 0.78 - loop.time()))
        self.ensure_session()
        await s._ensure_hid()
        self.last_input = loop.time()
        self.need_refresh = False

    async def reset_input(self):
        """Reattach input to the existing stream without replaying any user action."""
        if self.point is not None:
            await quietly(self.touch(self.point, False), 0.35)
            self.point = None
        self.need_refresh = True
        await asyncio.wait_for(self.s._stop_hid(), 1.4)
        await asyncio.wait_for(self.attach_input(), 2.5)

    async def prepare_input(self, action="down"):
        s = self.s
        now = asyncio.get_running_loop().time()
        if self.cover.slept and self.cover.awake and self.cover.visible is False and not self.cover.standby:
            self.need_refresh = True
            self.cover.slept = False
        if not self.need_refresh and now - self.last_input > 12 and s._uhs is not None:
            try:
                # Touch reports have no acknowledgement. Check the service
                # itself after idle time, before sending the next gesture.
                reply = await asyncio.wait_for(s._uhs.list_connected_services(), 0.65)
                ids = {service.get("_ServiceID") for service in reply.get("connectedServices", [])}
                self.need_refresh = s._touch_service_id not in ids or (
                    s._kb_service_id is not None and s._kb_service_id not in ids
                )
            except (PyMobileDevice3Exception, OSError, asyncio.IncompleteReadError, KeyError, ValueError):
                self.need_refresh = True
        self.ensure_session()
        if self.need_refresh or s._uhs is None or s._touch_service_id is None:
            await self.reset_input()
        self.ensure_session()
        self.last_input = asyncio.get_running_loop().time()
        mode = await self.cover.check(s._rsd, action)
        self.input_revision = self.cover.revision
        self.ensure_current()
        return mode

    async def browse_cover(self, path):
        """Use only wheel direction for the predefined Lock Screen swipes."""
        self.ensure_current()
        if not self.cover.visible or not self.cover.wake_confirmed or self.point is not None:
            raise NotReady(UNKNOWN_LOCK)
        rotation = self.s._display_rotation
        x1, y1, x2, y2 = path
        ax, ay = panel_point(x1 / 65535, y1 / 65535, -rotation)
        bx, by = panel_point(x2 / 65535, y2 / 65535, -rotation)
        if ax == bx and ay != by:
            # Stay away from the home indicator and the center of the keypad.
            start, end = (0.09, 0.49), (0.09, 0.76)
            forward = by > ay
        elif ay == by and ax != bx:
            start, end = (0.065, 0.37), (0.935, 0.37)
            forward = bx > ax
            # A second left swipe from the main Lock Screen can open Camera.
            # Only offer one return for a widget swipe on this same screen.
            if not forward and self.widget_swipe != (self.cover.revision, rotation):
                return
            self.widget_swipe = None
        else:
            raise NotReady(UNLOCK_HINT)
        if not forward:
            start, end = end, start
        try:
            for step in range(13):
                if step:
                    await asyncio.sleep(1 / 60)
                px = start[0] + (end[0] - start[0]) * step / 12
                py = start[1] + (end[1] - start[1]) * step / 12
                await self.touch(hid(px, py, rotation), rotation=rotation)
        finally:
            if self.point is not None:
                await self.touch(self.point, False)
        if ay == by and forward:
            self.widget_swipe = (self.input_revision, rotation)

    async def swipe_cover(self, *, opening, control_center=False):
        revision = self.cover.revision
        expected_visible = not opening
        self.ensure_current()
        await self.s._ensure_hid()
        self.ensure_current()
        if self.cover.revision != revision or self.cover.visible is not expected_visible:
            raise NotReady("화면이 바뀌었습니다. 다시 시도해 주세요.")
        # The two panels open from opposite ends of the phone's top edge.
        # A manual rotation of the PC view must not change that edge.
        rotation = self.s._display_rotation
        edges = (DIGITIZER_EDGE_TOP, DIGITIZER_EDGE_LEFT, DIGITIZER_EDGE_BOTTOM, DIGITIZER_EDGE_RIGHT)
        edge = edges[(rotation // 90 + (0 if opening else 2)) % 4]
        x, start, end = (0.86 if control_center else 0.22, 0.001, 0.70) if opening else (0.5, 0.999, 0.4)
        await self.s._indigo.drag(
            *panel_point(x, start, rotation),
            *panel_point(x, end, rotation),
            duration=0.31 if opening else 0.25,
            edge=edge,
        )
        if self.on_sent:
            self.on_sent("control_center" if control_center else "notifications")

    async def touch(self, point, down=True, *, rotation=None):
        s = self.s
        previous = self.point
        if down:
            self.ensure_current()
            await s._ensure_hid()
            self.ensure_current()
            if rotation is not None and rotation != s._display_rotation:
                raise NotReady("화면이 바뀌었습니다. 다시 시도해 주세요.")
            # Treat a cancelled write as possibly delivered. Cleanup may
            # release this point, but must never create a fresh HID to do so.
            self.point = point
        elif s._uhs is None or s._touch_service_id is None:
            self.point = None
            return
        state = TOUCHSCREEN_STATE_CONTACT if down else TOUCHSCREEN_STATE_RELEASE
        await s._uhs.send_touchscreen(state, *point, service_id=s._touch_service_id)
        self.point = point if down else None
        if self.on_sent:
            kind = ("down" if previous is None else "drag") if down else "up"
            self.on_sent(kind, [(*(previous or point), *point)])

    async def key(self, *usages):
        s = self.s
        self.ensure_current()
        await s._ensure_keyboard()
        try:
            self.ensure_current()
            self.cover.allow_text()
            await s._uhs.send_keyboard(s._kb_service_id, usages)
            await asyncio.sleep(0.024)
        finally:
            await s._uhs.send_keyboard(s._kb_service_id, ())

    async def paste_keys(self, verify=None):
        """Press Command, then V. Release even if the window was minimized."""
        s = self.s
        self.ensure_current()
        await s._ensure_keyboard()

        async def send(*keys):
            await s._uhs.send_keyboard(s._kb_service_id, keys)

        try:
            self.ensure_current()
            self.cover.allow_text()
            await send(0xE3)
            await asyncio.sleep(0.048)
            if verify:
                self.ensure_current()
                await asyncio.wait_for(verify(), 0.8)
            self.ensure_current()
            self.cover.allow_text()
            await send(0xE3, 0x19)
            await asyncio.sleep(0.060)
            await send(0xE3)
            await asyncio.sleep(0.025)
        finally:
            await send()

    @staticmethod
    def clip_matches(snapshot, payload):
        if isinstance(payload, str):
            return snapshot_text(snapshot) == payload
        pic = snapshot_image(snapshot)
        return pic is not None and pic[1] == payload

    async def write_clipboard(self, request):
        if self.receiver is not None:
            return await self.receiver.write(request)
        return await request

    @staticmethod
    def validate_payload(payload):
        if not payload:
            raise NotReady("클립보드에 텍스트나 이미지가 없습니다.")
        if isinstance(payload, bytes):
            if len(payload) > MAX_IMAGE:
                raise NotReady("PNG 이미지 크기가 8 MB를 넘습니다.")
        elif len(payload.encode("utf-8")) > MAX_TEXT:
            raise NotReady("텍스트는 한 번에 512 KB까지 복사할 수 있습니다.")

    async def previous_clipboard(self, pb):
        """Snapshot only data we can restore without changing its format."""
        # The composer is temporary. Some rich items cannot be re-created.
        head = await pb.get(data_policy=POLICY_ALL_PROMISED)
        possible = head.get("pasteboard", {}).get("items", [])
        if any("public.rtf" in i.get("types", []) or len(i.get("types", [])) > 8 for i in possible):
            raise NotReady("서식을 복원할 수 없습니다. PC에서 복사한 뒤 Ctrl+V를 누르세요.")
        self.ensure_current()
        original = await pb.get()
        revision = clip_revision(head)
        if revision is None or revision != clip_revision(original):
            raise NotReady("iPhone 클립보드가 바뀌어 입력을 취소했습니다. 다시 시도하세요.")
        previous = original.get("pasteboard", {}).get("items")
        if previous is None or any(
            not isinstance(item.get("data", {}).get(uti, {}).get("data"), bytes)
            for item in previous
            for uti in item.get("types", [])
        ):
            raise NotReady("클립보드를 보존할 수 없습니다. PC에서 복사한 뒤 Ctrl+V를 누르세요.")
        return previous

    async def transfer(self, payload, *, paste=True, restore=False, typing=False):
        """Explicit transfer to the phone. Never read the Windows clipboard in the background."""
        self.ensure_current()
        self.validate_payload(payload)
        if paste:
            await self.s._ensure_keyboard()
        self.ensure_current()
        async with PasteboardService(self.s._rsd) as pb:
            self.ensure_current()
            previous = await self.previous_clipboard(pb) if restore else None
            self.ensure_current()
            self.cover.allow_text()
            written = None
            try:
                if isinstance(payload, bytes):
                    sent = await self.write_clipboard(pb.set([data_item("public.png", payload)]))
                else:
                    sent = await self.write_clipboard(pb.set_text(payload))
                written = clip_revision(sent)

                async def verify():
                    current = await pb.get(data_policy=POLICY_PROMISE_SECONDARY)
                    if not self.clip_matches(current, payload) or (
                        written is not None and written != clip_revision(current)
                    ):
                        raise NotReady("iPhone 클립보드가 바뀌어 붙여넣기를 취소했습니다.")
                    return clip_revision(current)

                # A delayed write still needs a revision for safe restoration.
                # Never start a paste after the selection or permission changed.
                if written is not None:
                    self.ensure_current()
                verified = await verify()
                # Some service versions omit metadata from SET_REPLY.
                if written is None:
                    written = verified
                if paste:
                    await asyncio.sleep(0.09)
                    await self.paste_keys(verify)
                    if restore:
                        await asyncio.sleep(0.22 if typing else 1.0)
            finally:
                if previous is not None and written is not None:
                    async with asyncio.timeout(1.5):
                        current = await pb.get(data_policy=POLICY_PROMISE_SECONDARY)
                        if written == clip_revision(current) and self.clip_matches(current, payload):
                            await self.write_clipboard(pb.set(previous))

    async def paste(self, text):
        await self.transfer(text, restore=True)

    async def gesture(self, paths, duration, *, kind="gesture"):
        s = self.s
        self.ensure_current()
        await s._ensure_hid()
        self.ensure_current()
        await s._uhs.multi_drag(
            paths, steps=max(6, round(duration * 55)), duration=duration, service_id=s._touch_service_id
        )
        if self.on_sent:
            self.on_sent(kind, paths)

    async def switcher(self):
        # Indigo's hardware Home button works on a Face ID phone too. Two short
        # presses yield the switcher without touching the foreground app's UI.
        await self.home()
        await asyncio.sleep(0.09)
        await self.home()

    async def home(self):
        await self.button("home")

    async def sleeping_display(self):
        """Check all built-in panels before using the side button, which is a toggle."""
        s = self.s
        revision = self.cover.revision
        async with DeviceInfoService(s._rsd) as info:
            reply = await info.get_display_info()
        panels = [d for d in reply["displays"] if not d.get("external")]
        current = next((d for d in panels if d.get("displayId") in (s._display_id, str(s._display_id))), None)
        if current is None or self.cover.revision != revision:
            return False
        if current.get("backlightState") == "activeOn":
            self.cover.display(current)
        return all(self.cover.sleeping_panel(d.get("backlightState")) for d in panels)

    async def wake(self):
        self.ensure_current()
        s = self.s
        if not self.cover.can_check_wake or self.point is not None:
            raise NotReady(WAKE_FAILED)
        await s._ensure_hid()
        self.ensure_current()
        if not await self.sleeping_display():
            raise NotReady(WAKE_FAILED)
        self.ensure_current()
        if not self.cover.can_check_wake:
            raise NotReady(WAKE_FAILED)
        await self._press("wake", *SIDE_BUTTONS["lock"])

    async def button(self, name):
        usage, hold = (0x40, 0.062) if name == "home" else SIDE_BUTTONS[name]
        s = self.s
        self.ensure_current()
        await s._ensure_hid()
        self.ensure_current()
        await self._press(name, usage, hold)

    async def _press(self, name, usage, hold):
        send = self.s._indigo.send_button
        try:
            await send(0x0C, usage, HID_BUTTON_STATE_DOWN)
            if self.on_sent:
                self.on_sent(name)
            await asyncio.sleep(hold)
        finally:
            await send(0x0C, usage, HID_BUTTON_STATE_UP)

    async def close(self):
        if self.closed:
            return self.released
        self.closed = True
        self.released = not self.owned
        s = self.s
        s._subscribers.clear()
        for t in self.jobs:
            t.cancel()
        if self.jobs:
            await asyncio.gather(*self.jobs, return_exceptions=True)
        if self.point is not None:
            await quietly(self.touch(self.point, False), 0.5)
        if s._hid_worker_task is not None:
            s._hid_worker_task.cancel()
            await asyncio.gather(s._hid_worker_task, return_exceptions=True)
        await quietly(s._stop_hid())
        try:
            if self.owned:
                with contextlib.suppress(Exception):
                    options = {"audio": True} if self.audio_owned else {}
                    self.released = await asyncio.wait_for(
                        release_owned_stream(s._rsd, s._shared_session_id, **options), 2.5
                    )
        finally:
            await quietly(s._stop_active_stream(), 3)
        return self.released
