# -*- coding: utf-8 -*-
"""Vzhled Stahovače – palety, styl, ikony a vlastní prvky (v duchu aplikace Strážce)."""

from PyQt6.QtCore import Qt, QRectF, QSize, QPropertyAnimation, QEasingCurve, pyqtProperty
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
from PyQt6.QtWidgets import (QApplication, QAbstractButton, QPushButton, QWidget, QHBoxLayout,
                             QVBoxLayout, QLabel, QFrame)


def _theme(name, label, dark, **c):
    # aliasy, které používají starší části programu
    c.update(card=c["surface"], panel=c["surface"], input=c["surface2"], sub=c["muted"],
             err=c["danger"], dark=dark, name=name, label=label)
    return c


THEMES = {
    "dark": _theme("dark", "Tmavý", True,
                   bg="#0d1014", side="#11151a", surface="#161b21", surface2="#1c222a", hover="#232a33",
                   border="#262d36", text="#e8ebf0", muted="#8a94a3", accent="#14b8a6", accent2="#0ea5e9",
                   ok="#22c55e", warn="#f59e0b", danger="#ef4444", info="#3b82f6", sel="#123a3a",
                   rowalt="#13181d"),
    "light": _theme("light", "Světlý", False,
                    bg="#f3f5f8", side="#ffffff", surface="#ffffff", surface2="#f0f3f6", hover="#e8edf2",
                    border="#dde3ea", text="#141a22", muted="#5f6b7a", accent="#0d9488", accent2="#0284c7",
                    ok="#16a34a", warn="#d97706", danger="#dc2626", info="#2563eb", sel="#d5f0ec",
                    rowalt="#f7f9fb"),
    # Světlý „Mušle“: perleťový podklad, tmavě modrofialová skořápka
    "mussel": _theme("mussel", "Mušle", False,
                     bg="#f4f2f8", side="#ece9f4", surface="#ffffff", surface2="#f4f1f9", hover="#e8e3f2",
                     border="#ddd7e8", text="#1c1e35", muted="#6a6782", accent="#3d4a8f", accent2="#7b5aa6",
                     ok="#17876a", warn="#c07812", danger="#c0334f", info="#3a6ccf", sel="#e1ddf3",
                     rowalt="#faf8fd", nacre=True),
}
THEME_ORDER = ["dark", "light", "mussel"]


def _asset(name, color):
    """Malé SVG pro styly Qt (šipka seznamu, fajfka) – Qt umí obrázky jen ze souboru."""
    import os
    import tempfile
    body = {"chev": '<path d="M6 9l6 6 6-6" fill="none" stroke="{c}" stroke-width="2.4" '
                    'stroke-linecap="round" stroke-linejoin="round"/>',
            "check": '<path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="{c}" stroke-width="3.2" '
                     'stroke-linecap="round" stroke-linejoin="round"/>'}[name].replace("{c}", color)
    d = os.path.join(tempfile.gettempdir(), "stahovac-ui")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{name}_{color.strip('#')}.svg")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>')
    return path.replace("\\", "/")


