# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Un'operazione lunga alla volta, fuori dal thread della finestra."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QEventLoop, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget

from ..core.files import Cancelled
from ..i18n import tr


class _Task(QObject):
    progress = Signal(str, int, int)
    finished = Signal()

    def __init__(self, func):
        super().__init__()
        self.func, self.stop = func, False
        self.result = self.error = None
        self._last = 0.0

    def report(self, text: str, done: int = 0, total: int = 0) -> None:
        if self.stop:
            raise Cancelled()
        now = time.monotonic()
        if now - self._last > 0.08 or not total:        # non sommergere la finestra
            self._last = now
            self.progress.emit(text, int(done >> 10), int(total >> 10) if total >= 1 << 20 else 0)

    def run(self) -> None:
        try:
            self.result = self.func(self.report)
        except BaseException as e:
            self.error = e
        self.finished.emit()


def run(parent: QWidget, title: str, func, can_cancel: bool = True):
    """Esegue func(report) mostrando l'avanzamento; solleva i suoi errori."""
    task = _Task(func)
    box = QProgressDialog(title, tr('Annulla', 'Cancel') if can_cancel else '', 0, 0, parent)
    box.setWindowTitle('py-LAMP')
    box.setWindowModality(Qt.WindowModality.WindowModal)
    box.setMinimumWidth(420)
    box.setMinimumDuration(500)
    box.setAutoClose(False)
    box.setAutoReset(False)
    if not can_cancel:
        box.setCancelButton(None)
        box.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)

    def show(text, done, total):
        if not task.stop:
            box.setLabelText(text or title)
            box.setMaximum(total)
            box.setValue(min(done, total))

    def cancel():
        if can_cancel:
            task.stop = True
            box.setCancelButton(None)
            box.setLabelText(tr('Annullo...', 'Cancelling...'))
            box.setMaximum(0)
            if thread.is_alive():
                box.show()
    loop = QEventLoop()
    task.progress.connect(show)
    task.finished.connect(loop.quit)
    box.canceled.connect(cancel)
    thread = threading.Thread(target=task.run, daemon=True)
    if parent is not None:
        parent.setEnabled(False)
    box.setEnabled(True)
    QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
    try:
        thread.start()
        box.setValue(0)
        loop.exec()
        thread.join()
    finally:
        QApplication.restoreOverrideCursor()
        if parent is not None:
            parent.setEnabled(True)
        box.canceled.disconnect(cancel)
        box.close()
        box.deleteLater()
    if task.error is not None:
        raise task.error
    return task.result
