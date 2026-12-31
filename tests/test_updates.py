"""Offline signatures, channels, staging and startup policy. Never contact a real release."""

import base64
import hashlib
import io
import json
import os
import re
import time
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from iphonedesk import updates as u
from iphonedesk.ui.language import Language
from tools import sign_release as publisher


def verify_as_100(public, data, signature, expected):
    """Frozen v1.0.0:updates.py contract (416a502), with an injected disposable public key.

    Keep the URL, fields and limits independent of the current updater and signer.
    """
    if not 0 < len(data) <= 4096 or len(signature) != 64:
        raise ValueError("Invalid update envelope")
    Ed25519PublicKey.from_public_bytes(public).verify(signature, data)
    item = json.loads(data)
    if not isinstance(item, dict) or set(item) != {"version", "url", "size", "sha256"}:
        raise ValueError("Unexpected fields")
    url = f"https://github.com/HanChangHun/iphonedesk/releases/download/v{expected}/iPhoneDesk-{expected}-Setup-x64.exe"
    if (
        item["version"] != expected
        or item["url"] != url
        or type(item["size"]) is not int
        or not 0 < item["size"] <= 64 * 1024 * 1024
        or not isinstance(item["sha256"], str)
        or not re.fullmatch("[a-f0-9]{64}", item["sha256"])
    ):
        raise ValueError("Release mismatch")
    return item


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
        get.assert_called_once_with(u.LIST, u.LIST_LIMIT)

    def test_a_stable_version_gets_previews_only_when_the_user_asks(self):
        rc, stable = "1.0.1-rc.1", "1.0.0"
        previous = "0.9.0"
        entries = [
            {"tag_name": "v" + rc, "draft": False, "prerelease": True},
            {"tag_name": "v" + stable, "draft": False, "prerelease": False},
        ]
        self.assertEqual(u.next_version(entries, previous), stable)
        self.assertEqual(u.next_version(entries, previous, True), rc)
        self.assertIsNone(u.next_version(entries, rc, True))
        # Turned off on a preview: only its final version or a later one.
        self.assertIsNone(u.next_version(entries, rc, False))
        entries.append({"tag_name": "v1.0.1", "draft": False, "prerelease": False})
        entries.append({"tag_name": "v1.0.2-rc.1", "draft": False, "prerelease": True})
        self.assertEqual(u.next_version(entries, rc, False), "1.0.1")
        self.assertEqual(u.next_version(entries, "1.0.1", True), "1.0.2-rc.1")

        self.urls = {u.LIST: json.dumps(entries[:2]).encode()}
        seen = Mock(version=rc), None
        with patch.object(u, "highest", return_value=seen), patch.object(u, "stage"):
            self.assertEqual(u.offer(stable, self.dir, self.get, True), rc)
            self.assertEqual(u.offer(stable, self.dir, self.get, False), "")
            with self.assertRaises(ValueError):  # Without that choice, it means an older listing.
                u.offer(stable, self.dir, self.get)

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

    def test_one_bounded_request_keeps_the_full_window_and_finds_stable_behind_previews(self):
        preview = {"tag_name": "v1.0.1-rc.1", "draft": False, "prerelease": True, "body": "x" * 20000}
        stable = {"tag_name": "v1.0.0", "draft": False, "prerelease": False}
        listing = [preview] * 29 + [stable]
        self.assertGreater(len(json.dumps(listing)), 512 * 1024)
        self.assertIn("per_page=30", u.LIST)
        self.urls[u.LIST] = json.dumps(listing).encode()
        get = Mock(side_effect=self.get)
        entries = u.releases(get)
        get.assert_called_once_with(u.LIST, 3 * 1024 * 1024)
        self.assertEqual(u.next_version(entries, "0.9.9"), "1.0.0")
        self.assertEqual(u.next_version(entries, "1.0.0-rc.9"), "1.0.1-rc.1")
        with (
            patch.object(u, "stage", side_effect=AssertionError),
            patch.object(u, "highest", side_effect=AssertionError),
        ):
            self.assertEqual(u.available("0.9.9", self.get), "1.0.0")
        for invalid in (b"{}", b"null", json.dumps(listing + [stable]).encode()):
            self.urls[u.LIST] = invalid
            with self.assertRaises(ValueError):
                u.check("0.9.9", self.dir, self.get)
            self.assertFalse(self.dir.exists())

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
            self.assertFalse(u.launch(self.old, self.dir, self.dir.parent, "1.0.0"))
            run.assert_not_called()
            self.assertTrue(u.launch(self.old, self.dir, self.dir.parent, self.new))
            run.assert_called_once_with(
                [str(self.dir / u.STAGED_FILE), "--update-restart"], cwd=self.dir.parent, close_fds=True
            )
            run.reset_mock()
            (self.dir / u.STAGED_FILE).write_bytes(self.data[:-1] + b"?")
            with self.assertRaises(ValueError):
                u.launch(self.old, self.dir, self.dir.parent, self.new)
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
        for busy, closing, should_start in (
            (True, False, False),
            (False, True, False),
            (False, False, True),
        ):
            with self.subTest(busy=busy, closing=closing):
                obj = Mock(enabled=True, busy=busy)
                obj.window.closing = closing
                obj.window.settings.value.return_value = 50
                with patch.object(u.time, "time", return_value=2 * u.DAILY + 50):
                    u.Updates.due(obj)
                if should_start:
                    obj.start.assert_called_once_with()
                else:
                    obj.start.assert_not_called()

    def test_six_hour_check_respects_manual_policy_and_independent_proof_lifetime(self):
        obj = Mock(portable=False, busy=False, enabled=True, offered="", installing=False, generation=0)
        obj.window.closing = False
        self.assertEqual(u.PROOF_LIFETIME, 180 * 24 * 3600)
        with patch.object(u.time, "time", return_value=6 * 3600 + 50):
            obj.window.settings.value.return_value = 51
            u.Updates.due(obj)
            obj.start.assert_not_called()
            obj.window.settings.value.return_value = 50
            u.Updates.due(obj)
            obj.start.assert_called_once()
        u.Updates.toggle(obj, False)
        u.Updates.complete(obj, self.new, True, True, 0)
        self.assertFalse(obj.offered)
        with patch.object(u, "launch") as launch:
            u.Updates.complete(obj, self.new, True, True, obj.generation)
            self.assertEqual(obj.offered, self.new)
            launch.assert_not_called()

    def test_offer_only_lists_and_changed_selection_does_not_stage(self):
        get = Mock(side_effect=self.get)
        self.assertEqual(u.offer(self.old, self.dir, get), self.new)
        get.assert_called_once_with(u.LIST, u.LIST_LIMIT)
        self.assertFalse(self.dir.exists())
        self.urls[u.LIST] = json.dumps([{"tag_name": "v1.0.0", "draft": False}]).encode()
        with self.assertRaises(u.ReleaseChanged):
            u.check(self.old, self.dir, get, expected=self.new)
        self.assertEqual(get.call_count, 2)
        self.assertFalse(self.dir.exists())


