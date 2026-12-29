# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""I database di un'origine: si copia la cartella dati e sulla copia si avvia
il motore dell'origine, senza rete e senza password. L'originale non si tocca."""
from __future__ import annotations

import os
import re
import secrets
import subprocess
import time

from ..core import files
from ..core.database import Client
from ..core.winapi import NO_WINDOW, Job, processes_in
from ..i18n import tr
from .source import Source, server_exe

SKIP = re.compile(r'(binlog|mysql-bin|mariadb-bin)\.(\d+|index)$|\.(err|pid)$', re.I)


class SourceError(Exception):
    pass


class SourceDatabase:
    """with SourceDatabase(origine, cartella di lavoro) as client: ..."""

    def __init__(self, source: Source, work: str, tick: files.Tick = files.nothing):
        self.source, self.tick = source, tick
        self.copy = os.path.join(work, 'origine-' + secrets.token_hex(4))
        self.process: subprocess.Popen | None = None
        self.job: Job | None = None
        self.client: Client | None = None

    def __enter__(self) -> Client:
        try:
            return self._open()
        except BaseException:
            self.__exit__()
            raise

    def _open(self) -> Client:
        s = self.source
        if not s.data or not s.servers:
            raise SourceError(tr('Database dell\'origine non trovato.', 'No database found in the source.'))
        busy = [p for p in processes_in(s.root) if re.match(r'(?i)(mysqld|mariadbd)\.exe', p)]
        if busy:
            raise SourceError(tr(f'Il database di {s.kind} è acceso: chiudi {s.kind} e riprova.',
                                 f'The {s.kind} database is running: close {s.kind} and try again.'))
        error = ''
        for folder in s.servers:
            files.remove_tree(self.copy)
            os.makedirs(os.path.dirname(self.copy), exist_ok=True)
            files.copy_tree(s.data, self.copy, self.tick, lambda rel: bool(SKIP.search(rel)))
            error = self._start(folder)
            if not error:
                return self.client
        raise SourceError(tr('Il database dell\'origine non parte:\n', 'The source database does not start:\n') + error)

    def _start(self, folder: str, timeout: float = 120) -> str:
        """Vuota se il motore risponde, altrimenti la fine del suo log."""
        exe, name = server_exe(folder), 'pylamp' + secrets.token_hex(6)
        maria = b'MariaDB' in subprocess.run([exe, '--no-defaults', '--version'], capture_output=True,
                                             stdin=subprocess.DEVNULL, creationflags=NO_WINDOW).stdout
        cmd = [exe, '--no-defaults', '--basedir=' + folder, '--datadir=' + self.copy, '--console',
               '--skip-grant-tables', '--skip-networking', '--skip-log-bin', '--max-allowed-packet=256M']
        if maria:
            cmd += ['--named-pipe', '--socket=' + name]
            how = ['--protocol=pipe', '--socket=' + name]
        else:
            cmd += ['--shared-memory', '--shared-memory-base-name=' + name, '--mysqlx=OFF']
            how = ['--protocol=memory', '--shared-memory-base-name=' + name]
        log = self.copy + '.log'
        with open(log, 'wb') as out:
            self.job = Job()
            self.process = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                            creationflags=NO_WINDOW)
            self.job.add(self.process)
        self.client, end = Client(folder, how), time.monotonic() + timeout
        while self.process.poll() is None and time.monotonic() < end:
            if self.client.ready():
                return ''
            time.sleep(0.2)
        self._stop()
        with open(log, encoding='utf-8', errors='replace') as f:
            return f.read()[-1200:] or '?'

    def _stop(self) -> None:
        if self.process:
            if self.process.poll() is None and self.client and self.client.shutdown():
                try:
                    self.process.wait(60)
                except subprocess.TimeoutExpired:
                    pass
            self.job.close()                    # chiude il motore se e' ancora acceso
            self.process.wait(10)
        self.process = self.job = None

    def __exit__(self, *exc) -> None:
        self._stop()
        for attempt in range(10):
            try:
                files.remove_tree(self.copy)
                if os.path.isfile(self.copy + '.log'):
                    os.remove(self.copy + '.log')
                break
            except OSError:                     # file ancora in chiusura
                time.sleep(0.5)
