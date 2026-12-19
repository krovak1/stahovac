# -*- coding: utf-8 -*-
"""
Stránka „Statistika“: přehledové karty, živý graf rychlosti, sloupcový graf po dnech,
koláč podle zdrojů a poměr sdílení torrentů. Vše vykreslené vlastním malováním (bez dalších knihoven).
"""

import datetime
import math
import time

from PyQt6.QtCore import Qt, QRectF, QPointF, QTimer
from PyQt6.QtGui import QBrush, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                             QToolTip, QVBoxLayout, QWidget)

import stahovani as S
import vzhled as V

# ikona grafu do bočního panelu
V.ICONS.setdefault("chart", '<path d="M4 20h16"/><path d="M6 20v-8"/><path d="M11 20V5"/><path d="M16 20v-11"/>'
                            '<path d="M21 20v-5"/>')

DAYS_CZ = ["po", "út", "st", "čt", "pá", "so", "ne"]
STEPS = [64 << 10, 128 << 10, 256 << 10, 512 << 10, 1 << 20, 2 << 20, 5 << 20, 10 << 20, 20 << 20,
         50 << 20, 100 << 20, 200 << 20, 500 << 20, 1 << 30, 2 << 30, 5 << 30, 10 << 30, 20 << 30,
         50 << 30, 100 << 30, 200 << 30, 500 << 30, 1 << 40]


def hum(n, suffix=""):
    return (S.human(n) or "0 B") + suffix


def nice_max(v):
    """Nejbližší „hezká“ horní mez osy ≥ v."""
    v = max(float(v), 1.0) * 1.08
    for s in STEPS:
        if s >= v:
            return float(s)
    return float(STEPS[-1])


def smooth_path(pts):
    path = QPainterPath(pts[0])
    for a, b in zip(pts, pts[1:]):
        mx = (a.x() + b.x()) / 2
        path.cubicTo(QPointF(mx, a.y()), QPointF(mx, b.y()), b)
    return path


def with_alpha(color, a):
    c = QColor(color)
    c.setAlpha(a)
    return c


def donut_data(sources, top=6):
    """[(název, bajty, barva)] seřazeno sestupně, zbytek sloučen do „Ostatní“."""
    rows = sorted(((k, v[0], v[2]) for k, v in sources.items() if v[0] > 0), key=lambda x: -x[1])
    if len(rows) > top:
        rest = sum(r[1] for r in rows[top:])
        rows = rows[:top] + [("Ostatní", rest, "#7d8590")]
    return rows


# ------------------------------------------------------------------ grafy

class Chart(QWidget):
    def __init__(self, win, min_h=220):
        super().__init__()
        self.win = win
        self.setMinimumHeight(min_h)
        self.setMinimumWidth(260)

    def theme(self):
        return self.win.theme()

    def empty(self, p, text):
        t = self.theme()
        p.setPen(QColor(t["muted"]))
        p.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignCenter), text)


