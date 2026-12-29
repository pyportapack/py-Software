# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Icone disegnate e grafica del menu della tray, come nel menu py-PortaPack."""
from __future__ import annotations

import os

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QToolButton, QWidget

ICON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'py-LAMP.ico')
PETROL = '#125C6C'          # il colore del pack Web
GREEN, GREY, RED = '#2E9E5B', '#8A9499', '#E81123'


def app_icon() -> QIcon:
    return QIcon(ICON)


def _pixmap(size: int) -> tuple[QPixmap, QPainter]:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pix, p


def power_icon(color: str = RED, size: int = 64) -> QIcon:
    pix, p = _pixmap(size)
    p.setPen(QPen(QColor(color), size * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    m = size * 0.18
    p.drawArc(QRectF(m, m + size * 0.04, size - 2 * m, size - 2 * m), 120 * 16, 300 * 16)
    p.drawLine(QPoint(size // 2, int(size * 0.12)), QPoint(size // 2, int(size * 0.5)))
    p.end()
    return QIcon(pix)


def dot(color: str, size: int = 40) -> QIcon:
    pix, p = _pixmap(size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * .2, size * .2, size * .6, size * .6))
    p.end()
    return QIcon(pix)


def tray_icon(on: bool) -> QIcon:
    """La chiavetta petrolio; con i server accesi ha un punto verde."""
    out = QIcon()
    for size in (16, 20, 24, 32, 48):
        pix = app_icon().pixmap(size, size)
        if on:
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor('white'), max(1, size / 20)))
            p.setBrush(QColor(GREEN))
            side = pix.width() * .42
            p.drawEllipse(QRectF(pix.width() - side - 1, pix.height() - side - 1, side, side))
            p.end()
        out.addPixmap(pix)
    return out


def menu_style(palette: QPalette) -> str:
    text = palette.color(QPalette.ColorRole.Text)
    hover, line = (f'rgba({text.red()}, {text.green()}, {text.blue()}, {a})' for a in (22, 40))
    return ('QMenu { background-color: palette(base); color: palette(text);'
            f' border: 1px solid {line}; border-radius: 8px; padding: 4px; }}'
            ' QMenu::item { background: transparent; border-radius: 4px; padding: 7px 28px 7px 8px; }'
            f' QMenu::item:selected {{ background-color: {hover}; }}'
            ' QMenu::item:disabled { color: palette(mid); } QMenu::icon { padding-left: 8px; }'
            f' QMenu::separator {{ height: 1px; background: {line}; margin: 4px 2px; }}')


def style_menu(menu: QMenu, palette: QPalette | None = None) -> None:
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    menu.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
    menu.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
    if palette is not None:
        menu.setMinimumWidth(260)
        menu.setStyleSheet(menu_style(palette))


def menu_header(parent: QWidget, title: str, tooltip: str, on_exit) -> QWidget:
    """In cima al menu della tray: il nome e il tasto Esci."""
    header = QWidget(parent)
    row = QHBoxLayout(header)
    row.setContentsMargins(10, 2, 2, 2)
    label = QLabel(title, header)
    label.setEnabled(False)
    button = QToolButton(header)
    button.setIcon(power_icon())
    button.setIconSize(QSize(18, 18))
    button.setFixedSize(28, 28)
    button.setAutoRaise(True)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(on_exit)
    row.addWidget(label)
    row.addStretch(1)
    row.addWidget(button)
    return header
