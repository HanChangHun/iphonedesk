"""Optional per-user Windows sign-in shortcut for an installed copy."""

from pathlib import Path
from tempfile import TemporaryDirectory

from win32com.shell import shell, shellcon

from iphonedesk import updates
from iphonedesk.ui import taskbar
from support import INSTALL, LAUNCHER


def startup_folder():
    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, 0, 0))


def setting(enabled=None):
    if INSTALL is None or not updates.installed():
        raise ValueError("Only the active installation can change startup")
    exe = INSTALL / LAUNCHER
    folder = startup_folder()
    if not folder.is_absolute() or not folder.is_dir() or not exe.is_file():
        raise OSError("Windows Startup folder or launcher is unavailable")
    path = folder / taskbar.LINK
    # A sign-in shortcut may be disabled by Windows under its existing file name.
    # Keep that registration until the user explicitly switches it off.
    existing = taskbar.registered(path, exe)
    legacy = taskbar.legacy_shortcut(folder, INSTALL)
    current = existing or legacy is not None
    if enabled is None or enabled == current:
        return current
    if enabled:
        # Windows rename refuses to replace a shortcut created in the meantime.
        with TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / path.name
            taskbar.shortcut(staged, exe)
            staged.rename(path)
    else:
        if existing:
            path.unlink()
        if legacy:
            legacy.unlink()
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
