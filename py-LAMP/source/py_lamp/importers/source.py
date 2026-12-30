# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Riconosce una cartella di Laragon (6 o 8) o di XAMPP e ne elenca i siti.
Qui si legge soltanto: le cartelle di origine non si modificano mai."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from ..core import appconfig
from ..core.config import detect
from ..core.settings import clean_name

SYSTEM_DBS = {'mysql', 'sys', 'performance_schema', 'information_schema', 'test', 'phpmyadmin'}
XAMPP_DIRS = {'dashboard', 'img', 'webalizer', 'xampp', 'restricted', 'forbidden'}
LARAGON_DIRS = {'app', 'bin', 'data', 'etc', 'tmp', 'usr', 'www'}


@dataclass
class SourceSite:
    folder: str                 # cartella del sito nell'origine
    public: str = ''            # sottocartella pubblica
    kind: str = ''
    db: appconfig.DbConfig | None = None
    urls: list[str] = field(default_factory=list)       # indirizzi che aveva
    php: str = ''               # serie di PHP dell'origine, se nota
    min_php: str = ''           # la minima richiesta da Composer

    @property
    def name(self) -> str:
        return clean_name(os.path.basename(self.folder))


@dataclass
class Source:
    kind: str                   # Laragon o XAMPP
    root: str
    data: str = ''              # cartella dati del database
    servers: list[str] = field(default_factory=list)    # motori da provare, in ordine
    sites: list[SourceSite] = field(default_factory=list)
    databases: list[str] = field(default_factory=list)

    def database_of(self, site: SourceSite) -> str:
        """Il database del sito; '' se non c'e'. Un Laravel il cui .env ne indica
        uno che manca usa quello con il nome del sito, se non e' di un altro."""
        if not site.db:
            return ''
        have = {d.lower(): d for d in self.databases}
        found = have.get(site.db.name.lower(), '')
        if not found and site.kind == 'Laravel':
            declared = {s.db.name.lower() for s in self.sites if s.db}
            found = next((have[n] for n in (os.path.basename(site.folder).lower(), site.name)
                          if n in have and n not in declared), '')
        return found

    def orphan_databases(self) -> list[str]:
        """Database che nessun sito riconosciuto usa."""
        used = {self.database_of(s).lower() for s in self.sites}
        return [d for d in self.databases if d.lower() not in used]


def _read(path: str) -> str:
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def _ini(text: str) -> dict[tuple[str, str], str]:
    """laragon.ini ha sezioni e chiavi ripetute: vale l'ultimo valore non vuoto."""
    out, section = {}, ''
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('['):
            section = line.strip('[]').lower()
        elif '=' in line and not line.startswith((';', '#')):
            key, value = (x.strip() for x in line.split('=', 1))
            if value:
                out[section, key.lower()] = value
    return out


def version(text: str) -> tuple[int, ...]:
    m = re.search(r'(\d+(?:\.\d+)+)', text)
    return tuple(int(x) for x in m[1].split('.')) if m else ()


def decode_db(folder: str) -> str:
    """Nome del database dalla sua cartella (mio@002dsito -> mio-sito)."""
    return re.sub(r'@([0-9a-f]{4})', lambda m: chr(int(m[1], 16)), folder)


def list_databases(data: str) -> list[str]:
    try:
        names = [e.name for e in os.scandir(data) if e.is_dir()]
    except OSError:
        return []
    return sorted(d for d in map(decode_db, names) if d.lower() not in SYSTEM_DBS and not d.startswith('#'))


def data_version(data: str) -> tuple[int, ...]:
    """Versione del motore che ha scritto per ultimo la cartella dati."""
    for name in ('mariadb_upgrade_info', 'mysql_upgrade_info', 'mysql_upgrade_history'):
        found = re.findall(r'\d+\.\d+\.\d+', _read(os.path.join(data, name)))
        if found:
            return version(found[-1])
    return ()


def order_servers(data: str, folders: list[str]) -> list[str]:
    """I motori adatti alla cartella dati: prima quello della stessa versione,
    poi i successivi, dal piu' vicino. Uno piu' vecchio non la aprirebbe."""
    wrote = data_version(data)
    maria = os.path.isfile(os.path.join(data, 'mariadb_upgrade_info')) or 'mariadb' in os.path.basename(data).lower()
    known = sorted((version(os.path.basename(f)), f) for f in folders)
    same = [(v, f) for v, f in known if ('mariadb' in os.path.basename(f).lower()) == maria] or known
    return [f for v, f in same if not wrote or not v or v >= wrote] or [f for _, f in same]


