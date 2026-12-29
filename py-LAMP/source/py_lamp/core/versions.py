# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Le versioni di PHP e dei database presenti, incluse (Bin) o scaricate (Lib)."""
from __future__ import annotations

import os
import re

from .layout import Layout

ENGINES = ('mariadb', 'mysql')
SERIES_RE = re.compile(r'\d+\.\d+')


def _key(series: str):
    return tuple(int(x) for x in series.split('.'))


def _scan(layout: Layout, kind: str, exe: str) -> dict[str, str]:
    found = {}
    for base in (layout.lib, layout.bin):       # Bin per ultima: vince l'inclusa
        folder = os.path.join(base, kind)
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if SERIES_RE.fullmatch(name) and os.path.isfile(os.path.join(folder, name, exe)):
                    found[name] = os.path.join(folder, name)
    return dict(sorted(found.items(), key=lambda x: _key(x[0])))


def php_versions(layout: Layout) -> dict[str, str]:
    """{'8.4': cartella} delle versioni di PHP presenti."""
    return _scan(layout, 'php', 'php-cgi.exe')


def engines(layout: Layout) -> dict[str, str]:
    """{'mariadb-11.8': cartella} dei database presenti."""
    out = {}
    for kind, exe in (('mariadb', r'bin\mariadbd.exe'), ('mysql', r'bin\mysqld.exe')):
        out.update({f'{kind}-{s}': p for s, p in _scan(layout, kind, exe).items()})
    return out


def split_engine(engine: str) -> tuple[str, str]:
    kind, _, series = engine.partition('-')
    if kind not in ENGINES or not SERIES_RE.fullmatch(series):
        raise ValueError(engine)
    return kind, series


def engine_label(engine: str) -> str:
    kind, series = split_engine(engine)
    return {'mariadb': 'MariaDB', 'mysql': 'MySQL'}[kind] + ' ' + series


def clash(php: str, engine: str) -> bool:
    """MySQL 8.4 e successivi vogliono caching_sha2_password, che PHP conosce
    dalla 7.4. MariaDB va bene con tutti."""
    kind, series = split_engine(engine)
    return kind == 'mysql' and _key(series) >= (8, 4) and _key(php) < (7, 4)