class UpdateFailureTests(unittest.TestCase):
    now = 1_800_000_000

    def failure(self, code, headers, body=b""):
        with (
            patch.object(u.time, "time", return_value=self.now),
            u.HTTPError(u.LIST, code, "private response", headers, io.BytesIO(body)) as error,
        ):
            return u.http_failure(error)

    def test_reset_and_retry_after_respect_the_later_time_and_localize_it(self):
        headers = {"X-RateLimit-Remaining": "0", "x-ratelimit-reset": str(self.now + 90)}
        for code, delay, seconds in [(403, "", 90), (429, "15", 90), (403, "130", 130)]:
            with self.subTest(code=code, delay=delay):
                result = self.failure(code, headers | {"Retry-After": delay})
                self.assertEqual(result, u.RateLimit(self.now + seconds))
                stamp = time.strftime("%H:%M:%S", time.localtime(self.now + seconds))
                self.assertIn(stamp, result.message())
                self.assertIn(f"after {stamp}", Language("en")(result.message()))
        self.assertEqual(self.failure(429, {"Retry-After": "30"}), u.RateLimit(self.now + 30))

    def test_missing_or_invalid_limits_use_a_short_wait_without_inventing_a_reset_time(self):
        for result in (
            self.failure(403, {}, b'{"message":"You have exceeded a secondary rate limit."}'),
            self.failure(429, {"Retry-After": "9" * 5000}),
            self.failure(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(self.now - 1)}),
            self.failure(429, {"Retry-After": "-1"}),
        ):
            self.assertEqual(result, u.RateLimit(self.now + 60, known=False))
            self.assertIn("잠시 후", result.message())
            self.assertIn("Try again later", Language("en")(result.message()))

    def test_other_http_errors_do_not_block_retries_or_expose_server_content(self):
        for code, hint in [(403, "접근"), (404, "파일"), (503, "잠시 후")]:
            result = self.failure(code, {"X-RateLimit-Remaining": "9"}, b"private response")
            self.assertIn(hint, result)
            self.assertNotIn("private", result)
            self.assertNotEqual(result, Language("en")(result))

    def test_failed_install_distinguishes_network_disk_signature_and_stale_offer(self):
        for failure, hint in (
            (u.URLError("private"), "인터넷"),
            (TimeoutError(), "인터넷"),
            (PermissionError(), "권한"),
            (InvalidSignature(), "서명"),
            (ValueError(), "검증"),
            (u.ReleaseChanged(), "변경"),
        ):
            obj = Mock(
                portable=False, busy=False, generation=0, offered="3.0.0", installing=True, rate_limit=None
            )
            obj.window.closing = False
            obj.finished.emit.side_effect = partial(u.Updates.complete, obj)
            with (
                self.subTest(failure=failure),
                patch.object(u, "check", side_effect=failure),
                patch.object(u.threading, "Thread", side_effect=lambda **kw: Mock(start=kw["target"])),
            ):
                u.Updates.start(obj, manual=True)
                self.assertFalse(obj.busy or obj.installing)
                self.assertEqual(bool(obj.offered), not isinstance(failure, u.ReleaseChanged))
                obj.restart.assert_not_called()
                message = obj.window.toast.call_args.args[0]
                self.assertIn(hint, message)
                self.assertNotIn("private", message)
                self.assertNotEqual(message, Language("en")(message))


