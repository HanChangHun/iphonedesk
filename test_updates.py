"""Offline signatures, channels, staging and startup policy. Never contact a real release."""

import base64
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import updates as u


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name).resolve() / "test cache"
        self.key = Ed25519PrivateKey.generate()
        public = base64.b64encode(self.key.public_key().public_bytes_raw()).decode()
        self.enterContext(patch.object(u, "PUBLIC_KEY", public))
        self.old = "1.0.0-rc.3"
        self.new = "1.0.0-rc.12"
        self.data = b"MZ signed by the temporary unit test key"
        self.meta = {
            "version": self.new,
            "sha256": hashlib.sha256(self.data).hexdigest(),
            "url": u.asset(self.new, u.installer_name(self.new)),
            "size": len(self.data),
        }
        self.raw = json.dumps(self.meta).encode()
        self.sig = self.key.sign(self.raw)
        self.urls = {
            u.LIST: json.dumps([{"tag_name": "v" + self.new, "draft": False, "prerelease": True}]).encode(),
            u.asset(self.new, "update.json"): self.raw,
            u.asset(self.new, "update.sig"): self.sig,
            self.meta["url"]: self.data,
        }

    def get(self, url, limit):
        self.assertLessEqual(len(self.urls[url]), limit)
        return self.urls[url]

    def test_release_order(self):
        self.assertLess(u.order(self.old), u.order(self.new))
        self.assertLess(u.order(self.new), u.order("1.0.0"))
        self.assertLess(u.order("1.2.9"), u.order("1.10.0"))
        for item in (None, "v1.0.0", "1.0.0-rc.0", "1.00.0", "1.2.3+build", "../0.0.0", "1.2.3\n"):
            with self.subTest(item=item), self.assertRaises(ValueError):
                u.order(item)

    def test_channel_and_drafts(self):
        entries = [
            None,
            {},
            {"tag_name": None, "draft": False},
            {"tag_name": "v8.0.0", "draft": True},
            {"tag_name": "v1.0.0", "draft": False},
            {"tag_name": "v2.0.0-rc.1", "draft": False, "prerelease": True},
            {"tag_name": "v1.1.0", "draft": False, "prerelease": True},
        ]
        self.assertEqual(u.next_version(entries, self.old), "2.0.0-rc.1")
        self.assertEqual(u.next_version(entries, "0.9.0"), "1.0.0")
        self.assertIsNone(u.next_version(entries, "1.0.0"))
        self.assertIsNone(u.next_version([{"tag_name": "v3.0.0-rc.3", "draft": False}], "2.0.0"))
        with self.assertRaises(TypeError):
            u.next_version({}, self.old)

    def test_rc9_installs_first_stable_once_and_leaves_the_preview_channel(self):
        stable = "1.0.0"
        rc = "1.0.0-rc.9"
        entries = [
            {"tag_name": "v" + rc, "draft": False, "prerelease": True},
            {"tag_name": "v" + stable, "draft": False, "prerelease": False},
        ]
        url = u.asset(stable, "iPhoneDesk-1.0.0-Setup-x64.exe")
        metadata = json.dumps(self.meta | {"version": stable, "url": url}).encode()
        self.urls = {
            u.LIST: json.dumps(entries).encode(),
            u.asset(stable, "update.json"): metadata,
            u.asset(stable, "update.sig"): self.key.sign(metadata),
            url: self.data,
        }
        self.assertEqual(u.check(rc, self.dir, self.get), stable)
        self.assertEqual(u.pending(rc, self.dir), (stable, self.dir / u.STAGED_FILE))
        self.assertIsNone(u.pending(stable, self.dir))

        entries.append({"tag_name": "v1.1.0-rc.1", "draft": False, "prerelease": True})
        self.urls[u.LIST] = json.dumps(entries).encode()
        get = Mock(side_effect=self.get)
        self.assertEqual(u.check(stable, self.dir, get), "")
        get.assert_called_once_with(u.LIST, 512 * 1024)

    def test_only_release_hosts_over_tls(self):
        u.trusted_url(u.LIST)
        u.trusted_url("https://release-assets.githubusercontent.com/file?test=1")
        for url in (
            "file:///setup",
            "http://github.com/a",
            "https://github.com.example.com/a",
            "https://github.com@localhost/a",
            "https://github.com:443/file",
            "https://github.com/a#x",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                u.GitHubRedirect().redirect_request(None, None, 302, None, None, url)

    def test_signed_metadata_bound_to_exact_project_version_and_size(self):
        self.assertEqual(u.verify(self.raw, self.sig, self.new).size, len(self.data))
        for fields in (
            {"url": "https://github.com/example/file"},
            {"version": "1.0.0"},
            {"size": True},
            {"size": 0},
            {"size": u.MAX_SIZE + 1},
            {"sha256": "z" * 64},
            {"command": "unexpected"},
        ):
            body = json.dumps(self.meta | fields).encode()
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                u.verify(body, self.key.sign(body), self.new)

    def test_bad_signature_cannot_trigger_executable_download(self):
        for sig in (b"", b"x" * 64, Ed25519PrivateKey.generate().sign(self.raw)):
            get = Mock(side_effect=self.get)
            self.urls[u.asset(self.new, "update.sig")] = sig
            with self.assertRaises((ValueError, InvalidSignature)):
                u.check(self.old, self.dir, get)
            self.assertEqual(get.call_count, 3)
            self.assertFalse(self.dir.exists())

    def test_short_and_altered_installers_are_never_staged(self):
        for data in (self.data[:-1], self.data[:-1] + b"?"):
            self.urls[self.meta["url"]] = data
            with self.assertRaises(ValueError):
                u.stage(self.new, self.dir, self.get)
            self.assertFalse(self.dir.exists())

    def test_stage_once_and_recheck_before_launch(self):
        self.assertEqual(u.check(self.old, self.dir, self.get), self.new)
        self.assertEqual(u.pending(self.old, self.dir), (self.new, self.dir / u.STAGED_FILE))
        get = Mock(side_effect=self.get)
        self.assertEqual(u.check(self.old, self.dir, get), self.new)
        self.assertEqual(get.call_count, 1)
        self.assertIsNone(u.pending(self.new, self.dir))
        self.assertIsNone(u.pending("0.9.0", self.dir))
        self.assertIsNone(u.pending("1.0.1", self.dir))
        self.assertEqual({p.name for p in self.dir.iterdir()}, {u.STAGED_FILE, "pending.json"})
        with patch.object(u.subprocess, "Popen") as run:
            self.assertTrue(u.launch(self.old, self.dir, self.dir.parent))
            run.assert_called_once_with(
                [str(self.dir / u.STAGED_FILE), "--update"], cwd=self.dir.parent, close_fds=True
            )
            run.reset_mock()
            (self.dir / u.STAGED_FILE).write_bytes(self.data[:-1] + b"?")
            with self.assertRaises(ValueError):
                u.launch(self.old, self.dir, self.dir.parent)
            run.assert_not_called()
            self.assertEqual(u.check(self.old, self.dir, self.get), self.new)

    def test_installer_cannot_change_between_validation_and_launch(self):
        u.stage(self.new, self.dir, self.get)
        path = self.dir / u.STAGED_FILE
        with u.locked_update(path):
            with self.assertRaises(PermissionError):
                path.write_bytes(b"edited")
            self.assertEqual(path.read_bytes(), self.data)

    def test_corrupt_pending_marker_is_repaired_only_from_verified_download(self):
        u.stage(self.new, self.dir, self.get)
        for bad in (
            b"[",
            b"{}",
            b"null",
            b"[]",
            b'{"manifest":true,"signature":"?","version":"1.0.0"}',
            b"x" * 8193,
        ):
            (self.dir / "pending.json").write_bytes(bad)
            self.assertEqual(u.check(self.old, self.dir, self.get), self.new)
            self.assertEqual(u.pending(self.old, self.dir)[0], self.new)

    def test_network_interruption_keeps_last_verified_installer(self):
        u.stage(self.new, self.dir, self.get)
        with self.assertRaises(OSError):
            u.stage(self.new, self.dir, Mock(side_effect=OSError("offline")))
        self.assertEqual(u.pending(self.old, self.dir)[0], self.new)

    def test_only_current_installation_may_apply(self):
        home = self.dir.parent
        root = home / "versions" / "active" / "app"
        with patch.object(u, "ROOT", root), patch.object(u, "INSTALL", home):
            self.assertFalse(u.installed())
            for content, ok in ((b"active", True), (b"older", False), (b"\xff", False)):
                (home / "current.txt").write_bytes(content)
                self.assertEqual(u.installed(), ok)

    def test_overdue_check_only_starts_when_idle(self):
        for busy, ready, closing, should_start in (
            (True, "", False, False),
            (False, self.new, False, False),
            (False, "", True, False),
            (False, "", False, True),
        ):
            with self.subTest(busy=busy, ready=ready, closing=closing):
                obj = Mock(enabled=True, busy=busy, ready=ready)
                obj.window.closing = closing
                obj.window.settings.value.return_value = 50
                with patch.object(u.time, "time", return_value=2 * u.DAILY + 50):
                    u.Updates.due(obj)
                if should_start:
                    obj.start.assert_called_once_with()
                else:
                    obj.start.assert_not_called()

    def test_manual_policy_pause_and_daily_check(self):
        obj = Mock(busy=False, enabled=True, ready="", requested=False, generation=0)
        obj.window.closing = False
        with patch.object(u.time, "time", return_value=u.DAILY + 50):
            obj.window.settings.value.return_value = 51
            u.Updates.due(obj)
            obj.start.assert_not_called()
            obj.window.settings.value.return_value = 50
            u.Updates.due(obj)
            obj.start.assert_called_once()
        u.Updates.toggle(obj, False)
        u.Updates.complete(obj, self.new, True, True, 0)
        self.assertFalse(obj.requested or obj.ready)
        with patch.object(u, "installed", return_value=True), patch.object(u, "launch") as launch:
            u.Updates.apply_on_exit(obj)
            launch.assert_not_called()
            u.Updates.complete(obj, self.new, True, True, obj.generation)
            u.Updates.apply_on_exit(obj)
            launch.assert_called_once()
