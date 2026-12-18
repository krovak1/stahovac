# -*- coding: utf-8 -*-
"""
Statistiky přenosu, globální limity rychlosti a vypnutí počítače po dokončení stahování.

install(win)      – napojí na hlavní okno (limity, počítadla, tlačítko se součty)
after_finish(...) – po dokončení fronty případně spustí odpočet a vypnutí
show_dialog(win)  – okno se statistikami
"""

import os
import shutil
import subprocess
import sys
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                             QAbstractItemView, QMessageBox, QPushButton, QSpinBox, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

import fronta as F
import stahovani as S

COUNTDOWN = 60          # sekund do vypnutí počítače


# ------------------------------------------------------------------ pomocné

def fmt_ratio(dl, ul):
    return f"{ul / dl:.2f}" if dl > 0 else "–"


def fmt_dur(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h} h {m:02d} min" if h else (f"{m} min {s:02d} s" if m else f"{s} s")


def power_off():
    """Vypne počítač (Windows, macOS, Linux)."""
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["shutdown", "/s", "/t", "0"], **kw)
    elif sys.platform == "darwin":
        subprocess.Popen(["osascript", "-e", 'tell application "System Events" to shut down'])
    else:
        for cmd in (["systemctl", "poweroff"], ["loginctl", "poweroff"], ["shutdown", "-h", "now"],
                    ["poweroff"]):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd)
                return


# ------------------------------------------------------------------ ovládání limitu rychlosti

# kroky posuvníku (B/s); 0 = bez omezení
RATE_STEPS = [0, 100 << 10, 250 << 10, 500 << 10, 1 << 20, 2 << 20, 3 << 20, 5 << 20, 8 << 20,
              10 << 20, 20 << 20, 50 << 20, 100 << 20]


def rate_to_ui(b):
    """B/s → (hodnota, jednotka 'K' nebo 'M')."""
    b = int(b)
    if b <= 0:
        return 0, "K"
    if b >= 1 << 20 and b % (1 << 20) == 0:
        return min(99999, b >> 20), "M"
    return min(99999, max(1, round(b / 1024))), "K"


def ui_to_text(value, unit):
    return "" if value <= 0 else f"{value}{unit}"


def nearest_step(b):
    return min(range(len(RATE_STEPS)), key=lambda i: abs(RATE_STEPS[i] - b))


class RateEdit(QWidget):
    """Limit rychlosti: číslo se šipkami + jednotka (KB/s, MB/s). text() dává např. '5M' / '500K' / ''."""
    textChanged = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.spin = QSpinBox()
        self.spin.setRange(0, 99999)
        self.spin.setSpecialValueText("Bez omezení")
        self.spin.setFixedWidth(112)
        self.spin.setToolTip("Šipkami nebo číslem nastavte limit; 0 = bez omezení")
        self.unit = QComboBox()
        self.unit.addItem("KB/s", "K")
        self.unit.addItem("MB/s", "M")
        self.unit.setFixedWidth(84)
        lay.addWidget(self.spin)
        lay.addWidget(self.unit)
        self.spin.valueChanged.connect(self._changed)
        self.unit.currentIndexChanged.connect(self._changed)
        self._refresh_enabled()

    def bytes(self):
        return self.spin.value() * (1 << 20 if self.unit.currentData() == "M" else 1024)

    def text(self):
        return ui_to_text(self.spin.value(), self.unit.currentData())

    def _refresh_enabled(self):
        self.unit.setEnabled(self.spin.value() > 0)
        self.spin.setSingleStep(1 if self.unit.currentData() == "M" else 50)

    def setText(self, text):
        v, u = rate_to_ui(S.parse_rate(text))
        self._lock = True
        try:
            self.spin.setValue(v)
            self.unit.setCurrentIndex(1 if u == "M" else 0)
        finally:
            self._lock = False
        self._refresh_enabled()
        self.textChanged.emit(self.text())

    def _changed(self, *_):
        if self._lock:
            return
        self._refresh_enabled()
        self.textChanged.emit(self.text())


# ------------------------------------------------------------------ počítadla přenosu

