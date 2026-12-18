"""Check sharing status without starting a media session."""

import asyncio
import json
import logging
import sys

from iphonedesk.device import wireless
from iphonedesk.device.link import NotReady
from iphonedesk.device.probe import probe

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
