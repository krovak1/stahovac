# -*- coding: utf-8 -*-
"""
Sběrač odkazů (jako LinkGrabber v JDownloaderu).

Odkazy z Ctrl+V, ze schránky nebo z webové stránky se nejdřív sesbírají sem.
Na pozadí se ověří (název, velikost, dostupnost, typ) a uživatel pak vybrané
pošle do fronty stahování s volbami (složka, způsob, kvalita).
"""

import json
import os
import subprocess
import time
import urllib.parse

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer, QSize
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame, QLineEdit,
                             QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QComboBox,
                             QFileDialog, QMenu, QApplication, QStackedWidget)

import stahovani as S
import vzhled as V
from vzhled import icon, icon_pixmap, Toggle, vline


# ================================================================== ověření odkazu

def nice_error(msg):
    low = msg.lower()
    if "tunnel connection failed" in low or "name or service not known" in low or "urlopen error" in low \
            or "unable to download" in low or "connection refused" in low or "timed out" in low:
        return "Nelze se připojit k serveru (síť, nebo web nedostupný)"
    return msg[:160]


def check_link(url, env):
    """Zjistí o odkazu co nejvíc bez stahování. Vrací dict(name, size, status, kind, msg)."""
    tools = env["tools"]
    acc = env["account"](url) or {}
    r = {"name": "", "size": 0, "status": "Dostupné", "kind": "", "msg": "", "count": 0}
    # magnet
    if url.startswith("magnet:"):
        q = dict(urllib.parse.parse_qsl(url.split("?", 1)[-1]))
        r.update(name=q.get("dn", ""), kind="Torrent", status="Magnet")
        return r
    # lokální .torrent
    if os.path.isfile(url) and url.lower().endswith(".torrent"):
        with open(url, "rb") as f:
            info = S.torrent_info(f.read())
        r.update(name=info["name"], size=info["size"], kind="Privátní torrent" if info["private"] else "Torrent")
        return r
    if url.startswith("rclone:"):
        r.update(name=url[7:], kind="Úložiště")
        return r
    op = S.make_opener(acc, acc.get("cookiefile") if acc.get("mode") == "file" else None)
    path = urllib.parse.urlparse(url).path.lower()
    # .torrent na webu
    if path.endswith(".torrent"):
        return _torrent_url(url, op, r)
    # hostingy
    hz = S.find_hoster(url)
    if hz:
        name, fn, _c = hz
        r["kind"] = name
        if name == "Mega":
            r["status"] = "Neověřeno"
            return r
        if any(name == n for n, *_x in S._H.EXTRA):   # jen přehled ze stránky – nečerpá kredit
            try:
                r.update(S._H.page_info(url, acc))
            except Exception as e:
                msg = f"HTTP {e.code}" if hasattr(e, "code") else nice_error(str(e))
                r.update(status="Nedostupné", msg=msg)
            return r

        class _T:            # minimální „úloha“ pro resolver hostingu
            pass
        t = _T()
        t.tools, t.opts, t.extra = tools, {"outdir": "/tmp"}, {}
        t.account = env["account"]
        t.log = type("L", (), {"emit": staticmethod(lambda *_a: None)})()
        t.titled = t.log
        plan = fn(t, url)
        if plan.title:
            r["name"] = plan.title
        if plan.kind == "http" and plan.url:
            try:
                info = S.probe(plan.opener or S.make_opener(), plan.url)
                r["name"] = r["name"] or plan.filename or info["name"]
                r["size"] = info["size"] or 0
                if info["html"]:
                    r.update(status="Nedostupné", msg="hosting vrátil stránku místo souboru")
            except Exception as e:
                r.update(status="Nedostupné", msg=nice_error(str(e)))
        return r
    # videa z podporovaných webů
    if S.domain_match(S.host_of(url), env["media_domains"]):
        return _ytdlp(url, env, acc, r)
    # přímý soubor / neznámá stránka
    try:
        info = S.probe(op, url)
    except Exception as e:
        msg = f"HTTP {e.code}" if hasattr(e, "code") else nice_error(str(e))
        r.update(status="Nedostupné", msg=msg)
        return r
    if info["type"] in ("application/x-bittorrent", "application/x-torrent") or info["name"].lower().endswith(".torrent"):
        return _torrent_url(info["url"], op, r)
    if not info["html"]:
        r.update(name=info["name"], size=info["size"] or 0, kind="Soubor")
        return r
    # webová stránka – možná na ní je video
    res = _ytdlp(url, env, acc, r)
    if res["status"] == "Nedostupné":
        res.update(status="Stránka", kind="Stránka", msg="Na stránce není video – použijte „Z webové stránky…“")
    return res


