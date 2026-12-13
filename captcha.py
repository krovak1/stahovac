# -*- coding: utf-8 -*-
"""Okno pro ruční opsání kódu z obrázku (captcha) u hostingů zdarma."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QFrame


class CaptchaDialog(QDialog):
    answered = pyqtSignal(int, object)          # id úlohy, text (None = zrušeno)

    def __init__(self, parent, iid, image, hoster, name, waiting=0):
        super().__init__(parent)
        self.iid = iid
        self._done = False
        self.setWindowTitle(f"Opište kód – {hoster}")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        t = QLabel(f"{hoster}: opište kód z obrázku")
        t.setObjectName("title")
        v.addWidget(t)
        if name:
            n = QLabel(name)
            n.setObjectName("hint")
            n.setWordWrap(True)
            v.addWidget(n)
        box = QFrame()
        box.setObjectName("card")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(16, 16, 16, 16)
        img = QLabel()
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = QPixmap()
        if pm.loadFromData(image) and not pm.isNull():
            if pm.width() < 260:                       # malé obrázky zvětšit, ať jde kód přečíst
                pm = pm.scaledToWidth(min(pm.width() * 2, 360), Qt.TransformationMode.SmoothTransformation)
            img.setPixmap(pm)
        else:
            img.setText("Obrázek se nepodařilo zobrazit")
        img.setStyleSheet("background: white; border-radius: 8px; padding: 8px;")
        bl.addWidget(img)
        v.addWidget(box)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Sem napište kód z obrázku")
        self.edit.setMinimumHeight(38)
        f = self.edit.font()
        f.setPointSize(f.pointSize() + 3)
        self.edit.setFont(f)
        self.edit.returnPressed.connect(self.ok)
        v.addWidget(self.edit)
        if waiting:
            w = QLabel(f"Na opsání kódu čekají ještě další soubory: {waiting}")
            w.setObjectName("hint")
            v.addWidget(w)
        row = QHBoxLayout()
        row.addStretch()
        b = QPushButton("Zrušit stažení")
        b.clicked.connect(self.cancel)
        row.addWidget(b)
        self.btn = QPushButton("Pokračovat")
        self.btn.setObjectName("primary")
        self.btn.clicked.connect(self.ok)
        row.addWidget(self.btn)
        v.addLayout(row)
        self.edit.setFocus()

    def ok(self):
        text = self.edit.text().strip()
        if not text:
            self.edit.setFocus()
            return
        self._finish(text)

    def cancel(self):
        self._finish(None)

    def _finish(self, value):
        if not self._done:
            self._done = True
            self.answered.emit(self.iid, value)
        self.close()

    def closeEvent(self, e):
        if not self._done:
            self._done = True
            self.answered.emit(self.iid, None)
        super().closeEvent(e)

    def reject(self):
        self.cancel()
