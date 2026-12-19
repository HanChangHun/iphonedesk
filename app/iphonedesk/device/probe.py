"""Check Device Hub status without starting a stream or pairing a new phone."""

from iphonedesk.device import pairing, wireless
from iphonedesk.device.link import DisplayService, NotReady, check_phone, find_phone, tunnel


async def read_status(rsd, version, *, check=wireless.standalone):
    check()
    if DisplayService.SERVICE_NAME not in rsd.peer_info["Services"]:
        raise NotReady("개발자 화면 서비스가 열려 있지 않아 상태를 확인할 수 없습니다.")
    async with DisplayService(rsd) as ds:
        check()
        status = await ds.get_media_stream_server_status()
        running = status.get("running")
        sessions = status.get("sessions")
        if not isinstance(sessions, list) or not isinstance(running, bool):
            raise NotReady("iPhone에서 세션 수를 확인하지 못했습니다.")
        return {"ios": version, "running": running, "sessions": len(sessions)}


async def probe(wifi=False, target=None, *, check=wireless.standalone):
    check()
    pairing.require_ready()
    if wifi:
        async with wireless.connect(target, check=check) as rsd:
            return await read_status(rsd, rsd.product_version, check=check)
    serial = await find_phone(target)
    check()
    version = await check_phone(serial)
    check()
    async with tunnel(serial) as rsd:
        return await read_status(rsd, version, check=check)