class Stats:
    """Sčítá přenesená data (celkově, od spuštění, po dnech, podle zdroje) a drží živou historii rychlosti."""

    HIST = 300          # sekund historie pro živý graf

    def __init__(self, win):
        self.win = win
        d = win.cfg.get("stats") or {}
        self.total_dl = float(d.get("dl", 0) or 0)
        self.total_ul = float(d.get("ul", 0) or 0)
        self.since = float(d.get("since") or time.time())
        self.days = {k: [float(v[0]), float(v[1])] for k, v in (d.get("days") or {}).items()}
        self.sources = {k: [float(v[0]), float(v[1]), v[2]] for k, v in (d.get("sources") or {}).items()}
        self.sess_dl = self.sess_ul = 0.0
        self.sess_start = time.time()
        self.peak_dl = self.peak_ul = 0.0
        self.cur_dl = self.cur_ul = 0.0
        self.hist = []                      # [(↓ B/s, ↑ B/s)] po sekundách
        self._prev = {}
        self._last = time.monotonic()
        self.timer = QTimer(win)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.save()

    def save(self):
        self.win.cfg["stats"] = {"dl": self.total_dl, "ul": self.total_ul, "since": self.since,
                                 "days": self.days, "sources": self.sources}

    def reset_total(self):
        self.total_dl = self.total_ul = 0.0
        self.since = time.time()
        self.days, self.sources = {}, {}
        self.save()
        self.update_label()

    def today(self):
        return time.strftime("%Y-%m-%d")

    def tick(self):
        w = self.win
        now = time.monotonic()
        dt = min(max(now - self._last, 0.0), 5.0)
        self._last = now
        dl_s = ul_s = add_dl = add_ul = 0.0
        alive = set()
        for it in list(w.items):
            iid = it["id"]
            if iid not in w.tasks:
                continue
            alive.add(iid)
            det = it.get("det") or {}
            d_b = u_b = 0.0
            if det.get("torrent"):
                done, up = float(det.get("done", 0) or 0), float(det.get("uploaded", 0) or 0)
                dl_s += det.get("dl", 0) or 0
                ul_s += det.get("ul", 0) or 0
                prev = self._prev.get(iid)
                if prev is not None:
                    d_b = max(0.0, done - prev[0])
                    u_b = max(0.0, up - prev[1])
                self._prev[iid] = (done, up)
            elif it["status"] == "Stahuje":
                v = F.speed_val(it.get("speed", ""))
                dl_s += v
                d_b = v * dt
            if d_b or u_b:
                try:
                    lab, col = w.source_label(it)
                    lab = lab.split(" · ")[0]
                except Exception:
                    lab, col = "Ostatní", "#7d8590"
                s = self.sources.setdefault(lab, [0.0, 0.0, col])
                s[0] += d_b
                s[1] += u_b
                add_dl += d_b
                add_ul += u_b
        for k in list(self._prev):
            if k not in alive:
                del self._prev[k]
        self.cur_dl, self.cur_ul = dl_s, ul_s
        self.peak_dl, self.peak_ul = max(self.peak_dl, dl_s), max(self.peak_ul, ul_s)
        self.sess_dl += add_dl
        self.sess_ul += add_ul
        self.total_dl += add_dl
        self.total_ul += add_ul
        if add_dl or add_ul:
            day = self.days.setdefault(self.today(), [0.0, 0.0])
            day[0] += add_dl
            day[1] += add_ul
            if len(self.days) > 400:
                for k in sorted(self.days)[:-400]:
                    del self.days[k]
        self.hist.append((dl_s, ul_s))
        if len(self.hist) > self.HIST:
            del self.hist[:len(self.hist) - self.HIST]
        self.save()
        self.update_label()

    def update_label(self):
        b = getattr(self.win, "btn_totals", None)
        if b is not None:
            b.setText(f"Σ ↓ {S.human(self.total_dl) or '0 B'} · ↑ {S.human(self.total_ul) or '0 B'}"
                      f" · poměr {fmt_ratio(self.total_dl, self.total_ul)}")


# ------------------------------------------------------------------ napojení na okno

def _rate_ok(text):
    t = (text or "").strip()
    return not t or t == "0" or S.parse_rate(t) > 0


