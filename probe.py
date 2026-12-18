"""Check Device Hub status without starting a stream or pairing a new phone."""

import asyncio
import json
import logging
import sys

import wireless
from link import DisplayService, NotReady, check_phone, find_phone, tunnel


async def read_status(rsd, version):
    if DisplayService.SERVICE_NAME not in rsd.peer_info["Services"]:
        raise NotReady("개발자 화면 서비스가 열려 있지 않아 상태를 확인할 수 없습니다.")
    async with DisplayService(rsd) as ds:
        status = await ds.get_media_stream_server_status()
        running = status.get("running")
        sessions = status.get("sessions")
        if not isinstance(sessions, list) or not isinstance(running, bool):
            raise NotReady("iPhone에서 세션 수를 확인하지 못했습니다.")
        return {"ios": version, "running": running, "sessions": len(sessions)}


async def probe(wifi=False, target=None):
    if wifi:
        async with wireless.connect(target) as rsd:
            return await read_status(rsd, rsd.product_version)
    serial = await find_phone(target)
    version = await check_phone(serial)
    async with tunnel(serial) as rsd:
        return await read_status(rsd, version)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    wifi = "--wifi" in sys.argv
    try:
        data = asyncio.run(asyncio.wait_for(probe(wifi), timeout=20))
    except NotReady as e:
        data = {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - never expose phone identifiers in the status message
        data = {
            "error": wireless.NO_ROUTE
            if wifi
            else "iPhone 잠금과 USB 연결을 확인해 주세요. (" + type(e).__name__ + ")"
        }
    print(json.dumps(data, ensure_ascii=True))
