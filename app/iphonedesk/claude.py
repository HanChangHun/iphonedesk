"""Claude Code stream-json and a private in-process MCP server for the chat."""

import json
from functools import partial
from uuid import uuid4

from iphonedesk.chat import INSTRUCTIONS, Conversation, tools
from iphonedesk.chat_options import catalog, claude_account
from iphonedesk.chat_process import ChatProcess, executable
from iphonedesk.commands.schema import handshake

SERVER = "iphonedesk"
PREFIX = f"mcp__{SERVER}__"
NAMES = {PREFIX + tool["name"] for tool in tools(mcp=True)}


def command(options):
    if not (exe := executable("claude")):
        return None
    settings = {"disableAllHooks": True, "autoMemoryEnabled": False, "fastMode": options.fast}
    config = {"mcpServers": {SERVER: {"type": "sdk", "name": SERVER}}}
    # No persistent MCP registration, working tree, prompt in argv, or built-in PC tools.
    args = [
        str(exe),
        "--print",
        "--verbose",
        "--include-partial-messages",
        "--replay-user-messages",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--no-session-persistence",
        "--safe-mode",
        "--restricted",
        "--disable-slash-commands",
        "--tools",
        "",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
        "--allowedTools",
        ",".join(sorted(NAMES)),
        "--strict-mcp-config",
        "--mcp-config",
        json.dumps(config),
        "--settings",
        json.dumps(settings),
        "--system-prompt",
        INSTRUCTIONS,
    ]
    if options.model:
        args.extend(["--model", options.model])
    if options.effort:
        args.extend(["--effort", options.effort])
    return args


def _response(request_id, body):
    return {
        "type": "control_response",
        "response": {"subtype": "success", "request_id": request_id, "response": body},
    }