def stylesheet(t):
    chev, check = _asset("chev", t["muted"]), _asset("check", "#ffffff")
    extra = f"""
QComboBox::down-arrow {{ image: url("{chev}"); width: 12px; height: 12px; }}
QComboBox::down-arrow:on {{ top: 1px; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListWidget::indicator:checked,
QTableView::indicator:checked, QMenu::indicator:checked {{ image: url("{check}"); }}
"""
    if t.get("nacre"):
        extra += f"""
QFrame#Sidebar {{ background: qlineargradient(x1:0,y1:0,x2:0.4,y2:1, stop:0 #f3effa, stop:0.45 #e9eef8,
    stop:0.8 #f1eaf3, stop:1 #ebe8f5); border-right: 1px solid {t['border']}; }}
QWidget#Root {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #f6f3fa, stop:0.5 #f2f4f9, stop:1 #f6f1f6); }}
QPushButton#primary, QPushButton#start {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #2f3a78,
    stop:0.55 {t['accent']}, stop:1 {t['accent2']}); }}
QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {t['accent']}, stop:0.5 #6d8fd0,
    stop:1 {t['accent2']}); }}
"""
    return f"""
* {{ font-family: "Inter", "Noto Sans", "Cantarell", "DejaVu Sans", sans-serif; }}
QWidget {{ color: {t['text']}; font-size: 13px; }}
QMainWindow, QWidget#Root, QDialog, QMessageBox {{ background: {t['bg']}; }}
QFrame#Sidebar {{ background: {t['side']}; border-right: 1px solid {t['border']}; }}
QFrame#Sidebar QLabel {{ background: transparent; }}
QLabel#brand {{ font-size: 18px; font-weight: 700; letter-spacing: .3px; background: transparent; }}
QLabel#brandsub {{ color: {t['muted']}; font-size: 11px; background: transparent; }}
QLabel#pagetitle {{ font-size: 24px; font-weight: 700; background: transparent; }}
QLabel#pagesub {{ color: {t['muted']}; background: transparent; }}
QLabel#title {{ font-size: 20px; font-weight: 700; background: transparent; }}
QLabel#subtitle, QLabel#hint {{ color: {t['muted']}; background: transparent; }}
QLabel#hint {{ font-size: 12px; }}
QLabel#H3 {{ font-size: 14px; font-weight: 650; background: transparent; }}
QLabel#section {{ color: {t['muted']}; font-size: 11px; font-weight: 700; letter-spacing: 1px; background: transparent; }}
QLabel#badge {{ border-radius: 10px; padding: 3px 10px; font-weight: 700; color: white; }}
QLabel#emptytitle {{ font-size: 18px; font-weight: 700; background: transparent; }}
QLabel#stat {{ font-weight: 700; background: transparent; }}
QFrame#card {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 14px; }}
QFrame#card QLabel, QFrame#card QCheckBox {{ background: transparent; }}
QFrame#panel {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#panel QLabel {{ background: transparent; }}
QFrame#toolbar {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#statusbar {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QFrame#statusbar QLabel {{ background: transparent; }}
QFrame#hl {{ background: {t['border']}; border: none; }}
QFrame#vline {{ background: {t['border']}; max-width: 1px; min-width: 1px; margin: 6px 4px; }}

QPushButton {{ background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 9px;
    padding: 8px 16px; font-weight: 600; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['border']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton#primary, QPushButton#start {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
    stop:0 {t['accent']}, stop:1 {t['accent2']}); color: white; border: none; }}
QPushButton#primary:hover, QPushButton#start:hover {{ background: {t['accent']}; }}
QPushButton#primary:disabled, QPushButton#start:disabled {{ background: {t['border']}; color: {t['muted']}; }}
QPushButton#tool {{ background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 6px 10px; font-weight: 600; }}
QPushButton#tool:hover {{ background: {t['hover']}; border-color: {t['border']}; }}
QPushButton#tool:pressed {{ background: {t['border']}; }}
QPushButton#tool:disabled {{ color: {t['muted']}; }}
QPushButton#Ghost, QPushButton#flat {{ background: transparent; border: none; color: {t['accent']}; padding: 6px 8px; }}
QPushButton#Ghost:hover, QPushButton#flat:hover {{ background: {t['hover']}; }}
QPushButton#iconbtn {{ background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 7px; }}
QPushButton#iconbtn:hover {{ background: {t['hover']}; border-color: {t['border']}; }}
QPushButton#filter {{ background: transparent; border: none; border-radius: 8px; text-align: left;
    padding: 6px 10px; font-weight: 500; color: {t['text']}; }}
QPushButton#filter:hover {{ background: {t['hover']}; }}
QPushButton#filter:checked {{ background: {t['sel']}; font-weight: 700; }}
QToolButton#flat {{ background: transparent; border: none; border-radius: 8px; padding: 6px; }}
QToolButton#flat:hover {{ background: {t['hover']}; }}
QToolButton#flat::menu-indicator {{ image: none; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {t['surface2']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 6px 9px;
    selection-background-color: {t['accent']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {t['accent']}; }}
QLineEdit#search {{ border-radius: 15px; padding: 5px 12px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; border: 1px solid {t['border']};
    selection-background-color: {t['hover']}; selection-color: {t['text']}; outline: 0; padding: 4px; }}
QPlainTextEdit#log {{ font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", monospace; font-size: 12px;
    color: {t['muted']}; }}

QTableView, QTableWidget, QTreeWidget, QTreeView, QListWidget {{ background: {t['surface']};
    border: 1px solid {t['border']}; border-radius: 10px; gridline-color: transparent;
    alternate-background-color: {t['rowalt']}; selection-background-color: {t['sel']};
    selection-color: {t['text']}; outline: 0; }}
QTableView::item, QTableWidget::item, QTreeWidget::item {{ padding: 3px 6px; border: none; }}
QTableView::item:selected, QTreeWidget::item:selected {{ background: {t['sel']}; color: {t['text']}; }}
QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {t['sel']}; color: {t['text']}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{ background: {t['surface']}; color: {t['muted']}; border: none;
    border-bottom: 1px solid {t['border']}; border-right: 1px solid {t['border']}; padding: 7px 8px;
    font-weight: 600; font-size: 12px; }}
QHeaderView::section:last {{ border-right: none; }}
QTableCornerButton::section {{ background: {t['surface']}; border: none; }}
QTreeView::indicator, QListWidget::indicator, QTableView::indicator, QCheckBox::indicator {{
    width: 16px; height: 16px; border: 2px solid {t['muted']}; border-radius: 5px; background: transparent; }}
QTreeView::indicator:checked, QListWidget::indicator:checked, QTableView::indicator:checked,
QCheckBox::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QCheckBox {{ spacing: 9px; background: transparent; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QTabWidget::pane {{ border: none; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: 8px 16px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QTabBar::tab:disabled {{ color: {t['border']}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 8px; }}
QSplitter::handle:horizontal {{ width: 8px; }}

QToolTip {{ background: {t['surface2']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 6px;
    border-radius: 6px; }}
QMenu {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 24px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['hover']}; }}
QMenu::item:disabled {{ color: {t['muted']}; font-weight: 700; font-size: 11px; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 5px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; border-radius: 4px;
    border: 2px solid {t['muted']}; background: transparent; }}
QMenu::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']}; }}
QProgressBar {{ background: {t['surface2']}; border: none; border-radius: 4px; height: 8px; text-align: center;
    color: transparent; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
    stop:0 {t['accent']}, stop:1 {t['accent2']}); }}
""" + extra


