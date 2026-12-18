# -*- coding: utf-8 -*-
"""
Okno stahování ve stylu qBittorrentu: model tabulky fronty, vykreslení průběhu,
panel filtrů, panel podrobností (Obecné / Trackery / Peery / Soubory),
okno výpisu a dialog „Otevřít URL“.
"""

import os
import re
import time
import urllib.parse

from PyQt6.QtCore import (Qt, QAbstractTableModel, QModelIndex, QMimeData, QSize, QRectF, QByteArray,
                          pyqtSignal, QTimer)
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QFont, QFontMetrics, QLinearGradient, QBrush
from PyQt6.QtWidgets import (QStyledItemDelegate, QStyle, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QPushButton, QButtonGroup, QFrame, QTabWidget, QTableWidget, QTableWidgetItem,
                             QHeaderView, QAbstractItemView, QTreeWidget, QTreeWidgetItem, QGridLayout,
                             QDialog, QPlainTextEdit, QFileDialog, QComboBox, QLineEdit, QScrollArea,
                             QApplication)

import stahovani as S
import torrenty as TT
from vzhled import icon_pixmap, icon, Toggle

ACTIVE = ("Zjišťuji…", "Stahuje", "Zpracovává", "Rozbaluje", "Hledám peery…", "Seeduje", "Čeká na kód")
DOWNLOADING = ("Zjišťuji…", "Stahuje", "Zpracovává", "Rozbaluje", "Hledám peery…", "Čeká na kód")
SHOWN = {"Čeká": "Ve frontě", "Hotovo": "Dokončeno", "Pozastaveno": "Zastaveno", "Hledám peery…": "Hledá peery"}

# stav → (ikona, barva-klíč)
STATE_ICON = {
    "Stahuje": ("down", "ok"), "Zjišťuji…": ("down", "info"), "Hledám peery…": ("down", "warn"),
    "Zpracovává": ("refresh", "info"), "Rozbaluje": ("box", "info"), "Seeduje": ("up", "info"),
    "Hotovo": ("checkc", "accent2"), "Čeká": ("clock", "muted"), "Pozastaveno": ("pause", "muted"),
    "Zastaveno": ("pause", "muted"), "Chyba": ("alert", "danger"), "Čeká na kód": ("key", "warn"),
}


def fmt_size(n):
    return S.human(n) if n else ""


def norm_size(s):
    """„28MiB“ → „28 MiB“ (aria2 píše bez mezery)."""
    import re
    return re.sub(r"([\d.])\s*([KMGT]?i?B)(/s)?$", r"\1 \2\3", s or "")


def mask_secret(url):
    """Skryje passkey a podobné klíče v adrese trackeru."""
    import re
    return re.sub(r"(?i)((?:passkey|authkey|torrent_pass|apikey|key|uid|pid|secret|token)=)[^&]+", r"\1•••", url)


def fmt_speed(n):
    return (S.human(n) + "/s") if n else ""


def fmt_time(sec):
    if sec is None or sec < 0:
        return "∞"
    sec = int(sec)
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    if d:
        return f"{d} d {h} h"
    if h:
        return f"{h} h {m} min"
    if m:
        return f"{m} min {s} s"
    return f"{s} s"


def speed_val(text):
    import re
    m = re.match(r"\s*([\d.]+)\s*([KMGT]?)i?B/s", text or "")
    if not m:
        return 0.0
    return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)]


def size_bytes(it):
    """Velikost položky v bajtech (pro řazení); -1 = neznámá."""
    det = it.get("det") or {}
    if det.get("total"):
        return float(det["total"])
    m = re.match(r"\s*~?\s*([\d.,]+)\s*([KMGT]?)i?B", it.get("size") or "")
    if not m:
        return -1.0
    return float(m.group(1).replace(",", ".")) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3,
                                                   "T": 1024 ** 4}[m.group(2)]


def eta_seconds(text):
    """Zbývající čas z textu ('1:02:03', '2:30', '1m30s') pro řazení; neznámý = velmi dlouhý."""
    t = (text or "").split(" · ")[0].strip()
    if re.fullmatch(r"\d+(:\d+){1,2}", t):
        sec = 0
        for p in t.split(":"):
            sec = sec * 60 + int(p)
        return float(sec)
    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", t) if t else None
    if m and any(m.groups()):
        d, h, mi, s = (int(x or 0) for x in m.groups())
        return float(((d * 24 + h) * 60 + mi) * 60 + s)
    return 1e12


# ================================================================== model fronty

