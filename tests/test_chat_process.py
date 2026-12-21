"""Offline transport checks. The only child programs are small, isolated Python fixtures."""

import os
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import psutil
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from iphonedesk import chat_process


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Codex test ")))
        self.enterContext(patch.dict(os.environ, APPDATA=str(self.root)))
        self.enterContext(patch.object(Path, "cwd", return_value=self.root))
        self.enterContext(patch.object(Path, "home", return_value=self.root))

    def test_ignore_working_directory_relative_path_and_shell_launchers(self):
        (self.root / "codex.exe").touch()
        other = self.root / "other"
        other.mkdir()
        for name in ("codex.cmd", "codex.bat", "codex.ps1"):
            (other / name).touch()
        folders = ["", ".", "other", str(self.root), str(other)]
        with patch("os.get_exec_path", return_value=folders):
            self.assertIsNone(chat_process._command())
            binary = other / "codex.exe"
            binary.touch()
            command = chat_process._command()
        self.assertEqual(command[:4], [str(binary), "app-server", "--listen", "stdio://"])
        for feature in ("hooks", "plugins", "apps", "shell_tool"):
            self.assertIn(("--disable", feature), pairwise(command))

    def test_npm_binary_with_spaces_even_if_gui_path_has_not_refreshed(self):
        npm = self.root / "npm"
        package = npm / "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64"
        binary = package / "vendor/x86_64-pc-windows-msvc/bin/codex.exe"
        binary.parent.mkdir(parents=True)
        (npm / "codex.cmd").touch()
        binary.touch()
        with patch("os.get_exec_path", return_value=[]):
            self.assertEqual(chat_process._command()[0], str(binary))

    def test_claude_only_runs_a_native_binary_outside_the_working_directory(self):
        (self.root / "claude.exe").touch()
        folder = self.root / ".local/bin"
        folder.mkdir(parents=True)
        (folder / "claude.cmd").touch()
        with (
            patch.object(Path, "home", return_value=self.root),
            patch("os.get_exec_path", return_value=[".", str(self.root)]),
        ):
            self.assertIsNone(chat_process.executable("claude"))
            exe = folder / "claude.exe"
            exe.touch()
            self.assertEqual(chat_process.executable("claude"), exe)

    def test_provider_scan_rechecks_native_installations_without_launching_them(self):
        local = self.root / ".local/bin"
        local.mkdir(parents=True)
        with patch("os.get_exec_path", return_value=[]), patch("subprocess.Popen") as launch:
            self.assertEqual(chat_process.installed_providers(), ())
            (local / "claude.exe").touch()
            self.assertEqual(chat_process.installed_providers(), ("claude",))
            (local / "codex.exe").touch()
            self.assertEqual(chat_process.installed_providers(), ("codex", "claude"))
            (local / "claude.exe").unlink()
            self.assertEqual(chat_process.installed_providers(), ("codex",))
            launch.assert_not_called()


class ProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.server = chat_process.ChatProcess()
        self.started = []
        self.received = []
        self.stopped = []
        self.server.started.connect(lambda: self.started.append(threading.get_ident()))
        self.server.message.connect(self.received.append)
        self.server.stopped.connect(self.stopped.append)
        self.addCleanup(self.server.close)

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            self.app.processEvents()
            if time.monotonic() >= deadline:
                self.fail(f"Timed out waiting for Codex fixture. Stop reasons: {self.stopped}")
            time.sleep(0.005)

    def launch(self, script):
        command = [sys.executable, "-I", "-B", "-X", "utf8", "-c", textwrap.dedent(script)]
        self.enterContext(patch.object(chat_process, "_command", return_value=command))
        self.server.start()

    def test_missing_cli_and_single_use(self):
        with patch.object(chat_process, "_command", return_value=None) as command:
            self.server.start()
            self.wait_for(lambda: self.stopped)
            self.server.start()
            command.assert_called_once()
        self.assertEqual(self.stopped, ["missing"])
        self.assertFalse(self.started)

    def test_close_during_discovery_never_launches(self):
        discovering = threading.Event()
        release = threading.Event()

        def lookup():
            discovering.set()
            release.wait(5)
            return [sys.executable]

        with patch.object(chat_process, "_command", lookup), patch("subprocess.Popen") as launch:
            self.server.start()
            self.wait_for(discovering.is_set)
            self.server.close()
            release.set()
            self.wait_for(lambda: self.stopped)
            launch.assert_not_called()
        self.assertEqual(self.stopped, ["closed"])
        self.assertFalse(self.started)

    def test_utf8_json_lines_in_order_with_no_shared_workspace(self):
        self.assertFalse(self.server.send({}))
        self.launch("""
            import json, os, sys
            print(json.dumps({"cwd": os.getcwd()}), flush=True)
            for line in sys.stdin.buffer:
                value = json.loads(line.decode("utf-8"))
                raw = json.dumps(value, ensure_ascii=False).encode("utf-8") + b"\\n"
                sys.stdout.buffer.write(raw)
                sys.stdout.buffer.flush()
            """)
        self.wait_for(lambda: self.received)
        self.assertEqual(self.started, [threading.get_ident()])
        cwd = Path(self.received.pop()["cwd"])
        self.assertTrue(cwd.name.startswith("iphonedesk-chat-"))
        values = [{"id": 2, "text": "화면을 보여 주세요.\n📱", "flags": [True, None]}, {"id": 3}]
        for invalid in (None, [], {"value": float("nan")}, {"data": object()}):
            self.assertFalse(self.server.send(invalid))
        for value in values:
            self.assertTrue(self.server.send(value))
        self.wait_for(lambda: len(self.received) == len(values))
        self.assertEqual(self.received, values)
        self.server.close()
        self.server.close()
        self.assertFalse(self.server.send({}))
        self.wait_for(lambda: self.stopped)
        self.assertEqual(self.stopped, ["closed"])
        self.assertFalse(cwd.exists())

    def test_protocol_failure_is_sanitized(self):
        self.launch("""
            import sys, time
            print("sensitive stderr", file=sys.stderr)
            print("sensitive stdout", flush=True)
            time.sleep(30)
            """)
        self.wait_for(lambda: self.stopped)
        self.assertEqual(self.stopped, ["failed"])
        self.assertFalse(self.received)

    def test_close_releases_a_blocked_writer_and_terminates_descendants(self):
        self.launch("""
            import json, os, subprocess, sys, time
            child = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", "import time; time.sleep(30)"],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            print(json.dumps({"parent": os.getpid(), "child": child.pid}), flush=True)
            time.sleep(30)
            """)
        self.wait_for(lambda: self.received)
        processes = [psutil.Process(pid) for pid in self.received[0].values()]
        self.assertTrue(self.server.send({"data": "x" * 1_000_000}))
        self.wait_for(self.server._server.outbox.empty)
        self.server.close()
        self.wait_for(lambda: self.stopped)
        self.assertEqual(self.stopped, ["closed"])
        self.wait_for(lambda: all(not process.is_running() for process in processes))

    def test_destroying_the_qt_owner_cleans_up_a_live_child(self):
        self.launch("""
            import json, os, time
            print(json.dumps({"pid": os.getpid()}), flush=True)
            time.sleep(30)
            """)
        self.wait_for(lambda: self.received)
        process = psutil.Process(self.received[0]["pid"])
        self.server.deleteLater()
        self.app.sendPostedEvents(self.server, QEvent.Type.DeferredDelete)
        self.wait_for(lambda: not process.is_running())