class PortableReleaseTests(unittest.TestCase):
    """The release list locates signed metadata. It never authorizes a ZIP by itself."""

    def setUp(self):
        self.root = publisher.Identity(Ed25519PrivateKey.generate())
        self.enterContext(patch.object(u, "PUBLIC_KEY", self.root.public))
        self.version = "2.0.1"
        self.name = u.portable_name(self.version)
        self.record = {
            "version": self.version,
            "url": u.asset(self.version, self.name),
            "size": 99 * 1024 * 1024,
            "sha256": "c" * 64,
        }
        self.archive = {
            "name": self.name,
            "state": "uploaded",
            "size": self.record["size"],
            "digest": "sha256:" + self.record["sha256"],
            "browser_download_url": self.record["url"],
        }
        self.document = {
            "name": u.PORTABLE_FILE,
            "state": "uploaded",
            "browser_download_url": u.asset(self.version, u.PORTABLE_FILE),
        }
        self.entry = {"tag_name": "v" + self.version, "draft": False, "assets": [self.archive, self.document]}
        self.raw = self.signed()

    def signed(self, **changes):
        archive = self.record | changes
        data = u.PORTABLE_DOMAIN + u.canonical(archive)
        return u.canonical(
            {
                "archive": archive,
                "signature": u.encode(self.root.private.sign(data)),
                "proof": json.loads(publisher.release_proof(data, self.root)),
            }
        )

    def test_signed_announcement_checks_two_small_documents_without_staging(self):
        entries = [
            self.entry,
            {"tag_name": "v2.0.2", "draft": False, "assets": [{"name": "setup.exe"}]},
            {"tag_name": "v2.1.0", "draft": False, "prerelease": True},
            {"tag_name": "v3.0.0", "draft": True},
        ]
        get = Mock(side_effect=[u.canonical(entries), self.raw])
        with (
            patch.object(u, "stage", side_effect=AssertionError),
            patch.object(u, "highest", side_effect=AssertionError),
            patch.object(u, "save", side_effect=AssertionError),
        ):
            self.assertEqual(u.portable_offer("2.0.0", get), self.version)
        self.assertEqual(
            [call.args for call in get.call_args_list],
            [(u.LIST, u.LIST_LIMIT), (self.document["browser_download_url"], u.PORTABLE_LIMIT)],
        )

    def test_current_build_does_not_need_signed_files_for_historical_releases(self):
        get = Mock(return_value=u.canonical([self.entry | {"assets": [self.archive]}]))
        self.assertEqual(u.portable_offer(self.version, get), "")
        get.assert_called_once_with(u.LIST, u.LIST_LIMIT)
        with self.assertRaises(ValueError):
            u.portable_offer("2.0.0", get)
        self.assertEqual(get.call_count, 2)

    def test_portable_check_explains_expiry_and_wrong_clock_and_clears_the_offer(self):
        proof = json.loads(self.raw)["proof"]
        for now, hint in (
            (proof["expires"], "만료"),
            (proof["issued"] - u.CLOCK_SKEW - 1, "날짜와 시간"),
        ):
            obj = Mock(
                portable=True,
                busy=False,
                generation=0,
                offered=self.version,
                installing=False,
                rate_limit=None,
            )
            obj.window.closing = False
            obj.finished.emit.side_effect = partial(u.Updates.complete, obj)
            get = Mock(side_effect=[u.canonical([self.entry]), self.raw])
            with (
                self.subTest(now=now),
                patch.object(u.time, "time", return_value=now),
                patch.object(u, "portable_offer", side_effect=partial(u.portable_offer, "2.0.0", get)),
                patch.object(u.threading, "Thread", side_effect=lambda **kw: Mock(start=kw["target"])),
            ):
                u.Updates.start(obj, manual=True)
                self.assertFalse(obj.offered or obj.busy)
                message = obj.window.toast.call_args.args[0]
                self.assertIn(hint, message)
                self.assertNotEqual(Language("en")(message), message)

    def test_unverified_incomplete_or_changed_github_assets_cannot_offer_a_release(self):
        for assets in (
            None,
            [None],
            [{"name": []}],
            [self.document],
            [self.archive, self.document, self.document],
            [self.archive, self.archive, self.document],
            [self.archive, self.document | {"state": "open"}],
            [self.archive | {"browser_download_url": "https://example.org/moved"}, self.document],
            [self.archive | {"size": float(self.record["size"])}, self.document],
            [self.archive | {"size": 1}, self.document],
            [self.archive | {"digest": None}, self.document],
            [self.archive | {"digest": "sha256:" + "0" * 64}, self.document],
        ):
            entries = [self.entry | {"assets": assets}]
            with self.subTest(assets=assets), self.assertRaises(ValueError):
                u.portable_offer("2.0.0", Mock(side_effect=[u.canonical(entries), self.raw]))

    def test_portable_signature_expiry_domain_and_release_identity_are_enforced(self):
        envelope = json.loads(self.raw)
        for invalid in (
            b"",
            b"{}",
            self.raw + b"\n",
            self.raw + b" " * u.PORTABLE_LIMIT,
            u.canonical(envelope | {"unknown": 1}),
            u.canonical(envelope | {"proof": {}}),
            u.canonical(envelope | {"archive": self.record | {"sha256": "a" * 64}}),
            u.canonical(envelope | {"signature": u.encode(self.root.private.sign(u.canonical(self.record)))}),
            u.canonical(envelope | {"proof": json.loads(self.signed(size=1))["proof"]}),
            self.signed(url=u.asset(self.version, u.installer_name(self.version))),
            self.signed(version="2.0.2"),
            self.signed(size=True),
            self.signed(size=0),
            self.signed(size=u.MAX_PORTABLE_SIZE + 1),
            self.signed(sha256="c" * 63),
        ):
            with self.subTest(invalid=invalid[:55]), self.assertRaises((InvalidSignature, ValueError)):
                u.portable_offer("2.0.0", Mock(side_effect=[u.canonical([self.entry]), invalid]))
        with self.assertRaises(ValueError):
            u.verify_portable(self.raw, "2.0.2")
        proof = envelope["proof"]
        for now, error in (
            (proof["expires"], u.ExpiredProof),
            (proof["issued"] - u.CLOCK_SKEW - 1, u.FutureProof),
        ):
            with patch.object(u.time, "time", return_value=now), self.assertRaises(error):
                u.verify_portable(self.raw, self.version)


class ProofTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.cache = Path(temp).resolve() / "updates"
        self.root = publisher.Identity(Ed25519PrivateKey.generate())
        self.enterContext(patch.object(u, "PUBLIC_KEY", self.root.public))
        self.now = int(time.time())
        self.enterContext(patch.object(u.time, "time", return_value=self.now))
        self.release()

    def delegate(self, generation):
        private = Ed25519PrivateKey.generate()
        key = u.encode(private.public_key().public_bytes_raw())
        certificate = u.encode(self.root.private.sign(u.delegation(generation, key)))
        return publisher.Identity(private, generation, certificate)

    def release(self, version="1.0.1", identity=None, binary=b"MZ disposable setup"):
        self.version = version
        self.identity = identity or self.root
        self.url = u.asset(version, u.installer_name(version))
        self.proof_url = u.asset(version, u.PROOF_FILE)
        item = u.Download(version, self.url, len(binary), hashlib.sha256(binary).hexdigest())
        self.data = u.canonical(vars(item))
        self.urls = {
            u.LIST: u.canonical([{"tag_name": "v" + version, "draft": False}]),
            u.asset(version, "update.json"): self.data,
            u.asset(version, "update.sig"): self.root.private.sign(self.data),
            self.proof_url: publisher.release_proof(self.data, self.identity),
            self.url: binary,
        }

    def get(self, url, limit):
        result = self.urls[url]
        self.assertLessEqual(len(result), limit)
        return result

    def modified(self, **overrides):
        fields = json.loads(self.urls[self.proof_url])
        del fields["signature"]
        fields.update(overrides)
        fields["signature"] = u.encode(self.identity.private.sign(u.PROOF_DOMAIN + u.canonical(fields)))
        return u.canonical(fields)

    def test_no_downgrade_to_legacy_for_missing_expired_or_forged_proofs(self):
        valid = self.urls[self.proof_url]
        proofs = [
            b"",
            b"{}",
            valid + b"\n",
            valid[:-2],
            valid.replace(b'"generation":0', b'"generation":1'),
            self.modified(generation=True),
            self.modified(certificate="wrong"),
            self.modified(manifest="0" * 64),
            self.modified(issued=False),
            self.modified(issued=self.now + u.CLOCK_SKEW + 1),
            self.modified(issued=self.now - 1, expires=self.now),
            self.modified(expires=self.now + u.PROOF_LIFETIME + 1),
            self.modified(extra=True),
        ]
        for proof in proofs:
            self.urls[self.proof_url] = proof
            get = Mock(side_effect=self.get)
            with self.subTest(proof=proof[:16]), self.assertRaises((ValueError, InvalidSignature)):
                u.check("1.0.0", self.cache, get)
            self.assertNotIn(self.url, [call.args[0] for call in get.call_args_list])
            self.assertFalse(self.cache.exists())
        del self.urls[self.proof_url]
        with self.assertRaises(KeyError):
            u.check("1.0.0", self.cache, self.get)

    def test_expiration_during_download_and_immediately_before_launch(self):
        def slow_get(url, limit):
            if url == self.url:
                u.time.time.return_value = self.now + u.PROOF_LIFETIME
            return self.get(url, limit)

        with self.assertRaises(ValueError):
            u.stage(self.version, self.cache, slow_get)
        self.assertFalse((self.cache / u.STAGED_FILE).exists())
        u.time.time.return_value = self.now
        self.assertEqual(u.check("1.0.0", self.cache, self.get), self.version)
        with patch.object(u.subprocess, "Popen") as start:
            u.time.time.return_value = self.now + u.PROOF_LIFETIME
            with self.assertRaises(ValueError):
                u.launch("1.0.0", self.cache, self.cache.parent, self.version)
            start.assert_not_called()
        # Expired history still prevents rollback, but does not block a fresh higher release.
        self.release("1.0.2")
        self.assertEqual(u.check("1.0.0", self.cache, self.get), "1.0.2")

    def test_pending_proof_required_and_history_authenticated(self):
        u.stage(self.version, self.cache, self.get)
        marker = self.cache / "pending.json"
        saved = marker.read_bytes()
        entry = json.loads(saved)
        del entry["proof"]
        marker.write_bytes(u.canonical(entry))
        with self.assertRaises(ValueError):
            u.pending("1.0.0", self.cache)
        marker.write_bytes(saved)
        entry = json.loads(saved)
        entry["signature"] = u.encode(os.urandom(64))
        (self.cache / "highest.json").write_bytes(u.canonical(entry))
        with self.assertRaises(InvalidSignature):
            u.pending("1.0.0", self.cache)

    def test_100_handoff_retires_only_a_signed_consumed_marker(self):
        self.cache.mkdir()
        marker = self.cache / "pending.json"
        staged = self.cache / u.STAGED_FILE
        staged.write_bytes(self.urls[self.url])
        entry = {
            "version": self.version,
            "manifest": u.encode(self.data),
            "signature": u.encode(self.urls[u.asset(self.version, "update.sig")]),
        }
        old = json.dumps(entry).encode("ascii")
        marker.write_bytes(old)
        with patch.object(u.subprocess, "Popen") as start:
            with self.assertRaises(ValueError):
                u.launch("1.0.0", self.cache, self.cache.parent, self.version)
            self.assertEqual(marker.read_bytes(), old)
            self.assertFalse(u.launch(self.version, self.cache, self.cache.parent, self.version))
            self.assertFalse(marker.exists())
            self.assertFalse(u.launch(self.version, self.cache, self.cache.parent, self.version))
            start.assert_not_called()
        self.assertEqual(staged.read_bytes(), self.urls[self.url])
        history = self.cache / "highest.json"
        history.write_bytes(old)
        with self.assertRaises(ValueError):
            u.highest(self.cache)
        self.assertEqual(history.read_bytes(), old)
        marker.write_bytes(u.canonical(entry | {"signature": u.encode(bytes(64))}))
        with self.assertRaises(InvalidSignature):
            u.pending(self.version, self.cache)
        self.assertTrue(marker.exists())
        u.remove_consumed_marker(marker, old)
        self.assertTrue(marker.exists())

    def test_expiry_and_wrong_clock_have_distinct_manual_messages(self):
        obj = Mock(portable=False, busy=False, generation=0, offered="", installing=False, rate_limit=None)
        obj.window.closing = False
        obj.finished.emit.side_effect = lambda *args: u.Updates.complete(obj, *args)
        for now, hint in (
            (self.now + u.PROOF_LIFETIME, "만료"),
            (self.now - u.CLOCK_SKEW - 1, "날짜와 시간"),
        ):
            u.time.time.return_value = now
            with (
                patch.object(u, "offer", side_effect=lambda **_: u.stage(self.version, self.cache, self.get)),
                patch.object(u.threading, "Thread", side_effect=lambda **kw: Mock(start=kw["target"])),
            ):
                u.Updates.start(obj, manual=False)
                obj.window.toast.assert_not_called()
                u.Updates.start(obj, manual=True)
            message = obj.window.toast.call_args.args[0]
            self.assertIn(hint, message)
            self.assertNotEqual(Language("en")(message), message)
            obj.window.toast.reset_mock()
            self.assertFalse(obj.offered or self.cache.exists())

    def test_reject_omitted_older_replaced_or_wrong_generation_releases(self):
        first = self.delegate(1)
        self.release("1.0.2", first)
        u.stage("1.0.2", self.cache, self.get)
        self.urls[u.LIST] = b"[]"
        with self.assertRaises(ValueError):
            u.check("1.0.0", self.cache, self.get)
        for version, key in (
            ("1.0.1", first),
            ("1.0.2", first),
            ("1.0.3", self.root),
            ("1.0.3", self.delegate(1)),
        ):
            self.release(version, key, binary=b"MZ different")
            with self.subTest(version=version), self.assertRaises(ValueError):
                u.stage(version, self.cache, self.get)
        self.release("1.0.4", self.delegate(3))
        self.assertEqual(u.check("1.0.2", self.cache, self.get), "1.0.4")

    def test_delegation_requires_the_pinned_signature_and_exact_generation(self):
        self.release(identity=self.delegate(1))
        for proof in (
            self.modified(generation=2),
            self.modified(key=self.root.public),
            self.modified(certificate=u.encode(os.urandom(64))),
            self.modified(key=self.delegate(1).public),
        ):
            with self.assertRaises((InvalidSignature, ValueError)):
                u.verify_proof(proof, self.data)
        # Even a valid release key cannot replace the original signature required by old clients.
        self.urls[u.asset(self.version, "update.sig")] = self.identity.private.sign(self.data)
        with self.assertRaises(InvalidSignature):
            u.stage(self.version, self.cache, self.get)