class QueueModel(QAbstractTableModel):
    COLS = [("#", 40), ("Název", 320), ("Velikost", 84), ("Průběh", 140), ("Stav", 100), ("Seedy", 70),
            ("Peery", 70), ("Stahování", 92), ("Odesílání", 92), ("Zbývá", 76), ("Poměr", 58),
            ("Zdroj", 120), ("Přidáno", 120), ("Složka", 200)]
    C_NUM, C_NAME, C_SIZE, C_PROG, C_STATE, C_SEED, C_PEER, C_DL, C_UL, C_ETA, C_RATIO, C_SRC, C_ADDED, C_DIR = range(14)
    MIME = "application/x-stahovac-ids"
    SORT_LIVE = (C_SIZE, C_PROG, C_STATE, C_SEED, C_PEER, C_DL, C_UL, C_ETA, C_RATIO)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.rows = []          # seznam id v pořadí fronty (filtrovaný)
        self.sort_col = -1      # řazení podle sloupce (-1 = pořadí fronty)
        self.sort_desc = False

    # --- základ
    def set_rows(self, ids):
        self.beginResetModel()
        self.rows = self._sorted(list(ids))
        self.endResetModel()

    # --- řazení (jen zobrazení; pořadí fronty zůstává beze změny)
    def sort_key(self, iid, col):
        it = self.main.by_id.get(iid)
        if it is None:
            return 0
        det = it.get("det") or {}
        st = it["status"]
        tor = bool(det.get("torrent"))
        if col == self.C_NAME:
            return (it["title"] or urllib.parse.unquote(it["url"])).casefold()
        if col == self.C_SIZE:
            return size_bytes(it)
        if col == self.C_PROG:
            return 100.0 if st in ("Hotovo", "Seeduje") else float(it.get("pct") or 0.0)
        if col == self.C_STATE:
            return SHOWN.get(st, st).casefold()
        if col == self.C_SEED:
            return float(det.get("seeds", 0)) if tor else -1.0
        if col == self.C_PEER:
            return float(det.get("peers", 0)) if tor else -1.0
        if col == self.C_DL:
            return float(det.get("dl", 0)) if tor else (speed_val(it.get("speed")) if st == "Stahuje" else 0.0)
        if col == self.C_UL:
            return float(det.get("ul", 0)) if tor else 0.0
        if col == self.C_ETA:
            return eta_seconds(it.get("eta")) if st == "Stahuje" else 1e13
        if col == self.C_RATIO:
            return float(det.get("ratio", 0)) if tor else -1.0
        if col == self.C_SRC:
            return self.main.source_label(it)[0].casefold()
        if col == self.C_ADDED:
            return float(it.get("added") or 0)
        if col == self.C_DIR:
            return (it["opts"].get("outdir", "") or "").casefold()
        return 0

    def _sorted(self, ids):
        """ids = id v pořadí fronty → seřazené podle zvoleného sloupce."""
        col = self.sort_col
        if col < 0 or col == self.C_NUM:
            return ids[::-1] if col == self.C_NUM and self.sort_desc else ids
        return sorted(ids, key=lambda i: self.sort_key(i, col), reverse=self.sort_desc)

    def _relayout(self, new):
        if new == self.rows:
            return
        if set(new) != set(self.rows):
            self.set_rows(new)
            return
        self.layoutAboutToBeChanged.emit()
        old = self.rows
        pos = {iid: i for i, iid in enumerate(new)}
        persistent = self.persistentIndexList()
        self.rows = new
        fresh = [self.index(pos[old[p.row()]], p.column())
                 if 0 <= p.row() < len(old) and old[p.row()] in pos else QModelIndex() for p in persistent]
        self.changePersistentIndexList(persistent, fresh)
        self.layoutChanged.emit()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        """Volá hlavička tabulky při kliknutí (třetí kliknutí řazení zruší)."""
        self.sort_col = column if 0 <= column < len(self.COLS) else -1
        self.sort_desc = order == Qt.SortOrder.DescendingOrder
        self._relayout(self._sorted(self.main.visible_ids()))

    def resort_live(self):
        """Průběžné přeřazení podle měnících se hodnot (průběh, rychlost…)."""
        if self.sort_col in self.SORT_LIVE and self.rows:
            have = set(self.rows)
            self._relayout(self._sorted([it["id"] for it in self.main.items if it["id"] in have]))

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.COLS)

    def headerData(self, section, orient, role=Qt.ItemDataRole.DisplayRole):
        if orient == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.COLS[section][0]
        if orient == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.TextAlignmentRole:
            if section in (self.C_SIZE, self.C_SEED, self.C_PEER, self.C_DL, self.C_UL, self.C_RATIO, self.C_NUM):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def item(self, row):
        if 0 <= row < len(self.rows):
            return self.main.by_id.get(self.rows[row])
        return None

    def row_of(self, iid):
        try:
            return self.rows.index(iid)
        except ValueError:
            return -1

    def refresh_row(self, iid):
        r = self.row_of(iid)
        if r >= 0:
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(self.COLS) - 1))

    def refresh_all(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.COLS) - 1))

    # --- data
    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        it = self.item(idx.row())
        if it is None:
            return None
        c = idx.column()
        t = self.main.theme()
        st = it["status"]
        det = it.get("det") or {}
        if role == Qt.ItemDataRole.DisplayRole:
            if c == self.C_NUM:
                return str(self.main.queue_pos(it["id"]))
            if c == self.C_NAME:
                return it["title"] or urllib.parse.unquote(it["url"])
            if c == self.C_SIZE:
                return fmt_size(det.get("total")) or norm_size(it.get("size", ""))
            if c == self.C_STATE:
                return SHOWN.get(st, st)
            if c == self.C_SEED:
                if det.get("torrent"):
                    sw = det.get("swarm_seeds")
                    return f"{det.get('seeds', 0)} ({sw if sw is not None else '?'})"
                return ""
            if c == self.C_PEER:
                if det.get("torrent"):
                    sw = det.get("swarm_peers")
                    return f"{det.get('peers', 0)} ({sw if sw is not None else '?'})"
                return ""
            if c == self.C_DL:
                if st not in ACTIVE:
                    return ""
                return fmt_speed(det.get("dl")) if det.get("torrent") else (
                    norm_size(it.get("speed", "")) if st == "Stahuje" else "")
            if c == self.C_UL:
                return fmt_speed(det.get("ul")) if det.get("torrent") and st in ACTIVE else ""
            if c == self.C_ETA:
                if st == "Stahuje":
                    e = (it.get("eta", "") or "").split(" · ")[0]
                    return e if e and not e.startswith(("spojení", "poměr")) else ("∞" if det.get("torrent") else "")
                return ""
            if c == self.C_RATIO:
                return f"{det['ratio']:.2f}" if det.get("torrent") else ""
            if c == self.C_SRC:
                return self.main.source_label(it)[0]
            if c == self.C_ADDED:
                ts = it.get("added")
                return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts)) if ts else ""
            if c == self.C_DIR:
                return it["opts"].get("outdir", "")
            return None
        if role == Qt.ItemDataRole.DecorationRole and c == self.C_NAME:
            ic, col = STATE_ICON.get(st, ("clock", "muted"))
            return icon_pixmap(ic, t[col], 16, 2.0)
        if role == Qt.ItemDataRole.ForegroundRole:
            if st == "Chyba" and c in (self.C_NAME, self.C_STATE):
                return QColor(t["danger"])
            if c == self.C_STATE:
                return QColor(self.main.status_color(st))
            if c == self.C_SRC:
                return QColor(self.main.source_label(it)[1])
            if c in (self.C_NUM, self.C_ADDED, self.C_DIR):
                return QColor(t["muted"])
            if c == self.C_DL and st in ACTIVE:
                return QColor(t["ok"])
            if c == self.C_UL:
                return QColor(t["info"])
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if c in (self.C_SIZE, self.C_SEED, self.C_PEER, self.C_DL, self.C_UL, self.C_RATIO, self.C_NUM, self.C_ETA):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self.main.tooltip(it)
        if role == Qt.ItemDataRole.FontRole and c == self.C_NAME and st in ACTIVE:
            f = QFont(self.main.font())
            f.setWeight(QFont.Weight.DemiBold)
            return f
        if role == Qt.ItemDataRole.UserRole:
            return it["id"]
        return None

    # --- přetahování (změna pořadí)
    def flags(self, idx):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled
        if not idx.isValid():
            f |= Qt.ItemFlag.ItemIsDropEnabled
        return f

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return [self.MIME]

    def mimeData(self, indexes):
        ids = []
        for i in indexes:
            iid = self.rows[i.row()]
            if iid not in ids:
                ids.append(iid)
        md = QMimeData()
        md.setData(self.MIME, QByteArray(",".join(map(str, ids)).encode()))
        return md

    def canDropMimeData(self, data, action, row, column, parent):
        return data.hasFormat(self.MIME) and self.sort_col < 0       # při řazení se pořadí fronty nemění

    def dropMimeData(self, data, action, row, column, parent):
        if not data.hasFormat(self.MIME):
            return False
        ids = [int(x) for x in bytes(data.data(self.MIME)).decode().split(",") if x]
        if parent.isValid():
            row = parent.row()
        target = self.rows[row] if 0 <= row < len(self.rows) else None
        self.main.move_ids_before(ids, target)
        return False          # pořadí už je přeuspořádané – nic nemazat