# ------------------------------------------------------------------ ikony (24×24, tahové)

ICONS = {
    "download": '<path d="M12 4v11"/><path d="M7 10l5 5 5-5"/><path d="M5 20h14"/>',
    "upload": '<path d="M12 20V9"/><path d="M7 14l5-5 5 5"/><path d="M5 4h14"/>',
    "down": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "up": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "chevup": '<path d="M6 15l6-6 6 6"/>',
    "chevdown": '<path d="M6 9l6 6 6-6"/>',
    "top": '<path d="M5 4h14"/><path d="M6 14l6-6 6 6"/>',
    "bottom": '<path d="M5 20h14"/><path d="M6 10l6 6 6-6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "plusc": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "play": '<path d="M8 5l11 7-11 7z" fill="{c}"/>',
    "pause": '<path d="M9 5v14M15 5v14" stroke-width="2.6"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="{c}"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.9-4"/><path d="M4 3v4h4"/><path d="M4 13a8 8 0 0 0 14.9 4"/>'
               '<path d="M20 21v-4h-4"/>',
    "folder": '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15'
              'A1.5 1.5 0 0 1 3 17.5z"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "trash": '<path d="M4 6.5h16M9.5 6.5V4h5v2.5M6 6.5l1 14h10l1-14"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/>'
            '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "cloud": '<path d="M7 19a5 5 0 0 1-.6-9.96A6.5 6.5 0 0 1 19 9.5a4.5 4.5 0 0 1-1 9.5z"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1'
                'M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
    "sliders": '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1"/>'
               '<circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="17" cy="18" r="2"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
           'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "more": '<circle cx="5" cy="12" r="1.4" fill="{c}"/><circle cx="12" cy="12" r="1.4" fill="{c}"/>'
            '<circle cx="19" cy="12" r="1.4" fill="{c}"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7"/>',
    "checkc": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.7 2.7L16 9.5"/>',
    "alert": '<circle cx="12" cy="12" r="9" fill="{c}"/><path d="M12 7.5v5.5M12 16.5h.01" stroke="white" stroke-width="2.4"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "clipboard": '<rect x="6" y="4.5" width="12" height="16.5" rx="2"/><path d="M9 4.5h6v3H9z"/>',
    "log": '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.75" cy="6.5" r=".9"/><circle cx="4.75" cy="12" r=".9"/>'
           '<circle cx="4.75" cy="17.5" r=".9"/>',
    "terminal": '<path d="M5 7l4 5-4 5M12 17h7"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9'
             'c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
    "file": '<path d="M6 2.5h8.5L19 7v14.5H6z"/><path d="M14 2.5V7h5"/>',
    "video": '<rect x="3" y="6" width="13" height="12" rx="2.5"/><path d="M16 10.5l5-3v9l-5-3z"/>',
    "magnet": '<path d="M6 4v7a6 6 0 0 0 12 0V4"/><path d="M6 8h4M14 8h4"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "box": '<path d="M3.5 7.5 12 3.5l8.5 4v9L12 20.5l-8.5-4z"/><path d="M3.5 7.5 12 11.5l8.5-4M12 11.5v9"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.7h.01"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01" stroke-width="2.2"/>',
    "layers": '<path d="M12 3 2.5 8 12 13l9.5-5z"/><path d="M2.5 12.5 12 17.5l9.5-5M2.5 17 12 22l9.5-5"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7'
             'M18 14a6.5 6.5 0 0 1 3.5 6"/>',
    "tower": '<path d="M12 10v11M8 21h8"/><circle cx="12" cy="8" r="2"/><path d="M7.8 3.8a6 6 0 0 0 0 8.4M16.2 3.8'
             'a6 6 0 0 1 0 8.4M5 1.5a9.5 9.5 0 0 0 0 13M19 1.5a9.5 9.5 0 0 1 0 13"/>',
    "seed": '<path d="M12 20V9"/><path d="M7 14l5-5 5 5"/><circle cx="12" cy="12" r="9.5" stroke-dasharray="2 3"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
    "bolt": '<path d="M13 2.5 4.5 13.5H11l-1 8 8.5-11H12z"/>',
    "external": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    "power": '<path d="M12 3v8"/><path d="M6.5 6.5a7.5 7.5 0 1 0 11 0"/>',
    "palette": '<path d="M12 3a9 9 0 0 0 0 18c1.2 0 1.8-.9 1.4-2-.5-1.2.3-2.5 1.6-2.5H18a3 3 0 0 0 3-3C21 7 17 3 12 3z"/>'
               '<circle cx="7.5" cy="11" r="1" fill="{c}"/><circle cx="10.5" cy="7" r="1" fill="{c}"/>'
               '<circle cx="15" cy="7.5" r="1" fill="{c}"/>',
    "wrench": '<path d="M14.5 6.5a4 4 0 0 0 5 5L12 19a2.1 2.1 0 0 1-3-3z"/><path d="M14.5 6.5 17 4l3 3-2.5 2.5"/>',
}
_cache = {}


