# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Comandi SQL con il client del motore: creazione, copia e conteggio."""
from __future__ import annotations

import os
import secrets
import subprocess

from .winapi import NO_WINDOW

SYSTEM = {'mysql', 'sys', 'information_schema', 'performance_schema'}


class DbError(Exception):
    pass


def ident(name: str) -> str:
    return '`' + name.replace('`', '``') + '`'


def text(value: str) -> str:
    return "'" + value.replace('\\', '\\\\').replace("'", "''") + "'"


def new_tag() -> str:
    """Parte variabile dei nomi dei file provvisori."""
    return secrets.token_hex(4)


class Client:
    """args: come raggiungere il server (porta, oppure memoria condivisa)."""

    def __init__(self, folder: str, args: list[str], user: str = 'root'):
        b = os.path.join(folder, 'bin')
        maria = os.path.isfile(os.path.join(b, 'mariadb.exe'))
        self.maria = maria
        self.exe = os.path.join(b, 'mariadb.exe' if maria else 'mysql.exe')
        self.dump_exe = os.path.join(b, 'mariadb-dump.exe' if maria else 'mysqldump.exe')
        self.admin_exe = os.path.join(b, 'mariadb-admin.exe' if maria else 'mysqladmin.exe')
        self.args = ['--no-defaults', *args, '-u' + user]

    @classmethod
    def tcp(cls, folder: str, port: int) -> 'Client':
        return cls(folder, ['-h127.0.0.1', f'-P{port}'])

    def _run(self, cmd, **kw) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, creationflags=NO_WINDOW, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, **kw)

    def sql(self, sql: str, db: str = '') -> list[list[str]]:
        """L'SQL passa da stdin: niente password nella riga di comando."""
        cmd = [self.exe, *self.args, '--default-character-set=utf8mb4', '-N', '-B']
        r = self._run(cmd + ([db] if db else []), input=sql.encode('utf-8'))
        if r.returncode:
            raise DbError(r.stderr.decode('utf-8', 'replace').strip())
        out = r.stdout.decode('utf-8', 'replace').replace('\r\n', '\n')
        return [line.split('\t') for line in out.split('\n') if line]

    def ready(self) -> bool:
        return self._run([self.admin_exe, *self.args, 'ping'], stdin=subprocess.DEVNULL).returncode == 0

    def shutdown(self) -> bool:
        return self._run([self.admin_exe, *self.args, 'shutdown'], stdin=subprocess.DEVNULL).returncode == 0

    def databases(self) -> list[str]:
        return [r[0] for r in self.sql('SHOW DATABASES') if r[0].lower() not in SYSTEM]

    def create(self, db: str) -> None:
        self.sql(f'CREATE DATABASE {ident(db)} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci')

    def drop(self, db: str) -> None:
        self.sql(f'DROP DATABASE IF EXISTS {ident(db)}')

    def grant(self, user: str, password: str, dbs: list[str]) -> None:
        """Utente del sito, valido solo da questo PC e solo per i suoi database."""
        for host in ('localhost', '127.0.0.1'):
            who = f'{text(user)}@{text(host)}'
            self.sql(f'CREATE USER IF NOT EXISTS {who} IDENTIFIED BY {text(password)};'
                     f'ALTER USER {who} IDENTIFIED BY {text(password)};'
                     + ''.join(f'GRANT ALL ON {ident(d.replace("_", chr(92) + "_"))}.* TO {who};' for d in dbs))

    def drop_user(self, user: str) -> None:
        for host in ('localhost', '127.0.0.1'):
            self.sql(f'DROP USER IF EXISTS {text(user)}@{text(host)}')

    def close_test(self) -> None:
        """MariaDB nasce con un database "test" aperto a tutti gli utenti: si
        toglie quel permesso, cosi' ogni sito vede solo il suo."""
        if self.maria:
            self.sql("DELETE FROM mysql.db WHERE User IN ('', 'PUBLIC') AND Db LIKE 'test%'; FLUSH PRIVILEGES")

    def counts(self, db: str) -> dict[str, int]:
        """Righe di ogni tabella, per confrontare una copia con l'originale."""
        tables = [r[0] for r in self.sql(
            'SELECT table_name FROM information_schema.tables WHERE table_type='
            f"'BASE TABLE' AND table_schema={text(db)}")]
        if not tables:
            return {}
        rows = self.sql(' UNION ALL '.join(
            f'SELECT {text(t)}, COUNT(*) FROM {ident(t)}' for t in tables), db)
        return {r[0].lower(): int(r[1]) for r in rows}

    def dump(self, db: str, path: str) -> None:
        cmd = [self.dump_exe, *self.args, '--single-transaction', '--routines', '--triggers', '--events',
               '--hex-blob', '--default-character-set=utf8mb4', '--result-file=' + path]
        if not self.maria:
            cmd += ['--no-tablespaces', '--set-gtid-purged=OFF', '--column-statistics=0']
        r = self._run(cmd + [db], stdin=subprocess.DEVNULL)
        if r.returncode:
            raise DbError(r.stderr.decode('utf-8', 'replace').strip())

    def load(self, db: str, path: str) -> None:
        with open(path, 'rb') as f:
            r = self._run([self.exe, *self.args, '--default-character-set=utf8mb4',
                           '--max-allowed-packet=256M', db], stdin=f)
        if r.returncode:
            raise DbError(r.stderr.decode('utf-8', 'replace').strip())
