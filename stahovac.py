#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stahovač – univerzální stahovač (ve stylu JDownloaderu)
Videa z iPrima, ČT, STVR a 1800+ webů (yt-dlp), přímé soubory (aria2c), hostingy
(Webshare, Google Drive, Dropbox, OneDrive, pCloud, MediaFire, Mega), torrenty
a cloudová úložiště s přihlášením (rclone). PyQt6, tmavý/světlý motiv.
"""

import json
import os
import re
import shlex
import subprocess
import shutil
import sys
import time
import urllib.parse

from PyQt6.QtCore import (Qt, QProcess, QProcessEnvironment, QUrl, QSize, QRectF, QPointF, QTimer,
                          QThread, pyqtSignal, QEvent, QModelIndex, QItemSelectionModel)
from PyQt6.QtGui import (QAction, QActionGroup, QIcon, QPixmap, QPainter, QColor, QPalette,
                         QDesktopServices, QKeySequence, QFont, QPainterPath, QPolygonF, QPen, QBrush,
                         QLinearGradient, QFontMetrics, QCursor)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QCheckBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QProgressBar, QPlainTextEdit, QSplitter, QFileDialog,
    QMessageBox, QDialog, QDialogButtonBox, QStackedWidget, QFrame, QScrollArea, QMenu,
    QSizePolicy, QStyleFactory, QSpinBox, QListWidget, QListWidgetItem, QStyledItemDelegate, QStyle,
    QToolButton, QButtonGroup, QSystemTrayIcon, QToolTip, QDoubleSpinBox, QTableView)

import stahovani as S
import fronta as F
import sberac as SB
from uloziste import StorageDialog
from schranka import ClipboardWatcher
import statistiky as ST
import statistika as STP
import vzhled as V
from vzhled import (THEMES, THEME_ORDER, stylesheet, icon, icon_pixmap, Toggle, NavButton, SettingRow,
                    hline, vline)

APP_NAME = "Stahovač"
APP_VERSION = "3.9.2"

# ------------------------------------------------------------------ cesty

FROZEN = getattr(sys, "frozen", False)          # spuštěno jako .exe (PyInstaller)
EXE_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
RES_DIR = getattr(sys, "_MEIPASS", EXE_DIR)       # přibalená data (weby.json)
EXE_EXT = ".exe" if os.name == "nt" else ""


def bundled(name):
    """Program přibalený vedle aplikace nebo stažený při první přípravě (yt-dlp, ffmpeg…), jinak None."""
    from nastroje import TOOLS_DIR
    for d in (EXE_DIR, os.path.join(EXE_DIR, "bin"), TOOLS_DIR):
        p = os.path.join(d, name + EXE_EXT)
        if os.path.isfile(p):
            return p
    return None


def find_ffmpeg():
    return bundled("ffmpeg") or shutil.which("ffmpeg")


# ------------------------------------------------------------------ konfigurace

if os.name == "nt":
    CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "stahovac")
else:
    CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME",
                                             os.path.join(os.path.expanduser("~"), ".config")),
                              "stahovac")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
QUEUE_PATH = os.path.join(CONFIG_DIR, "fronta.json")
COLLECT_PATH = os.path.join(CONFIG_DIR, "sberac.json")
P_QUEUE, P_COLLECT, P_ACC, P_SET = range(4)
P_STATS = 4
LEGACY_CONFIG = os.path.join(os.path.expanduser("~"), ".prima_downloader.json")


def migrate_old_config():
    """Převezme nastavení, frontu a přihlášení z dřívějšího „TV Downloaderu“."""
    old = os.path.join(os.path.dirname(CONFIG_DIR), "tv-downloader")
    if not os.path.exists(CONFIG_DIR) and os.path.isdir(old):
        try:
            shutil.copytree(old, CONFIG_DIR)
        except Exception:
            pass


def default_outdir():
    home = os.path.expanduser("~")
    for name in ("Stažené", "Downloads", "Videa", "Videos"):
        p = os.path.join(home, name)
        if os.path.isdir(p):
            return p
    return home


MODES = ["Video", "Jen zvuk (mp3)", "Jen zvuk (m4a)"]
QUALITIES = ["Nejlepší", "2160p", "1440p", "1080p", "720p", "576p", "480p", "360p"]
AUDIOS = ["CZ/SK dabing (jinak původní)", "Pouze CZ/SK dabing", "Všechny zvukové stopy",
          "Výchozí stopa"]
CONTAINERS = ["mkv", "mp4"]
BROWSERS = ["firefox", "chrome", "chromium", "edge", "brave", "opera", "vivaldi"]
AUTH_MODES = [("none", "Bez přihlášení"), ("password", "Jméno a heslo"),
              ("browser", "Cookies z prohlížeče"), ("file", "Soubor cookies.txt")]

# Vestavěné služby: klíč, zobrazovaný název, domény, barva odznaku, poznámka
BUILTIN = [
    ("iprima", "iPrima", ["iprima.cz"], "#E8532F",
     "iPrima vyžaduje účet (i bezplatný). Zadejte e-mail a heslo z iprima.cz."),
    ("ct", "Česká televize", ["ceskatelevize.cz", "ct24.cz", "ctdecko.cz"], "#2F6FE8",
     "iVysílání je volně dostupné, přihlášení není potřeba. "
     "Některé pořady jsou dostupné jen z ČR."),
    ("stvr", "STVR", ["stvr.sk", "rtvs.sk"], "#D7263D",
     "Archív STVR (dříve RTVS) je volně dostupný, přihlášení není potřeba. "
     "Některé pořady jsou dostupné jen ze SR."),
    ("webshare", "Webshare.cz", ["webshare.cz"], "#f39c12",
     "Bez účtu stahuje Webshare pomalu a s omezením. Přihlášení (zvlášť VIP) zrychlí "
     "stahování. Zadejte uživatelské jméno nebo e-mail a heslo z webshare.cz."),
    ("fastshare", "Fastshare", ["fastshare.cz", "fastshare.cloud", "fastshare.live", "fastshare.sk",
                                   "fastshare.eu"], "#e94e1b",
     "Fastshare: zadejte jméno a heslo, nebo zvolte „Cookies z prohlížeče“ (stačí být na fastshare.cz "
     "přihlášený ve Firefoxu) – to je nejspolehlivější. Stahování z kreditu."),
    ("datoid", "Datoid.cz", ["datoid.cz", "datoid.sk"], "#00a0e3",
     "Datoid: zadejte e-mail a heslo – stahuje se přes oficiální API z kreditu účtu."),
    ("hellspy", "Hellspy", ["hellspy.cz", "hellspy.sk", "hellspy.to", "hellspy.com"], "#c0392b",
     "Hellspy: zadejte jméno a heslo, nebo „Cookies z prohlížeče“ (přihlaste se na webu v prohlížeči)."),
    ("sdilej", "Sdílej.cz", ["sdilej.cz"], "#27ae60",
     "Sdílej.cz: zadejte jméno a heslo, nebo „Cookies z prohlížeče“."),
    ("prehrajto", "Prehraj.to", ["prehraj.to", "prehrajto.cz"], "#ff6a00",
     "Prehraj.to: bez účtu se stahuje video v nejlepší dostupné kvalitě. S Premium účtem "
     "(jméno a heslo nebo cookies z prohlížeče) se stahuje originální soubor."),
    ("rapidgator", "Rapidgator", ["rapidgator.net", "rg.to"], "#2c7be5",
     "Rapidgator: zadejte jméno a heslo Premium účtu (stahování zdarma vyžaduje captchu)."),
    ("1fichier", "1fichier", ["1fichier.com"], "#f39c12",
     "1fichier: bez účtu stahuje zdarma (s čekáním mezi soubory). Pro Premium zvolte „Jméno a heslo“ "
     "a do pole Heslo vložte API klíč z nastavení účtu 1fichier (jméno může být libovolné)."),
]
SHORT = {"iprima": "iPrima", "ct": "ČT", "stvr": "STVR", "webshare": "Webshare", "fastshare": "Fastshare",
         "datoid": "Datoid", "hellspy": "Hellspy", "sdilej": "Sdílej", "prehrajto": "Prehraj.to",
         "rapidgator": "Rapidgator", "1fichier": "1fichier"}
SHORT_TV = ("iprima", "ct", "stvr")
METHODS = ["Automaticky", "Video (yt-dlp)", "Soubor (přímý odkaz)"]
OTHER_KEY = "_other"

DEFAULT_OPTS = {
    "outdir": default_outdir(), "template": "%(title)s.%(ext)s",
    "mode": "Video", "quality": "Nejlepší", "audio": AUDIOS[0], "container": "mkv",
    "subs": True, "thumb": False, "meta": True, "playlist": True, "rate": "", "extra": "",
    "method": "Automaticky", "aria2": True, "connections": 8, "extract": False,
    "extract_delete": False, "seed_private": True, "seed_public": False, "seed_ratio": 1.0,
    "seed_minutes": 120, "torrent_engine": "auto",
}


def blank_account(key, name, domains):
    return {"key": key, "name": name, "domains": domains, "mode": "none",
            "user": "", "password": "", "browser": "firefox", "cookiefile": ""}


def default_config():
    accounts = []
    for key, name, domains, _c, _n in BUILTIN:
        accounts.append(blank_account(key, name, domains))
    # výchozí přihlášení iPrima ze souboru vedle programu (není v gitu)
    try:
        with open(os.path.join(EXE_DIR, "prihlaseni.json"),
                  encoding="utf-8") as f:
            login = json.load(f).get("iprima", {})
        if login.get("user"):
            accounts[0].update(mode="password", user=login["user"],
                               password=login.get("password", ""))
    except Exception:
        pass
    return {
        "theme": "dark", "show_log": False, "opts": dict(DEFAULT_OPTS),
        "parallel": 3, "auto_start": False, "watch_clipboard": True, "clip_supported": True,
        "clip_v2": True,
        "accounts": accounts, "custom": [],
        "other": blank_account(OTHER_KEY, "Ostatní weby", []),
    }


def load_config():
    migrate_old_config()
    cfg = default_config()
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        cfg["theme"] = data.get("theme", cfg["theme"])
        cfg["show_log"] = data.get("show_log", False)
        for k in ("parallel", "auto_start", "watch_clipboard", "clip_supported", "notify", "paste_target",
                  "collector_check", "hidden_cols", "col_widths", "split_v", "setup_done", "lt_offered",
                  "seq_torrents", "seq_pieces", "limit_ul", "sort", "stats"):
            if k in data:
                cfg[k] = data[k]
        if not data.get("clip_v2"):
            cfg["watch_clipboard"] = True      # od verze 3.3 je sledování schránky výchozí
        cfg["opts"].update({k: v for k, v in data.get("opts", {}).items() if k in DEFAULT_OPTS})
        saved = {a.get("key"): a for a in data.get("accounts", [])}
        for acc in cfg["accounts"]:
            if acc["key"] in saved:
                acc.update({k: v for k, v in saved[acc["key"]].items()
                            if k not in ("key", "name", "domains")})
        cfg["custom"] = [dict(blank_account("", "", []), **c) for c in data.get("custom", [])]
        cfg["other"].update({k: v for k, v in data.get("other", {}).items()
                             if k not in ("key", "name", "domains")})
    except FileNotFoundError:
        # převzetí nastavení ze staré verze (Tkinter)
        try:
            with open(LEGACY_CONFIG, encoding="utf-8") as f:
                old = json.load(f)
            if old.get("user"):
                cfg["accounts"][0].update(mode="password", user=old["user"],
                                          password=old.get("password", ""))
            for k in ("outdir", "template", "container", "subs", "thumb", "meta", "rate", "extra"):
                if k in old:
                    cfg["opts"][k] = old[k]
        except Exception:
            pass
    except Exception:
        pass
    o = cfg["opts"]
    for key, allowed in (("mode", MODES), ("quality", QUALITIES), ("audio", AUDIOS),
                         ("container", CONTAINERS), ("method", METHODS)):
        if o[key] not in allowed:
            o[key] = DEFAULT_OPTS[key]
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        if os.name != "nt":
            os.chmod(CONFIG_PATH, 0o600)  # obsahuje hesla
    except Exception as e:
        print("Nelze uložit nastavení:", e, file=sys.stderr)


# ------------------------------------------------------------------ yt-dlp

CS_AUDIO = ["ba[language=cs]", "ba[language=cze]", "ba[language^=cs]",
            "ba[language=sk]", "ba[language=slo]", "ba[language^=sk]"]
PROG_TEMPLATE = ("download:PROG|%(progress._percent_str)s|%(progress._speed_str)s|"
                 "%(progress._eta_str)s|%(info.title)s|"
                 "%(progress._total_bytes_str,progress._total_bytes_estimate_str)s")


def host_of(url):
    h = url.split("://", 1)[-1].split("/", 1)[0].split("@")[-1].split(":")[0].lower()
    return h[4:] if h.startswith("www.") else h


def domain_match(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def ytdlp_base():
    exe = bundled("yt-dlp") or shutil.which("yt-dlp")
    if exe:
        return [exe]
    if FROZEN:
        return None
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except ImportError:
        return None


def auth_args(acc):
    m = acc.get("mode", "none")
    if m == "password" and acc.get("user"):
        return ["--username", acc["user"], "--password", acc.get("password", "")]
    if m == "browser" and acc.get("browser"):
        return ["--cookies-from-browser", acc["browser"]]
    if m == "file" and acc.get("cookiefile"):
        return ["--cookies", acc["cookiefile"]]
    return []


def build_args(url, o, acc):
    """Sestaví argumenty yt-dlp pro jednu položku."""
    args = ["--newline", "--no-colors", "--encoding", "utf-8",
            "--progress-template", PROG_TEMPLATE,
            "-P", o["outdir"], "-o", o["template"] or DEFAULT_OPTS["template"]]
    args.append("--yes-playlist" if o.get("playlist", True) else "--no-playlist")
    ff = bundled("ffmpeg")
    if ff:
        args += ["--ffmpeg-location", os.path.dirname(ff)]
    args += auth_args(acc)

    audio = o["audio"]
    # ČT/STVR a cizí weby často nemají jazykový štítek → "Pouze dabing" by selhalo
    if audio == "Pouze CZ/SK dabing" and acc.get("key") != "iprima":
        audio = AUDIOS[0]

    if o["mode"].startswith("Jen zvuk"):
        if audio == "Pouze CZ/SK dabing":
            fmt = "/".join(CS_AUDIO)
        elif audio == "Výchozí stopa":
            fmt = "ba/b"
        else:
            fmt = "/".join(CS_AUDIO) + "/ba/b"
        args += ["-f", fmt, "-x", "--audio-format", "mp3" if "mp3" in o["mode"] else "m4a"]
    else:
        h = None if o["quality"] == "Nejlepší" else o["quality"].rstrip("p")
        v = f"bv*[height<={h}]" if h else "bv*"
        best = f"b[height<={h}]/b" if h else "b"
        if audio == "Všechny zvukové stopy":
            fmt = f"{v}+mergeall[vcodec=none]/{v}+ba/{best}"
            args += ["--audio-multistreams"]
        elif audio == "Pouze CZ/SK dabing":
            fmt = "/".join(f"{v}+{a}" for a in CS_AUDIO)
        elif audio == "Výchozí stopa":
            fmt = f"{v}+ba/{best}"
        else:
            fmt = "/".join(f"{v}+{a}" for a in CS_AUDIO) + f"/{v}+ba/{best}"
        args += ["-f", fmt, "--merge-output-format", o["container"]]
        if o["subs"]:
            args += ["--write-subs", "--sub-langs", "cs.*,cze,sk.*,slo", "--embed-subs"]

    if o["thumb"]:
        args.append("--embed-thumbnail")
    if o["meta"]:
        args.append("--embed-metadata")
    lim = S.limit_bytes("dl")               # globální limit stahování (Nastavení → Limit stahování)
    if lim:
        args += ["-r", str(lim)]
    if o["extra"].strip():
        args += shlex.split(o["extra"], posix=(os.name != "nt"))
    return args + ["--", url]


def masked(cmd):
    out, hide = [], False
    for a in cmd:
        out.append("*****" if hide else a)
        hide = a == "--password"
    return " ".join(shlex.quote(a) for a in out)


def summary(o):
    if o["mode"] != "Video":
        return f"{o['mode']} · {o['audio'].split(' (')[0]}"
    s = f"{o['quality']} · {o['container']} · {o['audio'].split(' (')[0]}"
    return s + (" · titulky" if o["subs"] else "")


# ------------------------------------------------------------------ vzhled

def app_icon(size=256):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 128, size / 128)
    path = QPainterPath()
    path.addRoundedRect(QRectF(6, 14, 116, 86), 18, 18)
    p.fillPath(path, QColor("#4f8cff"))
    p.setBrush(QColor("white"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(52, 36), QPointF(52, 78), QPointF(86, 57)]))
    p.setBrush(QColor("#3fb950"))
    p.drawEllipse(QRectF(78, 76, 46, 46))
    p.setBrush(QColor("white"))
    p.drawPolygon(QPolygonF([QPointF(90, 95), QPointF(112, 95), QPointF(101, 108)]))
    p.drawRect(QRectF(97, 84, 8, 12))
    p.end()
    return QIcon(pm)


def card():
    f = QFrame()
    f.setObjectName("card")
    return f


def section(text):
    lb = QLabel(text.upper())
    lb.setObjectName("section")
    return lb


# ------------------------------------------------------------------ dialog přihlášení

class AccountDialog(QDialog):
    def __init__(self, parent, acc, note="", custom=False):
        super().__init__(parent)
        self.acc = dict(acc)
        self.custom = custom
        self.removed = False
        self.setWindowTitle(f"Přihlášení – {acc['name'] or 'nový web'}")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel(acc["name"] or "Nový web")
        head.setObjectName("title")
        lay.addWidget(head)
        if note:
            n = QLabel(note)
            n.setObjectName("hint")
            n.setWordWrap(True)
            lay.addWidget(n)

        form = QFormLayout()
        form.setSpacing(8)
        if custom:
            self.e_name = QLineEdit(acc["name"])
            self.e_name.setPlaceholderText("např. YouTube")
            self.e_domains = QLineEdit(", ".join(acc["domains"]))
            self.e_domains.setPlaceholderText("např. youtube.com, youtu.be")
            name_row = QHBoxLayout()
            name_row.addWidget(self.e_name, 1)
            pick = QPushButton("Vybrat ze seznamu…")
            pick.clicked.connect(self.pick_site)
            name_row.addWidget(pick)
            form.addRow("Název:", name_row)
            form.addRow("Domény:", self.e_domains)

        self.cb_mode = QComboBox()
        for key, label in AUTH_MODES:
            self.cb_mode.addItem(label, key)
        self.cb_mode.setCurrentIndex(max(0, [k for k, _ in AUTH_MODES].index(acc.get("mode", "none"))))
        form.addRow("Způsob:", self.cb_mode)
        lay.addLayout(form)

        self.stack = QStackedWidget()
        # none
        w0 = QLabel("Stahuje se bez přihlášení.")
        w0.setObjectName("hint")
        self.stack.addWidget(w0)
        # password
        w1 = QWidget()
        f1 = QFormLayout(w1)
        f1.setContentsMargins(0, 0, 0, 0)
        self.e_user = QLineEdit(acc.get("user", ""))
        self.e_pass = QLineEdit(acc.get("password", ""))
        self.e_pass.setEchoMode(QLineEdit.EchoMode.Password)
        show = QCheckBox("Zobrazit heslo")
        show.toggled.connect(lambda s: self.e_pass.setEchoMode(
            QLineEdit.EchoMode.Normal if s else QLineEdit.EchoMode.Password))
        f1.addRow("E-mail / jméno:", self.e_user)
        f1.addRow("Heslo:", self.e_pass)
        f1.addRow("", show)
        self.stack.addWidget(w1)
        # browser
        w2 = QWidget()
        f2 = QFormLayout(w2)
        f2.setContentsMargins(0, 0, 0, 0)
        self.cb_browser = QComboBox()
        self.cb_browser.addItems(BROWSERS)
        if acc.get("browser") in BROWSERS:
            self.cb_browser.setCurrentText(acc["browser"])
        f2.addRow("Prohlížeč:", self.cb_browser)
        h2 = QLabel("Použijí se cookies z prohlížeče, ve kterém jste na webu přihlášeni.")
        h2.setObjectName("hint")
        h2.setWordWrap(True)
        f2.addRow("", h2)
        self.stack.addWidget(w2)
        # file
        w3 = QWidget()
        f3 = QHBoxLayout(w3)
        f3.setContentsMargins(0, 0, 0, 0)
        self.e_file = QLineEdit(acc.get("cookiefile", ""))
        self.e_file.setPlaceholderText("cesta k cookies.txt (formát Netscape)")
        b3 = QPushButton("Vybrat…")
        b3.clicked.connect(self.pick_file)
        f3.addWidget(self.e_file)
        f3.addWidget(b3)
        self.stack.addWidget(w3)
        lay.addWidget(self.stack)
        self.cb_mode.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.stack.setCurrentIndex(self.cb_mode.currentIndex())

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                              QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Save).setText("Uložit")
        bb.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        if custom and acc.get("key"):
            rm = bb.addButton("Odebrat web", QDialogButtonBox.ButtonRole.DestructiveRole)
            rm.clicked.connect(self.remove)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def pick_site(self):
        d = SitesDialog(self.parent(), picker=True)
        if d.exec() and d.chosen:
            s = d.chosen
            self.e_name.setText(s["name"])
            self.e_domains.setText(", ".join(s["domains"]))
            if self.cb_mode.currentData() == "none":
                self.cb_mode.setCurrentIndex(1 if s["login"] else 2)

    def pick_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Soubor cookies", "", "Cookies (*.txt);;Vše (*)")
        if f:
            self.e_file.setText(f)

    def remove(self):
        if QMessageBox.question(self, "Odebrat", f"Odebrat web „{self.acc['name']}“?") == \
                QMessageBox.StandardButton.Yes:
            self.removed = True
            self.accept()

    def save(self):
        if self.custom:
            name = self.e_name.text().strip()
            doms = [host_of(d.strip()) for d in self.e_domains.text().replace(";", ",").split(",")
                    if d.strip()]
            if not name or not doms:
                QMessageBox.warning(self, "Chyba", "Vyplňte název a alespoň jednu doménu.")
                return
            self.acc.update(name=name, domains=doms, key="c_" + doms[0])
        self.acc.update(mode=self.cb_mode.currentData(), user=self.e_user.text().strip(),
                        password=self.e_pass.text(), browser=self.cb_browser.currentText(),
                        cookiefile=self.e_file.text().strip())
        if self.acc["mode"] == "password" and not self.acc["user"]:
            QMessageBox.warning(self, "Chyba", "Zadejte přihlašovací jméno.")
            return
        self.accept()


# ------------------------------------------------------------------ seznam podporovaných webů

SITES_USER = os.path.join(CONFIG_DIR, "weby.json")
SITES_BUNDLED = os.path.join(RES_DIR, "weby.json")


def load_sites():
    """Načte seznam webů – přednostně aktualizovaný v konfiguraci, jinak přibalený."""
    for path in (SITES_USER, SITES_BUNDLED):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return hoster_sites() + data.get("sites", []), data.get("yt_dlp", "?")
        except Exception:
            continue
    return hoster_sites(), "?"


def hoster_sites():
    """Souborové hostingy, které Stahovač umí sám (nejsou v seznamu yt-dlp)."""
    return [{"name": f"{n} (hosting)", "domains": list(ds), "login": True} for n, ds, _f, _c in S.HOSTERS]


class SitesDialog(QDialog):
    """Vyhledávatelný seznam webů podporovaných yt-dlp. V režimu picker vrací vybraný web."""

    def __init__(self, main, picker=False):
        super().__init__(main)
        self.main = main
        self.picker = picker
        self.chosen = None
        self.setWindowTitle("Podporované weby (yt-dlp)")
        self.resize(820, 620)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        head = QLabel("Podporované weby")
        head.setObjectName("title")
        lay.addWidget(head)
        self.info = QLabel()
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)

        row = QHBoxLayout()
        self.e_search = QLineEdit()
        self.e_search.setPlaceholderText("Hledat web nebo doménu… (např. youtube, nova, vimeo)")
        self.e_search.setClearButtonEnabled(True)
        self.e_search.textChanged.connect(self.fill)
        row.addWidget(self.e_search, 1)
        self.ch_login = QCheckBox("Jen weby s přihlášením jménem a heslem")
        self.ch_login.toggled.connect(self.fill)
        row.addWidget(self.ch_login)
        lay.addLayout(row)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Web", "Domény", "Přihlášení"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 200)
        self.table.setColumnWidth(2, 190)
        self.table.doubleClicked.connect(lambda _i: self.use())
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.btn_upd = QPushButton("↻ Aktualizovat seznam z yt-dlp")
        self.btn_upd.clicked.connect(self.update_list)
        row.addWidget(self.btn_upd)
        b = QPushButton("Otevřít web")
        b.clicked.connect(self.open_site)
        row.addWidget(b)
        row.addStretch()
        b = QPushButton("Zavřít")
        b.clicked.connect(self.reject)
        row.addWidget(b)
        self.btn_use = QPushButton("Vybrat" if picker else "Nastavit přihlášení…")
        self.btn_use.setObjectName("primary")
        self.btn_use.clicked.connect(self.use)
        row.addWidget(self.btn_use)
        lay.addLayout(row)

        self.load()
        self.e_search.setFocus()

    def load(self):
        self.sites, self.ver = load_sites()
        self.fill()

    def configured(self, site):
        for acc in self.main.cfg["accounts"] + self.main.cfg["custom"]:
            if acc.get("mode", "none") != "none" and \
                    any(domain_match(d, acc["domains"]) for d in site["domains"]):
                return True
        return False

    def fill(self, *_):
        q = self.e_search.text().strip().lower()
        only = self.ch_login.isChecked()
        rows = [s for s in self.sites
                if (not only or s["login"]) and
                (not q or q in s["name"].lower() or any(q in d for d in s["domains"]))]
        t = self.main.theme()
        self.table.setRowCount(len(rows))
        for r, s in enumerate(rows):
            n = QTableWidgetItem(s["name"])
            n.setData(Qt.ItemDataRole.UserRole, s)
            f = n.font()
            f.setBold(True)
            n.setFont(f)
            self.table.setItem(r, 0, n)
            d = QTableWidgetItem(", ".join(s["domains"]))
            d.setForeground(QColor(t["sub"]))
            d.setToolTip("\n".join(s["domains"]))
            self.table.setItem(r, 1, d)
            if self.configured(s):
                txt, col = "✔ nastaveno", t["ok"]
            elif s["login"]:
                txt, col = "jméno a heslo", t["accent"]
            else:
                txt, col = "jen cookies", t["sub"]
            li = QTableWidgetItem(txt)
            li.setForeground(QColor(col))
            self.table.setItem(r, 2, li)
        total = len(self.sites)
        nlogin = sum(s["login"] for s in self.sites)
        self.info.setText(
            f"{total} webů podporovaných yt-dlp {self.ver}, z toho {nlogin} umí přihlášení jménem "
            f"a heslem. U ostatních lze pro přihlášení použít cookies z prohlížeče. "
            f"Zobrazeno: {len(rows)}." if total else
            "Seznam webů není k dispozici. Zkuste „Aktualizovat seznam z yt-dlp“.")
        if rows:
            self.table.selectRow(0)

    def current(self):
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def open_site(self):
        s = self.current()
        if s:
            QDesktopServices.openUrl(QUrl("https://" + s["domains"][0]))

    def use(self):
        s = self.current()
        if not s:
            return
        if self.picker:
            self.chosen = s
            self.accept()
        else:
            self.main.login_for_site(s)
            self.fill()

    def update_list(self):
        try:
            if FROZEN or not os.path.isfile(os.path.join(EXE_DIR, "seznam_webu.py")):
                raise ImportError
            import yt_dlp  # noqa: F401
        except ImportError:
            QMessageBox.information(
                self, "Aktualizace seznamu",
                "Aktualizace seznamu potřebuje Python modul yt-dlp "
                "(pip install -U yt-dlp), který tu není k dispozici.\n\n"
                "Používá se seznam přibalený k aplikaci – aktualizuje se s novou verzí programu.")
            return
        os.makedirs(CONFIG_DIR, exist_ok=True)
        self.btn_upd.setEnabled(False)
        self.btn_upd.setText("Generuji…")
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)

        def done(code, _s):
            self.btn_upd.setEnabled(True)
            self.btn_upd.setText("↻ Aktualizovat seznam z yt-dlp")
            out = bytes(p.readAll()).decode("utf-8", "replace").strip()
            if code == 0:
                self.load()
                self.main.statusBar().showMessage(out, 6000)
            else:
                QMessageBox.warning(self, "Chyba", "Seznam se nepodařilo vygenerovat:\n\n" + out[-800:])
        p.finished.connect(done)
        self._p = p
        p.start(sys.executable, [os.path.join(EXE_DIR, "seznam_webu.py"), SITES_USER])


# ------------------------------------------------------------------ hlavní okno

class FetchLinks(QThread):
    done = pyqtSignal(list, str)

    def __init__(self, url, opener):
        super().__init__()
        self.url, self.opener = url, opener

    def run(self):
        try:
            self.done.emit(S.extract_links(self.url, self.opener), "")
        except Exception as e:
            self.done.emit([], str(e))


class LinkGrabberDialog(QDialog):
    """Odkazy ze stránky – najde na webu odkazy a nechá vybrat, které stáhnout."""
    CATS = [("Vše", None),
            ("Videa a hudba", r"\.(mp4|mkv|avi|mov|webm|m4v|ts|mp3|flac|wav|ogg|opus|m4a|aac)(\?|$)"),
            ("Archivy", r"\.(zip|rar|7z|tar|gz|tgz|bz2|xz|iso|r\d\d|\d{3})(\?|$)"),
            ("Dokumenty", r"\.(pdf|epub|mobi|docx?|xlsx?|pptx?|odt|ods|txt|csv)(\?|$)"),
            ("Obrázky", r"\.(jpe?g|png|gif|webp|svg)(\?|$)"),
            ("Programy", r"\.(exe|msi|apk|deb|rpm|appimage|dmg)(\?|$)"),
            ("Hostingy a úložiště", "HOSTER"),
            ("Videa z podporovaných webů", "MEDIA"),
            ("Torrenty", r"(\.torrent(\?|$)|^magnet:)")]

    def __init__(self, main, url=""):
        super().__init__(main)
        self.main = main
        self.links = []
        self.chosen = []
        self.setWindowTitle("Odkazy ze stránky")
        self.resize(900, 620)
        lay = QVBoxLayout(self)
        t = QLabel("Odkazy ze stránky")
        t.setObjectName("title")
        lay.addWidget(t)
        h = QLabel("Zadejte adresu webové stránky – najdu na ní všechny odkazy na soubory, "
                   "hostingy, videa a torrenty a vy vyberete, co stáhnout.")
        h.setObjectName("hint")
        h.setWordWrap(True)
        lay.addWidget(h)
        row = QHBoxLayout()
        self.e_url = QLineEdit(url)
        self.e_url.setPlaceholderText("https://…")
        self.e_url.returnPressed.connect(self.search)
        row.addWidget(self.e_url, 1)
        self.btn_search = QPushButton("Hledat odkazy")
        self.btn_search.setObjectName("primary")
        self.btn_search.clicked.connect(self.search)
        row.addWidget(self.btn_search)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.cb_cat = QComboBox()
        for name, _p in self.CATS:
            self.cb_cat.addItem(name)
        self.cb_cat.currentIndexChanged.connect(self.fill)
        row.addWidget(QLabel("Zobrazit:"))
        row.addWidget(self.cb_cat)
        self.e_filter = QLineEdit()
        self.e_filter.setPlaceholderText("Filtr textu v odkazu…")
        self.e_filter.setClearButtonEnabled(True)
        self.e_filter.textChanged.connect(self.fill)
        row.addWidget(self.e_filter, 1)
        lay.addLayout(row)
        self.lst = QListWidget()
        self.lst.itemChanged.connect(self.count)
        lay.addWidget(self.lst, 1)
        row = QHBoxLayout()
        for text, state in (("Vybrat vše", True), ("Zrušit výběr", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c, s=state: self.check_all(s))
            row.addWidget(b)
        self.lbl = QLabel("")
        self.lbl.setObjectName("hint")
        row.addWidget(self.lbl, 1)
        b = QPushButton("Zavřít")
        b.clicked.connect(self.reject)
        row.addWidget(b)
        self.btn_add = QPushButton("⬇ Přidat vybrané")
        self.btn_add.setObjectName("primary")
        self.btn_add.clicked.connect(self.take)
        row.addWidget(self.btn_add)
        lay.addLayout(row)
        if url:
            self.search()

    def search(self):
        url = self.e_url.text().strip()
        if not url.startswith(("http://", "https://")):
            return
        self.btn_search.setEnabled(False)
        self.lbl.setText("Hledám…")
        self.lst.clear()
        self.th = FetchLinks(url, self.main.opener_for(url))
        self.th.done.connect(self.found)
        self.th.start()
        V.keep_thread(self.th)

    def found(self, links, err):
        self.btn_search.setEnabled(True)
        if err:
            self.lbl.setText(f"✖ {err}")
            return
        self.links = links
        # předvolba: když jsou na stránce soubory/hostingy, ukázat rovnou je
        self.fill()

    def match(self, url):
        _n, pat = self.CATS[self.cb_cat.currentIndex()]
        if pat is None:
            return True
        if pat == "HOSTER":
            return S.find_hoster(url) is not None
        if pat == "MEDIA":
            return domain_match(host_of(url), self.main.media_domains)
        return re.search(pat, url, re.I) is not None

    def fill(self, *_):
        q = self.e_filter.text().strip().lower()
        self.lst.blockSignals(True)
        self.lst.clear()
        for u in self.links:
            if self.match(u) and (not q or q in u.lower()):
                label, _c = self.main.classify(u)
                it = QListWidgetItem(f"[{label}]  {urllib.parse.unquote(u)}")
                it.setData(Qt.ItemDataRole.UserRole, u)
                it.setToolTip(u)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked)
                self.lst.addItem(it)
        self.lst.blockSignals(False)
        self.count()

    def check_all(self, state):
        self.lst.blockSignals(True)
        for i in range(self.lst.count()):
            self.lst.item(i).setCheckState(Qt.CheckState.Checked if state else Qt.CheckState.Unchecked)
        self.lst.blockSignals(False)
        self.count()

    def selected(self):
        return [self.lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.lst.count())
                if self.lst.item(i).checkState() == Qt.CheckState.Checked]

    def count(self, *_):
        n = len(self.selected())
        self.lbl.setText(f"Nalezeno {len(self.links)} odkazů · zobrazeno {self.lst.count()} · vybráno {n}")
        self.btn_add.setText(f"⬇ Přidat vybrané ({n})")

    def take(self):
        self.chosen = self.selected()
        if self.chosen:
            self.accept()


def parse_speed(s):
    m = re.match(r"\s*([\d.]+)\s*([KMGT]?)i?B/s", s or "")
    if not m:
        return 0.0
    return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]


ACTIVE = ("Zjišťuji…", "Stahuje", "Zpracovává", "Rozbaluje", "Hledám peery…", "Seeduje", "Čeká na kód")


class SpeedGraph(QWidget):
    """Malý graf celkové rychlosti za poslední minutu."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.samples = [0.0] * 60
        self.setMinimumSize(160, 36)
        self.setMaximumHeight(42)

    def push(self, v):
        self.samples = self.samples[1:] + [v]
        self.update()

    def paintEvent(self, _e):
        t = self.main.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        mx = max(max(self.samples), 1.0)
        step = w / (len(self.samples) - 1)
        pts = [QPointF(i * step, h - 3 - (v / mx) * (h - 8)) for i, v in enumerate(self.samples)]
        line = QPainterPath(pts[0])
        for pt in pts[1:]:
            line.lineTo(pt)
        area = QPainterPath(line)
        area.lineTo(w, h)
        area.lineTo(0, h)
        area.closeSubpath()
        g = QLinearGradient(0, 0, 0, h)
        c1 = QColor(t["accent"])
        c1.setAlpha(90)
        c2 = QColor(t["accent"])
        c2.setAlpha(0)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillPath(area, QBrush(g))
        p.setPen(QPen(QColor(t["accent"]), 1.6))
        p.drawPath(line)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        self.lists = (METHODS, MODES, QUALITIES)
        self.items = []
        self.by_id = {}
        self.next_id = 1
        self.tasks = {}
        self.pausing = set()
        self.running = False
        self.ok = self.err = 0
        self.ignore_clip = False
        self.total_dl = self.total_ul = 0
        self.detect_tools()
        sites, _v = load_sites()
        doms = {d for s in sites for d in s["domains"]}
        doms.update(d for k, _n, ds, _c, _x in BUILTIN if k in SHORT_TV for d in ds)
        self.media_domains = sorted(d for d in doms if not domain_match(d, S.HOSTER_DOMAINS))

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1400, 860)
        self.setMinimumSize(1080, 660)
        self.setAcceptDrops(True)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.save_queue)
        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self.update_summary)
        self.ui_timer.start(1000)

        self.logwin = F.LogWindow(self)
        self.build_actions()
        self.build_ui()
        self.build_tray()
        self.apply_theme()
        self.load_opts()
        self.load_queue()
        ST.install(self)
        self.clipw = ClipboardWatcher(self)
        self.clipw.changed.connect(self.on_clipboard)
        self.clipw.info.connect(self.log)
        if self.cfg.get("watch_clipboard"):
            self.clipw.start()
        self._clip_seen = QApplication.clipboard().text() or ""   # starý obsah schránky nenačítat
        QTimer.singleShot(900, self.first_run)
        if not self.tools.get("ytdlp"):
            self.log("⚠ yt-dlp nebyl nalezen – videa nepůjde stahovat (Nastavení → Nástroje).\n")
        if not find_ffmpeg():
            self.log("⚠ ffmpeg nebyl nalezen – sloučení videa se zvukem nebude fungovat.\n")
        if not self.tools.get("aria2c"):
            self.log("ℹ aria2c není nainstalovaný – soubory se stahují vestavěným stahovačem, torrenty nepůjdou.\n")

    # ================================================================ akce, menu
    def build_actions(self):
        def act(text, fn, key=None, ic=None, col="muted"):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            self.addAction(a)
            a._icon = (ic, col)
            return a
        self.a = {
            "url": act("Otevřít URL…", self.open_url, "Ctrl+N", "link", "accent"),
            "torrent": act("Otevřít torrent soubor…", self.open_torrent, "Ctrl+T", "plusc", "accent"),
            "paste": act("Vložit odkazy (Ctrl+V)", self.paste_links, None, "clipboard"),
            "grab": act("Odkazy ze stránky…", self.link_grabber, "Ctrl+G", "globe"),
            "storage": act("Moje úložiště…", self.storage, "Ctrl+U", "cloud"),
            "folder": act("Otevřít složku se staženými", self.open_dir, "Ctrl+O", "folder"),
            "start": act("Spustit", self.start_selected, "Ctrl+S", "play", "ok"),
            "stop": act("Zastavit", self.pause_selected, "Ctrl+P", "stop", "warn"),
            "startall": act("Spustit vše", self.start_queue, "F5", "play", "ok"),
            "stopall": act("Zastavit vše", self.stop_queue, "Shift+F5", "stop", "warn"),
            "remove": act("Odebrat", self.remove_selected, "Del", "x", "danger"),
            "top": act("Začátek fronty", lambda: self.move_edge(True), "Ctrl+Home", "top", "info"),
            "up": act("Přesunout výše", lambda: self.move(-1), "Ctrl+Up", "chevup", "info"),
            "down": act("Přesunout níže", lambda: self.move(1), "Ctrl+Down", "chevdown", "info"),
            "bottom": act("Konec fronty", lambda: self.move_edge(False), "Ctrl+End", "bottom", "info"),
            "cleardone": act("Smazat dokončené", self.clear_done, None, "check"),
            "clearall": act("Vyprázdnit frontu", self.clear_all, None, "trash"),
            "log": act("Výpis stahování…", self.open_log, "Ctrl+L", "log"),
            "sites": act("Podporované weby…", self.show_sites, None, "globe"),
            "ytupd": act("Aktualizovat yt-dlp", self.update_ytdlp, None, "refresh"),
            "about": act("O programu", self.about, None, "info"),
            "quit": act("Ukončit", self.quit_app, "Ctrl+Q", "power"),
            "find": act("Hledat ve frontě", lambda: (self.go(0), self.e_search.setFocus()), "Ctrl+F", "search"),
            "stats": act("Statistiky přenosu…", self.show_stats, None, "layers"),
        }
        # Ctrl+V v okně = přidat odkazy ze schránky (v textových polích zůstává normální vkládání)
        self.a["paste"].setShortcuts([QKeySequence(QKeySequence.StandardKey.Paste), QKeySequence("Ctrl+Shift+V"),
                                      QKeySequence("Shift+Insert")])
        self.a["paste"].setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.act_clip = QAction("Automaticky přidávat odkazy ze schránky do fronty", self)
        self.act_clip.setCheckable(True)
        self.act_clip.setChecked(self.cfg.get("watch_clipboard", True))
        self.act_clip.toggled.connect(self.toggle_clip)
        self.addAction(self.act_clip)
        self.act_auto = QAction("Automaticky spouštět stahování po přidání", self)
        self.act_auto.setCheckable(True)
        self.act_auto.setChecked(self.cfg.get("auto_start", False))
        self.act_auto.toggled.connect(self.toggle_auto)
        self.addAction(self.act_auto)
        self.shutdown_after = False
        self.act_shutdown = QAction("Vypnout počítač po dokončení stahování", self)
        self.act_shutdown.setCheckable(True)
        self.act_shutdown.setChecked(False)
        self.act_shutdown.toggled.connect(self.toggle_shutdown)
        self.addAction(self.act_shutdown)

    def build_more_menu(self):
        m = self.more_menu
        m.clear()
        t = self.theme()

        def add(key):
            a = self.a[key]
            ic, col = a._icon
            if ic:
                a.setIcon(icon(ic, t[col], 16))
            m.addAction(a)
        for key in ("url", "torrent", "paste", "grab", "storage", "folder"):
            add(key)
        m.addSeparator()
        sec = m.addAction("AUTOMATICKY")
        sec.setEnabled(False)
        m.addAction(self.act_clip)
        m.addAction(self.act_auto)
        m.addAction(self.act_shutdown)
        m.addSeparator()
        for key in ("startall", "stopall", "cleardone", "clearall"):
            add(key)
        m.addSeparator()
        lm = m.addMenu(icon("key", t["muted"], 16), "Přihlášení")
        self.m_login = lm
        self.rebuild_login_menu()
        add("log")
        add("stats")
        m.addSeparator()
        for key in ("sites", "ytupd", "about", None, "quit"):
            if key is None:
                m.addSeparator()
            else:
                add(key)

    def toggle_auto(self, on):
        self.cfg["auto_start"] = on
        if hasattr(self, "ch_auto") and self.ch_auto.isChecked() != on:
            self.ch_auto.blockSignals(True)
            self.ch_auto.setChecked(on)
            self.ch_auto.blockSignals(False)
        save_config(self.cfg)
        self.toast("Stahování se spustí hned po přidání" if on else "Po přidání se stahování nespouští")

    def toggle_shutdown(self, on):
        self.shutdown_after = on
        if hasattr(self, "ch_shutdown") and self.ch_shutdown.isChecked() != on:
            self.ch_shutdown.blockSignals(True)
            self.ch_shutdown.setChecked(on)
            self.ch_shutdown.blockSignals(False)
        if not getattr(self, "_quiet_toggle", False):
            self.toast("Po dokončení stahování se počítač vypne" if on
                       else "Vypnutí počítače po dokončení stahování je vypnuté")

    def show_stats(self):
        self.go(P_STATS)

    def set_seq_torrents(self, on):
        self.cfg["seq_torrents"] = bool(on)
        save_config(self.cfg)
        self.toast("Torrenty se stahují postupně" if on else "Torrenty se stahují souběžně")
        if on is False and self.running:
            self.pump()

    def set_seq_pieces(self, on):
        self.cfg["seq_pieces"] = bool(on)
        S.SEQ["pieces"] = bool(on)
        save_config(self.cfg)
        self.toast("Kusy torrentů se stahují souvisle" if on else "Kusy torrentů se stahují v běžném pořadí")

    def torrent_busy(self):
        """Stahuje se právě nějaký torrent (seedování se nepočítá)?"""
        for i in list(self.tasks):
            it = self.by_id.get(i)
            if it and it["status"] != "Seeduje" and self.source_kind(it) == "torrent":
                return True
        return False

    def open_log(self):
        self.logwin.show()
        self.logwin.raise_()
        self.logwin.activateWindow()

    def log(self, text):
        self.logwin.append(text)

    # ================================================================ kostra
    def build_ui(self):
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self.build_sidebar())
        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_queue_page())
        self.collector = SB.CollectorPage(self, COLLECT_PATH)
        self.pages.addWidget(self.collector)
        self.pages.addWidget(self.build_accounts_page())
        self.pages.addWidget(self.build_settings_page())
        self.stats_page = STP.StatsPage(self)
        self.pages.addWidget(self.stats_page)
        h.addWidget(self.pages, 1)

    def build_sidebar(self):
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        v = QVBoxLayout(side)
        v.setContentsMargins(14, 20, 14, 16)
        v.setSpacing(2)
        brand = QHBoxLayout()
        lg = QLabel()
        lg.setPixmap(app_icon().pixmap(42, 42))
        brand.addWidget(lg)
        bt = QVBoxLayout()
        bt.setSpacing(0)
        n = QLabel(APP_NAME)
        n.setObjectName("brand")
        s = QLabel("univerzální stahovač")
        s.setObjectName("brandsub")
        bt.addWidget(n)
        bt.addWidget(s)
        brand.addLayout(bt, 1)
        v.addLayout(brand)
        v.addSpacing(18)
        self.nav = []
        for i, (text, ic) in enumerate((("Stahování", "download"), ("Sběrač odkazů", "link"),
                                        ("Účty a přihlášení", "key"), ("Nastavení", "settings"),
                                        ("Statistika", "chart"))):
            b = NavButton(text, ic, self.theme)
            b.clicked.connect(lambda _c, i=i: self.go(i))
            self.nav.append(b)
            v.addWidget(b)
        self.nav[0].setChecked(True)
        v.addSpacing(14)
        sec = QLabel("NÁSTROJE")
        sec.setObjectName("section")
        sec.setContentsMargins(16, 0, 0, 4)
        v.addWidget(sec)
        self.tool_btns = []
        for text, ic, fn in (("Odkazy ze stránky", "globe", self.link_grabber),
                             ("Moje úložiště", "cloud", self.storage),
                             ("Výpis stahování", "log", self.open_log)):
            b = NavButton(text, ic, self.theme, checkable=False)
            b.clicked.connect(fn)
            self.tool_btns.append(b)
            v.addWidget(b)
        v.addStretch()
        self.side_status = QLabel("")
        self.side_status.setObjectName("brandsub")
        self.side_status.setWordWrap(True)
        self.side_status.setContentsMargins(6, 0, 0, 8)
        v.addWidget(self.side_status)
        row = QHBoxLayout()
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("iconbtn")
        self.btn_theme.setToolTip("Přepnout motiv (Tmavý / Světlý / Mušle)")
        self.btn_theme.clicked.connect(self.cycle_theme)
        row.addWidget(self.btn_theme)
        self.more_menu = QMenu(self)
        self.more_menu.aboutToShow.connect(self.build_more_menu)
        self.btn_more = QToolButton()
        self.btn_more.setObjectName("flat")
        self.btn_more.setToolTip("Menu")
        self.btn_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setMenu(self.more_menu)
        self.btn_more.setIconSize(QSize(20, 20))
        row.addWidget(self.btn_more)
        row.addStretch()
        ver = QLabel(f"v{APP_VERSION}")
        ver.setObjectName("brandsub")
        row.addWidget(ver)
        v.addLayout(row)
        return side

    def cycle_theme(self):
        order = THEME_ORDER
        i = order.index(self.cfg.get("theme", "dark")) if self.cfg.get("theme") in order else 0
        self.set_theme(order[(i + 1) % len(order)])

    # ================================================================ stránka Stahování
    def build_queue_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)

        # panel nástrojů (jako qBittorrent)
        tb = QFrame()
        tb.setObjectName("toolbar")
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(8, 6, 8, 6)
        tl.setSpacing(2)
        self.tool_actions = []

        def tool(key, text=None):
            a = self.a[key]
            b = QPushButton(text or a.text().rstrip("…"))
            b.setObjectName("tool")
            b.setToolTip(a.text() + (f"  ({a.shortcut().toString()})" if not a.shortcut().isEmpty() else ""))
            b.setIconSize(QSize(18, 18))
            b.clicked.connect(a.trigger)
            b._key = key
            self.tool_actions.append(b)
            tl.addWidget(b)
            return b
        tool("torrent", "Otevřít")
        tool("url", "Otevřít URL")
        tool("remove")
        tl.addWidget(vline())
        tool("start")
        tool("stop")
        tl.addWidget(vline())
        tool("top")
        tool("up", "Výše")
        tool("down", "Níže")
        tool("bottom")
        tl.addStretch()
        self.e_search = QLineEdit()
        self.e_search.setObjectName("search")
        self.e_search.setPlaceholderText("Filtrovat názvy…")
        self.e_search.setClearButtonEnabled(True)
        self.e_search.setFixedWidth(230)
        self.e_search.textChanged.connect(lambda _t: self.apply_filter())
        tl.addWidget(self.e_search)
        self.btn_menu2 = QToolButton()
        self.btn_menu2.setObjectName("flat")
        self.btn_menu2.setToolTip("Menu")
        self.btn_menu2.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_menu2.setMenu(self.more_menu)
        self.btn_menu2.setIconSize(QSize(20, 20))
        tl.addWidget(self.btn_menu2)
        v.addWidget(tb)

        # filtry | tabulka + podrobnosti
        body = QSplitter(Qt.Orientation.Horizontal)
        body.setChildrenCollapsible(False)
        self.filters = F.FilterPanel(self)
        self.filters.changed.connect(self.apply_filter)
        body.addWidget(self.filters)
        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        self.right_split = right

        self.qstack = QStackedWidget()
        self.model = F.QueueModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setItemDelegateForColumn(F.QueueModel.C_PROG, F.ProgressDelegate(self))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(16, 16))
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDropIndicatorShown(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.table.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.table.setDragDropOverwriteMode(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.table_menu)
        self.table.doubleClicked.connect(self.on_double)
        hh = self.table.horizontalHeader()
        hh.setSectionsMovable(True)
        hh.setHighlightSections(False)
        hh.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        hh.customContextMenuRequested.connect(self.header_menu)
        hh.setStretchLastSection(False)
        # řazení kliknutím na hlavičku (název, velikost, průběh…); třetí kliknutí vrátí pořadí fronty
        hh.setSectionsClickable(True)
        if hasattr(hh, "setSortIndicatorClearable"):
            hh.setSortIndicatorClearable(True)
        sc, sd = (list(self.cfg.get("sort") or [-1, 0]) + [0, 0])[:2]
        hh.setSortIndicator(sc if isinstance(sc, int) and 0 <= sc < len(F.QueueModel.COLS) else -1,
                            Qt.SortOrder.DescendingOrder if sd else Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        for i, (_n, w) in enumerate(F.QueueModel.COLS):
            self.table.setColumnWidth(i, w)
        hh.setMinimumSectionSize(36)
        hidden = self.cfg.get("hidden_cols", [F.QueueModel.C_UL, F.QueueModel.C_ADDED, F.QueueModel.C_DIR])
        for c in hidden:
            self.table.setColumnHidden(c, True)
        widths = self.cfg.get("col_widths") or {}
        for c, w in widths.items():
            try:
                self.table.setColumnWidth(int(c), int(w))
            except ValueError:
                pass
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.on_selection())
        self.qstack.addWidget(self.table)
        self.qstack.addWidget(self.build_empty())
        right.addWidget(self.qstack)

        self.details = F.DetailsPanel(self)
        self.details.files_changed.connect(self.apply_file_selection)
        det_wrap = QFrame()
        det_wrap.setObjectName("panel")
        dl = QVBoxLayout(det_wrap)
        dl.setContentsMargins(12, 6, 12, 10)
        dl.addWidget(self.details)
        right.addWidget(det_wrap)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        right.setSizes(self.cfg.get("split_v") or [480, 250])
        body.addWidget(right)
        body.setStretchFactor(1, 1)
        v.addWidget(body, 1)

        # stavový řádek
        sb = QFrame()
        sb.setObjectName("statusbar")
        sl = QHBoxLayout(sb)
        sl.setContentsMargins(14, 6, 10, 6)
        sl.setSpacing(16)
        self.lbl_info = QLabel("")
        self.lbl_info.setObjectName("hint")
        sl.addWidget(self.lbl_info, 1)
        self.lbl_clip = QLabel("")
        self.lbl_clip.setObjectName("hint")
        sl.addWidget(self.lbl_clip)
        self.btn_totals = QToolButton()
        self.btn_totals.setObjectName("flat")
        self.btn_totals.setToolTip("Statistiky přenosu – celkově staženo, odesláno a poměr sdílení")
        self.btn_totals.clicked.connect(self.show_stats)
        sl.addWidget(self.btn_totals)
        self.graph = SpeedGraph(self)
        self.graph.setFixedSize(180, 30)
        sl.addWidget(self.graph)
        self.lbl_dl = QLabel("")
        self.lbl_dl.setObjectName("stat")
        self.lbl_ul = QLabel("")
        self.lbl_ul.setObjectName("stat")
        self.ic_dl, self.ic_ul = QLabel(), QLabel()
        for ic, lb in ((self.ic_dl, self.lbl_dl), (self.ic_ul, self.lbl_ul)):
            sl.addWidget(ic)
            sl.addWidget(lb)
        v.addWidget(sb)
        return page

    def build_empty(self):
        w = QFrame()
        w.setObjectName("panel")
        v = QVBoxLayout(w)
        v.addStretch()
        self.empty_icon = QLabel()
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty_icon)
        t = QLabel("Zatím nic ke stažení")
        t.setObjectName("emptytitle")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(t)
        s = QLabel("Zkopírujte odkaz v prohlížeči (Ctrl+C) a tady stiskněte Ctrl+V.\n"
                   "Nebo použijte Otevřít URL, přetáhněte odkaz či .torrent do okna.")
        s.setObjectName("hint")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(s)
        row = QHBoxLayout()
        row.addStretch()
        self.empty_btns = []
        for text, ic, fn, prim in (("Otevřít URL", "link", self.open_url, True),
                                   ("Odkazy ze stránky", "globe", self.link_grabber, False),
                                   ("Moje úložiště", "cloud", self.storage, False)):
            b = QPushButton("  " + text)
            b._icon = ic
            if prim:
                b.setObjectName("primary")
            b.clicked.connect(fn)
            self.empty_btns.append(b)
            row.addWidget(b)
        row.addStretch()
        v.addSpacing(10)
        v.addLayout(row)
        v.addStretch()
        return w

    def header_menu(self, pos):
        m = QMenu(self)
        for i, (name, _w) in enumerate(F.QueueModel.COLS):
            if i == F.QueueModel.C_NAME:
                continue
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(not self.table.isColumnHidden(i))
            a.toggled.connect(lambda on, i=i: (self.table.setColumnHidden(i, not on), self.save_layout()))
        m.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def save_layout(self):
        if not hasattr(self, "table"):
            return
        self.cfg["hidden_cols"] = [i for i in range(len(F.QueueModel.COLS)) if self.table.isColumnHidden(i)]
        self.cfg["col_widths"] = {str(i): self.table.columnWidth(i) for i in range(len(F.QueueModel.COLS))
                                  if not self.table.isColumnHidden(i)}
        self.cfg["split_v"] = self.right_split.sizes()
        hh = self.table.horizontalHeader()
        self.cfg["sort"] = [hh.sortIndicatorSection(),
                            1 if hh.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder else 0]

    # ================================================================ stránka Nastavení
    def build_settings_page(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(14)
        col, _s = self.page_header(outer, "Nastavení", "Volby se použijí pro nově přidané položky.")
        outer.addLayout(col)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        cols = QHBoxLayout(wrap)
        cols.setContentsMargins(0, 0, 6, 0)
        cols.setSpacing(16)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        scroll.setWidget(wrap)
        outer.addWidget(scroll, 1)
        self.setting_rows = []

        def group(lay, title):
            c = card()
            g = QVBoxLayout(c)
            g.setContentsMargins(18, 14, 18, 10)
            g.setSpacing(0)
            t = QLabel(title)
            t.setStyleSheet("font-weight: 700; font-size: 15px; background: transparent;")
            g.addWidget(t)
            g.addSpacing(4)
            lay.addWidget(c)
            return g

        def row(g, title, desc, ctrl, ic, first=False):
            if not first:
                g.addWidget(hline())
            r = SettingRow(title, desc, ctrl, ic, self.theme)
            self.setting_rows.append(r)
            g.addWidget(r)
            return r

        def tg(on=False):
            return Toggle(on, theme=self.theme)

        def combo(items, w=190):
            cb = QComboBox()
            cb.addItems(items)
            cb.setMinimumWidth(w)
            return cb

        # --- Obecné
        g = group(left, "Obecné")
        self.e_outdir = QLineEdit()
        self.e_outdir.setMinimumWidth(240)
        dirw = QWidget()
        dh = QHBoxLayout(dirw)
        dh.setContentsMargins(0, 0, 0, 0)
        dh.addWidget(self.e_outdir)
        b = QPushButton("…")
        b.setFixedWidth(40)
        b.setStyleSheet("padding: 6px 0;")
        b.clicked.connect(self.pick_dir)
        dh.addWidget(b)
        row(g, "Složka pro stahování", "", dirw, "folder", True)
        self.sp_parallel = QSpinBox()
        self.sp_parallel.setRange(1, 10)
        self.sp_parallel.setMinimumWidth(90)
        self.sp_parallel.valueChanged.connect(lambda v: (self.cfg.__setitem__("parallel", v), self.pump()))
        row(g, "Souběžná stahování", "Kolik položek se stahuje najednou (seedování se nepočítá).",
            self.sp_parallel, "layers")
        self.e_rate = ST.RateEdit()
        row(g, "Limit stahování", "Šipkami nebo číslem zvolte nejvyšší rychlost stahování; 0 je bez omezení. "
            "Dělí se mezi běžící stahování. Platí hned; u videí (yt-dlp) a souborů přes aria2c až po jejich "
            "novém spuštění.", self.e_rate, "bolt")
        self.e_ul_rate = ST.RateEdit()
        row(g, "Limit odesílání", "Nejvyšší rychlost odesílání při seedování torrentů; 0 je bez omezení. "
            "Platí hned.", self.e_ul_rate, "up")
        self.ch_clip = tg(self.cfg.get("watch_clipboard", True))
        self.ch_clip.toggled.connect(self.act_clip.setChecked)
        row(g, "Automaticky přidávat ze schránky", "Odkaz zkopírovaný v prohlížeči (Ctrl+C) se přidá do fronty "
            "sám, i když je okno na pozadí.", self.ch_clip, "clipboard")
        self.cb_target = combo(["do Sběrače odkazů", "rovnou do fronty"], 180)
        self.cb_target.setCurrentIndex(0 if self.cfg.get("paste_target", "collector") == "collector" else 1)
        self.cb_target.currentIndexChanged.connect(
            lambda i: (self.cfg.__setitem__("paste_target", "collector" if i == 0 else "queue"), save_config(self.cfg)))
        row(g, "Ctrl+V a schránka posílají odkazy", "Ve Sběrači odkazy zkontrolujete a vyberete, co stáhnout.",
            self.cb_target, "link")
        self.ch_check = tg(self.cfg.get("collector_check", True))
        self.ch_check.toggled.connect(lambda v: (self.cfg.__setitem__("collector_check", v), save_config(self.cfg)))
        row(g, "Ověřovat odkazy ve Sběrači", "Zjistit název, velikost a dostupnost (na pozadí).",
            self.ch_check, "check")
        self.ch_clipsup = tg(self.cfg.get("clip_supported", True))
        self.ch_clipsup.toggled.connect(lambda v: (self.cfg.__setitem__("clip_supported", v), save_config(self.cfg)))
        row(g, "Jen stažitelné odkazy", "Běžné webové stránky ze schránky přeskočit.", self.ch_clipsup, "check")
        self.ch_auto = tg(self.cfg.get("auto_start", False))
        self.ch_auto.toggled.connect(self.act_auto.setChecked)
        row(g, "Automaticky spouštět stahování", "Po přidání do fronty se stahování hned rozběhne.",
            self.ch_auto, "play")
        self.ch_notify = tg(self.cfg.get("notify", True))
        self.ch_notify.toggled.connect(lambda v: self.cfg.__setitem__("notify", v))
        row(g, "Oznámení", "Upozornit po dokončení stahování.", self.ch_notify, "info")
        self.ch_shutdown = tg(False)
        self.ch_shutdown.toggled.connect(self.act_shutdown.setChecked)
        row(g, "Vypnout počítač po dokončení stahování",
            "Jednorázově – po doběhnutí celé fronty se zobrazí 60s odpočet (jde zrušit) a počítač se vypne. "
            "Ve výchozím stavu vypnuto.", self.ch_shutdown, "power")
        b_stats = QPushButton("Zobrazit…")
        b_stats.clicked.connect(self.show_stats)
        row(g, "Statistiky přenosu", "Celkově staženo a odesláno, poměr sdílení a přehled torrentů.",
            b_stats, "layers")

        # --- Soubory
        g = group(left, "Soubory a hostingy")
        self.cb_method = combo(METHODS)
        row(g, "Způsob stahování", "Automaticky pozná video, soubor, hosting i torrent.", self.cb_method, "wrench", True)
        self.ch_aria = tg()
        self.r_aria = row(g, "Rychlé stahování (aria2c)", "Více spojení na soubor, navazování, torrenty.",
                          self.ch_aria, "bolt")
        self.sp_conn = QSpinBox()
        self.sp_conn.setRange(1, 16)
        self.sp_conn.setMinimumWidth(90)
        row(g, "Spojení na jeden soubor", "", self.sp_conn, "link")
        self.ch_extract = tg()
        row(g, "Rozbalit archivy", "ZIP, RAR, 7z a tar po stažení rozbalit do složky.", self.ch_extract, "box")
        self.ch_extdel = tg()
        row(g, "Smazat archiv po rozbalení", "", self.ch_extdel, "trash")
        self.ch_extract.toggled.connect(self.ch_extdel.setEnabled)
        if not self.tools.get("aria2c"):
            self.ch_aria.setEnabled(False)
            self.r_aria.desc.setText("aria2c není nainstalovaný – sudo dnf install aria2")
            self.sp_conn.setEnabled(False)

        # --- Vzhled
        g = group(left, "Vzhled")
        self.cb_theme = combo([THEMES[k]["label"] for k in THEME_ORDER], 160)
        self.cb_theme.currentIndexChanged.connect(lambda i: self.set_theme(THEME_ORDER[i]))
        row(g, "Motiv", "Tmavý, Světlý, nebo perleťová Mušle.", self.cb_theme, "palette", True)
        left.addStretch()

        # --- Video
        g = group(right, "Video a zvuk (yt-dlp)")
        self.cb_mode = combo(MODES)
        row(g, "Režim", "", self.cb_mode, "video", True)
        self.cb_quality = combo(QUALITIES)
        row(g, "Kvalita", "Nejvyšší povolené rozlišení.", self.cb_quality, "sliders")
        self.cb_cont = combo(CONTAINERS, 120)
        row(g, "Kontejner", "", self.cb_cont, "box")
        self.cb_audio = combo(AUDIOS, 230)
        row(g, "Zvuková stopa", "", self.cb_audio, "globe")
        self.ch_subs = tg()
        row(g, "CZ/SK titulky", "Stáhnout a vložit do videa.", self.ch_subs, "list")
        self.ch_thumb = tg()
        row(g, "Náhledový obrázek", "", self.ch_thumb, "file")
        self.ch_meta = tg()
        row(g, "Metadata", "Název, popis a další údaje vložit do souboru.", self.ch_meta, "info")
        self.ch_pl = tg()
        row(g, "Celé playlisty a seriály", "Pokud odkaz vede na seznam videí, stáhnout všechny díly.",
            self.ch_pl, "layers")
        self.e_template = QLineEdit()
        self.e_template.setFixedWidth(230)
        row(g, "Název souboru", "Šablona yt-dlp, např. %(series)s/%(title)s.%(ext)s", self.e_template, "file")
        self.e_extra = QLineEdit()
        self.e_extra.setFixedWidth(230)
        self.e_extra.setPlaceholderText("další parametry yt-dlp")
        row(g, "Parametry yt-dlp", "", self.e_extra, "terminal")
        self.cb_mode.currentTextChanged.connect(self.update_mode)

        # --- Torrenty
        g = group(right, "Torrenty")
        import torrent_lt as LT
        self.cb_engine = combo(["Automaticky", "libtorrent", "aria2"], 160)
        self.r_engine = row(g, "Engine pro torrenty",
                            (f"libtorrent {LT.version()} – nejlepší pro magnety (DHT, PEX, uTP)." if LT.available()
                             else "libtorrent není nainstalovaný, používá se aria2. Pro spolehlivé magnety "
                                  "nainstalujte libtorrent (Nastavení → Nástroje)."),
                            self.cb_engine, "magnet", True)
        self.ch_seed_priv = tg()
        row(g, "Seedovat privátní torrenty", "Privátní trackery vyžadují sdílení – bez něj hrozí "
            "za „hit & run“ zablokování účtu.", self.ch_seed_priv, "up")
        self.ch_seed_pub = tg()
        row(g, "Seedovat i veřejné torrenty", "", self.ch_seed_pub, "up")
        self.sp_ratio = QDoubleSpinBox()
        self.sp_ratio.setRange(0.1, 20.0)
        self.sp_ratio.setSingleStep(0.1)
        self.sp_ratio.setDecimals(1)
        self.sp_ratio.setMinimumWidth(90)
        row(g, "Seedovat do poměru", "Kolikrát odeslat velikost torrentu.", self.sp_ratio, "refresh")
        self.sp_seedmin = QSpinBox()
        self.sp_seedmin.setRange(1, 10080)
        self.sp_seedmin.setSuffix(" min")
        self.sp_seedmin.setMinimumWidth(110)
        row(g, "Seedovat nejdéle", "", self.sp_seedmin, "clock")
        self.ch_seqtor = tg(self.cfg.get("seq_torrents", False))
        self.ch_seqtor.toggled.connect(self.set_seq_torrents)
        row(g, "Torrenty stahovat jeden po druhém",
            "Další torrent začne, až se dokončí předchozí (seedování nevadí); ostatní stahování "
            "běží souběžně dál.", self.ch_seqtor, "list")
        self.ch_seqpieces = tg(self.cfg.get("seq_pieces", False))
        self.ch_seqpieces.toggled.connect(self.set_seq_pieces)
        row(g, "Stahovat kusy souvisle od začátku do konce",
            "Hodí se pro přehrávání videa během stahování. S libtorrentem stahuje přesně popořadě, s aria2 "
            "přibližně (v okně před aktuálním místem). Projeví se po novém spuštění torrentu.",
            self.ch_seqpieces, "down")

        # --- Nástroje
        g = group(right, "Nástroje")
        self.tool_labels = {}
        first = True
        for name, key, desc, _hint in self.TOOL_ROWS:
            st = QLabel("")
            st.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.tool_labels[key] = st
            row(g, name, desc, st, "wrench", first)
            first = False
        rowb = QHBoxLayout()
        b = QPushButton("Stáhnout chybějící…")
        b.setObjectName("primary")
        b.clicked.connect(self.setup_tools)
        rowb.addWidget(b)
        b = QPushButton("Zkontrolovat znovu")
        b.clicked.connect(lambda: (self.detect_tools(), self.refresh_tools()))
        rowb.addWidget(b)
        b = QPushButton("Aktualizovat yt-dlp")
        b.clicked.connect(self.update_ytdlp)
        rowb.addWidget(b)
        rowb.addStretch()
        g.addSpacing(6)
        g.addLayout(rowb)
        g.addSpacing(6)
        right.addStretch()
        return page

    # ================================================================ volby
    def load_opts(self):
        o = self.cfg["opts"]
        self.cb_method.setCurrentText(o["method"])
        self.cb_mode.setCurrentText(o["mode"])
        self.cb_quality.setCurrentText(o["quality"])
        self.cb_cont.setCurrentText(o["container"])
        self.cb_audio.setCurrentText(o["audio"])
        for w, k, d in ((self.ch_subs, "subs", True), (self.ch_thumb, "thumb", False), (self.ch_meta, "meta", True),
                        (self.ch_pl, "playlist", True), (self.ch_extract, "extract", False),
                        (self.ch_extdel, "extract_delete", False), (self.ch_seed_priv, "seed_private", True),
                        (self.ch_seed_pub, "seed_public", False)):
            w.blockSignals(True)
            w.setChecked(bool(o.get(k, d)))
            w.blockSignals(False)
        self.cb_engine.setCurrentIndex({"auto": 0, "libtorrent": 1, "aria2": 2}.get(o.get("torrent_engine", "auto"), 0))
        self.ch_aria.blockSignals(True)
        self.ch_aria.setChecked(o["aria2"] and bool(self.tools.get("aria2c")))
        self.ch_aria.blockSignals(False)
        self.e_outdir.setText(o["outdir"])
        self.e_template.setText(o["template"])
        self.e_rate.setText(o["rate"])
        self.e_extra.setText(o["extra"])
        self.sp_conn.setValue(int(o["connections"]))
        self.ch_extdel.setEnabled(o["extract"])
        self.sp_ratio.setValue(float(o.get("seed_ratio", 1.0)))
        self.sp_seedmin.setValue(int(o.get("seed_minutes", 120)))
        self.sp_parallel.setValue(int(self.cfg.get("parallel", 3)))
        self.cb_theme.blockSignals(True)
        th = self.cfg.get("theme", "dark")
        self.cb_theme.setCurrentIndex(THEME_ORDER.index(th) if th in THEME_ORDER else 0)
        self.cb_theme.blockSignals(False)
        self.update_mode()

    def current_opts(self):
        return {
            "outdir": self.e_outdir.text().strip() or default_outdir(),
            "template": self.e_template.text().strip() or DEFAULT_OPTS["template"],
            "method": self.cb_method.currentText(),
            "mode": self.cb_mode.currentText(), "quality": self.cb_quality.currentText(),
            "audio": self.cb_audio.currentText(), "container": self.cb_cont.currentText(),
            "subs": self.ch_subs.isChecked(), "thumb": self.ch_thumb.isChecked(),
            "meta": self.ch_meta.isChecked(), "playlist": self.ch_pl.isChecked(),
            "rate": self.e_rate.text(), "extra": self.e_extra.text(),
            "aria2": self.ch_aria.isChecked() or (not self.tools.get("aria2c") and self.cfg["opts"]["aria2"]),
            "connections": self.sp_conn.value(), "extract": self.ch_extract.isChecked(),
            "extract_delete": self.ch_extdel.isChecked(),
            "seed_private": self.ch_seed_priv.isChecked(), "seed_public": self.ch_seed_pub.isChecked(),
            "seed_ratio": self.sp_ratio.value(), "seed_minutes": self.sp_seedmin.value(),
            "torrent_engine": ("auto", "libtorrent", "aria2")[max(0, self.cb_engine.currentIndex())],
        }

    # ================================================================ motiv
    def apply_theme(self):
        app = QApplication.instance()
        t = self.theme()
        pal = QPalette()
        for role, key in ((QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.Base, "surface"),
                          (QPalette.ColorRole.Text, "text"), (QPalette.ColorRole.WindowText, "text"),
                          (QPalette.ColorRole.Button, "surface2"), (QPalette.ColorRole.ButtonText, "text"),
                          (QPalette.ColorRole.Highlight, "sel"), (QPalette.ColorRole.ToolTipBase, "surface2"),
                          (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.AlternateBase, "rowalt"),
                          (QPalette.ColorRole.PlaceholderText, "muted"), (QPalette.ColorRole.HighlightedText, "text")):
            pal.setColor(role, QColor(t[key]))
        app.setPalette(pal)
        app.setStyleSheet(stylesheet(t))
        for b in self.nav + self.tool_btns:
            b.restyle()
        for b in self.tool_actions:
            ic, col = self.a[b._key]._icon
            b.setIcon(icon(ic, t[col], 18, t["border"]))
        for b in self.empty_btns + self.acc_btns:
            b.setIcon(icon(b._icon, "white" if b.objectName() == "primary" else t["text"], 16))
        self.btn_theme.setIcon(icon({"dark": "sun", "light": "palette", "mussel": "moon"}.get(t["name"], "sun"),
                                    t["muted"], 18))
        self.btn_more.setIcon(icon("menu", t["muted"], 20))
        self.btn_menu2.setIcon(icon("menu", t["muted"], 20))
        self.ic_dl.setPixmap(icon_pixmap("down", t["ok"], 16, 2.2))
        self.ic_ul.setPixmap(icon_pixmap("up", t["info"], 16, 2.2))
        self.empty_icon.setPixmap(icon_pixmap("download", t["border"], 84, 1.3))
        for r in self.setting_rows:
            r.recolor(t)
        self.filters.recolor()
        self.collector.recolor()
        self.refresh_accounts()
        self.refresh_tools()
        self.refresh_table()
        self.graph.update()
        if hasattr(self, "clipw"):
            self.update_clip_label()

    def set_theme(self, th):
        self.cfg["theme"] = th
        self.cb_theme.blockSignals(True)
        self.cb_theme.setCurrentIndex(THEME_ORDER.index(th) if th in THEME_ORDER else 0)
        self.cb_theme.blockSignals(False)
        self.apply_theme()
        save_config(self.cfg)

    def update_clip_label(self):
        t = self.theme()
        on = self.cfg.get("watch_clipboard")
        self.lbl_clip.setText(("📋 schránka: " + (self.clipw.method or "zapnuto")) if on else "📋 schránka vypnuta")
        self.lbl_clip.setStyleSheet(f"color: {t['ok'] if on else t['muted']};")

    # ================================================================ zdroje
    def source_kind(self, it):
        url = it["url"]
        if url.startswith("rclone:"):
            return "cloud"
        if url.startswith("magnet:") or url.lower().split("?")[0].endswith(".torrent") or \
                "orrent" in (it.get("kind") or "") or (it.get("det") or {}).get("torrent"):
            return "torrent"
        if S.find_hoster(url):
            return "hoster"
        if it.get("kind") == "Soubor":
            return "file"
        if it.get("kind") == "Video":
            return "video"
        label, _c = self.classify(url)
        return "file" if label == "Soubor" else "video"

    def source_label(self, it):
        if "orrent" in (it.get("kind") or "") or (it.get("det") or {}).get("torrent"):
            priv = (it.get("det") or {}).get("private") or (it.get("kind") or "").startswith("Priv")
            return ("Torrent · privátní" if priv else "Torrent"), "#a259ff"
        return self.classify(it["url"])

    # ================================================================ přidávání
    def add_urls(self, text, extras=None, quiet=False, overrides=None, start=None):
        urls = self.tokens(text) if isinstance(text, str) else list(text)
        if not urls:
            if not quiet:
                self.toast("Nebyl nalezen žádný platný odkaz")
            return 0
        opts = self.current_opts()
        if overrides:
            opts.update({k: v for k, v in overrides.items() if v})
        known = {it["url"] for it in self.items if it["status"] not in ("Hotovo", "Chyba")}
        n = 0
        for u in urls:
            if u in known:
                continue
            known.add(u)
            ex = dict((extras or {}).get(u, {}))
            title = ex.pop("_title", "")
            if u.startswith("rclone:"):
                title = u[7:]
            elif os.path.isfile(u):
                title = os.path.basename(u)
            self.items.append({"id": self.next_id, "url": u, "title": title, "kind": "", "added": time.time(),
                               "status": "Čeká", "pct": 0.0, "speed": "", "eta": "", "size": "",
                               "msg": "", "opts": dict(opts), "extra": ex})
            self.next_id += 1
            n += 1
        self.refresh_table()
        self.toast(f"Přidáno do fronty: {n}" if n else "Odkaz už ve frontě je")
        self.save_all()
        if n and self.pages.currentIndex() not in (P_QUEUE, P_COLLECT):
            self.go(P_QUEUE)
        auto = self.cfg.get("auto_start") if start is None else start
        if n and (auto or self.running):
            self.start_queue() if not self.running else self.pump()
        return n

    def paste_links(self):
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QPlainTextEdit)) and not w.isReadOnly():
            w.paste()               # do textového pole vložit text jako obvykle
            return
        text = QApplication.clipboard().text()
        self._clip_seen = text
        if not self.tokens(text):
            self.toast("Ve schránce není žádný odkaz")
            return
        if self.cfg.get("paste_target", "collector") == "queue":
            if self.pages.currentIndex() != P_QUEUE:
                self.go(P_QUEUE)
            self.add_urls(text)
        else:
            self.go(P_COLLECT)
            self.collector.paste()

    def open_url(self):
        clip = QApplication.clipboard().text()
        pre = "\n".join(self.tokens(clip)) if clip else ""
        d = F.AddUrlDialog(self, pre)
        if d.exec():
            self.add_urls(d.edit.toPlainText(), overrides=d.overrides(), start=d.tg_start.isChecked())

    def link_grabber(self):
        d = LinkGrabberDialog(self, "")
        if d.exec() and d.chosen:
            self.collector.add(d.chosen)
            self.go(P_COLLECT)

    def first_run(self):
        """Při prvním spuštění automaticky stáhnout chybějící nástroje."""
        import nastroje as N
        self.detect_tools()
        missing = [k for k, _n, _d, req, _s in N.specs() if not self.tools.get(k)]
        need = [k for k, _n, _d, req, _s in N.specs() if req and not self.tools.get(k)]
        import torrent_lt as LT
        lt_missing = (os.name != "nt" and not FROZEN and not LT.available()
                      and N.package_manager() in LT.LT_PACKAGES and not self.cfg.get("lt_offered"))
        if (missing and not self.cfg.get("setup_done")) or lt_missing:
            self.cfg["lt_offered"] = True              # libtorrent nabídnout jen jednou
            N.SetupDialog(self, auto=True).exec()
        elif need:
            self.toast("Chybí nástroje ke stahování – Nastavení → Nástroje → Stáhnout chybějící", 8000)

    def setup_tools(self):
        import nastroje as N
        N.SetupDialog(self, auto=False).exec()

    def tools_changed(self):
        self.detect_tools()
        self.refresh_tools()
        has = bool(self.tools.get("aria2c"))
        self.ch_aria.setEnabled(has)
        self.sp_conn.setEnabled(has)
        if has:
            self.r_aria.desc.setText("Více spojení na soubor, navazování, torrenty.")
        save_config(self.cfg)

    def check_env(self):
        return {"tools": dict(self.tools), "media_domains": self.media_domains,
                "account": self.account_lookup, "auth": auth_args}

    def set_collector_badge(self, n):
        if hasattr(self, "nav") and len(self.nav) > P_COLLECT:
            self.nav[P_COLLECT].set_badge(n, "accent2")

    def copy_text(self, text):
        self.clipw.ignore_current(text)
        self._clip_seen = text
        self.ignore_clip = True
        QApplication.clipboard().setText(text)
        QTimer.singleShot(500, lambda: setattr(self, "ignore_clip", False))

    def changeEvent(self, e):
        super().changeEvent(e)
        # Wayland: na pozadí schránku často nevidíme – přečíst ji při přepnutí do okna
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and \
                self.cfg.get("watch_clipboard") and hasattr(self, "clipw"):
            QTimer.singleShot(150, self.check_clipboard_now)

    def check_clipboard_now(self):
        text = QApplication.clipboard().text() or ""
        if text and text != getattr(self, "_clip_seen", "") and self.tokens(text):
            self.on_clipboard(text)

    # ================================================================ tabulka fronty
    def visible_ids(self):
        q = self.e_search.text().strip().lower() if hasattr(self, "e_search") else ""
        return [it["id"] for it in self.items if self.filters.match(it) and
                (not q or q in (it["title"] + " " + it["url"]).lower())]

    def refresh_table(self):
        if not hasattr(self, "model"):
            return
        sel = set(self.selected_ids())
        self.by_id = {it["id"]: it for it in self.items}
        self.model.set_rows(self.visible_ids())
        self.restore_selection(sel)
        self.update_count()

    def restore_selection(self, ids):
        sm = self.table.selectionModel()
        sm.blockSignals(True)
        sm.clearSelection()
        for iid in ids:
            r = self.model.row_of(iid)
            if r >= 0:
                sm.select(self.model.index(r, 0), QItemSelectionModel.SelectionFlag.Select |
                          QItemSelectionModel.SelectionFlag.Rows)
        sm.blockSignals(False)
        self.on_selection()

    def apply_filter(self):
        self.refresh_table()

    def update_count(self):
        self.filters.update_counts(self.items)
        act = sum(1 for i in self.items if i["status"] in F.ACTIVE)
        err = sum(1 for i in self.items if i["status"] == "Chyba")
        self.nav[0].set_badge(act if act else err, "accent" if act else "danger")
        self.qstack.setCurrentIndex(0 if self.items else 1)

    def update_row(self, iid):
        it = self.by_id.get(iid)
        if it is None:
            return
        in_view = self.model.row_of(iid) >= 0
        if in_view != (self.filters.match(it)):
            self.refresh_table()
            return
        self.model.refresh_row(iid)
        if iid == self.details.iid:
            self.details.set_item(iid)

    def queue_pos(self, iid):
        for i, it in enumerate(self.items):
            if it["id"] == iid:
                return i + 1
        return 0

    def selected_ids(self):
        if not hasattr(self, "table"):
            return []
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.rows[r] for r in rows if r < len(self.model.rows)]

    def sel_items(self):
        ids = set(self.selected_ids())
        return [it for it in self.items if it["id"] in ids]

    def on_selection(self):
        ids = self.selected_ids()
        self.details.set_item(ids[0] if ids else None)

    def on_double(self, idx):
        it = self.model.item(idx.row())
        if it and it.get("path") and os.path.exists(it["path"]):
            QDesktopServices.openUrl(QUrl.fromLocalFile(it["path"]))
        else:
            self.open_dir()

    def move(self, d):
        sel = set(self.selected_ids())
        if not sel:
            return
        rng = range(len(self.items) - 1, -1, -1) if d > 0 else range(len(self.items))
        for i in rng:
            j = i + d
            if self.items[i]["id"] in sel and 0 <= j < len(self.items) and self.items[j]["id"] not in sel:
                self.items[i], self.items[j] = self.items[j], self.items[i]
        self.refresh_table()
        self.schedule_save()

    def move_edge(self, top):
        sel = set(self.selected_ids())
        if not sel:
            return
        moved = [it for it in self.items if it["id"] in sel]
        rest = [it for it in self.items if it["id"] not in sel]
        self.items = moved + rest if top else rest + moved
        self.refresh_table()
        self.schedule_save()

    def move_ids_before(self, ids, target):
        ids = [i for i in ids if i != target]
        moved = [it for it in self.items if it["id"] in ids]
        rest = [it for it in self.items if it["id"] not in ids]
        if target is None:
            self.items = rest + moved
        else:
            pos = next((k for k, it in enumerate(rest) if it["id"] == target), len(rest))
            self.items = rest[:pos] + moved + rest[pos:]
        QTimer.singleShot(0, lambda: (self.refresh_table(), self.restore_selection(set(ids))))
        self.schedule_save()

    def remove_selected(self):
        if self.pages.currentIndex() != 0 or self.e_search.hasFocus():
            return
        sel = set(self.selected_ids())
        for iid in sel:
            if iid in self.tasks:
                self.pausing.add(iid)
                self.tasks[iid].stop()
        self.items = [it for it in self.items if it["id"] not in sel]
        self.refresh_table()
        self.save_all()

    def start_selected(self):
        items = self.sel_items()
        if not items:
            return self.start_queue()
        n = 0
        for it in items:
            if it["status"] in ("Chyba", "Zastaveno", "Pozastaveno", "Čeká"):
                if it["status"] == "Chyba":
                    it["pct"] = 0.0
                it.update(status="Čeká", speed="", eta="", msg="")
                n += 1
        # vybrané dát na začátek fronty, aby se spustily hned
        ids = {it["id"] for it in items}
        self.items = [it for it in self.items if it["id"] in ids] + [it for it in self.items if it["id"] not in ids]
        self.refresh_table()
        if n:
            self.start_queue() if not self.running else self.pump()

    def apply_file_selection(self, iid, sel):
        it = self.by_id.get(iid)
        if not it:
            return
        it.setdefault("extra", {})["select"] = sel
        self.toast("Výběr souborů uložen – torrent pokračuje s novým výběrem")
        if iid in self.tasks:
            self._restart_after = iid
            self.pausing.add(iid)
            self.tasks[iid].stop()
        self.schedule_save()

    def table_menu(self, pos):
        idx = self.table.indexAt(pos)
        if idx.isValid() and not self.table.selectionModel().isRowSelected(idx.row(), QModelIndex()):
            self.table.selectRow(idx.row())
        items = self.sel_items()
        if not items:
            return
        t = self.theme()
        m = QMenu(self)

        def add(text, fn, ic=None, col="muted"):
            return m.addAction(icon(ic, t[col], 16), text, fn) if ic else m.addAction(text, fn)
        add("Spustit", self.start_selected, "play", "ok")
        add("Zastavit", self.pause_selected, "stop", "warn")
        add("Stáhnout znovu od začátku", self.requeue, "refresh")
        m.addSeparator()
        add("Začátek fronty", lambda: self.move_edge(True), "top", "info")
        add("Přesunout výše", lambda: self.move(-1), "chevup", "info")
        add("Přesunout níže", lambda: self.move(1), "chevdown", "info")
        add("Konec fronty", lambda: self.move_edge(False), "bottom", "info")
        m.addSeparator()
        add("Otevřít složku", lambda: self.item_action(items[0]["id"], "folder"), "folder")
        if len(items) == 1 and items[0].get("path") and os.path.exists(items[0]["path"]):
            add("Otevřít soubor", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(items[0]["path"])), "file")
        add("Kopírovat odkaz", self.copy_link, "clipboard")
        det = items[0].get("det") or {}
        if det.get("infohash"):
            add("Kopírovat info hash", lambda: QApplication.clipboard().setText(det["infohash"]), "key")
            add("Vybrat soubory…", lambda: self.details.setCurrentIndex(3), "list")
        if len(items) == 1 and items[0]["url"].startswith("http"):
            add("Otevřít v prohlížeči", self.open_link, "globe")
            add("Odkazy z této stránky…", lambda: self.grab_from(items[0]["url"]), "link")
        m.addSeparator()
        add("Odebrat", lambda: [self.item_action(i["id"], "remove") for i in items], "x", "danger")
        m.exec(self.table.viewport().mapToGlobal(pos))

    # ================================================================ správce stahování
    def start_queue(self):
        if not any(it["status"] == "Čeká" for it in self.items):
            for it in self.items:
                if it["status"] in ("Pozastaveno", "Zastaveno"):
                    it.update(status="Čeká")
            self.refresh_table()
        if not any(it["status"] == "Čeká" for it in self.items):
            if not self.tasks:
                self.toast("Ve frontě nic nečeká")
            return
        self.detect_tools()
        for it in self.items:
            if it["status"] == "Čeká" and self.account_for(it["url"]).get("key") == "iprima" \
                    and self.account_for(it["url"]).get("mode") == "none":
                if QMessageBox.question(self, "iPrima", "Ve frontě je video z iPrima, ale přihlášení je "
                                        "vypnuté.\nBez účtu stahování nejspíš selže. Pokračovat?") != \
                        QMessageBox.StandardButton.Yes:
                    return
                break
        self.save_all()
        if not self.running:
            self.running = True
            self.ok = self.err = 0
        self.pump()

    def start_item(self, it):
        it.update(status="Zjišťuji…", speed="", eta="", msg="")
        t = S.Task(it, self.env(), self)
        t.progress.connect(self.on_progress)
        t.titled.connect(self.on_titled)
        t.status.connect(self.on_status)
        t.log.connect(self.log)
        t.captcha.connect(self.on_captcha)
        t.details.connect(self.on_details)
        t.finished_item.connect(self.on_done_wrap)
        self.tasks[it["id"]] = t
        self.update_row(it["id"])
        self.update_count()
        t.start()

    def on_details(self, iid, det):
        it = self.by_id.get(iid)
        if it is None:
            return
        it["det"] = det
        if det.get("total"):
            it["size"] = S.human(det["total"])
        self.update_row(iid)

    def on_done_wrap(self, iid, res, msg):
        it = self.by_id.get(iid)
        if it and res == "Hotovo":
            it["done_at"] = time.time()
        self.on_done(iid, res, msg)
        if getattr(self, "_restart_after", None) == iid:
            self._restart_after = None
            it = self.by_id.get(iid)
            if it:
                it["status"] = "Čeká"
                self.update_row(iid)
                self.start_queue() if not self.running else self.pump()

    def finish(self):
        was = self.running
        self.running = False
        msg = f"Hotovo {self.ok}" + (f" · chyby {self.err}" if self.err else "")
        self.lbl_info.setText(msg)
        self.side_status.setText("")
        self.save_all()
        if was and (self.ok or self.err):
            QApplication.alert(self)
            self.notify("Stahování dokončeno", msg)
        ST.after_finish(self, was)

    def update_summary(self, force=False):
        act = [it for it in self.items if it["id"] in self.tasks]
        dl = ul = 0.0
        for it in act:
            det = it.get("det") or {}
            if det.get("torrent"):
                dl += det.get("dl", 0)
                ul += det.get("ul", 0)
            elif it["status"] == "Stahuje":
                dl += F.speed_val(it.get("speed", ""))
        self.graph.push(dl)
        self.lbl_dl.setText(f"{S.human(dl)}/s")
        self.lbl_ul.setText(f"{S.human(ul)}/s")
        if act:
            self.model.resort_live()
            self.model.refresh_all()
            if self.details.iid is not None:
                self.details.set_item(self.details.iid)
            waiting = sum(it["status"] == "Čeká" for it in self.items)
            self.side_status.setText(f"↓ {S.human(dl)}/s · ↑ {S.human(ul)}/s\naktivní {len(act)} · ve frontě {waiting}")
            if not getattr(self, "_toast_until", 0) > time.time():
                self.lbl_info.setText(f"Běží {len(act)} · ve frontě {waiting} · hotovo {self.ok}"
                                      + (f" · chyby {self.err}" if self.err else ""))
            if self.tray:
                self.tray.setToolTip(f"{APP_NAME} – ↓ {S.human(dl)}/s ↑ {S.human(ul)}/s")
        if hasattr(self, "clipw"):
            self.update_clip_label()

    # ================================================================ ukládání fronty
    def save_queue(self):
        data = []
        for it in self.items[-2000:]:
            d = {k: it.get(k) for k in ("id", "url", "title", "kind", "status", "pct", "size", "added",
                                        "done_at", "msg", "opts", "extra", "path")}
            if d["status"] in F.ACTIVE:
                d["status"] = "Čeká"
            data.append(d)
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            with open(QUEUE_PATH, "w", encoding="utf-8") as f:
                json.dump({"next_id": self.next_id, "items": data}, f, ensure_ascii=False)
        except Exception:
            pass
        self.save_layout()
        save_config(self.cfg)

    def load_queue(self):
        try:
            with open(QUEUE_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            self.refresh_table()
            return
        for d in data.get("items", []):
            o = dict(DEFAULT_OPTS)
            o.update(d.get("opts") or {})
            self.items.append({"id": d.get("id", self.next_id), "url": d["url"], "title": d.get("title", ""),
                               "kind": d.get("kind", ""), "status": d.get("status", "Čeká"),
                               "pct": float(d.get("pct") or 0), "speed": "", "eta": "", "added": d.get("added"),
                               "done_at": d.get("done_at"), "size": d.get("size") or "", "msg": d.get("msg") or "",
                               "opts": o, "extra": d.get("extra") or {}, "path": d.get("path")})
        self.next_id = max([data.get("next_id", 1)] + [i["id"] + 1 for i in self.items])
        self.refresh_table()
        waiting = sum(i["status"] == "Čeká" for i in self.items)
        if waiting:
            self.lbl_info.setText(f"Obnovena fronta – ve frontě {waiting} položek (F5 = spustit vše)")

    def update_ytdlp(self):
        exe = bundled("yt-dlp") or shutil.which("yt-dlp")
        if os.name != "nt":
            # Linux: yt-dlp z balíčku (dnf/apt) se přes -U aktualizovat nedá a v repozitářích bývá starý
            # (rozbité extraktory, např. ČT). Stáhne se proto nejnovější yt-dlp do uživatelské složky
            # (~/.local/share/stahovac/bin), kterou Stahovač používá přednostně.
            import nastroje as N
            self.open_log()
            self.log(f"\n━━━ Aktualizace yt-dlp\nPůvodní: {exe or 'nenalezen'}\n"
                     f"Stahuji nejnovější yt-dlp z GitHubu do {N.TOOLS_DIR}…\n")
            th = N.InstallThread(["ytdlp"])
            th.log.connect(self.log)

            def done(_k, ok, msg):
                self.detect_tools()
                new = (self.tools.get("ytdlp") or ["?"])[0]
                ver = ""
                try:
                    ver = subprocess.run([new, "--version"], capture_output=True, text=True,
                                         timeout=30).stdout.strip()
                except Exception:
                    pass
                self.log(f"✔ Hotovo – yt-dlp {ver} ({new})\n" if ok else f"✖ Nepodařilo se: {msg}\n")
                if ok:
                    self.toast(f"yt-dlp aktualizován na {ver}")
                    self.refresh_tools()
            th.finished_tool.connect(done)
            V.keep_thread(th)
            self.upd = th
            th.start()
            return
        if exe and (FROZEN or bundled("yt-dlp") or not exe.startswith(os.path.dirname(sys.executable))):
            cmd = [exe, "-U"]
        else:
            cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp"]
            if os.name != "nt" and sys.prefix == sys.base_prefix:
                cmd.insert(4, "--user")
        self.open_log()
        self.log(f"\n━━━ Aktualizace yt-dlp\n$ {' '.join(cmd)}\n")
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        p.readyReadStandardOutput.connect(
            lambda: self.log(bytes(p.readAllStandardOutput()).decode("utf-8", "replace")))
        p.finished.connect(lambda c, _s: self.log("✔ Hotovo\n" if c == 0 else
                                                  f"✖ Skončilo s kódem {c} (zkuste "
                                                  "pip install --user --break-system-packages -U yt-dlp)\n"))
        self.upd = p
        p.start(cmd[0], cmd[1:])

    def detect_tools(self):
        def find(*names):
            for n in names:
                p = bundled(n) or shutil.which(n)
                if p:
                    return p
            return None
        sz = find("7z", "7za", "7zz", "7zr")
        if not sz and os.name == "nt":
            for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
                p = os.path.join(base, "7-Zip", "7z.exe")
                if base and os.path.isfile(p):
                    sz = p
        self.tools = {"ytdlp": ytdlp_base(), "aria2c": find("aria2c"), "rclone": find("rclone"),
                      "7z": sz, "megadl": find("megadl"), "ffmpeg": find_ffmpeg()}
        try:
            import torrent_lt as LT
            self.tools["libtorrent"] = LT.version() or None
        except Exception:
            self.tools["libtorrent"] = None

    TOOL_ROWS = [("yt-dlp", "ytdlp", "videa z 1800+ webů", "Stáhnout chybějící"),
                 ("ffmpeg", "ffmpeg", "slučování videa a zvuku", "dnf install ffmpeg"),
                 ("libtorrent", "libtorrent", "torrenty a magnety (jako qBittorrent)",
                  "sudo dnf install rb_libtorrent-python3" if os.name != "nt" else "součást instalace"),
                 ("aria2c", "aria2c", "rychlé soubory a torrenty", "dnf install aria2"),
                 ("rclone", "rclone", "cloudová úložiště", "dnf install rclone"),
                 ("7-Zip", "7z", "rozbalování RAR a 7z", "dnf install 7zip"),
                 ("megatools", "megadl", "stahování z Mega", "dnf install megatools")]

    # ================================================================ akce a zkratky
    def acc_state(self, acc):
        mode = acc.get("mode", "none")
        if mode == "password" and acc.get("user"):
            return acc["user"]
        if mode == "browser":
            return f"cookies z prohlížeče {acc.get('browser')}"
        if mode == "file" and acc.get("cookiefile"):
            return "soubor cookies.txt"
        return ""

    def rebuild_login_menu(self):
        m = self.m_login
        m.clear()
        for i, (key, name, _d, _c, note) in enumerate(BUILTIN):
            acc = self.cfg["accounts"][i]
            st = self.acc_state(acc)
            a = m.addAction(f"{name}" + (f"  —  {st}" if st else ""))
            a.setCheckable(True)
            a.setChecked(acc.get("mode", "none") != "none")
            a.triggered.connect(lambda _c, i=i, note=note: self.edit_builtin(i, note))
        m.addSeparator()
        for i, acc in enumerate(self.cfg["custom"]):
            st = self.acc_state(acc)
            a = m.addAction(f"{acc['name']}" + (f"  —  {st}" if st else ""))
            a.setCheckable(True)
            a.setChecked(acc.get("mode", "none") != "none")
            a.triggered.connect(lambda _c, i=i: self.edit_custom(i))
        m.addAction("Přidat web…").triggered.connect(lambda: self.edit_custom(None))
        m.addAction("Všechny ostatní weby…").triggered.connect(self.edit_other)

    def after_account_change(self):
        save_config(self.cfg)
        self.refresh_accounts()
        self.refresh_table()

    def edit_builtin(self, i, note):
        d = AccountDialog(self, self.cfg["accounts"][i], note)
        if d.exec():
            self.cfg["accounts"][i] = d.acc
            self.after_account_change()

    def show_sites(self):
        SitesDialog(self).exec()
        self.refresh_accounts()
        self.refresh_table()

    def login_for_site(self, site):
        def hit(doms):
            return any(domain_match(d, doms) for d in site["domains"])
        for i, (_k, _n, bdoms, _c, note) in enumerate(BUILTIN):
            if hit(bdoms):
                return self.edit_builtin(i, note)
        for i, acc in enumerate(self.cfg["custom"]):
            if hit(acc["domains"]):
                return self.edit_custom(i)
        acc = blank_account("", site["name"], list(site["domains"]))
        acc["mode"] = "password" if site["login"] else "browser"
        self.edit_custom(None, acc)

    def edit_custom(self, i, preset=None):
        acc = self.cfg["custom"][i] if i is not None else (preset or blank_account("", "", []))
        d = AccountDialog(self, acc, "Přihlášení pro konkrétní web. U videí se předá yt-dlp, "
                                     "u přímých souborů se použije jako HTTP přihlášení nebo cookies. "
                                     "Platí pro uvedené domény i jejich subdomény.", custom=True)
        if not d.exec():
            return
        if d.removed:
            if i is None:
                return
            del self.cfg["custom"][i]
        elif i is None:
            self.cfg["custom"].append(d.acc)
        else:
            self.cfg["custom"][i] = d.acc
        self.after_account_change()

    def edit_other(self):
        d = AccountDialog(self, self.cfg["other"],
                          "Použije se pro všechny weby, které nemají vlastní nastavení. "
                          "Doporučeno: Bez přihlášení, nebo Cookies z prohlížeče.")
        if d.exec():
            self.cfg["other"] = d.acc
            self.after_account_change()

    def account_for(self, url):
        host = host_of(url)
        for acc in self.cfg["accounts"] + self.cfg["custom"]:
            if domain_match(host, acc["domains"]):
                return acc
        return self.cfg["other"]

    def account_lookup(self, key_or_url):
        if "/" not in key_or_url and "." not in key_or_url:
            for acc in self.cfg["accounts"]:
                if acc["key"] == key_or_url:
                    return dict(acc)
            return {}
        return dict(self.account_for(key_or_url))

    def opener_for(self, url):
        acc = self.account_for(url)
        return S.make_opener(acc, acc.get("cookiefile") if acc.get("mode") == "file" else None)

    # ================================================================ UI – kostra
    def go(self, i):
        self.pages.setCurrentIndex(i)
        for k, b in enumerate(self.nav):
            b.setChecked(k == i)
        if i == P_ACC:
            self.refresh_accounts()
        if i == P_SET:
            self.refresh_tools()
        if i == P_STATS:
            self.stats_page.refresh()

    def page_header(self, lay, title, sub):
        t = QLabel(title)
        t.setObjectName("pagetitle")
        s = QLabel(sub)
        s.setObjectName("pagesub")
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(t)
        col.addWidget(s)
        return col, s

    # ================================================================ stránka Stahování
    def build_accounts_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(26, 22, 26, 18)
        v.setSpacing(14)
        top = QHBoxLayout()
        col, _s = self.page_header(v, "Účty a přihlášení",
                                   "Přihlášení pro televize, hostingy a weby. Hesla se ukládají jen u vás v počítači.")
        top.addLayout(col)
        top.addStretch()
        self.acc_btns = []
        for text, ic, fn, primary in (("Podporované weby", "globe", self.show_sites, False),
                                      ("Moje úložiště", "cloud", self.storage, False),
                                      ("Přidat web", "plus", lambda: self.edit_custom(None), True)):
            b = QPushButton("  " + text)
            b._icon = ic
            if primary:
                b.setObjectName("primary")
            b.clicked.connect(fn)
            self.acc_btns.append(b)
            top.addWidget(b)
        v.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.acc_wrap = QWidget()
        self.acc_lay = QVBoxLayout(self.acc_wrap)
        self.acc_lay.setContentsMargins(0, 0, 6, 0)
        self.acc_lay.setSpacing(8)
        scroll.setWidget(self.acc_wrap)
        v.addWidget(scroll, 1)
        return page

    def refresh_accounts(self):
        if not hasattr(self, "acc_lay"):
            return
        while self.acc_lay.count():
            it = self.acc_lay.takeAt(0)
            wd = it.widget()
            if wd:
                wd.hide()                     # jinak staré řádky do smazání překrývají nové
                wd.deleteLater()
        t = self.theme()

        def row(name, color, state, fn, ic="globe", note=""):
            c = card()
            h = QHBoxLayout(c)
            h.setContentsMargins(14, 10, 12, 10)
            h.setSpacing(12)
            tile = QLabel()
            tile.setFixedSize(40, 40)
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col = QColor(color)
            col.setAlpha(55 if t["dark"] else 38)
            tile.setStyleSheet(f"background: rgba({col.red()},{col.green()},{col.blue()},{col.alpha()});"
                               "border-radius: 11px;")
            tile.setPixmap(icon_pixmap(ic, QColor(color).lighter(135).name() if t["dark"] else color, 20))
            h.addWidget(tile)
            tv = QVBoxLayout()
            tv.setSpacing(1)
            n = QLabel(name)
            n.setStyleSheet("font-weight: 700;")
            s = QLabel(("✓ " + state) if state else (note or "bez přihlášení"))
            s.setStyleSheet(f"color: {t['ok'] if state else t['sub']};")
            tv.addWidget(n)
            tv.addWidget(s)
            h.addLayout(tv, 1)
            b = QPushButton("Nastavit")
            b.clicked.connect(fn)
            h.addWidget(b)
            return c

        def head(text):
            lb = QLabel(text.upper())
            lb.setObjectName("section")
            lb.setContentsMargins(2, 8, 0, 0)
            self.acc_lay.addWidget(lb)

        head("Televize")
        notes = {"ct": "volně dostupné", "stvr": "volně dostupné", "iprima": "vyžaduje účet",
                 "webshare": "bez účtu pomalé stahování", "fastshare": "kredit / cookies",
                 "datoid": "API, kredit", "hellspy": "kredit / cookies", "sdilej": "zdarma / premium",
                 "prehrajto": "zdarma video, premium originál", "rapidgator": "premium",
                 "1fichier": "zdarma, premium API klíč"}
        for i, (key, name, _d, color, note) in enumerate(BUILTIN):
            if key == "webshare":
                head("Hostingy")
            self.acc_lay.addWidget(row(name, color, self.acc_state(self.cfg["accounts"][i]),
                                       lambda _c=False, i=i, note=note: self.edit_builtin(i, note),
                                       "video" if key in SHORT_TV else "box",
                                       " · ".join(x for x in (notes.get(key, ""), ", ".join(_d[:3])) if x)))
        if self.cfg["custom"]:
            head("Další weby")
            for i, acc in enumerate(self.cfg["custom"]):
                self.acc_lay.addWidget(row(acc["name"], "#8957e5", self.acc_state(acc),
                                           lambda _c=False, i=i: self.edit_custom(i), "globe",
                                           ", ".join(acc["domains"][:3])))
        head("Ostatní")
        self.acc_lay.addWidget(row("Všechny ostatní weby", "#6e7681", self.acc_state(self.cfg["other"]),
                                   self.edit_other, "globe", "výchozí pro weby bez vlastního nastavení"))
        self.acc_lay.addStretch()

    # ================================================================ stránka Nastavení
    def refresh_tools(self):
        t = self.theme()
        for _n, key, _d, hint in self.TOOL_ROWS:
            lb = self.tool_labels.get(key)
            if lb is None:
                continue
            if self.tools.get(key):
                lb.setText(f"<span style='color:{t['ok']}'>✓ nainstalováno</span>")
            else:
                lb.setText(f"<span style='color:{t['err']}'>✗ chybí</span> "
                           f"<code style='color:{t['sub']}'>{hint}</code>")

    # ================================================================ volby
    def update_mode(self, *_):
        video = self.cb_mode.currentText() == "Video"
        for w in (self.cb_quality, self.cb_cont, self.ch_subs):
            w.setEnabled(video)

    def theme(self):
        return THEMES[self.cfg.get("theme", "dark")]

    def toggle_clip(self, on):
        self.cfg["watch_clipboard"] = on
        if hasattr(self, "clipw"):
            self.clipw.start() if on else self.clipw.stop()
            self.update_clip_label()
        if hasattr(self, "ch_clip"):
            self.ch_clip.blockSignals(True)
            self.ch_clip.setChecked(on)
            self.ch_clip.blockSignals(False)
        save_config(self.cfg)
        self.toast("Sledování schránky zapnuto" if on else "Sledování schránky vypnuto")

    def toast(self, text, ms=3500):
        self._toast_until = time.time() + ms / 1000
        self.lbl_info.setText(text)
        QTimer.singleShot(ms, lambda: self.lbl_info.text() == text and self.update_summary(force=True))

    # ================================================================ tray
    def build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        m = QMenu()
        m.addAction("Zobrazit", self.show_window)
        m.addAction(self.a["start"])
        m.addAction(self.a["stop"])
        m.addAction(self.a["paste"])
        m.addSeparator()
        m.addAction(self.a["quit"])
        self.tray_menu = m
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.show_window()
                                    if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.show()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def notify(self, title, text):
        if self.tray and self.cfg.get("notify", True):
            self.tray.showMessage(title, text, app_icon(), 5000)

    # ================================================================ rozpoznání zdroje
    def classify(self, url):
        if url.startswith("rclone:"):
            return "Úložiště", "#8957e5"
        if url.startswith("magnet:") or url.lower().split("?")[0].endswith(".torrent"):
            return "Torrent", "#a259ff"
        hz = S.find_hoster(url)
        if hz:
            return hz[0], hz[2]
        acc = self.account_for(url)
        for key, _name, _d, color, _n in BUILTIN:
            if acc.get("key") == key:
                return SHORT[key], color
        if acc.get("key", "").startswith("c_"):
            return acc["name"][:12], "#8957e5"
        h = host_of(url)
        if domain_match(h, self.media_domains):
            name = h.split(".")[-2] if h.count(".") >= 1 else h
            return name[:1].upper() + name[1:12], "#5b7bd5"
        if S.looks_like_file(url):
            return "Soubor", "#2da44e"
        name = h.split(".")[-2] if h.count(".") >= 1 else (h or "web")
        return name[:1].upper() + name[1:12], "#7d8590"

    def tokens(self, text):
        out = []
        for u in text.split():
            u = u.strip("<>\"'()[],;")
            if u.startswith(("http://", "https://", "magnet:", "rclone:")):
                out.append(u)
            elif u.startswith("file://"):
                p = QUrl(u).toLocalFile()
                if p.lower().endswith(".torrent") and os.path.isfile(p):
                    out.append(p)
            elif u.lower().endswith(".torrent") and os.path.isfile(u):
                out.append(os.path.abspath(u))
        return out

    def add_from_clipboard(self):
        self.add_urls(QApplication.clipboard().text())

    def downloadable(self, url):
        """Umím odkaz stáhnout? (pro schránku – běžné webové stránky přeskočit)"""
        if url.startswith(("magnet:", "rclone:")) or url.lower().split("?")[0].endswith(".torrent"):
            return True
        if S.find_hoster(url) or S.looks_like_file(url):
            return True
        h = host_of(url)
        if domain_match(h, self.media_domains):
            return True
        acc = self.account_for(url)
        return acc.get("key") != OTHER_KEY and acc.get("mode", "none") != "none" or \
            any(acc.get("key") == k for k in SHORT)

    def on_clipboard(self, text):
        if not self.cfg.get("watch_clipboard") or self.ignore_clip:
            return
        urls = self.tokens(text)
        if self.cfg.get("clip_supported", True):
            urls = [u for u in urls if self.downloadable(u)]
        self._clip_seen = text
        everything = {it["url"] for it in self.items} | {x["url"] for x in self.collector.links}
        urls = [u for u in urls if u not in everything]
        if not urls:
            return
        if self.cfg.get("paste_target", "collector") == "collector":
            n = self.collector.add(urls)
            if n:
                self.toast(f"Ze schránky do Sběrače: {n}")
                if not self.isActiveWindow():
                    self.notify("Přidáno do Sběrače odkazů", f"{n} odkaz(ů) ze schránky")
            return
        before = len(self.items)
        n = self.add_urls(urls, quiet=True)
        if n:
            new = self.items[before:]
            name = new[0]["title"] or urllib.parse.unquote(new[0]["url"])
            self.toast(f"Ze schránky přidáno: {n}")
            if not self.isActiveWindow():
                self.notify("Přidáno ze schránky", name if n == 1 else f"{name} a další ({n - 1})")

    def storage(self):
        self.detect_tools()
        rc = self.tools.get("rclone")
        if not rc:
            QMessageBox.information(self, "Moje úložiště",
                                    "Pro cloudová úložiště je potřeba program rclone.\n\n"
                                    "Fedora:  sudo dnf install rclone\nDebian/Ubuntu:  sudo apt install rclone\n"
                                    "Windows: součástí instalátoru")
            return
        d = StorageDialog(self, rc)
        if d.exec() and d.chosen:
            urls = ["rclone:" + p for p, _d in d.chosen]
            self.add_urls(urls, extras={"rclone:" + p: {"dir": isdir} for p, isdir in d.chosen})

    def open_torrent(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Torrent soubory", "", "Torrent (*.torrent)")
        if files:
            self.add_urls(files)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasUrls():
            parts = [u.toLocalFile() if u.isLocalFile() else u.toString() for u in md.urls()]
            self.add_urls(" ".join(parts))
        else:
            self.add_urls(md.text())

    # ================================================================ fronta – zobrazení
    def status_color(self, st):
        t = self.theme()
        return {"Hotovo": t["ok"], "Chyba": t["err"], "Zastaveno": t["warn"], "Pozastaveno": t["warn"],
                "Stahuje": t["accent"], "Zpracovává": t["accent"], "Rozbaluje": t["accent"],
                "Zjišťuji…": t["accent"], "Hledám peery…": t["accent"],
                "Seeduje": t["ok"], "Čeká na kód": t["warn"]}.get(st, t["sub"])

    def tooltip(self, it):
        tip = it["url"]
        if it.get("kind") == "Video" or it["opts"].get("method") == "Video (yt-dlp)":
            tip += "\n" + summary(it["opts"])
        tip += "\nSložka: " + it["opts"]["outdir"]
        if it.get("path"):
            tip += "\nSoubor: " + it["path"]
        if it.get("msg") and it["status"] == "Chyba":
            tip += "\n\nChyba: " + it["msg"]
        return tip

    def row_of(self, iid):
        for r, it in enumerate(self.items):
            if it["id"] == iid:
                return r, it
        return None, None

    def item_action(self, iid, name):
        it = self.by_id.get(iid)
        if not it:
            return
        if name == "pause":
            if iid in self.tasks:
                self.pausing.add(iid)
                self.tasks[iid].stop()
            elif it["status"] == "Čeká":
                it["status"] = "Pozastaveno"
                self.update_row(iid)
                self.update_count()
        elif name in ("play", "retry"):
            it.update(status="Čeká", speed="", eta="", msg="")
            if name == "retry":
                it["pct"] = 0.0
            self.update_row(iid)
            self.update_count()
            self.start_queue() if not self.running else self.pump()
        elif name == "folder":
            p = it.get("path")
            d = os.path.dirname(p) if p and os.path.isfile(p) else (p if p and os.path.isdir(p) else it["opts"]["outdir"])
            if os.path.isdir(d):
                QDesktopServices.openUrl(QUrl.fromLocalFile(d))
            else:
                self.toast("Složka zatím neexistuje")
        elif name == "remove":
            if iid in self.tasks:
                self.pausing.add(iid)
                self.tasks[iid].stop()
            self.items = [x for x in self.items if x["id"] != iid]
            self.refresh_table()
            self.save_all()
        self.schedule_save()

    def pause_selected(self):
        for it in self.sel_items():
            self.item_action(it["id"], "pause")

    def requeue(self):
        n = 0
        for it in self.sel_items():
            if it["status"] in ("Chyba", "Zastaveno", "Hotovo", "Pozastaveno"):
                it.update(status="Čeká", speed="", eta="", msg="")
                if it["pct"] >= 100:
                    it["pct"] = 0.0
                n += 1
        self.refresh_table()
        if n:
            self.start_queue() if not self.running else self.pump()

    def clear_done(self):
        self.items = [it for it in self.items if it["status"] != "Hotovo"]
        self.refresh_table()
        self.save_all()

    def clear_all(self):
        if self.tasks:
            QMessageBox.information(self, APP_NAME, "Nejdřív zastavte stahování.")
            return
        if self.items and QMessageBox.question(self, APP_NAME, "Odebrat všechny položky z fronty?") == \
                QMessageBox.StandardButton.Yes:
            self.items = []
            self.refresh_table()
            self.save_all()

    def grab_from(self, url):
        d = LinkGrabberDialog(self, url)
        if d.exec() and d.chosen:
            self.add_urls(d.chosen)

    def copy_link(self):
        text = "\n".join(it["url"] for it in self.sel_items())
        self.clipw.ignore_current(text)
        self.ignore_clip = True
        QApplication.clipboard().setText(text)
        QTimer.singleShot(500, lambda: setattr(self, "ignore_clip", False))

    def open_link(self):
        for it in self.sel_items()[:5]:
            if it["url"].startswith("http"):
                QDesktopServices.openUrl(QUrl(it["url"]))

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Složka pro stahování", self.e_outdir.text())
        if d:
            self.e_outdir.setText(d)
            self.save_all()

    def open_dir(self):
        items = self.sel_items()
        d = items[0]["opts"]["outdir"] if items else self.e_outdir.text().strip()
        if os.path.isdir(d):
            QDesktopServices.openUrl(QUrl.fromLocalFile(d))
        else:
            self.toast("Složka zatím neexistuje")

    # ================================================================ správce stahování
    def env(self):
        return {"tools": dict(self.tools), "media_domains": self.media_domains,
                "account": self.account_lookup, "ytdlp_args": build_args, "masked": masked}

    def pump(self):
        if not self.running:
            return
        limit = int(self.cfg.get("parallel", 3))
        for it in self.items:
            busy = sum(1 for i in self.tasks if self.by_id.get(i, {}).get("status") != "Seeduje")
            if busy >= limit:
                break
            if it["status"] == "Čeká" and it["id"] not in self.tasks:
                if self.cfg.get("seq_torrents") and self.source_kind(it) == "torrent" and self.torrent_busy():
                    continue            # torrenty postupně – tenhle počká, až doběhne předchozí
                self.start_item(it)
        if not self.tasks and not any(it["status"] == "Čeká" for it in self.items):
            self.finish()

    def on_progress(self, iid, pct, speed, eta, size):
        it = self.by_id.get(iid)
        if not it:
            return
        it["pct"] = pct
        it["speed"], it["eta"] = speed, eta
        if size:
            it["size"] = size
        if it["status"] == "Zjišťuji…":
            it["status"] = "Stahuje"
            self.update_count()
        self.update_row(iid)

    def on_titled(self, iid, title, kind):
        it = self.by_id.get(iid)
        if not it:
            return
        if title:
            it["title"] = title
        if kind:
            it["kind"] = kind
        self.update_row(iid)

    def on_status(self, iid, st):
        it = self.by_id.get(iid)
        if it:
            it["status"] = st
            self.update_row(iid)
            self.update_count()

    # ---------------------------------------------------------------- captcha (ruční opsání kódu)
    def on_captcha(self, iid, image, hoster, name):
        if not hasattr(self, "_cap_queue"):
            self._cap_queue, self._cap_dlg = [], None
        self._cap_queue.append((iid, image, hoster, name))
        if iid in self.by_id:
            self.by_id[iid]["status"] = "Čeká na kód"
            self.update_row(iid)
        self.notify("Opište kód", f"{hoster} chce opsat kód z obrázku, aby mohl stahovat zdarma.")
        self.show_next_captcha()

    def show_next_captcha(self):
        from captcha import CaptchaDialog
        if self._cap_dlg is not None or not self._cap_queue:
            return
        iid, image, hoster, name = self._cap_queue.pop(0)
        if iid not in self.tasks:
            return self.show_next_captcha()
        d = CaptchaDialog(self, iid, image, hoster, name, len(self._cap_queue))
        d.answered.connect(self.on_captcha_answer)
        self._cap_dlg = d
        if self.isMinimized() or not self.isVisible():
            self.showNormal()
        self.raise_()
        self.activateWindow()
        d.show()
        d.raise_()
        d.activateWindow()

    def on_captcha_answer(self, iid, text):
        t = self.tasks.get(iid)
        if t is not None:
            t.captcha_answer(text)
        d, self._cap_dlg = self._cap_dlg, None
        if d is not None:
            d.deleteLater()
        self.show_next_captcha()

    def close_captcha_for(self, iid):
        q = getattr(self, "_cap_queue", None)
        if q is None:
            return
        self._cap_queue = [x for x in q if x[0] != iid]
        if self._cap_dlg is not None and self._cap_dlg.iid == iid:
            self._cap_dlg.close()

    def on_done(self, iid, res, msg):
        self.close_captcha_for(iid)
        V.retire_thread(self.tasks.pop(iid, None))
        it = self.by_id.get(iid)
        if it and it in self.items:
            if res == "Zastaveno" and iid in self.pausing:
                res = "Pozastaveno"
            it["status"] = res
            it["speed"] = it["eta"] = ""
            if res == "Hotovo":
                it["pct"] = 100.0
                it["path"] = msg
                if msg and not it["title"]:
                    it["title"] = os.path.basename(msg.rstrip("/\\"))
                self.ok += 1
                self.notify("Staženo", it["title"] or it["url"])
            elif res == "Chyba":
                it["msg"] = msg
                self.err += 1
            self.update_row(iid)
        self.pausing.discard(iid)
        self.update_count()
        self.schedule_save()
        self.pump()
        if not self.running and not self.tasks:
            self.finish()

    def stop_queue(self):
        self.running = False
        for t in list(self.tasks.values()):
            t.stop()
        self.toast("Zastavuji…" if self.tasks else "Zastaveno")
        if not self.tasks:
            self.finish()

    def schedule_save(self):
        self.save_timer.start(1500)

    def save_all(self):
        self.cfg["opts"] = self.current_opts()
        self.cfg["parallel"] = self.sp_parallel.value()
        self.cfg["auto_start"] = self.ch_auto.isChecked()
        save_config(self.cfg)
        self.save_queue()

    # ================================================================ ostatní
    def about(self):
        QMessageBox.about(self, "O programu",
                          f"<h3>{APP_NAME} {APP_VERSION}</h3>"
                          "<p>Univerzální stahovač: videa z iPrima, ČT, STVR a 1800+ dalších webů (yt-dlp), "
                          "přímé soubory (aria2c), hostingy (Webshare, Google Drive, Dropbox, OneDrive, pCloud, "
                          "MediaFire, Mega), torrenty a cloudová úložiště (rclone).</p>"
                          "<p>Autor: Marek Chromý · github.com/krovak1</p>")

    def quit_app(self):
        self._quitting = True
        self.close()

    def closeEvent(self, e):
        if self.tasks:
            if QMessageBox.question(self, APP_NAME, "Stahování běží. Ukončit? "
                                    "(Rozstahované soubory budou příště pokračovat.)") != \
                    QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.running = False
            for t in list(self.tasks.values()):
                t.stop()
            for t in list(self.tasks.values()):
                t.wait(4000)
        self.save_all()
        self.clipw.stop()
        if self.tray:
            self.tray.hide()
        e.accept()
        QApplication.quit()




def self_test(path):
    """Kontrola sestavení (CI): zapíše, které součásti se v hotové aplikaci načtou, a skončí."""
    lines = [f"{APP_NAME} {APP_VERSION}", f"python {sys.version.split()[0]}"]
    try:
        import torrent_lt as LT
        if LT.available():
            ses = LT.lt.session({"listen_interfaces": "127.0.0.1:0", "enable_dht": False})
            del ses
            lines.append(f"libtorrent {LT.version()} OK")
        else:
            lines.append("libtorrent CHYBI")
    except Exception as e:
        lines.append(f"libtorrent CHYBA {e}")
    try:
        from PyQt6.QtCore import QT_VERSION_STR
        lines.append(f"qt {QT_VERSION_STR} OK")
    except Exception as e:
        lines.append(f"qt CHYBA {e}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    if "--self-test" in sys.argv:
        i = sys.argv.index("--self-test")
        self_test(sys.argv[i + 1] if len(sys.argv) > i + 1 else "selftest.txt")
        return
    QApplication.setApplicationName(APP_NAME)
    QApplication.setDesktopFileName("stahovac")
    app = QApplication(sys.argv)
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket
    key = "stahovac-" + (os.environ.get("USER") or os.environ.get("USERNAME") or "u")
    args = " ".join(a for a in sys.argv[1:] if not a.startswith("-"))
    sock = QLocalSocket()
    sock.connectToServer(key)
    if sock.waitForConnected(500):
        # program už běží → předat mu odkazy a skončit
        sock.write((args or "\x00show").encode("utf-8"))
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return
    QLocalServer.removeServer(key)
    server = QLocalServer()
    server.listen(key)
    app.setStyle(QStyleFactory.create("Fusion"))
    f = app.font()
    f.setPointSizeF(max(f.pointSizeF(), 10))
    app.setFont(f)
    w = MainWindow()
    w.show()

    def incoming():
        c = server.nextPendingConnection()
        if not c:
            return

        def read():
            data = bytes(c.readAll()).decode("utf-8", "replace")
            if data and data != "\x00show":
                w.add_urls(data)
            w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
            w.raise_()
            w.activateWindow()
        c.readyRead.connect(read)
    server.newConnection.connect(incoming)
    if args:
        w.add_urls(args)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
