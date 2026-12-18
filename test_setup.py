"""Setup and upgrade tests in a disposable profile, with no network or real phone."""

import ast
import hashlib
import os
import unittest
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from unittest.mock import patch

from runtime_files import include_file
from tools import bootstrap as b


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
            "iPhone Desk.exe",
            "deskctl.exe",
            "app/bootstrap.py",
            "app/requirements.lock",
            "app/runtime_files.py",
        ):
            (path / file).write_bytes(b"test program")
        return path

    def inventory(self, slot):
        (slot / "SHA256SUMS.txt").write_text(b.inventory(slot), encoding="utf8", newline="\n")

    def test_builds_package_the_hashed_pins_under_the_installed_name(self):
        from tools.build_portable import APP_FILES, ROOT, app_source

        pins = ROOT / "requirements.txt"
        self.assertIn("requirements.lock", APP_FILES)
        self.assertEqual(app_source("requirements.lock"), pins)
        self.assertEqual(b.dependencies(), b.dependencies(pins))
        alias = (ROOT / "requirements.lock").read_text("ascii").splitlines()
        self.assertEqual(
            [line for line in alias if line and not line.startswith("#")], ["-r requirements.txt"]
        )

    def test_bundle_contains_exactly_the_local_imports_of_its_entry_points(self):
        from tools.build_portable import APP_FILES, ROOT, app_source

        # Follow local imports even on optional paths that selfcheck does not execute.
        pending = {"desk", "deskctl", "selfcheck"}
        required = set()
        while pending:
            name = pending.pop()
            required.add(name)
            source = (ROOT / f"{name}.py").read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports = [node.module]
                else:
                    continue
                for module in imports:
                    local = module.partition(".")[0]
                    if local not in required and (ROOT / f"{local}.py").is_file():
                        pending.add(local)

        expected = {f"{name}.py" for name in required} | {"iPhoneDesk.ico", "requirements.lock"}
        self.assertCountEqual(APP_FILES, expected)
        for name in APP_FILES:
            self.assertTrue(app_source(name).is_file(), name)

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