class LiveChart(Chart):
    """Rychlost stahování a odesílání za posledních 5 minut."""

    def paintEvent(self, _e):
        t = self.theme()
        st = getattr(self.win, "stats", None)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = 300
        data = list(st.hist)[-n:] if st else []
        data = [(0.0, 0.0)] * (n - len(data)) + data
        mx = nice_max(max(max(d for d, _u in data), max(u for _d, u in data)))
        p.setFont(self.font())
        fm = QFontMetrics(self.font())        # levý okraj podle nejdelšího popisku osy (jinak se ořízne)
        L = max(62, max(fm.horizontalAdvance(hum(mx * k / 4, "/s")) for k in range(1, 5)) + 14)
        R, T, B = 14, 10, 24
        w, h = self.width() - L - R, self.height() - T - B
        if w < 20 or h < 20:
            p.end()
            return
        # mřížka a popisky osy
        for i in range(5):
            y = T + h * i / 4
            p.setPen(QPen(QColor(t["border"]), 1, Qt.PenStyle.DashLine if 0 < i < 4 else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(L, y), QPointF(L + w, y))
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(0, y - 9, L - 8, 18), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       hum(mx * (4 - i) / 4, "/s") if i < 4 else "0")
        for frac, label in ((0, "před 5 min"), (0.5, "2:30"), (1, "teď")):
            x = L + w * frac
            al = (Qt.AlignmentFlag.AlignLeft if frac == 0 else
                  Qt.AlignmentFlag.AlignRight if frac == 1 else Qt.AlignmentFlag.AlignHCenter)
            rect = QRectF(x - (0 if frac == 0 else 80 if frac == 1 else 40), T + h + 4, 80, 16)
            p.drawText(rect, int(al | Qt.AlignmentFlag.AlignVCenter), label)
        # série
        for idx, key in ((1, "info"), (0, "ok")):
            pts = [QPointF(L + w * i / (n - 1), T + h - (d[idx] / mx) * h) for i, d in enumerate(data)]
            line = smooth_path(pts)
            area = QPainterPath(line)
            area.lineTo(L + w, T + h)
            area.lineTo(L, T + h)
            area.closeSubpath()
            g = QLinearGradient(0, T, 0, T + h)
            g.setColorAt(0, with_alpha(t[key], 110))
            g.setColorAt(1, with_alpha(t[key], 0))
            p.fillPath(area, QBrush(g))
            p.setPen(QPen(QColor(t[key]), 2.0))
            p.drawPath(line)
        # aktuální hodnoty (legenda vpravo nahoře)
        cur_dl, cur_ul = (st.cur_dl, st.cur_ul) if st else (0, 0)
        x = L + 8
        for key, txt in (("ok", f"↓ {hum(cur_dl, '/s')}"), ("info", f"↑ {hum(cur_ul, '/s')}")):
            p.setBrush(QColor(t[key]))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(x + 4, T + 14), 4, 4)
            p.setPen(QColor(t["text"]))
            wtxt = QFontMetrics(p.font()).horizontalAdvance(txt) + 6
            p.drawText(QRectF(x + 12, T + 4, wtxt + 10, 20), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), txt)
            x += wtxt + 34
        p.end()


class DaysChart(Chart):
    """Sloupce staženo / odesláno po dnech (7, 14 nebo 30 dní)."""

    def __init__(self, win):
        super().__init__(win, 230)
        self.n = 14
        self.bars = []
        self.setMouseTracking(True)

    def series(self):
        st = getattr(self.win, "stats", None)
        days = st.days if st else {}
        today = datetime.date.today()
        out = []
        for i in range(self.n - 1, -1, -1):
            d = today - datetime.timedelta(days=i)
            v = days.get(d.strftime("%Y-%m-%d"), [0.0, 0.0])
            out.append((d, v[0], v[1]))
        return out

    def paintEvent(self, _e):
        t = self.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        data = self.series()
        mx = nice_max(max([max(d, u) for _x, d, u in data] + [1]))
        fm = QFontMetrics(self.font())
        L = max(62, max(fm.horizontalAdvance(hum(mx * k / 4)) for k in range(1, 5)) + 14)
        R, T, B = 10, 10, 28
        w, h = self.width() - L - R, self.height() - T - B
        self.bars = []
        if w < 40 or h < 20:
            p.end()
            return
        for i in range(5):
            y = T + h * i / 4
            p.setPen(QPen(QColor(t["border"]), 1, Qt.PenStyle.DashLine if 0 < i < 4 else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(L, y), QPointF(L + w, y))
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(0, y - 9, L - 8, 18), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       hum(mx * (4 - i) / 4) if i < 4 else "0")
        slot = w / len(data)
        bw = max(3.0, min(22.0, slot * 0.34))
        step = 1 if len(data) <= 14 else 3
        for i, (d, dl, ul) in enumerate(data):
            cx = L + slot * (i + 0.5)
            for k, (val, key) in enumerate(((dl, "ok"), (ul, "info"))):
                x = cx - bw + k * bw
                bh = (val / mx) * h
                rect = QRectF(x + 0.5, T + h - bh, bw - 1, max(bh, 0))
                if bh > 0.5:
                    path = QPainterPath()
                    path.addRoundedRect(rect, min(4, bw / 2), min(4, bw / 2))
                    g = QLinearGradient(0, rect.top(), 0, rect.bottom())
                    g.setColorAt(0, QColor(t[key]))
                    g.setColorAt(1, with_alpha(t[key], 150))
                    p.fillPath(path, QBrush(g))
            self.bars.append((QRectF(cx - slot / 2, T, slot, h), d, dl, ul))
            if i % step == 0 or i == len(data) - 1:
                p.setPen(QColor(t["text"] if d == datetime.date.today() else t["muted"]))
                p.drawText(QRectF(cx - slot * step / 2, T + h + 4, slot * step, 20),
                           int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                           f"{DAYS_CZ[d.weekday()]} {d.day}.{d.month}." if len(data) <= 8 else f"{d.day}.{d.month}.")
        if not any(dl or ul for _d, dl, ul in data):
            self.empty(p, "Zatím žádná data – statistika se plní při stahování")
        p.end()

    def mouseMoveEvent(self, ev):
        pt = ev.position()
        for rect, d, dl, ul in self.bars:
            if rect.contains(pt):
                QToolTip.showText(ev.globalPosition().toPoint(),
                                  f"{DAYS_CZ[d.weekday()]} {d.day}.{d.month}.{d.year}\n"
                                  f"↓ staženo {hum(dl)}\n↑ odesláno {hum(ul)}", self)
                return
        QToolTip.hideText()


