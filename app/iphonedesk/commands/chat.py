"""iPhone tools for the active, explicitly authorized in-app chat."""

import asyncio
import json

from iphonedesk.commands import schema

TIMEOUT = 8.0
OFF = (
    "Phone access is off. Only the user can choose Allow screen only (화면만 허용) or "
    "Allow screen and control (화면과 조작 허용) in this chat."
)
INTERRUPTED = "Request interrupted. Check the phone before trying again."


def tools(*, mcp=False):
    specs = schema.tools()
    for spec in specs:
        if not mcp:
            del spec["annotations"]
            spec["type"] = "function"
        if spec["name"] == "iphone_status":
            spec["description"] = (
                "Check this chat's access without reading the screen. "
                "access=true allows viewing and control=true also allows input. "
                "If access=true and ready=false, the phone is temporarily unavailable. "
                "Never ask again for a permission already granted. "
                "Only the user may allow access in iPhoneDesk."
            )
    return specs


def _result(reply, *, screen=False):
    data = reply.copy()
    png = data.pop("png", None)
    if screen and data.get("ok"):
        if isinstance(png, str) and png:
            data["warning"] = schema.SCREEN_WARNING
        else:
            data = {"ok": False, "error": "No screen image returned."}
    items = [{"type": "inputText", "text": json.dumps(data, ensure_ascii=False)}]
    if screen and data.get("ok"):
        items.append({"type": "inputImage", "imageUrl": "data:image/png;base64," + png})
    return {"success": bool(data.get("ok")), "contentItems": items}


def _error(message):
    return _result({"ok": False, "error": message})


class PhoneAccess:
    """Keep the exact grant issued to this chat, never borrow the current listener's permission."""

    def __init__(self, engine):
        self.engine = engine
        self._token = None

    @property
    def active_grant(self):
        control, token = self.engine.control, self._token
        if token is None or control is None or not control.permitted(token):
            return None
        return token

    @property
    def mode(self) -> str:
        token = self.active_grant
        if token is None:
            return "off"
        return "control" if token.control else "screen"

    def grant(self, mode: str) -> bool:
        """Apply a user's manual or remembered choice to the current share."""
        control = self.engine.control
        if mode not in ("screen", "control") or control is None:
            return False
        token = control.grant_chat(self._token, control=mode == "control")
        if token is None:
            return False
        self._token = token
        return True

    def transfer_to(self, other: "PhoneAccess") -> bool:
        """Move access to a fresh chat selected by the UI for the same provider."""
        control = self.engine.control
        if control is None or other is self or other.engine is not self.engine:
            return False
        with control.guard:
            if self._token is None or other._token is not None:
                return False
            token = control.transfer_chat(self._token)
            if token is None:
                return False
            self._token = None
            other._token = token
            return True

    def revoke(self):
        control, token = self.engine.control, self._token
        self._token = None
        if token is not None and control is not None:
            with control.guard:
                if control.permission is token:
                    control.disable()

    def begin(self, name, arguments, callback):
        """Return immediately. The callback can run here or on the engine thread."""
        try:
            if not isinstance(name, str) or not name.startswith("iphone_"):
                raise ValueError
            op, args = schema.validate({"operation": name[7:], "args": arguments})
        except ValueError:
            callback(_error("Invalid command or arguments."))
            return
        control, token, loop = self.engine.control, self._token, self.engine.loop
        if token is None or control is None or not control.permitted(token):
            if op == "status":
                callback(_result({"ok": True, "access": False, "ready": False, "message": OFF}))
            else:
                callback(_error(OFF))
            return
        if loop is None or not loop.is_running():
            callback(_error(INTERRUPTED))
            return

        body = {"operation": op, "args": args.copy()}
        deadline = loop.time() + TIMEOUT

        async def request():
            if loop.time() >= deadline:
                raise TimeoutError
            async with asyncio.timeout_at(deadline):
                reply = await control.handle(token, body)
                return _result(reply, screen=op == "screen")

        def finish(pending):
            try:
                result = pending.result()
            except Exception:  # noqa: BLE001 - never forward exceptions or phone data
                result = _error(INTERRUPTED)
            callback(result if control.permitted(token) else _error(OFF))

        coro = request()
        try:
            pending = asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError:
            coro.close()
            callback(_error(INTERRUPTED))
            return
        pending.add_done_callback(finish)
