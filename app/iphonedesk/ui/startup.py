"""Optional per-user Windows sign-in shortcut for an installed copy."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon

from iphonedesk import updates
from iphonedesk.ui import taskbar
from support import INSTALL


def startup_folder():
    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, 0, 0))


def registered(path, exe):
    """Only manage our own plain shortcut to the stable installed launcher."""
    if not os.path.lexists(path):
        return False
    if path.is_symlink() or not path.is_file():
        raise ValueError("Unexpected Startup entry")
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
        or store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() != taskbar.APP_ID
    ):
        raise ValueError("Unrelated Startup shortcut")
    return True


def setting(enabled=None):
    if INSTALL is None or not updates.installed():
        raise ValueError("Only the active installation can change startup")
    exe = INSTALL / "iPhone Desk.exe"
    folder = startup_folder()
    if not folder.is_absolute() or not folder.is_dir() or not exe.is_file():
        raise OSError("Windows Startup folder or launcher is unavailable")
    path = folder / "iPhone Desk.lnk"
    current = registered(path, exe)
    if enabled is None or enabled == current:
        return current
    if enabled:
        # Windows rename refuses to replace a shortcut created in the meantime.
        with TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / path.name
            taskbar.shortcut(staged, exe)
            staged.rename(path)
    else:
        path.unlink()
    return enabled


def add_action(menu, window):
    item = menu.addAction(window.ui("Windows 로그인 시 실행"))
    item.setCheckable(True)
    try:
        current = setting()
    except taskbar.ERRORS:
        item.setEnabled(False)
        item.setText(window.ui("자동 실행 설정 불가"))
        return
    item.setChecked(current)

    def change(enabled):
        try:
            setting(enabled)
        except taskbar.ERRORS:
            item.setChecked(current)
            window.toast("자동 실행 설정을 변경할 수 없습니다.")

    item.triggered.connect(change)
