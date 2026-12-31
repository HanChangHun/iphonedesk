"""Setup and upgrade tests in a disposable profile, with no network or real phone."""

import ast
import hashlib
import os
import unittest
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from unittest.mock import call, patch
from zipfile import ZipFile

from selfcheck import check_manifest
from tools import bootstrap as b
from tools.runtime_files import include_file


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "App for 테스트"
        self.file = {
            "name": "mock-1.0-py3-none-any.whl",
            "sha256": "1" * 64,
            "url": "https://files.pythonhosted.org/packages/mock-1.0-py3-none-any.whl",
            "size": 30,
        }
        self.lock = {"mock": ("1.0", {"1" * 64})}

    def slot(self, n):
        path = self.home / "versions" / f"1.0.0-rc.{n}-{n:012x}"
        (path / "app").mkdir(parents=True)
        for file in (
            "iPhoneDesk.exe",
            "deskctl.exe",
            "app/bootstrap.py",
            "app/requirements.lock",
            "app/runtime_files.py",
        ):
            (path / file).write_bytes(b"test program")
        return path

    def inventory(self, slot):
        (slot / "SHA256SUMS.txt").write_text(b.inventory(slot), encoding="utf8", newline="\n")

    def test_profile_paths_are_bound_to_the_same_state_before_import(self):
        import support
        from iphonedesk import updates
        from iphonedesk.device import link, wifi_address, wireless
        from iphonedesk.ui import window

        self.assertEqual(link.TARGET, support.STATE / "device.sha256")
        self.assertEqual(wireless.TARGET, link.TARGET)
        self.assertEqual(wireless.WIFI_TARGET, support.STATE / "wifi.sha256")
        self.assertEqual(wifi_address.PROFILE, support.STATE / "wifi-addresses.ini")
        self.assertEqual(window.STATE, support.STATE)
        self.assertEqual(updates.CACHE, support.STATE / "updates")

    def test_verifier_removes_the_disposable_profile_on_failure(self):
        import support
        from tools import verify

        state = support.STATE
        local = os.environ.get("LOCALAPPDATA")
        folders = []

        def fail(app, *, soak):
            self.assertTrue(soak)
            self.assertNotEqual(app.STATE, state)
            self.assertEqual(Path(os.environ["LOCALAPPDATA"]), app.STATE)
            folders.append(app.STATE)
            (app.STATE / "window.ini").write_text("test", encoding="ascii")
            raise RuntimeError("Simulated failure")

        with (
            patch.object(verify, "application", return_value=support),
            patch.object(verify, "run_checks", side_effect=fail),
            patch("sys.argv", ["verify.py", "--soak"]),
            self.assertRaisesRegex(RuntimeError, "Simulated failure"),
        ):
            verify.main()
        self.assertEqual(support.STATE, state)
        self.assertEqual(os.environ.get("LOCALAPPDATA"), local)
        self.assertFalse(folders[0].exists())

    def test_build_paths_keep_checkout_outputs_under_dot_build(self):
        from tools.build_portable import BUILD_DIR, ROOT, build_path

        self.assertEqual(BUILD_DIR, ROOT / ".build")
        for path in (ROOT, ROOT / "app", BUILD_DIR, BUILD_DIR / ".." / "docs", ROOT / ".build-old"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                build_path(path)
        for path in (BUILD_DIR / "cache", BUILD_DIR / "wheels", self.home):
            self.assertEqual(build_path(path), path.resolve())

    def test_builds_reuse_caches_but_never_overwrite_output(self):
        from tools import build_portable

        work = self.home / ".build"
        output = work / "1.2.3" / "portable"
        with patch.object(build_portable, "ROOT", self.home), patch.object(build_portable, "BUILD_DIR", work):
            self.assertEqual(build_portable.build_path(output, fresh=True), output)
            output.mkdir(parents=True)
            self.assertEqual(build_portable.build_path(output), output)
            with self.assertRaisesRegex(ValueError, "--out"):
                build_portable.build_path(output, fresh=True)

    def test_builds_package_the_hashed_pins_under_the_installed_name(self):
        from support import EDITION
        from tools.build_portable import APP_FILES, ROOT, app_source, portable_pins

        pins = ROOT / "requirements.txt"
        self.assertIn("requirements.lock", APP_FILES)
        self.assertEqual(app_source("requirements.lock"), pins)
        expected = b.dependencies(pins)
        portable = self.home.parent / "portable.lock"
        portable.write_bytes(portable_pins())
        subset = {key: value for key, value in expected.items() if key != "symbolicator-server"}
        self.assertEqual(b.dependencies(portable), subset)
        self.assertEqual(b.dependencies(), subset if EDITION == "portable" else expected)
        alias = (ROOT / "requirements.lock").read_text("ascii").splitlines()
        self.assertEqual(
            [line for line in alias if line and not line.startswith("#")], ["-r requirements.txt"]
        )

    def test_portable_archive_checksum_and_download_link_use_the_same_name(self):
        from tools import build_portable, verify_site

        app = self.home / "iPhoneDesk" / "app" / "desk.py"
        app.parent.mkdir(parents=True)
        app.write_bytes(b"# fixture")
        with patch.object(build_portable, "VERSION", "2.0.0"):
            archive, checksum = build_portable.write_archive(self.home, [app])

        self.assertEqual(archive.name, "iPhoneDesk-2.0.0-Portable-x64.zip")
        with ZipFile(archive) as bundle:
            self.assertEqual(bundle.read("iPhoneDesk/app/desk.py"), app.read_bytes())
        self.assertEqual(checksum, hashlib.sha256(archive.read_bytes()).hexdigest())
        sidecar = self.home / (archive.name + ".sha256")
        self.assertEqual(sidecar.read_text("ascii"), f"{checksum}  {archive.name}\n")
        setup, portable = verify_site.download_urls("2.0.0")
        base = f"{verify_site.REPO}/releases/download/v2.0.0/"
        self.assertEqual(setup, base + "iPhoneDesk-2.0.0-Setup-x64.exe")
        self.assertEqual(portable, base + archive.name)

    def test_legacy_portable_download_keeps_the_published_filename(self):
        from tools.verify_site import download_urls

        self.assertTrue(download_urls("1.4.3")[1].endswith("/v1.4.3/iPhoneDesk-1.4.3-windows-x64.zip"))
        self.assertTrue(download_urls("2.1.0")[1].endswith("/v2.1.0/iPhoneDesk-2.1.0-Portable-x64.zip"))

    def test_bundle_contains_exactly_the_local_imports_of_its_entry_points(self):
        from tools.build_portable import APP_FILES, ROOT, app_source

        # Walk optional imports as well as those reached by the startup check.
        app = ROOT / "app"
        # documents.py runs as a process of its own, so nothing imports it.
        pending = {"desk.py", "deskctl.py", "probe.py", "selfcheck.py", "iphonedesk/documents.py"}
        required = set()
        while pending:
            name = pending.pop()
            required.add(name)
            source = (app / name).read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
                else:
                    continue
                for module in imports:
                    parts = module.split(".")
                    candidates = ["/".join(parts) + ".py"]
                    for depth in range(1, len(parts) + 1):
                        candidates.append("/".join(parts[:depth]) + "/__init__.py")
                    for path in candidates:
                        if path not in required and (app / path).is_file():
                            pending.add(path)

        expected = required | {"iPhoneDesk.ico", "requirements.lock"}
        self.assertCountEqual(APP_FILES, expected)
        for name in APP_FILES:
            self.assertTrue(app_source(name).is_file(), name)
            if name != "requirements.lock":
                self.assertEqual(app_source(name), app / name)

    def test_wheel_selection_prefers_the_embedded_python_and_enforces_hashes(self):
        from tools.build_release import select_wheel

        def wheel(tags, digest):
            return {"filename": f"example-1.0-{tags}.whl", "digests": {"sha256": digest}}

        generic = wheel("py3-none-any", "portable")
        older = wheel("cp39-abi3-win_amd64", "older")
        newer = wheel("cp311-abi3-win_amd64", "newer")
        native = wheel("cp313-cp313-win_amd64", "native")
        wrong = wheel("cp313-cp313-win_arm64", "arm")
        choices = [generic, older, newer, native, wrong]
        for entries in (choices, choices[::-1]):
            self.assertIs(select_wheel(entries, {"native", "newer", "portable", "arm"}), native)
            self.assertIs(select_wheel(entries, {"older", "newer", "portable"}), newer)
            self.assertIs(select_wheel(entries, {"portable"}), generic)
            with self.assertRaises(ValueError):
                select_wheel(entries, {"arm", "unknown"})
        with self.assertRaises(ValueError):
            select_wheel([native, native], {"native"})

    def test_locked_packages_and_hosts(self):
        self.assertEqual(b.locked([self.file], self.lock), [self.file])
        for item in (
            {"name": "../" + self.file["name"]},
            {"size": True},
            {"size": b.MAX_WHEEL + 1},
            {"sha256": "2" * 64},
            {"url": "http://files.pythonhosted.org/packages/" + self.file["name"]},
            {"url": "https://example.org/packages/" + self.file["name"]},
            {"url": self.file["url"] + "?query"},
            {"url": self.file["url"] + "d"},
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                b.locked([self.file | item], self.lock)
        for files in ([], [self.file, self.file]):
            with self.assertRaises(ValueError):
                b.locked(files, self.lock)
        with self.assertRaises(ValueError):
            b.Direct().redirect_request()

    def test_wheel_cannot_escape(self):
        for entry in ("../x", "/abs", "package/../../x", "C:/x", r"pkg\win\evil"):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                include_file(PurePosixPath(entry))
        self.assertFalse(include_file(PurePosixPath("startup.pth")))
        self.assertFalse(include_file(PurePosixPath("pkg/file.exe")))

    def test_runtime_keeps_pillow_image_without_imagemath(self):
        for name in ("ImageMath.py", "_imagingmath.cp313-win_amd64.pyd", "_imagingmath.pyd"):
            with self.subTest(name=name):
                self.assertFalse(include_file(PurePosixPath("PIL", name)))
        for name in ("Image.py", "_imaging.cp313-win_amd64.pyd"):
            with self.subTest(name=name):
                self.assertTrue(include_file(PurePosixPath("PIL", name)))

    def test_activation_and_fallback(self):
        first = self.slot(1)
        second = self.slot(2)
        self.assertIsNone(b.previous(self.home))
        b.activate(self.home, first)
        self.assertEqual(b.previous(self.home), first)
        b.activate(self.home, second)
        self.assertEqual(b.previous(self.home), second)
        self.assertEqual(b.previous(self.home, "previous.txt"), first)
        self.assertFalse(b.retire(self.home, first))
        self.assertFalse(b.retire(self.home, second))

    def test_upgrade_from_spaced_launcher_preserves_mcp_and_old_entry_point(self):
        first, second, third = (self.slot(i) for i in (1, 2, 3))
        (first / b.LAUNCHER).rename(first / b.LEGACY_LAUNCHER)
        self.inventory(first)
        (self.home / "current.txt").write_text(first.name, encoding="ascii")
        legacy = self.home / b.LEGACY_LAUNCHER
        legacy.write_bytes(b"original launcher")
        command = self.home / "deskctl.exe"
        command.write_bytes(b"test program")
        b.activate(self.home, second)
        self.assertTrue((self.home / "iPhoneDesk.exe").is_file())
        self.assertEqual(legacy.read_bytes(), b"original launcher")
        self.assertEqual(command.read_bytes(), b"test program")
        self.assertEqual(b.previous(self.home, "previous.txt"), first)
        b.activate(self.home, third)
        self.assertFalse(first.exists())
        self.assertTrue(legacy.is_file())
        self.assertEqual(b.previous(self.home), third)

    def test_failed_upgrade_keeps_current(self):
        first = self.slot(1)
        second = self.slot(2)
        b.activate(self.home, first)

        def fail():
            raise OSError("cannot create shortcut")

        with self.assertRaises(OSError):
            b.activate(self.home, second, fail)
        self.assertEqual(b.previous(self.home), first)
        with patch.object(b, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            b.activate(self.home, second)
        self.assertEqual(b.previous(self.home), first)

    def test_missing_launcher_cannot_become_current(self):
        first = self.slot(1)
        bad = self.slot(2)
        b.activate(self.home, first)
        (bad / "deskctl.exe").unlink()
        with self.assertRaises(ValueError):
            b.activate(self.home, bad)
        self.assertEqual(b.previous(self.home), first)

    def test_stale_copy_cleanup_is_limited_to_unchanged_installer_files(self):
        one, two, three, four = [self.slot(i) for i in range(1, 5)]
        for slot in (one, two, three, four):
            self.inventory(slot)
        b.activate(self.home, one)
        b.activate(self.home, two)
        self.assertTrue(one.is_dir())
        (two / "unexpected.txt").write_bytes(b"leave alone")
        b.activate(self.home, three)
        self.assertFalse(one.exists())
        b.activate(self.home, four)
        self.assertEqual((two / "unexpected.txt").read_bytes(), b"leave alone")
        self.assertTrue(three.is_dir() and four.is_dir())
        self.assertFalse(b.retire(self.home, self.home))

    def test_pointer_rejects_unexpected_locations(self):
        slot = self.slot(1)
        for value in (
            "",
            "../" + slot.name,
            slot.name + "/..",
            "C:\\Windows",
            "x" * 500,
            "1.0.0-123456abcdef",
        ):
            (self.home / "current.txt").write_text(value, encoding="ascii")
            with self.subTest(value=value), self.assertRaises(ValueError):
                b.previous(self.home)

    def test_reuse_requires_independent_inventory_and_matching_hashes(self):
        old = self.slot(1)
        new = self.slot(2)
        rel = "runtime/Lib/site-packages/pkg/code.py"
        (old / rel).parent.mkdir(parents=True)
        (old / rel).write_bytes(b"test")
        self.inventory(old)
        good = b.package_inventory(old)[0]
        self.assertFalse(b.reuse(old, new))
        with patch.object(b, "REUSE_HASH", good):
            lock = new / "app/requirements.lock"
            lock.write_bytes(b"changed pins")
            self.assertFalse(b.reuse(old, new))
            lock.write_bytes((old / "app/requirements.lock").read_bytes())
            rules = new / "app/runtime_files.py"
            rules.write_bytes(b"changed wheel filter")
            self.assertFalse(b.reuse(old, new))
            rules.write_bytes((old / "app/runtime_files.py").read_bytes())
            (old / rel).write_bytes(b"other")
            self.assertFalse(b.reuse(old, new))
            self.inventory(old)
            self.assertFalse(b.reuse(old, new))
            (old / rel).write_bytes(b"test")
            self.inventory(old)
            self.assertTrue(b.reuse(old, new))
            self.assertEqual(b.digest(new / rel), hashlib.sha256(b"test").hexdigest())
            self.assertFalse(os.path.samefile(old / "app/bootstrap.py", new / "app/bootstrap.py"))

    def test_unreadable_or_untrusted_package_list_reverts_to_clean_provisioning(self):
        old = self.slot(1)
        new = self.slot(2)
        self.assertFalse(b.reuse(old, new))
        for value in ("?", "a" * 64 + "  runtime/Lib/site-packages/../outside.py"):
            (old / "SHA256SUMS.txt").write_text(value, encoding="utf8")
            self.assertFalse(b.reuse(old, new))

    def test_inventory_skips_only_verified_dependencies_before_full_self_check(self):
        old, new = self.slot(1), self.slot(2)
        rel = "runtime/Lib/site-packages/pkg/code.py"
        (old / rel).parent.mkdir(parents=True)
        (old / rel).write_bytes(b"library")
        self.inventory(old)
        with (
            patch.object(b, "REUSE_HASH", b.package_inventory(old)[0]),
            patch.object(b, "digest", wraps=b.digest) as digest,
        ):
            verified = b.reuse(old, new)
            manifest = b.inventory(new, verified)
        self.assertEqual(verified, {rel: hashlib.sha256(b"library").hexdigest()})
        self.assertEqual(digest.call_args_list.count(call(old / rel)), 1)
        self.assertNotIn(call(new / rel), digest.call_args_list)
        self.assertIn(call(new / "app/bootstrap.py"), digest.call_args_list)
        self.assertEqual(manifest, b.inventory(new))
        (new / "SHA256SUMS.txt").write_text(manifest, encoding="utf8")
        self.assertEqual(check_manifest(new), len(manifest.splitlines()))
        (new / rel).unlink()
        with self.assertRaisesRegex(ValueError, "Missing reused dependency"):
            b.inventory(new, verified)

    def test_final_self_check_catches_a_bad_copy_even_before_inventory(self):
        old, new = self.slot(1), self.slot(2)
        rel = "runtime/pythoncom313.dll"
        (old / rel).parent.mkdir()
        (old / rel).write_bytes(b"library")
        self.inventory(old)
        with (
            patch.object(b, "REUSE_HASH", b.package_inventory(old)[0]),
            patch.object(b.os, "link", side_effect=OSError),
        ):
            verified = b.reuse(old, new)
        self.assertFalse(os.path.samefile(old / rel, new / rel))
        (new / rel).write_bytes(b"corrupt copy")
        (new / "SHA256SUMS.txt").write_text(b.inventory(new, verified), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "File mismatch"):
            check_manifest(new)