class ClaudeChat(Conversation):
    provider = "claude"
    can_steer = can_use_files = can_search = can_attach = True

    @property
    def steerable(self):
        return self.busy and self.turn is not None and self.submitted

    def _new_process(self):
        self.initialized = self.listed = self.negotiated = self.connected = False
        self.waiting = set()
        return ChatProcess(self, command_factory=partial(command, self.options))

    def _initialize(self):
        if self.sender() is self.process:
            self._send(
                {
                    "type": "control_request",
                    "request_id": "init",
                    "request": {"subtype": "initialize", "hooks": {}},
                }
            )

    def _interrupt(self, process):
        process.send({"type": "control_request", "request_id": "stop", "request": {"subtype": "interrupt"}})

    def _initialized(self, response):
        if response.get("request_id") != "init" or self.initialized:
            return
        info = response.get("response", {})
        if response.get("subtype") != "success" or info.get("current_permission_mode") != "dontAsk":
            self.stop("unsupported")
            return
        account = info.get("account") or {}
        if (
            account.get("apiProvider") == "firstParty"
            and account.get("tokenSource") == "none"
            and not account.get("apiKeySource")
        ):
            self.stop("login")
            return
        self.account = claude_account(account, str(info.get("claude_code_version") or ""))
        state = info.get("fast_mode_state")
        self.models = catalog(
            self.provider,
            info.get("models", []),
            fast_state=state,
            fast_disabled=info.get("fast_mode_disabled_reason"),
        )
        self.initialized = True
        if self.probing:
            if self.options.fast:
                selected = self.models.get(self.options.model)
                if state != "on" or not selected or not selected.fast:
                    self.stop("fast_unavailable")
                    return
            self._ready()
            return
        if (state == "on") != self.options.fast:
            self.stop("options")
            return
        if self.listed:
            self._ready()

    def _changes(self, options):
        model = self.models.get(options.model)
        # The model list comes from a session without Fast, but this one already proved it for its model.
        if not model or not model.supports(options, allow_check=options.model == self.options.model):
            return None
        return {
            "set_model": {"model": options.model} if options.model else {},
            "apply_flag_settings": {"settings": {"effortLevel": options.effort or None}},
        }

    def _continue(self):
        if not self.changed:
            self._start_turn()
            return
        self.progress.emit("thinking")
        self.watchdog.start(30000)
        changes = self._changes(self.options)
        self.waiting = set(changes)
        for subtype, fields in changes.items():
            self._send(
                {
                    "type": "control_request",
                    "request_id": subtype,
                    "request": {"subtype": subtype, **fields},
                }
            )

    def _changed(self, response):
        """Send the message only after Claude Code confirmed both changes."""
        if response.get("subtype") != "success":
            # An older version may not know this request. A new session gets the options as flags.
            self._close()
            self._launch()
            return
        self.waiting.discard(response["request_id"])
        if not self.waiting:
            self.changed = False
            self._start_turn()

    def _start_turn(self):
        self.turn = str(uuid4())
        self.submitted = False
        self.tool_uses = {}
        self.block = 0
        self.progress.emit("thinking")
        self.watchdog.start(30000)
        self._steer(self.turn, self._turn_text(), self.files)
        self.question, self.files = "", ()

    def _steer(self, ident, text, files=()):
        """Claude Code reads a later message after the current tool call, or after its reply."""
        pictures = [
            {"type": "image", "source": {"type": "base64", "media_type": file.mime, "data": file.data}}
            for file in files
            if file.mime
        ]
        self._send(
            {
                "type": "user",
                "uuid": ident,
                "session_id": self.thread or "",
                "parent_tool_use_id": None,
                "message": {
                    "role": "user",
                    "content": [{"type": "text", "text": text}, *pictures] if pictures else text,
                },
            }
        )

    def _message(self, message):
        if self.sender() is not self.process:
            return
        try:
            kind = message["type"]
            if kind == "control_request":
                self._control(message["request_id"], message["request"])
            elif kind == "control_response":
                response = message["response"]
                if response.get("request_id") in self.waiting:
                    self._changed(response)
                else:
                    self._initialized(response)
            elif self.busy and self.turn:
                self._event(kind, message)
        except (AttributeError, KeyError, TypeError, ValueError):
            self.stop("failed")

    def _control(self, request_id, request):
        if request.get("subtype") != "mcp_message" or request.get("server_name") != SERVER:
            self._send(
                {
                    "type": "control_response",
                    "response": {
                        "subtype": "error",
                        "request_id": request_id,
                        "error": "Not available",
                    },
                }
            )
            return
        message = request["message"]
        if message.get("jsonrpc") != "2.0" or type(message.get("id")) not in (int, str, type(None)):
            self.stop("unsupported")
            return
        method = message["method"]
        params = message.get("params", {})
        rpc = (request_id, message.get("id"))
        if method == "initialize" and not self.negotiated:
            self.negotiated = True
            self._mcp_reply(rpc, handshake(params))
        elif method == "notifications/initialized" and self.negotiated:
            self.connected = True
            self._mcp_reply(rpc, {})
        elif method == "ping":
            self._mcp_reply(rpc, {})
        elif method == "tools/list" and self.connected:
            specs = tools(mcp=True, monitor=bool(self.access.reader_options))
            if self._mcp_reply(rpc, {"tools": specs}) and not self.listed:
                self.listed = True
                if self.initialized and not self.probing:
                    self._ready()
        elif method == "tools/call" and self.listed and self.busy and self.turn and self.submitted:
            call = params.get("_meta", {}).get("claudecode/toolUseId")
            name, args = params["name"], params.get("arguments", {})
            # A private MCP request must match a tool use in this turn, exactly once.
            if rpc[1] is not None and self.tool_uses.pop(call, None) == (PREFIX + name, args):
                self._tool(rpc, {"callId": call, "tool": name, "arguments": args})
            else:
                self._mcp_reply(rpc, error=True)
        else:
            self._mcp_reply(rpc, error=True)

    def _mcp_reply(self, rpc, result=None, *, error=False):
        request_id, rpc_id = rpc
        reply = {"jsonrpc": "2.0"}
        if rpc_id is not None:
            reply["id"] = rpc_id
        if error:
            reply["error"] = {"code": -32601, "message": "Not available"}
        else:
            reply["result"] = result
        return self._send(_response(request_id, {"mcp_response": reply}))

    def _tool_reply(self, request_id, result):
        content = []
        for item in result["contentItems"]:
            if item["type"] == "inputText":
                content.append({"type": "text", "text": item["text"]})
            elif item["type"] == "inputImage" and item["imageUrl"].startswith("data:image/png;base64,"):
                content.append(
                    {
                        "type": "image",
                        "mimeType": "image/png",
                        "data": item["imageUrl"].split(",", 1)[1],
                    }
                )
        return self._mcp_reply(request_id, {"content": content, "isError": not result["success"]})

    def _event(self, kind, message):
        session = message.get("session_id")
        if self.thread and self.thread != session:
            return
        if kind == "system" and message.get("subtype") == "init":
            if (
                not isinstance(session, str)
                or not session
                or set(message["tools"]) != NAMES
                or [(s["name"], s["status"]) for s in message["mcp_servers"]] != [(SERVER, "connected")]
            ):
                self.stop("unsupported")
                return
            self.thread = session
        elif not self.thread or kind not in ("stream_event", "assistant", "result", "user"):
            return
        if not self.submitted:
            self.submitted = True
            self.accepted.emit()
            if not self.busy:
                return
        self.watchdog.start(180000)
        if kind == "stream_event":
            event = message["event"]
            if event["type"] == "content_block_start":
                self.block += 1
            elif event["type"] == "content_block_delta" and event["delta"]["type"] == "text_delta":
                self.parts[self.block] = self.parts.get(self.block, "") + event["delta"]["text"]
                self._answered()
        elif kind == "assistant":
            if error := message.get("error"):
                # Claude Code takes out a picture that was refused and asks again by itself.
                # The result line still reports a failure if that didn't help.
                if error != "invalid_request":
                    self.stop("login" if error == "authentication_failed" else "failed")
                return
            for item in message["message"]["content"]:
                if item["type"] == "tool_use" and item["name"] in NAMES:
                    self.tool_uses[item["id"]] = (item["name"], item["input"])
                elif item["type"] == "text" and isinstance(item["text"], str):
                    self.parts[self.block] = item["text"]
                    self._answered()
        elif kind == "user":
            if message.get("isReplay"):
                self._steered(message.get("uuid"))
        elif kind == "result":
            self.tool_uses.clear()
            if message.get("subtype") != "success" or message.get("is_error"):
                self.stop("failed")
            else:
                if not self.parts and isinstance(message.get("result"), str):
                    self.parts[0] = message["result"]
                if self.steers:
                    # Too late for that reply. Claude Code starts another one for the added message.
                    self.progress.emit("thinking")
                else:
                    self._finish("done")
