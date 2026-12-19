"""Resolve one user selection and hand its authenticated tunnel to the streaming worker."""

import asyncio
import contextlib
import time

from pymobiledevice3.services.cryptexd import CryptexdService
from pymobiledevice3.services.mobile_image_mounter import auto_mount

from iphonedesk.device import pairing, wireless
from iphonedesk.device.link import (
    DisplayService,
    NotReady,
    check_phone,
    close_tunnel,
    device_hash,
    find_phone,
    tunnel,
)
from iphonedesk.device.probe import probe
from iphonedesk.diagnostics import Stage


class _Superseded(Exception):
    """The window changed its selection while a device operation was pending."""


class ConnectionAttempt:
    """Keep a request's target and transport fixed even when its reply arrives late."""

    def __init__(self, engine, generation):
        self.engine = engine
        self.generation = generation
        self.target = engine.target
        self.transport = engine.transport
        self.address = engine.address
        self.retry = engine.retry

    def check(self):
        # The Qt thread can revoke a request before asyncio delivers cancellation.
        if not self.engine.current(self.generation):
            raise _Superseded

    def loading(self, message):
        self.check()
        self.engine.say("loading", message, self.generation)

    async def run(self):
        try:
            self.check()
            if self.transport in ("check_usb", "check_wifi"):
                return await self.inspect()
            elif self.transport == "address":
                return await self.set_address()
            elif self.transport == "allow":
                self.loading("USB로 연결한 iPhone을 확인하고 있습니다.")
                await asyncio.wait_for(wireless.add_usb(self.target, check=self.check), 7)
                self.check()
                return "iPhone을 추가했습니다. 연결 방식을 선택하세요."
            elif self.transport == "register":
                return await self.register()
            elif self.transport == "pair":
                return await self.pair()
            elif self.transport == "wifi":
                await self.wifi()
            elif self.transport == "usb":
                await self.usb()
            else:
                raise ValueError("Unknown connection request")
        except _Superseded:
            # The context managers have released the old request's resources.
            return

    async def inspect(self):
        self.loading("화면 공유 상태를 확인하고 있습니다.")
        wifi = self.transport == "check_wifi"
        info = await asyncio.wait_for(probe(wifi, self.target, check=self.check), 20)
        self.check()
        if info["sessions"]:
            message = (
                "활성 미디어 세션 "
                + str(info["sessions"])
                + "개가 있습니다. iPhone에서 연결 기록을 확인하세요."
            )
        elif info["running"]:
            message = "화면 서비스가 실행 중입니다. iPhone에서 연결 기록을 확인하세요."
        else:
            message = "현재 기기 허브 화면 공유가 없습니다."
            if self.target:
                self.engine.share_pending.emit(self.target, False)
        return time.strftime("%H:%M:%S") + "  ·  " + message

    async def set_address(self):
        self.loading("IP 주소를 확인하고 있습니다.")
        await wireless.verify_address(self.target, self.address, check=self.check)
        self.check()
        wireless.save_address(self.target, self.address, check=self.check)
        return (
            "이 PC에 주소를 저장했습니다. Wi-Fi 연결을 누르세요."
            if self.address
            else "저장한 주소를 지웠습니다. 자동 검색은 계속됩니다."
        )

    async def register(self):
        self.loading("USB로 연결한 iPhone을 Wi-Fi에 등록하고 있습니다.")
        name = await asyncio.wait_for(wireless.register(self.target, check=self.check), 30)
        self.check()
        if name:
            self.engine.verified_name.emit(self.target, name)
        return "등록했습니다. 이제 Wi-Fi로 연결할 수 있습니다."

    async def pair(self):
        def notify(step, value):
            self.check()
            # The transient code must never enter status history or a diagnostic report.
            self.engine.pairing_step.emit(self.generation, step, value)

        async def confirm(name):
            self.check()
            await self.engine.review_pairing(self.generation, name)
            self.check()

        def commit(keep):
            if not self.engine.commit_pairing(self.generation, keep):
                raise _Superseded

        self.loading("무선 등록을 준비하고 있습니다.")
        digest, name = await pairing.register(self.address, notify, confirm, check=self.check, commit=commit)
        if self.engine.current(self.generation):
            self.engine.paired.emit(self.generation, digest, name)
        return "등록했습니다. iPhone을 선택하고 Wi-Fi 연결을 누르세요."

    async def prepare_image(self, rsd):
        self.check()
        if self.retry or await asyncio.wait_for(CryptexdService(rsd)._installed_ddi(), 10) is not None:
            raise NotReady("개발자 이미지 상태를 확인해 주세요. iPhone 재연결이 필요합니다.")
        self.loading("Apple 개발자 이미지를 준비하고 있습니다.")
        self.engine.connection_stage(self.generation, Stage.IMAGE)
        await asyncio.wait_for(auto_mount(rsd, replace=False), 60)
        self.check()

    async def prepare_wifi_image(self, rsd):
        try:
            await self.prepare_image(rsd)
        except _Superseded:
            raise
        except Exception:  # noqa: BLE001 - never display library diagnostics or network addresses
            raise NotReady(wireless.IMAGE_FAILED) from None
        self.loading("개발자 이미지를 준비했습니다. Wi-Fi로 다시 연결하고 있습니다.")
        self.engine.connection_stage(self.generation, Stage.TUNNEL)

    async def wifi(self):
        self.loading("선택한 iPhone의 Wi-Fi 연결을 확인하고 있습니다.")
        prepare = self.prepare_wifi_image if self.target and not self.retry else None
        async with wireless.connect(self.target, check=self.check, prepare=prepare) as rsd:
            self.check()
            # A label is optional. Identity comes from the authenticated tunnel.
            if self.target:
                name = ""
                with contextlib.suppress(Exception):
                    name = wireless.display_name(await asyncio.wait_for(rsd.get_value(key="DeviceName"), 1))
                self.check()
                if name:
                    self.engine.verified_name.emit(self.target, name)
            await self.engine.stream(rsd, self.generation, rsd.product_version)

    async def usb(self):
        serial = await asyncio.wait_for(find_phone(self.target), 4)
        if self.retry and self.target != device_hash(serial):
            raise NotReady("선택한 iPhone과 달라서 다시 연결하지 않았습니다.")
        self.loading("iPhone에 연결하는 중입니다.")
        self.engine.connection_stage(self.generation, Stage.CHECK)
        version = await asyncio.wait_for(check_phone(serial), 6)
        for attempt in range(2):
            self.check()
            self.engine.connection_stage(self.generation, Stage.TUNNEL)
            conn = tunnel(serial)
            try:
                rsd = await asyncio.wait_for(conn.aopen(), 10)
                self.check()
                if self.retry and (rsd.udid != serial or not str(rsd.product_type).startswith("iPhone")):
                    raise NotReady("선택한 iPhone과 달라서 다시 연결하지 않았습니다.")
                if DisplayService.SERVICE_NAME in rsd.peer_info["Services"]:
                    await self.engine.stream(rsd, self.generation, version)
                    return
                if attempt:
                    raise NotReady("개발자 이미지 상태를 확인해 주세요. iPhone 재연결이 필요합니다.")
                await self.prepare_image(rsd)
                await asyncio.sleep(1)
            finally:
                await close_tunnel(conn)
