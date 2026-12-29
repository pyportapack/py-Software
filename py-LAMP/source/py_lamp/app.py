# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Avvio del pannello, uno solo per suite."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import sys

from PySide6.QtCore import QLibraryInfo, QTimer, QTranslator
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from .core.layout import Layout
from .core.settings import Settings
from .i18n import set_language, tr
from .ui.window import Window


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog='py-LAMP')
    p.add_argument('--root', help='cartella py-PortaPack della suite')
    p.add_argument('--tray', action='store_true', help='parte nella tray, senza finestra')
    p.add_argument('--quit', action='store_true', help='ferma i server e chiude il pannello aperto')
    args = p.parse_args(argv)
    layout = Layout.find(args.root)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('UncleDan.py-LAMP')
    app = QApplication(sys.argv[:1])
    app.setApplicationName('py-LAMP')
    app.setQuitOnLastWindowClosed(False)
    set_language(Settings.load(layout.settings).language)
    qt = QTranslator(app)
    if tr('it', 'en') == 'it' and qt.load('qtbase_it', QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt)

    # Un secondo avvio porta davanti il pannello gia' aperto.
    key = 'py-LAMP-' + hashlib.sha256(os.path.normcase(layout.root).encode()).hexdigest()[:16]
    other = QLocalSocket()
    other.connectToServer(key)
    if other.waitForConnected(500):
        other.write(b'quit' if args.quit else b'show')
        other.waitForBytesWritten(2000)
        other.waitForDisconnected(60000 if args.quit else 3000)
        return 0
    if args.quit:
        return 0
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(key)
    window = Window(layout)

    def called():
        caller = server.nextPendingConnection()
        if not caller.bytesAvailable():
            caller.waitForReadyRead(1000)
        if bytes(caller.readAll()) == b'quit':
            window.quit()                       # chi chiama aspetta la fine del collegamento
        else:
            caller.close()
            window.bring_up()
    server.newConnection.connect(called)
    app.commitDataRequest.connect(lambda _: window.servers.close())     # chiusura di Windows
    app.aboutToQuit.connect(window.servers.close)
    if not args.tray:
        window.show()
    if window.settings.start_servers:
        QTimer.singleShot(200, window.toggle)
    return app.exec()