def _vhosts(text: str):
    """(DocumentRoot, [nomi]) dei VirtualHost di un file."""
    text = re.sub(r'(?m)^\s*#.*$', '', text)
    for block in re.findall(r'(?is)<VirtualHost[^>]*>(.*?)</VirtualHost>', text):
        root = re.search(r'(?im)^\s*DocumentRoot\s+(?:"([^"]+)"|(\S+))', block)
        names = re.findall(r'(?im)^\s*ServerName\s+(\S+)', block)
        if root:
            yield (root[1] or root[2]), [re.sub(r':\d+$', '', n) for n in names]


def _site(folder: str, public: str, urls: list[str], php: str) -> SourceSite:
    kind, found = detect(folder)
    s = SourceSite(folder, public or found, kind, appconfig.read(folder, kind), urls, php)
    m = re.search(r'PHP_VERSION_ID >= (\d)(\d\d)\d\d',
                  _read(os.path.join(folder, 'vendor', 'composer', 'platform_check.php')))
    if m:
        s.min_php = f'{m[1]}.{int(m[2])}'
    return s


def _subfolders(folder: str) -> list[str]:
    try:
        return sorted(e.path for e in os.scandir(folder) if e.is_dir() and not e.name.startswith('.'))
    except OSError:
        return []


def _split_root(root: str, base: str) -> tuple[str, str]:
    """(cartella del sito, sottocartella pubblica) di una DocumentRoot."""
    root = os.path.normpath(root)
    rel = os.path.relpath(root, base) if os.path.splitdrive(root)[0].lower() == os.path.splitdrive(base)[0].lower() else '..'
    if rel.startswith('..') or rel == '.':
        if os.path.basename(root).lower() in ('public', 'web', 'public_html'):
            return os.path.dirname(root), os.path.basename(root)
        return root, ''
    top, _, rest = rel.partition(os.sep)
    return os.path.join(base, top), rest


def _collect(www: str, vhosts, tld: str, php: str, skip: set[str], localhost: bool) -> list[SourceSite]:
    """I siti dei VirtualHost piu' le altre cartelle di www."""
    found: dict[str, tuple[str, str, list[str]]] = {}
    for root, names in vhosts:
        folder, public = _split_root(root, www)
        if os.path.isdir(folder):
            key = os.path.normcase(folder)
            old = found.get(key, (folder, public, []))
            found[key] = (folder, old[1] or public, old[2] + [f'http://{n}' for n in names if n != 'localhost'])
    for folder in _subfolders(www):
        found.setdefault(os.path.normcase(folder), (folder, '', []))
    out = []
    for folder, public, urls in found.values():
        base = os.path.basename(folder)
        if base.lower() in skip or not os.listdir(folder):
            continue
        urls = list(urls)
        if tld:
            urls.append(f'http://{base}.{tld}'.lower())
        if localhost:
            urls.append(f'http://localhost/{base}')
        out.append(_site(folder, public, list(dict.fromkeys(urls)), php))
    return sorted(out, key=lambda s: s.name)