class PromptTests(unittest.TestCase):
    def test_never_read_from_redirected_input_or_fall_back_to_visible_input(self):
        with (
            patch.object(publisher.sys.stdin, "isatty", return_value=False),
            patch.object(publisher.getpass, "getpass") as ask,
        ):
            with self.assertRaises(RuntimeError):
                publisher.prompt("Test")
            ask.assert_not_called()
        with patch.object(publisher.sys.stdin, "isatty", return_value=True):
            for values in ([" "], [os.urandom(24).hex(), os.urandom(24).hex()]):
                with (
                    patch.object(publisher.getpass, "getpass", side_effect=values),
                    self.assertRaises(ValueError),
                ):
                    publisher.prompt("Test", new=True)

            def visible(_):
                publisher.warnings.warn("Cannot hide input", publisher.getpass.GetPassWarning)
                self.fail("Refuse echo before accepting any text")

            with (
                patch.object(publisher.getpass, "getpass", side_effect=visible),
                self.assertRaises(publisher.getpass.GetPassWarning),
            ):
                publisher.prompt("Test")


class PublisherTests(unittest.TestCase):
    """Only disposable test identities in an isolated directory. Never access publisher data."""

    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.local = self.base / "first" / "test.dpapi"
        self.local.parent.mkdir()
        self.backup = self.base / "offline.idkey"
        self.enterContext(patch.object(publisher, "KEY_FILE", self.local))
        self.enterContext(patch.object(publisher, "ROOT", self.base / "checkout"))
        self.temporary = Ed25519PrivateKey.generate()
        self.pin = u.encode(self.temporary.public_key().public_bytes_raw())
        self.enterContext(patch.object(u, "PUBLIC_KEY", self.pin))
        self.secret = ("  테스트 " + os.urandom(32).hex() + " ").encode()
        self.enterContext(patch.object(publisher, "prompt", return_value=self.secret))
        self.enterContext(patch.object(publisher, "SCRYPT_N", 2**10))
        self.enterContext(patch("builtins.print"))
        self.credentials = {}
        self.enterContext(patch.object(publisher.win32cred, "CredRead", side_effect=self.cred_read))
        self.enterContext(patch.object(publisher.win32cred, "CredWrite", side_effect=self.cred_write))
        self.enterContext(patch.object(publisher.win32cred, "CredDelete", side_effect=self.cred_delete))
        self.original = publisher.win32crypt.CryptProtectData(
            self.temporary.private_bytes_raw(), publisher.LABEL, None, None, None, 1
        )
        self.local.write_bytes(self.original)

    def cred_read(self, target, kind):
        self.assertEqual(kind, publisher.win32cred.CRED_TYPE_GENERIC)
        if target not in self.credentials:
            raise publisher.pywintypes.error(publisher.winerror.ERROR_NOT_FOUND, "CredRead", "missing")
        return self.credentials[target]

    def cred_write(self, record):
        self.assertEqual(record["Type"], publisher.win32cred.CRED_TYPE_GENERIC)
        self.assertEqual(record["Persist"], publisher.win32cred.CRED_PERSIST_LOCAL_MACHINE)
        self.credentials[record["TargetName"]] = {
            **record,
            "CredentialBlob": record["CredentialBlob"].encode("utf-16-le"),
        }

    def cred_delete(self, target, kind):
        self.cred_read(target, kind)
        del self.credentials[target]

    def test_only_sign_uses_saved_passphrase_and_forget_preserves_the_key(self):
        publisher.protect(self.backup)
        protected = self.local.read_bytes()
        publisher.remember_passphrase("pinned")
        self.assertEqual(publisher.saved_passphrase("pinned"), self.secret)
        self.assertIsNone(publisher.saved_passphrase("release"))
        with patch.object(u, "PUBLIC_KEY", u.encode(os.urandom(32))):
            self.assertIsNone(publisher.saved_passphrase("pinned"))
        publisher.prompt.reset_mock()
        (self.base / u.installer_name(publisher.VERSION)).write_bytes(b"MZ disposable")
        publisher.sign(self.base)
        publisher.prompt.assert_not_called()
        publisher.recover(self.backup)
        publisher.prompt.assert_called_once_with("Offline backup")
        publisher.forget_passphrase("pinned")
        publisher.forget_passphrase("pinned")
        self.assertIsNone(publisher.saved_passphrase("pinned"))
        self.assertEqual(self.local.read_bytes(), protected)

    def test_wrong_passphrase_cannot_replace_a_saved_credential(self):
        publisher.protect(self.backup)
        publisher.remember_passphrase("pinned")
        with self.assertRaises(ValueError):
            publisher.remember_passphrase("pinned", b"invalid")
        self.assertEqual(publisher.saved_passphrase("pinned"), self.secret)
        publisher.win32cred.CredWrite.assert_called_once()
        with (
            patch.object(publisher.win32cred, "CredRead", side_effect=publisher.pywintypes.error(5, "", "")),
            self.assertRaises(publisher.pywintypes.error),
        ):
            publisher.saved_passphrase("pinned")

    def test_checked_backup_and_recovery_leave_existing_identity_untouched(self):
        with self.assertRaises(ValueError):
            publisher.read_local(self.local)
        publisher.protect(self.backup)
        blob = self.backup.read_bytes()
        protected = self.local.read_bytes()
        self.assertNotIn(self.temporary.private_bytes_raw(), blob)
        self.assertNotIn(self.temporary.private_bytes_raw().hex().encode(), blob)
        self.assertEqual(publisher.unwrap(protected), blob)
        self.assertEqual(publisher.recover(self.backup).public, self.pin)
        with self.assertRaises(FileExistsError):
            publisher.recover(self.backup, restore=True)
        with self.assertRaises(ValueError):
            publisher.protect(self.base / "duplicate.idkey")
        self.assertEqual(self.local.read_bytes(), protected)
        second = self.base / "second" / "test.dpapi"
        with patch.object(publisher, "KEY_FILE", second):
            publisher.recover(self.backup, restore=True)
            restored = publisher.read_local(second)
            self.assertEqual(restored.public, self.pin)
            self.temporary.public_key().verify(restored.private.sign(blob), blob)
            self.assertNotEqual(protected, second.read_bytes())

    def test_bad_password_damage_and_unrelated_key_cannot_restore(self):
        publisher.protect(self.backup)
        saved = self.backup.read_bytes()
        second = self.base / "second" / "test.dpapi"
        with patch.object(publisher, "KEY_FILE", second):
            with (
                patch.object(publisher, "prompt", return_value=os.urandom(32)),
                self.assertRaises(ValueError),
            ):
                publisher.recover(self.backup, restore=True)
            with patch.object(u, "PUBLIC_KEY", u.encode(os.urandom(32))), self.assertRaises(ValueError):
                publisher.recover(self.backup, restore=True)
            for bad in (saved[:5], saved[:-1], saved[:-1] + bytes([saved[-1] ^ 1]), b"\0" * 4097):
                self.backup.write_bytes(bad)
                with self.assertRaises(ValueError):
                    publisher.recover(self.backup, restore=True)
            self.assertFalse(second.exists())

    def test_failed_backup_or_replace_never_alters_original(self):
        self.backup.write_bytes(b"existing backup")
        with self.assertRaises(FileExistsError):
            publisher.protect(self.backup)
        self.assertEqual(self.backup.read_bytes(), b"existing backup")
        with patch.object(publisher, "read_backup", return_value=b"damaged"), self.assertRaises(ValueError):
            publisher.protect(self.base / "bad.idkey")
        with patch.object(publisher.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            publisher.protect(self.base / "verified.idkey")
        self.assertEqual(self.local.read_bytes(), self.original)
        self.assertEqual(list(self.local.parent.iterdir()), [self.local])
        self.assertEqual(publisher.recover(self.base / "verified.idkey").public, self.pin)

    def test_two_backups_are_verified_before_protecting_the_local_key(self):
        second = self.base / "second.idkey"
        with self.assertRaises(ValueError):
            publisher.protect(self.backup, backup_copy=self.backup)
        second.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            publisher.protect(self.backup, backup_copy=second)
        self.assertEqual(second.read_bytes(), b"keep")
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.local.read_bytes(), self.original)
        publisher.prompt.assert_not_called()
        copy = self.base / "copy.idkey"
        with patch.object(
            publisher.sys,
            "argv",
            ["sign_release.py", "--protect", str(self.backup), "--backup-copy", str(copy)],
        ):
            publisher.main()
        self.assertEqual(copy.read_bytes(), self.backup.read_bytes())
        self.assertEqual(publisher.recover(copy).public, self.pin)
        self.assertEqual(publisher.read_local(self.local).public, self.pin)

    def test_second_backup_read_failure_leaves_the_original_key_and_first_backup_intact(self):
        second = self.base / "copy.idkey"
        read = publisher.read_backup

        def damaged(path):
            return b"damaged" if path == second else read(path)

        with patch.object(publisher, "read_backup", side_effect=damaged), self.assertRaises(ValueError):
            publisher.protect(self.backup, backup_copy=second)
        self.assertEqual(self.local.read_bytes(), self.original)
        self.assertEqual(publisher.recover(self.backup).public, self.pin)

    def test_refuse_backup_in_checkout_key_folder_or_unintended_file(self):
        publisher.ROOT.mkdir()
        for path in (publisher.ROOT / "test.idkey", self.local.with_suffix(".idkey"), self.base / "test.txt"):
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                publisher.protect(path)
            self.assertFalse(path.exists())
        self.assertEqual(self.local.read_bytes(), self.original)
        with (
            patch.object(publisher.win32file, "GetDriveType", return_value=publisher.win32file.DRIVE_REMOTE),
            self.assertRaises(ValueError),
        ):
            publisher.protect(self.backup)
        self.assertFalse(self.backup.exists())

    def test_mismatched_original_or_unconfirmed_password_cannot_change_the_local_key(self):
        with patch.object(u, "PUBLIC_KEY", u.encode(os.urandom(32))), self.assertRaises(ValueError):
            publisher.protect(self.backup)
        publisher.prompt.assert_not_called()
        with patch.object(publisher, "prompt", side_effect=ValueError), self.assertRaises(ValueError):
            publisher.protect(self.backup)
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.local.read_bytes(), self.original)

    def test_sign_and_verify_portable_cli_before_publication(self):
        from tools import build_portable

        self.enterContext(patch.object(build_portable, "VERSION", "2.0.1"))
        self.enterContext(patch.object(publisher, "VERSION", "2.0.1"))
        sample = self.base / "fixture"
        sample.write_bytes(b"plain test content")
        archive, checksum = build_portable.write_archive(self.base, [sample])
        sidecar = archive.with_name(archive.name + ".sha256")
        signed = self.base / u.PORTABLE_FILE
        self.assertFalse(signed.exists())
        self.assertEqual(archive.name, u.portable_name("2.0.1"))
        self.assertFalse((self.base / "update.json").exists())
        original = sidecar.read_bytes()
        sidecar.write_bytes(b"wrong checksum")
        with self.assertRaises(ValueError):
            publisher.sign_portable(archive)
        self.assertFalse(signed.exists())
        publisher.prompt.assert_not_called()
        publisher.win32cred.CredRead.assert_not_called()
        sidecar.write_bytes(original)
        publisher.protect(self.backup)
        publisher.rotate(self.base / "delegated.idkey")
        path = str(self.local.parent / ".." / archive.name)
        with patch.object(publisher.sys, "argv", ["sign_release.py", "--sign-portable", path]):
            publisher.main()
        with self.assertRaises(FileExistsError):
            publisher.sign_portable(archive)
        manifest = signed.read_bytes()
        record, proof = u.verify_portable(manifest, "2.0.1")
        self.assertEqual(proof["generation"], 1)
        self.assertEqual(record.sha256, checksum)
        self.assertEqual(record.size, archive.stat().st_size)
        with (
            patch.object(publisher, "read_local", side_effect=AssertionError),
            patch.object(publisher, "saved_passphrase", side_effect=AssertionError),
            patch.object(u.subprocess, "Popen", side_effect=AssertionError),
            patch.object(publisher.sys, "argv", ["sign_release.py", "--verify", path]),
        ):
            publisher.main()
            sidecar.write_bytes(b"wrong checksum")
            with self.assertRaises(ValueError):
                publisher.verify_archive(archive)
            sidecar.unlink()
            self.assertEqual(publisher.verify_archive(archive), record)
            signed.write_bytes(manifest[:-1])
            with self.assertRaises(ValueError):
                publisher.verify_archive(archive)
            signed.write_bytes(manifest)
            data = archive.read_bytes()
            archive.write_bytes(data.replace(b"fixture", b"revised"))
            with self.assertRaises(ValueError):
                publisher.verify_archive(archive)
            archive.write_bytes(data)
            renamed = self.base / u.portable_name("2.0.2")
            renamed.write_bytes(data)
            with self.assertRaises(ValueError):
                publisher.verify_archive(renamed)

    def test_only_an_explicit_matching_zip_and_checksum_can_be_signed(self):
        archive = self.base / u.portable_name(publisher.VERSION)
        data = b"not a ZIP"
        archive.write_bytes(data)
        archive.with_name(archive.name + ".sha256").write_text(
            f"{hashlib.sha256(data).hexdigest()}  {archive.name}\n", encoding="ascii"
        )
        with self.assertRaises(ValueError):
            publisher.sign_portable(archive)
        self.assertFalse((self.base / u.PORTABLE_FILE).exists())
        publisher.prompt.assert_not_called()
        publisher.win32cred.CredRead.assert_not_called()

    def test_rotate_restore_and_sign_for_both_verifiers(self):
        publisher.protect(self.backup)
        pinned = self.local.read_bytes()
        for number in (1, 2):
            delegated = self.base / f"release-{number}.idkey"
            publisher.rotate(delegated)
            self.assertEqual(publisher.recover(delegated).generation, number)
            self.assertEqual(self.local.read_bytes(), pinned)
        second = self.base / "new" / "test.dpapi"
        with patch.object(publisher, "KEY_FILE", second), patch.object(publisher, "VERSION", "1.0.1"):
            with self.assertRaises(ValueError):
                publisher.recover(delegated, restore=True)
            publisher.recover(self.backup, restore=True)
            publisher.recover(delegated, restore=True)
            name = u.installer_name(publisher.VERSION)
            (self.base / name).write_bytes(b"MZ test only")
            publisher.sign(self.base)
            with self.assertRaises(FileExistsError):
                publisher.sign(self.base)
            manifest = (self.base / "update.json").read_bytes()
            old = verify_as_100(
                self.temporary.public_key().public_bytes_raw(),
                manifest,
                (self.base / "update.sig").read_bytes(),
                "1.0.1",
            )
            self.assertEqual(old["size"], (self.base / name).stat().st_size)
            self.assertEqual(old["sha256"], hashlib.sha256((self.base / name).read_bytes()).hexdigest())
            proof = u.verify_proof((self.base / u.PROOF_FILE).read_bytes(), manifest)
            self.assertEqual(proof["generation"], 2)
            u.stage(
                publisher.VERSION,
                self.base / "cache",
                lambda url, limit: (self.base / url.split("/")[-1]).read_bytes(),
            )
            self.assertEqual(u.pending("1.0.0", self.base / "cache")[0], publisher.VERSION)

    def test_offline_verifier_checks_every_release_file_without_using_a_private_key(self):
        publisher.protect(self.backup)
        setup = self.base / u.installer_name("1.0.1")
        setup.write_bytes(b"MZ offline verifier fixture")
        with patch.object(publisher, "VERSION", "1.0.1"):
            publisher.sign(self.base)
        with (
            patch.object(publisher, "read_local", side_effect=AssertionError),
            patch.object(u.subprocess, "Popen") as run,
            patch("builtins.print") as report,
        ):
            self.assertEqual(publisher.verify_installer(setup).version, "1.0.1")
            expiry = json.loads((self.base / u.PROOF_FILE).read_bytes())["expires"]
            report.assert_called_with(
                "Release key generation",
                0,
                "proof expires",
                time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(expiry)),
            )
            for name in (setup.name, "update.json", "update.sig", u.PROOF_FILE, "SHA256SUMS.txt"):
                file = self.base / name
                data = file.read_bytes()
                file.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
                with self.subTest(name=name), self.assertRaises((ValueError, InvalidSignature)):
                    publisher.verify_installer(setup)
                file.write_bytes(data)
            (self.base / u.PROOF_FILE).unlink()
            with self.assertRaises(ValueError):
                publisher.verify_installer(setup)
            run.assert_not_called()