def install(win):
    win.shutdown_after = False
    win.stats = Stats(win)

    def n_dl():
        return sum(1 for i in list(win.tasks) if (win.by_id.get(i) or {}).get("status") != "Seeduje")

    def n_ul():
        return sum(1 for i in list(win.tasks)
                   if win.by_id.get(i) and win.source_kind(win.by_id[i]) == "torrent")

    S.LIMITS["n_dl"], S.LIMITS["n_ul"] = n_dl, n_ul

    def bind(edit, key, cfg_key=None):
        def changed(text):
            S.LIMITS[key] = text.strip() if _rate_ok(text) else ""
            edit.setStyleSheet("" if _rate_ok(text) else "border: 1px solid #f85149;")
            edit.setToolTip("" if _rate_ok(text) else "Neplatná hodnota – zadejte např. 500K nebo 5M (MiB/s)")
            if cfg_key:
                win.cfg[cfg_key] = text.strip()
        edit.textChanged.connect(changed)
        changed(edit.text())

    if win.cfg.get("limit_ul"):
        win.e_ul_rate.setText(win.cfg["limit_ul"])
    bind(win.e_rate, "dl")
    bind(win.e_ul_rate, "ul", "limit_ul")

    win.ch_seqtor.setChecked(bool(win.cfg.get("seq_torrents", False)))
    S.SEQ["pieces"] = bool(win.cfg.get("seq_pieces", False))
    win.stats.update_label()


def after_finish(win, was):
    """Voláno z MainWindow.finish(): po dokončení celé fronty případně vypnout počítač."""
    if not was or not getattr(win, "shutdown_after", False):
        return
    if win.tasks or any(it["status"] == "Čeká" for it in win.items) or not win.ok:
        return
    dlg = ShutdownDialog(win)
    win._shutdown_dlg = dlg
    # jednorázové: přepínač se vrátí do výchozího stavu (vypnuto)
    win._quiet_toggle = True
    win.act_shutdown.setChecked(False)
    win._quiet_toggle = False
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()


class ShutdownDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.left = COUNTDOWN
        self.setWindowTitle("Vypnutí počítače")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        t = QLabel("Stahování je dokončeno")
        t.setObjectName("title")
        v.addWidget(t)
        self.lbl = QLabel("")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        row = QHBoxLayout()
        row.addStretch()
        b = QPushButton("Zrušit vypnutí")
        b.setObjectName("primary")
        b.clicked.connect(self.cancel)
        row.addWidget(b)
        b = QPushButton("Vypnout hned")
        b.clicked.connect(self.go)
        row.addWidget(b)
        v.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.show_text()
        try:
            win.notify("Stahování dokončeno", f"Počítač se vypne za {COUNTDOWN} s")
        except Exception:
            pass

    def show_text(self):
        self.lbl.setText(f"Počítač se vypne za {self.left} s.\nStisknutím „Zrušit vypnutí“ ho nechte zapnutý.")

    def tick(self):
        self.left -= 1
        if self.left <= 0:
            self.go()
        else:
            self.show_text()

    def cancel(self):
        self.timer.stop()
        self.close()

    def go(self):
        self.timer.stop()
        try:
            self.win.save_all()
        except Exception:
            pass
        power_off()
        self.close()

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)


# ------------------------------------------------------------------ okno se statistikami

class StatsDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Statistiky přenosu")
        self.resize(760, 560)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        t = QLabel("Statistiky přenosu")
        t.setObjectName("title")
        v.addWidget(t)
        g = QGridLayout()
        g.setHorizontalSpacing(24)
        g.setVerticalSpacing(6)
        self.f = {}
        cols = [("TOTO SPUŠTĚNÍ", [("s_dl", "Staženo"), ("s_ul", "Odesláno"), ("s_ratio", "Poměr"),
                                   ("s_time", "Doba běhu"), ("s_peak", "Maximální rychlost")]),
                ("CELKOVĚ", [("t_dl", "Staženo"), ("t_ul", "Odesláno"), ("t_ratio", "Poměr"),
                              ("t_since", "Počítáno od")]),
                ("TEĎ", [("c_dl", "Stahování"), ("c_ul", "Odesílání"), ("c_act", "Aktivní"),
                         ("c_seed", "Seeduje"), ("c_wait", "Ve frontě")])]
        for ci, (title, keys) in enumerate(cols):
            h = QLabel(title)
            h.setObjectName("section")
            g.addWidget(h, 0, ci * 2, 1, 2)
            for ri, (key, label) in enumerate(keys, start=1):
                a = QLabel(label + ":")
                a.setObjectName("hint")
                val = QLabel("")
                val.setObjectName("stat")
                self.f[key] = val
                g.addWidget(a, ri, ci * 2)
                g.addWidget(val, ri, ci * 2 + 1)
        v.addLayout(g)
        h = QLabel("TORRENTY")
        h.setObjectName("section")
        v.addWidget(h)
        self.tb = QTableWidget(0, 5)
        self.tb.setHorizontalHeaderLabels(["Název", "Staženo", "Odesláno", "Poměr", "Stav"])
        self.tb.verticalHeader().setVisible(False)
        self.tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tb.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tb.setAlternatingRowColors(True)
        self.tb.setShowGrid(False)
        hh = self.tb.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.tb, 1)
        row = QHBoxLayout()
        b = QPushButton("Vynulovat celkové statistiky")
        b.clicked.connect(self.reset)
        row.addWidget(b)
        row.addStretch()
        b = QPushButton("Zavřít")
        b.setObjectName("primary")
        b.clicked.connect(self.close)
        row.addWidget(b)
        v.addLayout(row)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)
        self.refresh()

    def reset(self):
        if QMessageBox.question(self, "Statistiky", "Vynulovat celkové statistiky přenosu?") == \
                QMessageBox.StandardButton.Yes:
            self.win.stats.reset_total()
            self.refresh()

    def refresh(self):
        st, w, f = self.win.stats, self.win, self.f
        h = S.human
        f["s_dl"].setText(h(st.sess_dl) or "0 B")
        f["s_ul"].setText(h(st.sess_ul) or "0 B")
        f["s_ratio"].setText(fmt_ratio(st.sess_dl, st.sess_ul))
        f["s_time"].setText(fmt_dur(time.time() - st.sess_start))
        f["s_peak"].setText(f"↓ {h(st.peak_dl) or '0 B'}/s · ↑ {h(st.peak_ul) or '0 B'}/s")
        f["t_dl"].setText(h(st.total_dl) or "0 B")
        f["t_ul"].setText(h(st.total_ul) or "0 B")
        f["t_ratio"].setText(fmt_ratio(st.total_dl, st.total_ul))
        f["t_since"].setText(time.strftime("%d.%m.%Y", time.localtime(st.since)))
        f["c_dl"].setText(f"{h(st.cur_dl) or '0 B'}/s")
        f["c_ul"].setText(f"{h(st.cur_ul) or '0 B'}/s")
        f["c_act"].setText(str(len(w.tasks)))
        f["c_seed"].setText(str(sum(1 for it in w.items if it["status"] == "Seeduje")))
        f["c_wait"].setText(str(sum(1 for it in w.items if it["status"] == "Čeká")))
        tors = [it for it in w.items if (it.get("det") or {}).get("torrent")]
        self.tb.setRowCount(len(tors))
        for r, it in enumerate(tors):
            det = it["det"]
            done, up = det.get("done", 0), det.get("uploaded", 0)
            vals = [it["title"] or it["url"], h(done) or "0 B", h(up) or "0 B",
                    f"{det.get('ratio', 0):.2f}", F.SHOWN.get(it["status"], it["status"])]
            for c, val in enumerate(vals):
                ti = QTableWidgetItem(val)
                if c in (1, 2, 3):
                    ti.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tb.setItem(r, c, ti)

    def closeEvent(self, e):
        self.timer.stop()
        super().closeEvent(e)


def show_dialog(win):
    d = getattr(win, "_stats_dlg", None)
    if d is None or not d.isVisible():
        d = StatsDialog(win)
        win._stats_dlg = d
    d.show()
    d.raise_()
    d.activateWindow()
