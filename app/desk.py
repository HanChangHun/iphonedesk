"""Start the Windows desktop client for a paired iPhone."""

import ctypes
import logging
import sys
from contextlib import ExitStack

from PySide6.QtWidgets import QApplication

from iphonedesk import updates
from iphonedesk.engine import Engine
from iphonedesk.ui import taskbar
from iphonedesk.ui.media import title
from iphonedesk.ui.style import icon
from iphonedesk.ui.window import Window
from support import INSTALL, PORTABLE, VERSION


def main():
    import os

    with ExitStack() as stack:
        if sys.stdout is None:
            sys.stdout = stack.enter_context(open(os.devnull, "w"))
        if sys.stderr is None:
            sys.stderr = stack.enter_context(open(os.devnull, "w"))
        run_window()


def run_window(*, local_stats_port=None):
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(taskbar.APP_ID)
    user32 = ctypes.windll.user32
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\iPhoneDeskLocalUsbWindow")
    if mutex and kernel.GetLastError() == 183:
        user32.FindWindowW.restype = ctypes.c_void_p
        prev = None
        for flags in range(8):
            prev = user32.FindWindowW(None, title(flags & 1, flags & 2, flags & 4))
            if prev:
                break
        if prev:
            user32.ShowWindow(ctypes.c_void_p(prev), 9)
            user32.SetForegroundWindow(ctypes.c_void_p(prev))
        return
    app = QApplication(sys.argv)
    app.setApplicationName("iPhone Desk")
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(icon("logo"))
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    logging.disable(logging.CRITICAL)
    engine = Engine()
    w = Window(engine, local_stats_port=local_stats_port)
    if updates.installed():
        w.updater = updates.Updates(w)
    elif PORTABLE and INSTALL is None:
        w.updater = updates.Updates(w, portable=True)
    # Supply the native identity before the first visible frame reaches the shell.
    if app.platformName() == "windows":
        w.shell_identity = taskbar.WindowIdentity(int(w.winId()))
        app.aboutToQuit.connect(w.shell_identity.close)
    w.show()
    w.monitor_session()
    dark = ctypes.c_int(1)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 20, ctypes.byref(dark), 4)
    # Opt into native rounded corners where DWM supports them.
    corners = ctypes.c_int(2)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), 33, ctypes.byref(corners), 4)
    engine.thread.start()
    app.exec()
    if not engine.closing:
        engine.closing = True
        engine.change(False)
    engine.thread.join(2)
    if w.updater is not None and not engine.thread.is_alive() and w.closing:
        w.updater.apply_on_exit()


if __name__ == "__main__":
    main()