class ProgressDelegate(QStyledItemDelegate):
    """Průběh v tabulce: zaoblený pruh s procenty."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main

    def paint(self, p, opt, idx):
        it = idx.model().item(idx.row())
        if not it:
            return
        t = self.main.theme()
        self.initStyleOption(opt, idx)
        style = opt.widget.style() if opt.widget else QApplication.style()
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, p, opt.widget)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(opt.rect).adjusted(6, 0, -8, 0)
        st = it["status"]
        pct = 100.0 if st in ("Hotovo", "Seeduje") else max(0.0, min(100.0, it.get("pct", 0.0)))
        bar = QRectF(r.left(), r.center().y() - 3.5, r.width() - 50, 7)
        tr = QPainterPath()
        tr.addRoundedRect(bar, 3.5, 3.5)
        p.fillPath(tr, QColor(t["surface2"] if not t["dark"] else t["border"]))
        if pct > 0:
            fill = QRectF(bar.left(), bar.top(), max(7.0, bar.width() * pct / 100), bar.height())
            fp = QPainterPath()
            fp.addRoundedRect(fill, 3.5, 3.5)
            if st == "Chyba":
                p.fillPath(fp, QColor(t["danger"]))
            elif st in ("Pozastaveno", "Zastaveno", "Čeká"):
                p.fillPath(fp, QColor(t["muted"]))
            elif st == "Hotovo":
                p.fillPath(fp, QColor(t["accent2"]))
            elif st == "Seeduje":
                p.fillPath(fp, QColor(t["info"]))
            else:
                g = QLinearGradient(fill.topLeft(), fill.topRight())
                g.setColorAt(0, QColor(t["accent"]))
                g.setColorAt(1, QColor(t["accent2"]))
                p.fillPath(fp, QBrush(g))
        p.setPen(QColor(t["text"] if st != "Chyba" else t["danger"]))
        f = QFont(opt.font)
        f.setPointSizeF(max(7.5, f.pointSizeF() - 0.5))
        p.setFont(f)
        p.drawText(QRectF(bar.right() + 4, r.top(), 46, r.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), f"{pct:.1f} %")
        p.restore()


# ================================================================== panel filtrů

class FilterPanel(QFrame):
    changed = pyqtSignal()
    STATES = [("all", "Vše", "layers", "accent"), ("down", "Stahuje", "down", "ok"),
              ("seed", "Seeduje", "up", "info"), ("done", "Dokončené", "checkc", "accent2"),
              ("queued", "Ve frontě", "clock", "muted"), ("running", "Běží", "play", "ok"),
              ("stopped", "Zastavené", "pause", "muted"), ("active", "Aktivní", "bolt", "warn"),
              ("inactive", "Neaktivní", "clock", "muted"), ("error", "Chyby", "alert", "danger")]
    SOURCES = [("any", "Vše", "layers"), ("video", "Videa", "video"), ("file", "Soubory", "file"),
               ("torrent", "Torrenty", "magnet"), ("hoster", "Hostingy", "box"), ("cloud", "Úložiště", "cloud")]

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setObjectName("panel")
        self.setFixedWidth(196)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 10, 8, 10)
        v.setSpacing(1)
        self.state, self.source = "all", "any"
        self.btns = {}

        def head(text):
            lb = QLabel(text)
            lb.setObjectName("section")
            lb.setContentsMargins(8, 6, 0, 4)
            v.addWidget(lb)
        head("STAV")
        g1 = QButtonGroup(self)
        for key, text, ic, col in self.STATES:
            b = QPushButton(text)
            b.setObjectName("filter")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b._meta = (text, ic, col)
            b.clicked.connect(lambda _c, k=key: self.set_state(k))
            g1.addButton(b)
            self.btns[("s", key)] = b
            v.addWidget(b)
        v.addSpacing(10)
        head("ZDROJ")
        g2 = QButtonGroup(self)
        for key, text, ic in self.SOURCES:
            b = QPushButton(text)
            b.setObjectName("filter")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b._meta = (text, ic, "accent")
            b.clicked.connect(lambda _c, k=key: self.set_source(k))
            g2.addButton(b)
            self.btns[("z", key)] = b
            v.addWidget(b)
        v.addStretch()
        self.btns[("s", "all")].setChecked(True)
        self.btns[("z", "any")].setChecked(True)
        self.recolor()

    def recolor(self):
        t = self.main.theme()
        for (_k, _key), b in self.btns.items():
            _text, ic, col = b._meta
            b.setIcon(icon(ic, t[col], 16))

    def set_state(self, k):
        self.state = k
        self.changed.emit()

    def set_source(self, k):
        self.source = k
        self.changed.emit()

    def match_state(self, it, key=None):
        key = key or self.state
        st = it["status"]
        det = it.get("det") or {}
        if key == "all":
            return True
        if key == "down":
            return st in DOWNLOADING
        if key == "seed":
            return st == "Seeduje"
        if key == "done":
            return st in ("Hotovo", "Seeduje")
        if key == "queued":
            return st == "Čeká"
        if key == "running":
            return st in ACTIVE
        if key == "stopped":
            return st in ("Pozastaveno", "Zastaveno")
        if key == "active":
            return st in ACTIVE and (speed_val(it.get("speed")) > 0 or det.get("dl") or det.get("ul"))
        if key == "inactive":
            return not (st in ACTIVE and (speed_val(it.get("speed")) > 0 or det.get("dl") or det.get("ul")))
        if key == "error":
            return st == "Chyba"
        return True

    def match_source(self, it, key=None):
        key = key or self.source
        return key == "any" or self.main.source_kind(it) == key

    def match(self, it):
        return self.match_state(it) and self.match_source(it)

    def update_counts(self, items):
        for key, text, _ic, _c in self.STATES:
            n = sum(1 for it in items if self.match_state(it, key))
            self.btns[("s", key)].setText(f"{text} ({n})")
        for key, text, _ic in self.SOURCES:
            n = sum(1 for it in items if self.match_source(it, key))
            self.btns[("z", key)].setText(f"{text} ({n})")


# ================================================================== panel podrobností

class PiecesBar(QWidget):
    """Pruh kusů torrentu (jako v qBittorrentu)."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.bits = []
        self.pct = 0.0
        self.setFixedHeight(16)

    def set_data(self, bits, pct):
        self.bits, self.pct = bits, pct
        self.update()

    def paintEvent(self, _e):
        t = self.main.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 5, 5)
        p.fillPath(path, QColor(t["surface2"] if not t["dark"] else t["border"]))
        p.setClipPath(path)
        col = QColor(t["accent"])
        if self.bits:
            n = len(self.bits)
            w = r.width() / n
            i = 0
            while i < n:
                if self.bits[i]:
                    j = i
                    while j < n and self.bits[j]:
                        j += 1
                    p.fillRect(QRectF(r.left() + i * w, r.top(), (j - i) * w + 0.6, r.height()), col)
                    i = j
                else:
                    i += 1
        elif self.pct:
            p.fillRect(QRectF(r.left(), r.top(), r.width() * self.pct / 100, r.height()), col)
        p.end()