class DonutChart(Chart):
    """Podíl zdrojů na staženém objemu."""

    def paintEvent(self, _e):
        t = self.theme()
        st = getattr(self.win, "stats", None)
        rows = donut_data(st.sources) if st else []
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        total = sum(r[1] for r in rows)
        if total <= 0:
            self.empty(p, "Zatím žádná data")
            p.end()
            return
        size = min(self.height() - 20, self.width() * 0.46, 230)
        th = max(14.0, size * 0.17)
        ring = QRectF(12 + th / 2, (self.height() - size) / 2 + th / 2, size - th, size - th)
        angle = 90.0
        for name, val, col in rows:
            span = -360.0 * val / total
            gap = 2.0 if len(rows) > 1 else 0.0
            p.setPen(QPen(QColor(col), th, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(ring, int(angle * 16), int((span + gap if span < -gap else span) * 16))
            angle += span
        p.setPen(QColor(t["text"]))
        f = p.font()
        f.setPointSizeF(f.pointSizeF() + 4)
        f.setBold(True)
        p.setFont(f)
        cx = ring.center()
        p.drawText(QRectF(cx.x() - 70, cx.y() - 20, 140, 26), int(Qt.AlignmentFlag.AlignCenter), hum(total))
        f.setPointSizeF(f.pointSizeF() - 4)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(t["muted"]))
        p.drawText(QRectF(cx.x() - 70, cx.y() + 6, 140, 18), int(Qt.AlignmentFlag.AlignCenter), "staženo celkem")
        # legenda
        lx = 12 + size + 18
        row_h = 26
        y = max(8.0, (self.height() - row_h * len(rows)) / 2)
        for name, val, col in rows:
            p.setBrush(QColor(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(lx, y + 7, 12, 12), 3, 3)
            p.setPen(QColor(t["text"]))
            fm = QFontMetrics(p.font())
            wname = max(40, self.width() - lx - 150)
            p.drawText(QRectF(lx + 20, y, wname, row_h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       fm.elidedText(name, Qt.TextElideMode.ElideRight, int(wname)))
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(self.width() - 150, y, 142, row_h),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       f"{hum(val)} · {100 * val / total:.0f} %")
            y += row_h
        p.end()


class RatioChart(Chart):
    """Poměr sdílení jednotlivých torrentů."""
    ROW = 50

    def __init__(self, win):
        super().__init__(win, 120)
        self.rows = []

    def set_rows(self, rows):
        self.rows = rows
        self.setMinimumHeight(max(120, self.ROW * len(rows) + 8))
        self.update()

    def paintEvent(self, _e):
        t = self.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.rows:
            self.empty(p, "Žádné torrenty")
            p.end()
            return
        target = float(self.win.cfg.get("opts", {}).get("seed_ratio", 1.0) or 1.0)
        mx = max([r[1] for r in self.rows] + [target, 0.5]) * 1.1
        fm = QFontMetrics(p.font())
        y = 4
        for name, ratio, done, up in self.rows:
            w = self.width() - 16
            p.setPen(QColor(t["text"]))
            p.drawText(QRectF(8, y, w - 70, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       fm.elidedText(name, Qt.TextElideMode.ElideRight, int(w - 70)))
            col = t["ok"] if ratio >= target else t["info"]
            p.setPen(QColor(col))
            f = p.font()
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(8 + w - 64, y, 64, 18), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                       f"{ratio:.2f}")
            f.setBold(False)
            p.setFont(f)
            bar = QRectF(8, y + 22, w, 8)
            tr = QPainterPath()
            tr.addRoundedRect(bar, 4, 4)
            p.fillPath(tr, QColor(t["border"]))
            if ratio > 0:
                fill = QRectF(bar.left(), bar.top(), max(8.0, bar.width() * min(ratio / mx, 1.0)), bar.height())
                fp = QPainterPath()
                fp.addRoundedRect(fill, 4, 4)
                g = QLinearGradient(fill.topLeft(), fill.topRight())
                g.setColorAt(0, with_alpha(col, 160))
                g.setColorAt(1, QColor(col))
                p.fillPath(fp, QBrush(g))
            tx = bar.left() + bar.width() * min(target / mx, 1.0)       # značka cílového poměru
            p.setPen(QPen(QColor(t["muted"]), 1.5))
            p.drawLine(QPointF(tx, bar.top() - 3), QPointF(tx, bar.bottom() + 3))
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(8, y + 32, w, 16), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       f"↓ {hum(done)}   ↑ {hum(up)}")
            y += self.ROW
        p.end()


# ------------------------------------------------------------------ karty a stránka

class Kpi(QFrame):
    def __init__(self, title, big=True):
        super().__init__()
        self.setObjectName("card")
        self.big = big
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(2)
        self.t = QLabel(title.upper())
        self.t.setObjectName("section")
        self.v = QLabel("–")
        self.s = QLabel("")
        self.s.setObjectName("hint")
        self.s.setWordWrap(True)
        for w in (self.t, self.v, self.s):
            v.addWidget(w)

    def set(self, value, sub="", color=None, text="#fff"):
        size = 26 if self.big else 17
        self.v.setStyleSheet(f"font-size: {size}px; font-weight: 800; background: transparent;"
                             + (f" color: {color};" if color else ""))
        self.v.setText(value)
        self.s.setText(sub)
        self.s.setVisible(bool(sub))


class StatsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(14)
        top = QHBoxLayout()
        col, _s = win.page_header(outer, "Statistika", "Přehled přenesených dat, rychlosti a sdílení torrentů.")
        top.addLayout(col, 1)
        self.btn_reset = QPushButton("Vynulovat statistiky")
        self.btn_reset.clicked.connect(self.reset)
        top.addWidget(self.btn_reset, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        body = QVBoxLayout(wrap)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(14)
        scroll.setWidget(wrap)
        outer.addWidget(scroll, 1)

        # karty s čísly
        row = QHBoxLayout()
        row.setSpacing(12)
        self.k_dl, self.k_ul, self.k_ratio, self.k_speed = (Kpi("Staženo celkem"), Kpi("Odesláno celkem"),
                                                            Kpi("Poměr sdílení"), Kpi("Aktuální rychlost"))
        for k in (self.k_dl, self.k_ul, self.k_ratio, self.k_speed):
            row.addWidget(k, 1)
        body.addLayout(row)

        # živý graf + koláč
        self.live = LiveChart(win, 240)
        self.donut = DonutChart(win, 240)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.card("Rychlost v reálném čase", self.live), 3)
        row.addWidget(self.card("Odkud se stahuje", self.donut), 2)
        body.addLayout(row)

        # dny + poměr torrentů
        self.days = DaysChart(win)
        self.ratio = RatioChart(win)
        self.range_btns = []
        rb = QHBoxLayout()
        rb.setSpacing(4)
        for n, text in ((7, "7 dní"), (14, "14 dní"), (30, "30 dní")):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setChecked(n == 14)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, n=n: self.set_range(n))
            b._n = n
            self.range_btns.append(b)
            rb.addWidget(b)
        rbw = QWidget()
        rbw.setLayout(rb)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.card("Přenesená data po dnech", self.days, rbw), 3)
        row.addWidget(self.card("Poměr sdílení torrentů", self.ratio), 2)
        body.addLayout(row)

        # menší karty
        row = QHBoxLayout()
        row.setSpacing(12)
        self.chips = [Kpi(x, big=False) for x in ("Toto spuštění", "Doba běhu", "Maximální rychlost",
                                                  "Ve frontě", "Dokončeno")]
        for k in self.chips:
            row.addWidget(k, 1)
        body.addLayout(row)
        body.addStretch()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def card(self, title, widget, right=None):
        c = QFrame()
        c.setObjectName("card")
        v = QVBoxLayout(c)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(6)
        head = QHBoxLayout()
        t = QLabel(title)
        t.setStyleSheet("font-weight: 700; font-size: 15px; background: transparent;")
        head.addWidget(t, 1)
        if right is not None:
            head.addWidget(right)
        v.addLayout(head)
        v.addWidget(widget, 1)
        return c

    def set_range(self, n):
        self.days.n = n
        for b in self.range_btns:
            b.setChecked(b._n == n)
        self.refresh()

    def reset(self):
        if QMessageBox.question(self, "Statistika", "Vynulovat celkové statistiky přenosu (včetně historie po dnech)?") \
                == QMessageBox.StandardButton.Yes:
            self.win.stats.reset_total()
            self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start(1000)
        self.refresh()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def refresh(self):
        w = self.win
        st = getattr(w, "stats", None)
        if st is None:
            return
        t = w.theme()
        today = st.days.get(st.today(), [0.0, 0.0])
        since = time.strftime("%d.%m.%Y", time.localtime(st.since))
        self.k_dl.set(hum(st.total_dl), f"dnes {hum(today[0])} · od {since}", t["ok"])
        self.k_ul.set(hum(st.total_ul), f"dnes {hum(today[1])}", t["info"])
        r = st.total_ul / st.total_dl if st.total_dl > 0 else 0.0
        self.k_ratio.set(f"{r:.2f}" if st.total_dl > 0 else "–", "odesláno ÷ staženo", t["accent"])
        self.k_speed.set(f"↓ {hum(st.cur_dl, '/s')}", f"↑ {hum(st.cur_ul, '/s')}", t["text"])
        act = len(w.tasks)
        wait = sum(1 for it in w.items if it["status"] == "Čeká")
        done = sum(1 for it in w.items if it["status"] in ("Hotovo", "Seeduje"))
        seed = sum(1 for it in w.items if it["status"] == "Seeduje")
        err = sum(1 for it in w.items if it["status"] == "Chyba")
        dur = int(time.time() - st.sess_start)
        h, rem = divmod(dur, 3600)
        self.chips[0].set(f"↓ {hum(st.sess_dl)}  ↑ {hum(st.sess_ul)}", "", t["text"])
        self.chips[1].set(f"{h} h {rem // 60:02d} min" if h else f"{rem // 60} min {rem % 60:02d} s", "", t["text"])
        self.chips[2].set(f"↓ {hum(st.peak_dl, '/s')}", f"↑ {hum(st.peak_ul, '/s')}", t["text"])
        self.chips[3].set(f"{wait}", f"běží {act} · seeduje {seed}", t["text"])
        self.chips[4].set(f"{done}", f"chyby {err}" if err else "bez chyb", t["danger"] if err else t["text"])
        tors = [(it["title"] or it["url"], float(it["det"].get("ratio", 0) or 0),
                 it["det"].get("done", 0), it["det"].get("uploaded", 0))
                for it in w.items if (it.get("det") or {}).get("torrent")]
        tors.sort(key=lambda x: -x[1])
        self.ratio.set_rows(tors[:8])
        for b in self.range_btns:
            on = b.isChecked()
            b.setStyleSheet(f"QPushButton{{padding:4px 12px;border-radius:8px;font-weight:600;"
                            f"border:1px solid {t['accent'] if on else t['border']};"
                            f"background:{t['accent'] if on else 'transparent'};"
                            f"color:{'#ffffff' if on else t['muted']};}}")
        self.live.update()
        self.days.update()
        self.donut.update()