def _torrent_url(url, op, r):
    _f, h, body = S.http_get(op, url, timeout=30, limit=50 * 1024 * 1024)
    if not body.startswith(b"d"):
        r.update(status="Nedostupné", kind="Torrent",
                 msg="tracker vrátil stránku – chybí přihlášení (Účty → přidat web, cookies)")
        return r
    info = S.torrent_info(body)
    r.update(name=info["name"], size=info["size"], kind="Privátní torrent" if info["private"] else "Torrent")
    return r


def _ytdlp(url, env, acc, r):
    base = env["tools"].get("ytdlp")
    r["kind"] = "Video"
    if not base:
        r.update(status="Neověřeno", msg="yt-dlp není nainstalovaný")
        return r
    cmd = base + ["--no-warnings", "--skip-download", "--flat-playlist", "-J", "--encoding", "utf-8"] + \
        env["auth"](acc) + ["--", url]
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL, **kw)
    except subprocess.TimeoutExpired:
        r.update(status="Neověřeno", msg="ověření trvalo příliš dlouho")
        return r
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip().splitlines()
        msg = next((e for e in reversed(err) if e.startswith("ERROR")), err[-1] if err else "chyba")
        r.update(status="Nedostupné", msg=nice_error(msg.replace("ERROR: ", "")))
        return r
    try:
        d = json.loads(p.stdout.decode("utf-8", "replace"))
    except ValueError:
        r.update(status="Neověřeno")
        return r
    if d.get("_type") == "playlist":
        n = len(d.get("entries") or [])
        r.update(name=d.get("title") or "", count=n, kind="Playlist")
        r["msg"] = f"{n} položek"
    else:
        r.update(name=d.get("title") or "", size=d.get("filesize") or d.get("filesize_approx") or 0)
        dur = d.get("duration")
        if dur:
            r["msg"] = f"{int(dur) // 60} min"
    return r


class CheckThread(QThread):
    done = pyqtSignal(int, dict)

    def __init__(self, cid, url, env):
        super().__init__()
        self.cid, self.url, self.env = cid, url, env

    def run(self):
        try:
            res = check_link(self.url, self.env)
        except Exception as e:
            msg = f"HTTP {e.code}" if hasattr(e, "code") else (str(e) or e.__class__.__name__)
            res = {"name": "", "size": 0, "status": "Nedostupné", "kind": "", "msg": nice_error(msg)}
        self.done.emit(self.cid, res)


# ================================================================== stránka sběrače