class DetailsPanel(QTabWidget):
    files_changed = pyqtSignal(int, list)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.iid = None
        self.setDocumentMode(False)
        self.addTab(self.build_general(), "Obecné")
        self.tr_tab = self.make_table(["Tracker", "Stav", "Seedy", "Peery", "Zpráva"], [360, 110, 70, 70, 260])
        self.addTab(self.tr_tab, "Trackery")
        self.peer_tab = self.make_table(["IP adresa", "Port", "Klient", "Průběh", "Stahování", "Odesílání", "Typ"],
                                        [150, 60, 170, 80, 100, 100, 70])
        self.addTab(self.peer_tab, "Peery")
        self.addTab(self.build_files(), "Soubory")
        self.set_item(None)

    def make_table(self, cols, widths):
        tb = QTableWidget(0, len(cols))
        tb.setHorizontalHeaderLabels(cols)
        tb.verticalHeader().setVisible(False)
        tb.verticalHeader().setDefaultSectionSize(26)
        tb.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tb.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tb.setAlternatingRowColors(True)
        tb.setShowGrid(False)
        tb.horizontalHeader().setStretchLastSection(True)
        for i, w in enumerate(widths):
            tb.setColumnWidth(i, w)
        return tb

    # --- Obecné
    def build_general(self):
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 4, 4)
        v.setSpacing(10)
        row = QHBoxLayout()
        self.lbl_prog_t = QLabel("Průběh:")
        self.lbl_prog_t.setObjectName("hint")
        row.addWidget(self.lbl_prog_t)
        self.pieces = PiecesBar(self.main)
        row.addWidget(self.pieces, 1)
        self.lbl_pct = QLabel("")
        self.lbl_pct.setObjectName("stat")
        self.lbl_pct.setMinimumWidth(60)
        self.lbl_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.lbl_pct)
        v.addLayout(row)
        cols = QHBoxLayout()
        cols.setSpacing(28)
        self.fields = {}

        def block(title, keys):
            b = QVBoxLayout()
            h = QLabel(title)
            h.setObjectName("section")
            b.addWidget(h)
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(5)
            for i, (key, label) in enumerate(keys):
                a = QLabel(label + ":")
                a.setObjectName("hint")
                val = QLabel("")
                val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                val.setWordWrap(key in ("path", "url", "hash", "comment", "error"))
                self.fields[key] = val
                g.addWidget(a, i, 0, Qt.AlignmentFlag.AlignTop)
                g.addWidget(val, i, 1)
            g.setColumnStretch(1, 1)
            b.addLayout(g)
            b.addStretch()
            return b
        cols.addLayout(block("PŘENOS", [("elapsed", "Uplynulý čas"), ("eta", "Zbývá"), ("conn", "Spojení"),
                                        ("downloaded", "Staženo"), ("uploaded", "Odesláno"), ("ratio", "Poměr")]), 1)
        cols.addLayout(block("RYCHLOST A ROJ", [("dl", "Stahování"), ("ul", "Odesílání"), ("seeds", "Seedy"),
                                                ("peers", "Peery"), ("state", "Stav"), ("source", "Zdroj")]), 1)
        cols.addLayout(block("INFORMACE", [("size", "Velikost"), ("piecesinfo", "Kusy"), ("path", "Uloženo do"),
                                           ("hash", "Info hash"), ("url", "Odkaz"), ("added", "Přidáno"),
                                           ("comment", "Komentář"), ("error", "Chyba")]), 2)
        v.addLayout(cols)
        v.addStretch()
        sc.setWidget(w)
        return sc

    # --- Soubory
    def build_files(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(6)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["Název", "Velikost", "Průběh", "Stahovat"])
        self.files.setRootIsDecorated(False)
        self.files.setAlternatingRowColors(True)
        self.files.setColumnWidth(0, 460)
        self.files.setColumnWidth(1, 100)
        self.files.setColumnWidth(2, 90)
        self.files.itemChanged.connect(self.file_toggled)
        v.addWidget(self.files, 1)
        row = QHBoxLayout()
        self.files_hint = QLabel("")
        self.files_hint.setObjectName("hint")
        row.addWidget(self.files_hint, 1)
        self.btn_all = QPushButton("Vybrat vše")
        self.btn_all.clicked.connect(lambda: self.check_all(True))
        row.addWidget(self.btn_all)
        self.btn_apply = QPushButton("Použít výběr")
        self.btn_apply.setObjectName("primary")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.apply_files)
        row.addWidget(self.btn_apply)
        v.addLayout(row)
        return w

    def file_toggled(self, _it, col):
        if col == 0:
            self.btn_apply.setEnabled(True)

    def check_all(self, on):
        self.files.blockSignals(True)
        for i in range(self.files.topLevelItemCount()):
            self.files.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.files.blockSignals(False)
        self.btn_apply.setEnabled(True)

    def apply_files(self):
        sel = []
        for i in range(self.files.topLevelItemCount()):
            it = self.files.topLevelItem(i)
            if it.checkState(0) == Qt.CheckState.Checked:
                sel.append(it.data(0, Qt.ItemDataRole.UserRole))
        if not sel:
            self.files_hint.setText("Vyberte alespoň jeden soubor.")
            return
        self.btn_apply.setEnabled(False)
        self.files_changed.emit(self.iid, sel)

    # --- naplnění
    def set_item(self, iid):
        changed = iid != self.iid
        self.iid = iid
        it = self.main.by_id.get(iid) if iid is not None else None
        det = (it or {}).get("det") or {}
        tor = bool(det.get("torrent")) or (it is not None and self.main.source_kind(it) == "torrent")
        self.setTabEnabled(1, tor)
        self.setTabEnabled(2, tor)
        self.setTabEnabled(3, tor)
        if not tor and self.currentIndex() in (1, 2, 3):
            self.setCurrentIndex(0)
        self.fill_general(it, det)
        if self.currentIndex() == 1 or changed:
            self.fill_trackers(det)
        if self.currentIndex() == 2 or changed:
            self.fill_peers(det)
        if changed or not self.btn_apply.isEnabled():
            self.fill_files(it, det)

    def fill_general(self, it, det):
        f = self.fields
        if not it:
            for v in f.values():
                v.setText("")
            self.pieces.set_data([], 0)
            self.lbl_pct.setText("")
            return
        t = self.main.theme()
        st = it["status"]
        pct = 100.0 if st in ("Hotovo", "Seeduje") else it.get("pct", 0.0)
        self.lbl_pct.setText(f"{pct:.1f} %")
        if det.get("torrent"):
            n = det.get("pieces", 0)
            self.pieces.set_data(TT.bitfield_bits(det.get("bitfield"), n), pct)
            have = TT.bitfield_count(det.get("bitfield"), n)
            f["piecesinfo"].setText(f"{n} × {S.human(det.get('piece_len', 0))} (máte {have})" if n else "")
            f["elapsed"].setText(fmt_time(det.get("elapsed", 0)))
            dl = det.get("dl", 0)
            remain = det.get("total", 0) - det.get("done", 0)
            f["eta"].setText("" if st not in DOWNLOADING else (fmt_time(remain / dl) if dl else "∞"))
            f["conn"].setText(str(det.get("seeds", 0) + det.get("peers", 0)))
            f["downloaded"].setText(S.human(det.get("done", 0)))
            f["uploaded"].setText(S.human(det.get("uploaded", 0)))
            f["ratio"].setText(f"{det.get('ratio', 0):.2f}")
            f["dl"].setText(fmt_speed(dl) or "0 B/s")
            f["ul"].setText(fmt_speed(det.get("ul")) or "0 B/s")
            sw, pw = det.get("swarm_seeds"), det.get("swarm_peers")
            f["seeds"].setText(f"{det.get('seeds', 0)} (celkem {sw if sw is not None else '?'})")
            f["peers"].setText(f"{det.get('peers', 0)} (celkem {pw if pw is not None else '?'})")
            f["size"].setText(S.human(det.get("total", 0)) + (" · privátní" if det.get("private") else ""))
            f["hash"].setText(det.get("infohash", ""))
            f["comment"].setText(det.get("comment", ""))
        else:
            self.pieces.set_data([], pct)
            f["piecesinfo"].setText("")
            f["elapsed"].setText("")
            f["eta"].setText(it.get("eta", "") if st == "Stahuje" else "")
            f["conn"].setText("")
            f["downloaded"].setText("")
            f["uploaded"].setText("")
            f["ratio"].setText("")
            f["dl"].setText(it.get("speed", "") if st == "Stahuje" else "")
            f["ul"].setText("")
            f["seeds"].setText("")
            f["peers"].setText("")
            f["size"].setText(it.get("size", ""))
            f["hash"].setText("")
            f["comment"].setText("")
        f["state"].setText(SHOWN.get(st, st))
        f["state"].setStyleSheet(f"color: {self.main.status_color(st)}; font-weight: 600;")
        lab, col = self.main.source_label(it)
        f["source"].setText(lab)
        f["source"].setStyleSheet(f"color: {col}; font-weight: 600;")
        f["path"].setText(it.get("path") or it["opts"].get("outdir", ""))
        u = mask_secret(it["url"])
        f["url"].setText(u if len(u) < 300 else u[:300] + "…")
        ts = it.get("added")
        f["added"].setText(time.strftime("%d.%m.%Y %H:%M", time.localtime(ts)) if ts else "")
        err = it.get("msg", "") if st == "Chyba" else ""
        f["error"].setText(err)
        f["error"].setStyleSheet(f"color: {t['danger']};")

    def fill_trackers(self, det):
        tb = self.tr_tab
        rows = det.get("trackers") or []
        tb.setRowCount(len(rows))
        t = self.main.theme()
        for r, x in enumerate(rows):
            vals = [mask_secret(x.get("url", "")), x.get("status") or "Nezjištěno",
                    "" if x.get("seeds") is None else str(x["seeds"]),
                    "" if x.get("peers") is None else str(x["peers"]), x.get("msg", "")]
            for c, v in enumerate(vals):
                ti = QTableWidgetItem(v)
                if c == 1:
                    ti.setForeground(QColor(t["ok"] if v == "Funguje" else (t["danger"] if v == "Chyba" else t["muted"])))
                tb.setItem(r, c, ti)

    def fill_peers(self, det):
        tb = self.peer_tab
        rows = det.get("peer_list") or []
        tb.setRowCount(len(rows))
        t = self.main.theme()
        for r, x in enumerate(rows):
            vals = [x.get("ip", ""), str(x.get("port", "")), x.get("client", ""), f"{x.get('progress', 0):.0f} %",
                    fmt_speed(x.get("dl")), fmt_speed(x.get("ul")), "seed" if x.get("seeder") else "peer"]
            for c, v in enumerate(vals):
                ti = QTableWidgetItem(v)
                if c == 4 and v:
                    ti.setForeground(QColor(t["ok"]))
                if c == 5 and v:
                    ti.setForeground(QColor(t["info"]))
                tb.setItem(r, c, ti)

    def fill_files(self, it, det):
        self.files.blockSignals(True)
        self.files.clear()
        files = det.get("files") or []
        base = det.get("dir", "")
        sel = set((it or {}).get("extra", {}).get("select") or [])
        for f in files:
            name = f["path"]
            if base and name.startswith(base):
                name = name[len(base):].lstrip("/\\")
            ti = QTreeWidgetItem([name or "(metadata)", S.human(f["length"]),
                                  f"{(f['done'] * 100 / f['length']) if f['length'] else 0:.0f} %",
                                  "ano" if f["selected"] else "ne"])
            ti.setData(0, Qt.ItemDataRole.UserRole, f["index"])
            on = f["selected"] if not sel else f["index"] in sel
            ti.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            ti.setTextAlignment(1, Qt.AlignmentFlag.AlignRight)
            ti.setTextAlignment(2, Qt.AlignmentFlag.AlignRight)
            self.files.addTopLevelItem(ti)
        self.files.blockSignals(False)
        if files:
            self.files_hint.setText(f"{len(files)} souborů · odškrtnuté soubory se nebudou stahovat")
        else:
            self.files_hint.setText("Seznam souborů se zobrazí po spuštění torrentu.")
        self.btn_apply.setEnabled(False)


