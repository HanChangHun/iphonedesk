"""Use the same Windows identity for the launcher, shortcut and Qt taskbar button."""

import ctypes
import os
import subprocess
import sys
from contextlib import suppress
from ctypes import wintypes
from pathlib import Path

import pythoncom
import pywintypes
import win32process
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon

from support import APP_NAME, INSTALL, LAUNCHER, LEGACY_LAUNCHER, PORTABLE, ROOT

APP_ID = "HanChangHun.iPhoneDesk"
TITLE = APP_NAME
LINK = APP_NAME + ".lnk"
KEYS = (
    pscon.PKEY_AppUserModel_RelaunchCommand,
    pscon.PKEY_AppUserModel_RelaunchDisplayNameResource,
    pscon.PKEY_AppUserModel_RelaunchIconResource,
    pscon.PKEY_AppUserModel_ID,
)
ERRORS = (OSError, ValueError, pywintypes.error, pythoncom.com_error)
API = ctypes.WinDLL("user32", use_last_error=True)
RESTORE_MESSAGE = API.RegisterWindowMessageW(APP_ID + ".Restore")
API.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
API.GetClassLongPtrW.restype = ctypes.c_size_t
API.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_size_t]
API.SetClassLongPtrW.restype = ctypes.c_size_t
API.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.HWND]
API.SetWindowLongPtrW.restype = ctypes.c_size_t
API.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
API.GetDpiForWindow.argtypes = [wintypes.HWND]
API.GetDpiForWindow.restype = wintypes.UINT
API.LoadImageW.argtypes = [
    wintypes.HINSTANCE,
    wintypes.LPCWSTR,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
API.LoadImageW.restype = wintypes.HANDLE
API.DestroyIcon.argtypes = [wintypes.HICON]
CLASS_ICONS = ((-14, 11), (-34, 49))  # GCLP_HICON / GCLP_HICONSM and the corresponding SM_CX* metrics


def set_owner(window, owner):
    """Windows hides a window together with its minimized owner. Without an owner it stays on the screen."""
    API.SetWindowLongPtrW(window, -8, owner)  # GWLP_HWNDPARENT
    if owner is None:
        API.ShowWindow(window, 8)  # SW_SHOWNA


def variant(value):
    return propsys.PROPVARIANTType(value, pythoncom.VT_LPWSTR if value is not None else pythoncom.VT_EMPTY)


def relaunch():
    if PORTABLE:
        exe = (INSTALL or ROOT.parent) / LAUNCHER
        return subprocess.list2cmdline([str(exe)]), f"{exe},0"
    python = Path(sys.executable).with_name("pythonw.exe")
    return subprocess.list2cmdline([str(python), str(ROOT / "desk.py")]), str(ROOT / "iPhoneDesk.ico") + ",0"


class WindowIdentity:
    """Qt owns WM_SETICON. Supply the two separate class icons used by Explorer as fallbacks."""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.icons = {}
        self.store = None
        if win32process.GetWindowThreadProcessId(hwnd)[1] != os.getpid():
            raise ValueError("Only the app's own window can be branded.")
        self.refresh()
        with suppress(*ERRORS):
            self.store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
            command, resource = relaunch()
            # The shell evaluates the relaunch properties when the ID is assigned.
            for key, value in zip(KEYS, (command, TITLE, resource, APP_ID), strict=True):
                self.store.SetValue(key, variant(value))

    def refresh(self):
        dpi = API.GetDpiForWindow(self.hwnd) or 96
        for key, metric in CLASS_ICONS:
            size = API.GetSystemMetricsForDpi(metric, dpi)
            icon = API.LoadImageW(None, str(ROOT / "iPhoneDesk.ico"), 1, size, size, 0x10)
            if not icon:
                continue
            ctypes.set_last_error(0)
            previous = API.SetClassLongPtrW(self.hwnd, key, icon)
            if not previous and ctypes.get_last_error():
                API.DestroyIcon(icon)
                continue
            old = self.icons.get(key)
            if old:
                API.DestroyIcon(old[1])
            self.icons[key] = (old[0] if old and previous == old[1] else previous, icon)

    def close(self):
        if self.store is not None:
            for key in reversed(KEYS):
                with suppress(*ERRORS):
                    self.store.SetValue(key, variant(None))
            self.store = None
        for key, (previous, icon) in self.icons.items():
            if API.GetClassLongPtrW(self.hwnd, key) == icon:
                API.SetClassLongPtrW(self.hwnd, key, previous)
            if API.GetClassLongPtrW(self.hwnd, key) != icon:
                API.DestroyIcon(icon)
        self.icons.clear()


def registered(path, exe):
    """Only manage plain shortcuts to the stable launcher with our application ID."""
    if not os.path.lexists(path):
        return False
    if path.is_symlink() or not path.is_file():
        raise ValueError("Unexpected shortcut entry")
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(path))
    target = link.GetPath(shell.SLGP_RAWPATH)[0]
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    if (
        not target
        or Path(target) != exe
        or link.GetArguments()
        or store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() != APP_ID
    ):
        raise ValueError("Unrelated shortcut")
    return True


def legacy_shortcut(folder, home):
    """A 1.x link is ours only if both its target and shell ID match."""
    exe = home / LEGACY_LAUNCHER
    path = folder / exe.with_suffix(".lnk").name
    with suppress(*ERRORS):
        if exe.is_file() and registered(path, exe):
            return path
    return None


def start_menu_shortcut(programs, home):
    path, exe = programs / LINK, home / LAUNCHER
    if not registered(path, exe):
        shortcut(path, exe)


def retire_legacy_shortcut(programs, home):
    """Only after successful activation. Leave custom and pinned links alone."""
    with suppress(*ERRORS):
        if registered(programs / LINK, home / LAUNCHER) and (old := legacy_shortcut(programs, home)):
            old.unlink()


def shortcut(path, exe):
    """Write an iPhoneDesk shortcut with the same ID used on the running window."""
    if not exe.is_file() or exe.name != LAUNCHER or path.name != LINK:
        raise ValueError("Unexpected shortcut location")
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    link.SetPath(str(exe))
    link.SetWorkingDirectory(str(exe.parent))
    link.SetIconLocation(str(exe), 0)
    link.SetDescription(TITLE)
    store = link.QueryInterface(propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID, variant(APP_ID))
    store.Commit()
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(path), True)
    shell.SHChangeNotify(shellcon.SHCNE_UPDATEITEM, shellcon.SHCNF_PATHW, str(path), None)