class CollectorPage(QWidget):
    COLS = [("", 34), ("Název", 340), ("Typ", 130), ("Velikost", 86), ("Stav", 104), ("Poznámka", 260),
            ("Odkaz", 240)]
    STATUS_COL = {"Dostupné": "ok", "Magnet": "ok", "Ověřuji…": "info", "Čeká na ověření": "muted",
                  "Nedostupné": "danger", "Neověřeno": "warn", "Stránka": "warn"}

    def __init__(self, main, path):
        super().__init__()
        self.main = main
        self.path = path
        self.links = []          # dict(id, url, name, size, status, kind, msg, checked)
        self.next_id = 1
        self.threads = {}
        self.pending = []
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 18)
        v.setSpacing(12)

        top = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(2)
        t = QLabel("Sběrač odkazů")
        t.setObjectName("pagetitle")
        self.sub = QLabel("")
        self.sub.setObjectName("pagesub")
        col.addWidget(t)
        col.addWidget(self.sub)
        top.addLayout(col)
        top.addStretch()
        v.addLayout(top)

        tb = QFrame()
        tb.setObjectName("toolbar")
        tl = QHBoxLayout(tb)
        tl.setContentsMargins(8, 6, 8, 6)
        tl.setSpacing(2)
        self.tbtns = []

        def tool(text, ic, col, fn, tip=""):
            b = QPushButton(text)
            b.setObjectName("tool")
            b.setIconSize(QSize(18, 18))
            b.setToolTip(tip or text)
            b.clicked.connect(fn)
            b._ic = (ic, col)
            self.tbtns.append(b)
            tl.addWidget(b)
            return b
        tool("Vložit", "clipboard", "accent", self.paste, "Vložit odkazy ze schránky (Ctrl+V)")
        tool("Přidat odkazy", "plusc", "accent", self.add_dialog)
        tool("Z webové stránky", "globe", "accent", self.main.link_grabber, "Najít odkazy na webové stránce (Ctrl+G)")
        tl.addWidget(vline())
        tool("Ověřit znovu", "refresh", "info", self.recheck_selected)
        tool("Odebrat", "x", "danger", self.remove_selected)
        tool("Vyčistit", "trash", "muted", self.clear_all)
        tl.addStretch()
        self.e_filter = QLineEdit()
        self.e_filter.setObjectName("search")
        self.e_filter.setPlaceholderText("Filtrovat…")
        self.e_filter.setClearButtonEnabled(True)
        self.e_filter.setFixedWidth(220)
        self.e_filter.textChanged.connect(self.apply_filter)
        tl.addWidget(self.e_filter)
        v.addWidget(tb)

        self.stack = QStackedWidget()
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([c for c, _w in self.COLS])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(16, 16))
        for i, (_c, w) in enumerate(self.COLS):
            self.table.setColumnWidth(i, w)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemChanged.connect(self.on_item_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.build_empty())
        v.addWidget(self.stack, 1)

        # odeslání do fronty
        bar = QFrame()
        bar.setObjectName("statusbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 12, 10)
        bl.setSpacing(10)
        o = main.cfg["opts"]
        METHODS, MODES, QUALITIES = main.lists
        lb = QLabel("Uložit do")
        lb.setObjectName("hint")
        bl.addWidget(lb)
        self.e_dir = QLineEdit(o.get("outdir", ""))
        self.e_dir.setMinimumWidth(200)
        bl.addWidget(self.e_dir, 1)
        b = QPushButton("…")
        b.setFixedWidth(38)
        b.setStyleSheet("padding: 6px 0;")
        b.clicked.connect(self.pick_dir)
        bl.addWidget(b)
        self.cb_method = QComboBox()
        self.cb_method.addItems(METHODS)
        self.cb_method.setCurrentText(o.get("method", METHODS[0]))
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(MODES)
        self.cb_mode.setCurrentText(o.get("mode", MODES[0]))
        self.cb_quality = QComboBox()
        self.cb_quality.addItems(QUALITIES)
        self.cb_quality.setCurrentText(o.get("quality", QUALITIES[0]))
        for w, tip in ((self.cb_method, "Způsob stahování"), (self.cb_mode, "Video / jen zvuk"),
                       (self.cb_quality, "Kvalita videa")):
            w.setToolTip(tip)
            bl.addWidget(w)
        bl.addWidget(vline())
        self.tg_start = Toggle(main.cfg.get("auto_start", False), theme=main.theme)
        bl.addWidget(self.tg_start)
        lb = QLabel("Spustit hned")
        bl.addWidget(lb)
        self.btn_all = QPushButton("Přidat vše")
        self.btn_all.clicked.connect(lambda: self.send(all_=True))
        bl.addWidget(self.btn_all)
        self.btn_send = QPushButton("Přidat vybrané do fronty")
        self.btn_send.setObjectName("primary")
        self.btn_send.setMinimumWidth(250)
        self.btn_send.clicked.connect(lambda: self.send(all_=False))
        bl.addWidget(self.btn_send)
        v.addWidget(bar)

        self.load()
        self.refresh()

    def build_empty(self):
        w = QFrame()
        w.setObjectName("panel")
        v = QVBoxLayout(w)
        v.addStretch()
        self.empty_icon = QLabel()
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty_icon)
        t = QLabel("Sběrač je prázdný")
        t.setObjectName("emptytitle")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(t)
        s = QLabel("Označte v prohlížeči třeba 50 odkazů, dejte Ctrl+C a tady kdekoli Ctrl+V.\n"
                   "Odkazy se ověří (název, velikost, dostupnost) a vybrané pošlete do fronty.")
        s.setObjectName("hint")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(s)
        v.addStretch()
        return w

    # ---------------------------------------------------------------- vzhled
    def recolor(self):
        t = self.main.theme()
        for b in self.tbtns:
            ic, col = b._ic
            b.setIcon(icon(ic, t[col], 18))
        self.empty_icon.setPixmap(icon_pixmap("link", t["border"], 84, 1.3))
        self.refresh()

    # ---------------------------------------------------------------- přidávání
    def add(self, urls, check=True):
        if isinstance(urls, str):
            urls = self.main.tokens(urls)
        known = {x["url"] for x in self.links} | {it["url"] for it in self.main.items
                                                  if it["status"] not in ("Hotovo", "Chyba")}
        n = 0
        for u in urls:
            if u in known:
                continue
            known.add(u)
            lk = {"id": self.next_id, "url": u, "name": "", "size": 0, "kind": "", "msg": "",
                  "status": "Čeká na ověření", "checked": True, "added": time.time()}
            label, _c = self.main.source_label({"url": u, "kind": "", "det": {}})
            lk["kind"] = label
            self.next_id += 1
            self.links.append(lk)
            n += 1
            if check and self.main.cfg.get("collector_check", True):
                self.pending.append(lk["id"])
        self.refresh()
        self.pump()
        self.save()
        return n

    def paste(self):
        text = QApplication.clipboard().text()
        n = self.add(text)
        if n:
            self.main.toast(f"Do sběrače přidáno: {n}")
        elif self.main.tokens(text):
            self.main.toast("Tyto odkazy už ve sběrači nebo ve frontě jsou")
        else:
            self.main.toast("Ve schránce není žádný odkaz")
        return n

    def add_dialog(self):
        from fronta import AddUrlDialog
        d = AddUrlDialog(self.main, "")
        d.setWindowTitle("Přidat odkazy do sběrače")
        if d.exec():
            self.add(d.edit.toPlainText())

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Složka pro stahování", self.e_dir.text())
        if d:
            self.e_dir.setText(d)

    # ---------------------------------------------------------------- ověřování
    def pump(self):
        while self.pending and len(self.threads) < 4:
            cid = self.pending.pop(0)
            lk = self.by_id(cid)
            if not lk:
                continue
            lk["status"] = "Ověřuji…"
            th = CheckThread(cid, lk["url"], self.main.check_env())
            th.done.connect(self.on_checked)
            self.threads[cid] = th
            th.start()
            self.update_row(cid)
        self.update_sub()

    def on_checked(self, cid, res):
        V.retire_thread(self.threads.pop(cid, None))
        lk = self.by_id(cid)
        if lk:
            lk.update({k: v for k, v in res.items() if k in ("name", "size", "status", "kind", "msg") and
                       (v or k in ("status", "msg"))})
            if lk["status"] == "Nedostupné":
                lk["checked"] = False
            self.update_row(cid)
        self.pump()
        self.save()

    def recheck_selected(self):
        ids = self.selected_ids() or [x["id"] for x in self.links]
        for cid in ids:
            lk = self.by_id(cid)
            if lk and cid not in self.threads and cid not in self.pending:
                lk["status"] = "Čeká na ověření"
                self.pending.append(cid)
        self.refresh()
        self.pump()

    # ---------------------------------------------------------------- tabulka
    def by_id(self, cid):
        return next((x for x in self.links if x["id"] == cid), None)

    def row_values(self, lk):
        last = urllib.parse.unquote(lk["url"].rstrip("/").split("/")[-1].split("?")[0])
        if not lk["name"] and (not last or "." not in last):
            last = lk["url"].split("://", 1)[-1]          # např. youtube.com/watch?v=… místo „watch“
        name = lk["name"] or last or lk["url"]
        return ["", name, lk["kind"], S.human(lk["size"]) if lk["size"] else "", lk["status"], lk["msg"], lk["url"]]

    def refresh(self):
        t = self.main.theme()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.links))
        for r, lk in enumerate(self.links):
            self.fill_row(r, lk, t)
        self.table.blockSignals(False)
        self.apply_filter()
        self.stack.setCurrentIndex(0 if self.links else 1)
        self.update_sub()

    def fill_row(self, r, lk, t):
        vals = self.row_values(lk)
        for c, v in enumerate(vals):
            it = self.table.item(r, c)
            if it is None:
                it = QTableWidgetItem()
                self.table.setItem(r, c, it)
            it.setText(v)
            if c == 0:
                it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                it.setCheckState(Qt.CheckState.Checked if lk["checked"] else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, lk["id"])
            if c == 1:
                ic = {"Video": "video", "Playlist": "list", "Soubor": "file", "Torrent": "magnet",
                      "Privátní torrent": "magnet", "Úložiště": "cloud", "Stránka": "globe"}.get(lk["kind"], "box"
                      if "orrent" not in lk["kind"] and self._is_hoster(lk) else "link")
                it.setData(Qt.ItemDataRole.DecorationRole, icon_pixmap(ic, t["accent"], 16))
                it.setToolTip(lk["url"])
            if c == 2:
                it.setForeground(QColor(t["accent2"]))
            if c == 3:
                it.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            if c == 4:
                it.setForeground(QColor(t[self.STATUS_COL.get(lk["status"], "muted")]))
            if c in (5, 6):
                it.setForeground(QColor(t["muted"]))
                it.setToolTip(v)

    def _is_hoster(self, lk):
        return S.find_hoster(lk["url"]) is not None

    def update_row(self, cid):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.data(Qt.ItemDataRole.UserRole) == cid:
                self.table.blockSignals(True)
                self.fill_row(r, self.by_id(cid), self.main.theme())
                self.table.blockSignals(False)
                break
        self.update_sub()

    def update_sub(self):
        n = len(self.links)
        sel = sum(1 for x in self.links if x["checked"])
        ok = sum(1 for x in self.links if x["status"] in ("Dostupné", "Magnet"))
        bad = sum(1 for x in self.links if x["status"] == "Nedostupné")
        busy = len(self.threads) + len(self.pending)
        size = sum(x["size"] for x in self.links if x["checked"])
        txt = f"{n} odkazů · vybráno {sel}" + (f" ({S.human(size)})" if size else "") + \
            f" · dostupné {ok}" + (f" · nedostupné {bad}" if bad else "") + (f" · ověřuji {busy}" if busy else "")
        self.sub.setText(txt if n else "Odkazy z Ctrl+V, ze schránky a z webových stránek – zkontrolujte je a pošlete do fronty.")
        self.btn_send.setText(f"Přidat vybrané do fronty ({sel})")
        self.btn_send.setEnabled(sel > 0)
        self.btn_all.setEnabled(n > 0)
        self.main.set_collector_badge(n)

    def on_item_changed(self, it):
        if it.column() != 0:
            return
        lk = self.by_id(it.data(Qt.ItemDataRole.UserRole))
        if lk:
            lk["checked"] = it.checkState() == Qt.CheckState.Checked
            self.update_sub()
            self.save()

    def apply_filter(self, *_):
        q = self.e_filter.text().strip().lower()
        for r in range(self.table.rowCount()):
            text = " ".join((self.table.item(r, c).text() if self.table.item(r, c) else "") for c in (1, 2, 4, 6)).lower()
            self.table.setRowHidden(r, bool(q) and q not in text)

    def selected_ids(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows if self.table.item(r, 0)]

    def menu(self, pos):
        if not self.selected_ids():
            return
        m = QMenu(self)
        t = self.main.theme()
        m.addAction(icon("check", t["ok"], 16), "Zaškrtnout vybrané", lambda: self.set_checked(True))
        m.addAction(icon("x", t["muted"], 16), "Odškrtnout vybrané", lambda: self.set_checked(False))
        m.addSeparator()
        m.addAction(icon("download", t["accent"], 16), "Přidat vybrané do fronty",
                    lambda: self.send(ids=self.selected_ids()))
        m.addAction(icon("refresh", t["info"], 16), "Ověřit znovu", self.recheck_selected)
        m.addAction(icon("clipboard", t["muted"], 16), "Kopírovat odkazy", self.copy_links)
        m.addSeparator()
        m.addAction(icon("x", t["danger"], 16), "Odebrat", self.remove_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def set_checked(self, on):
        for cid in self.selected_ids():
            lk = self.by_id(cid)
            if lk:
                lk["checked"] = on
        self.refresh()
        self.save()

    def copy_links(self):
        urls = [self.by_id(c)["url"] for c in self.selected_ids() if self.by_id(c)]
        self.main.copy_text("\n".join(urls))

    def remove_selected(self):
        ids = set(self.selected_ids())
        self.links = [x for x in self.links if x["id"] not in ids]
        self.pending = [p for p in self.pending if p not in ids]
        self.refresh()
        self.save()

    def clear_all(self):
        self.links = []
        self.pending = []
        self.refresh()
        self.save()

    # ---------------------------------------------------------------- do fronty
    def send(self, all_=False, ids=None):
        if ids is not None:
            chosen = [self.by_id(c) for c in ids if self.by_id(c)]
        elif all_:
            chosen = list(self.links)
        else:
            chosen = [x for x in self.links if x["checked"]]
        if not chosen:
            return
        urls = [x["url"] for x in chosen]
        extras = {x["url"]: ({"_title": x["name"]} if x["name"] else {}) for x in chosen}
        ov = {"outdir": self.e_dir.text().strip(), "method": self.cb_method.currentText(),
              "mode": self.cb_mode.currentText(), "quality": self.cb_quality.currentText()}
        n = self.main.add_urls(urls, extras=extras, overrides=ov, start=self.tg_start.isChecked())
        sent = {x["id"] for x in chosen}
        self.links = [x for x in self.links if x["id"] not in sent]
        self.pending = [p for p in self.pending if p not in sent]
        self.refresh()
        self.save()
        if n:
            self.main.go(0)

    # ---------------------------------------------------------------- uložení
    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"next_id": self.next_id, "links": self.links}, f, ensure_ascii=False)
        except Exception:
            pass

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return
        self.links = d.get("links", [])
        self.next_id = max([d.get("next_id", 1)] + [x["id"] + 1 for x in self.links])
        for x in self.links:
            if x.get("status") in ("Ověřuji…",):
                x["status"] = "Čeká na ověření"
                self.pending.append(x["id"])
        QTimer.singleShot(500, self.pump)