def open_laragon(root: str) -> Source:
    ini = _ini(_read(os.path.join(root, 'usr', 'laragon.ini')))
    src = Source('Laragon', root)
    # Cartella rinominata o spostata: i percorsi del vecchio posto si riportano qui.
    olds = [os.path.dirname(os.path.normpath(ini[k])) for k in (('preferences', 'datadir'),) if k in ini]
    doc = os.path.normpath(ini.get(('apache', 'documentroot'), os.path.join(root, 'www')))
    olds.append(os.path.dirname(doc) if os.path.basename(doc).lower() == 'www' else doc)

    def here(path: str) -> str:
        path = os.path.normpath(path)
        for old in olds:
            if os.path.normcase(path + os.sep).startswith(os.path.normcase(old.rstrip('\\') + os.sep)):
                moved = os.path.normpath(os.path.join(root, path[len(old):].lstrip('\\')))
                if os.path.exists(moved):
                    return moved
        return path

    www = os.path.join(root, 'www')
    enabled, vhosts = os.path.join(root, 'etc', 'apache2', 'sites-enabled'), []
    if os.path.isdir(enabled):
        for name in sorted(os.listdir(enabled)):
            if name.lower().endswith('.conf') and not name.startswith('00-'):
                vhosts += [(here(r), n) for r, n in _vhosts(_read(os.path.join(enabled, name)))]
    vhosts = [(r, n) for r, n in vhosts if not (
        os.path.normcase(os.path.dirname(os.path.normpath(r))) == os.path.normcase(root)
        and os.path.basename(r).lower() in LARAGON_DIRS) and os.path.normcase(r) != os.path.normcase(root)]
    php = '.'.join(map(str, version(ini.get(('php', 'version'), ''))[:2]))
    tld = ini.get(('preferences', 'hostname'), '{name}.test').split('.', 1)[-1]
    src.sites = _collect(www, vhosts, tld, php, set(), True)

    datas = [d for base in (os.path.join(root, 'data'), here(ini.get(('preferences', 'datadir'), '')) if
             ('preferences', 'datadir') in ini else '') if base for d in _subfolders(base)
             if os.path.isdir(os.path.join(d, 'mysql')) or os.path.isfile(os.path.join(d, 'ibdata1'))]
    datas = list(dict.fromkeys(datas))
    if datas:
        wanted = ini.get(('mysql', 'version'), '').lower()
        match = [d for d in datas if wanted.startswith(os.path.basename(d).lower())]
        src.data = max(match or datas, key=lambda d: os.path.getmtime(os.path.join(d, 'ibdata1'))
                       if os.path.isfile(os.path.join(d, 'ibdata1')) else 0)
        servers = [f for f in _subfolders(os.path.join(root, 'bin', 'mysql')) if server_exe(f)]
        src.servers = order_servers(src.data, servers)
        src.databases = list_databases(src.data)
    return src


def open_xampp(root: str) -> Source:
    src = Source('XAMPP', root)
    www = os.path.join(root, 'htdocs')
    drive = os.path.splitdrive(root)[0]

    def here(path: str) -> str:
        path = path if os.path.splitdrive(path)[0] else drive + path    # portatile: \xampp\htdocs
        m = re.search(r'(?i)[\\/]xampp[^\\/]*[\\/](.*)$', path)
        moved = os.path.join(root, os.path.normpath(m[1])) if m else ''
        return moved if moved and os.path.exists(moved) else os.path.normpath(path)

    vhosts = [(here(r), n) for r, n in
              _vhosts(_read(os.path.join(root, 'apache', 'conf', 'extra', 'httpd-vhosts.conf')))]
    vhosts = [(r, n) for r, n in vhosts if os.path.normcase(r) != os.path.normcase(www)]
    m = re.search(r'PHP (\d+\.\d+)\.\d+', _read(os.path.join(root, 'readme_en.txt'))) or \
        re.search(r'^\s*(?:version\s*=\s*)?(\d+\.\d+)\.\d+', _read(os.path.join(root, 'php', 'snapshot.txt')))
    src.sites = _collect(www, vhosts, '', m[1] if m else '', XAMPP_DIRS, True)
    data = os.path.join(root, 'mysql', 'data')
    if os.path.isfile(os.path.join(data, 'ibdata1')) and server_exe(os.path.join(root, 'mysql')):
        src.data, src.servers = data, [os.path.join(root, 'mysql')]
        src.databases = list_databases(data)
    return src


def server_exe(folder: str) -> str:
    for name in ('mariadbd.exe', 'mysqld.exe'):
        path = os.path.join(folder, 'bin', name)
        if os.path.isfile(path):
            return path
    return ''


def open_source(folder: str) -> Source | None:
    """L'origine dentro folder; None se non e' ne' Laragon ne' XAMPP."""
    folder = os.path.abspath(folder)
    for root in (folder, os.path.join(folder, 'xampp'), os.path.join(folder, 'laragon'), os.path.dirname(folder)):
        if os.path.isfile(os.path.join(root, 'usr', 'laragon.ini')):
            return open_laragon(root)
        if os.path.isdir(os.path.join(root, 'htdocs')) and os.path.isdir(os.path.join(root, 'apache')):
            return open_xampp(root)
    return None