def icon_pixmap(name, color, size=18, width=1.8):
    key = (name, color, size, width)
    if key in _cache:
        return _cache[key]
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    try:
        from PyQt6.QtSvg import QSvgRenderer
        body = ICONS.get(name, ICONS["info"]).replace("{c}", color)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
               f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        r = QSvgRenderer(svg.encode())
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r.render(p, QRectF(0, 0, size * dpr, size * dpr))
        p.end()
    except Exception:
        pass
    pm.setDevicePixelRatio(dpr)
    _cache[key] = pm
    return pm


def icon(name, color, size=18, disabled=None):
    ic = QIcon(icon_pixmap(name, color, size))
    if disabled:
        ic.addPixmap(icon_pixmap(name, disabled, size), QIcon.Mode.Disabled)
    return ic


# ------------------------------------------------------------------ prvky

class Toggle(QAbstractButton):
    """Přepínač (jako ve Strážci) – chová se jako zaškrtávátko."""

    def __init__(self, checked=False, parent=None, theme=None):
        super().__init__(parent)
        self.theme = theme or (lambda: THEMES["dark"])
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._pos = 1.0 if checked else 0.0
        self.anim = QPropertyAnimation(self, b"pos", self)
        self.anim.setDuration(160)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self.anim.stop()
        self.anim.setStartValue(self._pos)
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def setChecked(self, on):
        super().setChecked(on)
        anim = getattr(self, "anim", None)
        if anim is None or self.signalsBlocked() or not self.isVisible():
            if anim is not None:
                anim.stop()
            self._pos = 1.0 if on else 0.0
        self.update()

    def get_pos(self):
        return self._pos

    def set_pos(self, v):
        self._pos = v
        self.update()

    pos = pyqtProperty(float, get_pos, set_pos)

    def sizeHint(self):
        return QSize(46, 26)

    def paintEvent(self, _e):
        t = self.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        off, on = QColor(t["border"]), QColor(t["accent"])
        c = QColor(int(off.red() + (on.red() - off.red()) * self._pos),
                   int(off.green() + (on.green() - off.green()) * self._pos),
                   int(off.blue() + (on.blue() - off.blue()) * self._pos))
        if not self.isEnabled():
            c.setAlpha(110)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(0, 0, 46, 26), 13, 13)
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(3 + self._pos * 20, 3, 20, 20))
        p.end()


