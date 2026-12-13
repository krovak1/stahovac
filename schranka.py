# -*- coding: utf-8 -*-
"""
Sledování schránky i na pozadí.

Wayland nedovolí aplikaci číst změny schránky, když nemá zaměřené okno. Proto:
  1. KDE Plasma: signál správce schránky Klipper přes D-Bus (funguje vždy na pozadí)
  2. ostatní Wayland: `wl-paste --watch` (balíček wl-clipboard)
  3. X11 / Windows / macOS: běžná schránka Qt (tam funguje i na pozadí)
Signál Qt je připojený vždy – když je okno aktivní, zachytí změnu okamžitě.
"""

import os
import shutil

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QApplication

KLIPPER = ("org.kde.klipper", "/klipper", "org.kde.klipper.klipper")
SEP = b"\x1e"   # oddělovač záznamů z wl-paste


def is_wayland():
    app = QApplication.instance()
    return (app is not None and app.platformName().startswith("wayland")) or \
        (bool(os.environ.get("WAYLAND_DISPLAY")) and os.name != "nt")


class ClipboardWatcher(QObject):
    changed = pyqtSignal(str)      # nový text ve schránce
    info = pyqtSignal(str)         # informace pro výpis

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.method = ""
        self.last = ""
        self.proc = None
        self.buf = b""
        self.klipper = None

    # ---------------------------------------------------------------- start / stop
    def start(self):
        if self.active:
            return
        self.active = True
        self.last = QApplication.clipboard().text() or ""
        QApplication.clipboard().dataChanged.connect(self._qt_changed)
        methods = ["Qt"]
        if is_wayland():
            if self._start_klipper():
                methods.append("KDE Klipper")
            elif self._start_wlpaste():
                methods.append("wl-paste")
            else:
                self.info.emit("⚠ Sledování schránky na pozadí pod Waylandem: nainstalujte wl-clipboard "
                               "(sudo dnf install wl-clipboard), jinak se odkazy načtou jen při "
                               "aktivním okně Stahovače.\n")
        self.method = " + ".join(methods)

    def stop(self):
        if not self.active:
            return
        self.active = False
        try:
            QApplication.clipboard().dataChanged.disconnect(self._qt_changed)
        except TypeError:
            pass
        if getattr(self, "poll", None):
            self.poll.stop()
        if self.klipper:
            try:
                from PyQt6.QtDBus import QDBusConnection
                QDBusConnection.sessionBus().disconnect(*KLIPPER, "clipboardHistoryUpdated",
                                                        self._klipper_changed)
            except Exception:
                pass
            self.klipper = None
        if self.proc:
            p, self.proc = self.proc, None
            try:
                p.finished.disconnect()
            except TypeError:
                pass
            p.kill()
            p.waitForFinished(1500)

    def ignore_current(self, text):
        """Text, který jsme do schránky dali sami – nepřidávat."""
        self.last = text or ""

    # ---------------------------------------------------------------- zdroje
    def _emit(self, text):
        text = (text or "").strip()
        if not text or text == self.last:
            return
        self.last = text
        self.changed.emit(text)

    def _qt_changed(self):
        self._emit(QApplication.clipboard().text())

    def _start_klipper(self):
        try:
            from PyQt6.QtDBus import QDBusConnection, QDBusInterface
        except ImportError:
            return False
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return False
        reg = bus.interface().isServiceRegistered(KLIPPER[0])
        if not (reg.isValid() and reg.value()):
            return False
        bus.connect(*KLIPPER, "clipboardHistoryUpdated", self._klipper_changed)
        self.klipper = QDBusInterface(*KLIPPER, bus)
        # pojistka: některé verze Plasmy signál neposílají – obsah se proto i pravidelně čte
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._klipper_read)
        self.poll.start(1200)
        return True

    @pyqtSlot()
    def _klipper_changed(self):
        # Klipper posílá signál dřív, než má obsah – načíst s malým zpožděním
        QTimer.singleShot(60, self._klipper_read)

    def _klipper_read(self):
        if not self.klipper:
            return
        reply = self.klipper.call("getClipboardContents")
        args = reply.arguments() if reply else []
        if args and isinstance(args[0], str):
            self._emit(args[0])

    def _start_wlpaste(self):
        wl = shutil.which("wl-paste")
        if not wl:
            return False
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self._wl_read)
        self.proc.finished.connect(self._wl_finished)
        # při každé změně vypíše text a oddělovač
        self.proc.start(wl, ["--type", "text", "--watch", "sh", "-c", "cat; printf '\\036'"])
        return self.proc.waitForStarted(2000)

    def _wl_read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        while SEP in self.buf:
            rec, self.buf = self.buf.split(SEP, 1)
            self._emit(rec.decode("utf-8", "replace"))

    def _wl_finished(self, code, _status):
        if self.active and code != 0:
            err = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip() if self.proc else ""
            self.info.emit("⚠ wl-paste skončil – schránka se na pozadí nesleduje"
                           + (f" ({err[:150]})" if err else "") + "\n")
        self.proc = None