# ================================================================== okno výpisu

class LogWindow(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle("Výpis stahování")
        self.resize(900, 520)
        v = QVBoxLayout(self)
        t = QLabel("Výpis stahování")
        t.setObjectName("title")
        v.addWidget(t)
        h = QLabel("Podrobný výstup programů yt-dlp, aria2c a rclone – hodí se při hledání chyb.")
        h.setObjectName("hint")
        v.addWidget(h)
        self.box = QPlainTextEdit()
        self.box.setObjectName("log")
        self.box.setReadOnly(True)
        self.box.setMaximumBlockCount(8000)
        v.addWidget(self.box, 1)
        row = QHBoxLayout()
        for text, fn in (("Vymazat", self.box.clear), ("Kopírovat vše", self.copy), ("Uložit…", self.save)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch()
        b = QPushButton("Zavřít")
        b.clicked.connect(self.hide)
        row.addWidget(b)
        v.addLayout(row)

    def append(self, text):
        self.box.moveCursor(self.box.textCursor().MoveOperation.End)
        self.box.insertPlainText(text)
        self.box.ensureCursorVisible()

    def copy(self):
        QApplication.clipboard().setText(self.box.toPlainText())

    def save(self):
        f, _ = QFileDialog.getSaveFileName(self, "Uložit výpis", "stahovac-vypis.txt", "Text (*.txt)")
        if f:
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(self.box.toPlainText())


# ================================================================== dialog Otevřít URL

class AddUrlDialog(QDialog):
    def __init__(self, main, text=""):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Přidat odkazy")
        self.resize(720, 470)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        t = QLabel("Přidat odkazy")
        t.setObjectName("title")
        v.addWidget(t)
        h = QLabel("Každý odkaz na nový řádek – videa, soubory, hostingy, magnet odkazy i .torrent.")
        h.setObjectName("hint")
        v.addWidget(h)
        self.edit = QPlainTextEdit(text)
        self.edit.setPlaceholderText("https://…\nmagnet:?xt=…")
        v.addWidget(self.edit, 1)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        o = main.current_opts()
        self.e_dir = QLineEdit(o["outdir"])
        b = QPushButton("Vybrat…")
        b.clicked.connect(self.pick)
        g.addWidget(QLabel("Uložit do"), 0, 0)
        g.addWidget(self.e_dir, 0, 1, 1, 3)
        g.addWidget(b, 0, 4)
        METHODS, MODES, QUALITIES = main.lists
        self.cb_method = QComboBox()
        self.cb_method.addItems(METHODS)
        self.cb_method.setCurrentText(o["method"])
        self.cb_mode = QComboBox()
        self.cb_mode.addItems(MODES)
        self.cb_mode.setCurrentText(o["mode"])
        self.cb_quality = QComboBox()
        self.cb_quality.addItems(QUALITIES)
        self.cb_quality.setCurrentText(o["quality"])
        g.addWidget(QLabel("Způsob"), 1, 0)
        g.addWidget(self.cb_method, 1, 1)
        g.addWidget(QLabel("Video"), 1, 2)
        hb = QHBoxLayout()
        hb.addWidget(self.cb_mode)
        hb.addWidget(self.cb_quality)
        g.addLayout(hb, 1, 3, 1, 2)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        v.addLayout(g)
        row = QHBoxLayout()
        self.tg_start = Toggle(main.cfg.get("auto_start", False), theme=main.theme)
        row.addWidget(self.tg_start)
        lb = QLabel("Spustit stahování hned")
        row.addWidget(lb)
        row.addStretch()
        cancel = QPushButton("Zrušit")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        ok = QPushButton("Přidat do fronty")
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        v.addLayout(row)

    def pick(self):
        d = QFileDialog.getExistingDirectory(self, "Složka pro stahování", self.e_dir.text())
        if d:
            self.e_dir.setText(d)

    def overrides(self):
        return {"outdir": self.e_dir.text().strip(), "method": self.cb_method.currentText(),
                "mode": self.cb_mode.currentText(), "quality": self.cb_quality.currentText()}