class NavButton(QPushButton):
    """Položka boční navigace s akcentovým proužkem a odznakem (jako Strážce)."""

    def __init__(self, text, icon_name, theme, checkable=True):
        super().__init__(text)
        self.icon_name = icon_name
        self.theme = theme
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40)
        self.badge = 0
        self.badge_color = "accent"
        self.restyle()
        self.toggled.connect(lambda _: self.restyle())

    def set_badge(self, n, color="accent"):
        self.badge, self.badge_color = n, color
        self.update()

    def restyle(self):
        t = self.theme()
        on = self.isChecked()
        self.setIcon(icon(self.icon_name, t["accent"] if on else t["muted"], 20))
        self.setIconSize(QSize(20, 20))
        self.setStyleSheet(
            f"QPushButton{{text-align:left;padding-left:16px;border:none;border-radius:10px;"
            f"background:{t['hover'] if on else 'transparent'};color:{t['text'] if on else t['muted']};"
            f"font-weight:{'700' if on else '600'};font-size:13.5px;}}"
            f"QPushButton:hover{{background:{t['hover']};color:{t['text']};}}")

    def paintEvent(self, e):
        super().paintEvent(e)
        t = self.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawRoundedRect(QRectF(0, 10, 4, self.height() - 20), 2, 2)
        if self.badge:
            txt = str(self.badge) if self.badge < 100 else "99+"
            r = QRectF(self.width() - 40, (self.height() - 20) / 2, 28, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t[self.badge_color]))
            p.drawRoundedRect(r, 10, 10)
            p.setPen(QColor("white"))
            f = QFont(self.font())
            f.setPixelSize(11)
            f.setBold(True)
            p.setFont(f)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
        p.end()


class SettingRow(QWidget):
    """Řádek nastavení: ikona, nadpis, popis a ovládací prvek vpravo (jako Strážce)."""

    def __init__(self, title, desc="", control=None, icon_name=None, theme=None):
        super().__init__()
        t = (theme or (lambda: THEMES["dark"]))()
        self.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(14)
        self.ic = None
        if icon_name:
            self.ic = QLabel()
            self.ic.icon_name = icon_name
            self.ic.setPixmap(icon_pixmap(icon_name, t["accent"], 22))
            self.ic.setFixedWidth(26)
            lay.addWidget(self.ic, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("H3")
        col.addWidget(self.title)
        self.desc = QLabel(desc)
        self.desc.setObjectName("hint")
        self.desc.setWordWrap(True)
        self.desc.setVisible(bool(desc))
        col.addWidget(self.desc)
        lay.addLayout(col, 1)
        if control is not None:
            lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self.control = control

    def recolor(self, t):
        if self.ic:
            self.ic.setPixmap(icon_pixmap(self.ic.icon_name, t["accent"], 22))


def hline():
    f = QFrame()
    f.setFixedHeight(1)
    f.setObjectName("hl")
    return f


def vline():
    f = QFrame()
    f.setObjectName("vline")
    return f


# ---------------------------------------------------------------- bezpečné uvolnění vláken
_RETIRED = set()


def retire_thread(th):
    """Vlákno, které už nepotřebujeme, podržet, dokud opravdu neskončí.
    (Zahození běžícího QThread shodí celý program – „QThread: Destroyed while thread is still running“.)"""
    if th is None:
        return
    try:
        if not th.isRunning():
            return
    except RuntimeError:
        return
    _RETIRED.add(th)
    th.finished.connect(lambda: _RETIRED.discard(th))


def keep_thread(th):
    """Podržet spuštěné vlákno i po zavření okna, které ho vytvořilo, dokud neskončí."""
    _RETIRED.add(th)
    th.finished.connect(lambda: _RETIRED.discard(th))
