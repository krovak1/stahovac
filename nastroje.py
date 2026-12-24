# -*- coding: utf-8 -*-
"""
Automatická příprava nástrojů při prvním spuštění.

Chybějící programy (yt-dlp, ffmpeg, aria2c, rclone, 7-Zip) se stáhnou jako přenosné
verze do uživatelské složky – bez hesla a bez správce balíčků:
  Linux:   ~/.local/share/stahovac/bin
  Windows: %LOCALAPPDATA%\\stahovac\\bin
Na Linuxu lze místo toho vše nainstalovat přes správce balíčků (dnf/apt/pacman/zypper).
"""

import io
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QProcess
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar, QFrame,
                             QGridLayout, QPlainTextEdit)

IS_WIN = os.name == "nt"
EXT = ".exe" if IS_WIN else ""
if IS_WIN:
    TOOLS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "stahovac", "bin")
else:
    TOOLS_DIR = os.path.join(os.environ.get("XDG_DATA_HOME", os.path.join(os.path.expanduser("~"), ".local", "share")),
                             "stahovac", "bin")
UA = "Stahovac/1.0 (+https://github.com/krovak1/stahovac)"


def arch():
    m = platform.machine().lower()
    return "arm64" if m in ("aarch64", "arm64") else "x64"


def _gh_asset(repo, pattern):
    """Najde soubor v posledním vydání na GitHubu (záloha, když pevný odkaz nefunguje)."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.load(r)
    for a in d.get("assets", []):
        if re.search(pattern, a["name"]):
            return a["browser_download_url"]
    raise RuntimeError("soubor ve vydání nenalezen")


def specs():
    """Nástroje: klíč, název, popis, povinný, zdroje [(url | funkce, druh, {člen v archivu: cílový název})]."""
    a = arch()
    gh = "https://github.com"
    if IS_WIN:
        return [
            ("ytdlp", "yt-dlp", "videa z 1800+ webů", True,
             [(f"{gh}/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe", "file", {"": "yt-dlp.exe"})]),
            ("ffmpeg", "ffmpeg", "slučování videa a zvuku", True,
             [(f"{gh}/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip", "zip",
               {r"bin/ffmpeg\.exe$": "ffmpeg.exe", r"bin/ffprobe\.exe$": "ffprobe.exe"})]),
            ("aria2c", "aria2c", "rychlé soubory a torrenty", True,
             [(f"{gh}/aria2/aria2/releases/download/release-1.37.0/aria2-1.37.0-win-64bit-build1.zip", "zip",
               {r"aria2c\.exe$": "aria2c.exe"})]),
            ("rclone", "rclone", "cloudová úložiště", False,
             [("https://downloads.rclone.org/rclone-current-windows-amd64.zip", "zip", {r"rclone\.exe$": "rclone.exe"}),
              (lambda: _gh_asset("rclone/rclone", r"windows-amd64\.zip$"), "zip", {r"rclone\.exe$": "rclone.exe"})]),
            ("7z", "7-Zip", "rozbalování 7z (RAR vyžaduje plný 7-Zip)", False,
             [(f"{gh}/ip7z/7zip/releases/download/24.09/7zr.exe", "file", {"": "7zr.exe"})]),
        ]
    ffa = "linuxarm64" if a == "arm64" else "linux64"
    a2 = "aarch64" if a == "arm64" else "x86_64"
    rca = "arm64" if a == "arm64" else "amd64"
    return [
        ("ytdlp", "yt-dlp", "videa z 1800+ webů", True,
         [(f"{gh}/yt-dlp/yt-dlp/releases/latest/download/yt-dlp", "file", {"": "yt-dlp"})]),
        ("ffmpeg", "ffmpeg", "slučování videa a zvuku", True,
         [(f"{gh}/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-{ffa}-gpl.tar.xz", "tar",
           {r"/bin/ffmpeg$": "ffmpeg", r"/bin/ffprobe$": "ffprobe"})]),
        ("aria2c", "aria2c", "rychlé soubory a torrenty", True,
         [(f"{gh}/abcfy2/aria2-static-build/releases/latest/download/aria2-{a2}-linux-musl_static.zip", "zip",
           {r"(^|/)aria2c$": "aria2c"})]),
        ("rclone", "rclone", "cloudová úložiště", False,
         [(f"https://downloads.rclone.org/rclone-current-linux-{rca}.zip", "zip", {r"/rclone$": "rclone"}),
          (lambda: _gh_asset("rclone/rclone", rf"linux-{rca}\.zip$"), "zip", {r"/rclone$": "rclone"})]),
        ("7z", "7-Zip", "rozbalování RAR a 7z", False,
         [(lambda: _gh_asset("ip7z/7zip", rf"linux-{a}\.tar\.xz$"), "tar", {r"(^|/)7zz$": "7zz"}),
          (f"{gh}/ip7z/7zip/releases/download/24.09/7z2409-linux-{a}.tar.xz", "tar", {r"(^|/)7zz$": "7zz"})]),
    ]


# balíčky pro správce balíčků (Linux)
PKGS = {
    "dnf": ["yt-dlp", "ffmpeg-free", "aria2", "rclone", "7zip", "megatools", "wl-clipboard", "rb_libtorrent-python3"],
    "apt-get": ["yt-dlp", "ffmpeg", "aria2", "rclone", "7zip", "megatools", "wl-clipboard", "python3-libtorrent"],
    "pacman": ["yt-dlp", "ffmpeg", "aria2", "rclone", "7zip", "megatools", "wl-clipboard", "libtorrent-rasterbar"],
    "zypper": ["yt-dlp", "ffmpeg", "aria2", "rclone", "7zip", "megatools", "wl-clipboard",
               "python3-libtorrent-rasterbar"],
}


def package_manager():
    if IS_WIN:
        return None
    for pm in ("dnf", "apt-get", "pacman", "zypper"):
        if shutil.which(pm):
            return pm
    return None


def pm_command(pm):
    pk = PKGS[pm]
    if pm == "pacman":
        return ["pkexec", "pacman", "-S", "--needed", "--noconfirm"] + pk
    if pm == "zypper":
        return ["pkexec", "zypper", "--non-interactive", "install"] + pk
    if pm == "apt-get":
        return ["pkexec", "apt-get", "install", "-y"] + pk
    return ["pkexec", "dnf", "install", "-y", "--skip-unavailable"] + pk


# ================================================================== stahování nástrojů

class InstallThread(QThread):
    progress = pyqtSignal(str, int, str)      # klíč, procenta, text
    finished_tool = pyqtSignal(str, bool, str)
    log = pyqtSignal(str)

    def __init__(self, keys):
        super().__init__()
        self.keys = keys
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        os.makedirs(TOOLS_DIR, exist_ok=True)
        for key, name, _d, _req, sources in specs():
            if key not in self.keys or self._stop:
                continue
            ok, msg = False, ""
            for src, kind, members in sources:
                try:
                    url = src() if callable(src) else src
                    self.progress.emit(key, 0, "stahuji…")
                    data = self.download(key, url)
                    self.progress.emit(key, 100, "rozbaluji…")
                    self.extract(data, kind, members)
                    ok, msg = True, "nainstalováno"
                    break
                except Exception as e:
                    msg = str(e)[:160]
                    self.log.emit(f"{name}: {url if not callable(src) else 'GitHub'} – {msg}\n")
            self.finished_tool.emit(key, ok, msg)

    def download(self, key, url):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        buf = io.BytesIO()
        with urllib.request.urlopen(req, timeout=60) as r:
            total = int(r.headers.get("Content-Length") or 0)
            done, last = 0, 0
            while True:
                if self._stop:
                    raise RuntimeError("přerušeno")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                buf.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if now - last > 0.2:
                    last = now
                    pct = int(done * 100 / total) if total else 0
                    self.progress.emit(key, pct, f"{done / 1048576:.1f} / {total / 1048576:.1f} MiB" if total
                                       else f"{done / 1048576:.1f} MiB")
        return buf.getvalue()

    def extract(self, data, kind, members):
        def put(target, content):
            path = os.path.join(TOOLS_DIR, target)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(content)
            os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.replace(tmp, path)
        if kind == "file":
            put(members[""], data)
            return
        found = set()
        if kind == "zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():
                    for pat, target in members.items():
                        if target not in found and re.search(pat, n):
                            put(target, z.read(n))
                            found.add(target)
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
                for m in t.getmembers():
                    if not m.isfile():
                        continue
                    for pat, target in members.items():
                        if target not in found and re.search(pat, m.name):
                            put(target, t.extractfile(m).read())
                            found.add(target)
        missing = set(members.values()) - found
        if missing:
            raise RuntimeError("v archivu chybí " + ", ".join(sorted(missing)))


# ================================================================== dialog Příprava

class SetupDialog(QDialog):
    def __init__(self, main, auto=False):
        super().__init__(main)
        self.main = main
        self.thread = None
        self.setWindowTitle("Příprava Stahovače")
        self.setMinimumWidth(700)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        t = QLabel("Příprava Stahovače")
        t.setObjectName("title")
        v.addWidget(t)
        h = QLabel("Stahovač ke stahování používá několik osvědčených programů. Chybějící se teď stáhnou "
                   "automaticky do vaší uživatelské složky – bez hesla a bez zásahu do systému.")
        h.setObjectName("hint")
        h.setWordWrap(True)
        v.addWidget(h)
        box = QFrame()
        box.setObjectName("card")
        g = QGridLayout(box)
        g.setContentsMargins(16, 12, 16, 12)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(12)
        self.rows = {}
        for r, (key, name, desc, req, _s) in enumerate(specs()):
            n = QLabel(f"<b>{name}</b>" + ("" if req else "  <span style='font-weight:400'>(volitelné)</span>"))
            n.setMinimumHeight(24)
            d = QLabel(desc)
            d.setObjectName("hint")
            st = QLabel("")
            st.setMinimumWidth(150)
            pb = QProgressBar()
            pb.setRange(0, 100)
            pb.setFixedWidth(120)
            pb.setTextVisible(False)
            pb.hide()
            g.addWidget(n, r, 0)
            g.addWidget(d, r, 1)
            g.addWidget(pb, r, 2)
            g.addWidget(st, r, 3)
            self.rows[key] = (st, pb)
        # libtorrent (Linux): knihovna pro Python ze systémových balíčků – instalace chce heslo správce
        import torrent_lt as LT
        self.LT = LT
        self.lt_row = None
        if not IS_WIN and not getattr(sys, "frozen", False) and package_manager() in LT.LT_PACKAGES:
            r = len(self.rows)
            n = QLabel("<b>libtorrent</b>")
            n.setMinimumHeight(24)
            d = QLabel("torrenty a magnety (jako qBittorrent)")
            d.setObjectName("hint")
            self.lt_status = QLabel("")
            self.lt_btn = QPushButton("Nainstalovat")
            self.lt_btn.setToolTip(f"sudo {package_manager().replace('-get', '')} install "
                                   f"{LT.LT_PACKAGES[package_manager()]} – vyžaduje heslo správce")
            self.lt_btn.clicked.connect(self.install_libtorrent)
            g.addWidget(n, r, 0)
            g.addWidget(d, r, 1)
            g.addWidget(self.lt_btn, r, 2)
            g.addWidget(self.lt_status, r, 3)
            self.lt_row = True
        g.setColumnStretch(1, 1)
        v.addWidget(box)
        self.where = QLabel(f"Umístění: {TOOLS_DIR}")
        self.where.setObjectName("hint")
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.where)
        self.logbox = QPlainTextEdit()
        self.logbox.setObjectName("log")
        self.logbox.setReadOnly(True)
        self.logbox.setFixedHeight(90)
        self.logbox.hide()
        v.addWidget(self.logbox)
        row = QHBoxLayout()
        self.pm = package_manager()
        if self.pm:
            b = QPushButton(f"Nainstalovat přes systém ({self.pm.replace('-get', '')})")
            b.setToolTip("Nainstaluje balíčky ze systémových repozitářů – vyžaduje heslo správce")
            b.clicked.connect(self.system_install)
            row.addWidget(b)
            self.btn_pm = b
        row.addStretch()
        self.btn_close = QPushButton("Zavřít")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_close)
        self.btn_go = QPushButton("Stáhnout chybějící")
        self.btn_go.setObjectName("primary")
        self.btn_go.setMinimumWidth(190)
        self.btn_go.clicked.connect(self.start)
        row.addWidget(self.btn_go)
        v.addLayout(row)
        self.refresh()
        if auto and self.missing():
            self.start()
        if auto and self.lt_row and not LT.available():
            self.install_libtorrent()             # při prvním spuštění rovnou (systém si řekne o heslo)

    def install_libtorrent(self):
        pm = package_manager()
        pkg = self.LT.LT_PACKAGES.get(pm)
        if not pkg:
            return
        cmd = ["pkexec", pm, "install", "-y", pkg] if pm in ("dnf", "apt-get") else \
            (["pkexec", "pacman", "-S", "--needed", "--noconfirm", pkg] if pm == "pacman" else
             ["pkexec", "zypper", "--non-interactive", "install", pkg])
        self.logbox.show()
        self.logbox.appendPlainText("$ " + " ".join(cmd))
        self.lt_btn.setEnabled(False)
        self.lt_status.setText("instaluji… (zadejte heslo)")
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(lambda: self.logbox.appendPlainText(
            bytes(p.readAllStandardOutput()).decode("utf-8", "replace").rstrip()))

        def done(code, _s):
            ok = self.LT.retry()
            self.logbox.appendPlainText(f"✔ libtorrent {self.LT.version()} připraven" if ok else
                                        f"✖ libtorrent se nenainstaloval (kód {code})")
            self.main.tools_changed()
            self.refresh()
        p.finished.connect(done)
        p.errorOccurred.connect(lambda _e: done(-1, None))
        self.ltproc = p
        p.start(cmd[0], cmd[1:])

    def missing(self):
        self.main.detect_tools()
        return [k for k, *_r in specs() if not self.main.tools.get(k)]

    def refresh(self):
        t = self.main.theme()
        if self.lt_row:
            if self.LT.available():
                self.lt_status.setText(f"✓ {self.LT.version()}")
                self.lt_status.setStyleSheet(f"color: {t['ok']};")
                self.lt_btn.hide()
            else:
                self.lt_status.setText("chybí")
                self.lt_status.setStyleSheet(f"color: {t['warn']};")
                self.lt_btn.setEnabled(True)
        miss = self.missing()
        for key, (st, pb) in self.rows.items():
            if key in miss:
                st.setText("chybí")
                st.setStyleSheet(f"color: {t['warn']};")
            else:
                p = self.main.tools.get(key)
                p = p[0] if isinstance(p, list) else p
                own = bool(p) and os.path.abspath(str(p)).startswith(os.path.abspath(TOOLS_DIR))
                st.setText("✓ stažený" if own else "✓ v systému")
                st.setStyleSheet(f"color: {t['ok']};")
        self.btn_go.setEnabled(bool(miss))
        self.btn_go.setText("Stáhnout chybějící" if miss else "Vše je připraveno")

    def start(self):
        miss = self.missing()
        if not miss:
            return
        self.btn_go.setEnabled(False)
        self.btn_go.setText("Stahuji…")
        for k in miss:
            st, pb = self.rows[k]
            st.setText("čeká…")
            pb.setValue(0)
            pb.show()
        self.thread = InstallThread(miss)
        self.thread.progress.connect(self.on_progress)
        self.thread.finished_tool.connect(self.on_tool)
        self.thread.log.connect(self.on_log)
        self.thread.finished.connect(self.on_all_done)
        self.thread.start()
        import vzhled
        vzhled.keep_thread(self.thread)

    def on_progress(self, key, pct, text):
        st, pb = self.rows[key]
        pb.setValue(pct)
        st.setText(text)

    def on_tool(self, key, ok, msg):
        t = self.main.theme()
        st, pb = self.rows[key]
        pb.hide()
        st.setText("✓ stažený" if ok else "✗ nepodařilo se")
        st.setStyleSheet(f"color: {t['ok'] if ok else t['danger']};")
        st.setToolTip(msg)

    def on_log(self, text):
        self.logbox.show()
        self.logbox.appendPlainText(text.rstrip())
        self.main.log(text)

    def on_all_done(self):
        self.main.cfg["setup_done"] = True
        self.main.tools_changed()
        self.refresh()
        if not self.missing():
            self.main.toast("Všechny nástroje jsou připravené")

    def system_install(self):
        cmd = pm_command(self.pm)
        self.logbox.show()
        self.logbox.appendPlainText("$ " + " ".join(cmd))
        self.btn_pm.setEnabled(False)
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(lambda: self.logbox.appendPlainText(
            bytes(p.readAllStandardOutput()).decode("utf-8", "replace").rstrip()))
        p.finished.connect(lambda c, _s: (self.logbox.appendPlainText("✔ Hotovo" if c == 0 else
                                                                      f"✖ Skončilo s kódem {c}"),
                                          self.btn_pm.setEnabled(True), self.main.tools_changed(), self.refresh()))
        self.pmproc = p
        p.start(cmd[0], cmd[1:])

    def closeEvent(self, e):
        if self.thread and self.thread.isRunning():
            self.thread.stop()
            for sig in (self.thread.progress, self.thread.finished_tool, self.thread.log):
                sig.disconnect()
            self.thread.finished.disconnect(self.on_all_done)
        super().closeEvent(e)
