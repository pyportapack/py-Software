# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
r"""Archivi zip, tar (tgz, tar.gz, tar.bz2, tar.xz) e 7z, riconosciuti dal
contenuto. Per i 7z serve 7-Zip, cercato come fa il menu py-PortaPack: py-7Zip
della suite, 7zr.exe in Lib\7zip (scaricabile), 7-Zip installato nel PC."""
from __future__ import annotations

import configparser
import fnmatch
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
import winreg
import zipfile

from .files import Tick, link_target, long, make_link, nothing, remove_tree, walk
from .winapi import NO_WINDOW
from ..i18n import tr

SEVEN_URL = 'https://github.com/ip7z/7zip/releases/download/26.06/7zr.exe'
SEVEN_SHA256 = 'e80db2dad715a6c5adabe292d31ed54e11f4e9b99ca349827b50573b175891bc'
SAVED = 'py-LAMP-sito.ini'         # riconosce lo zip di un sito salvato
FILTER = '*.zip *.tgz *.tar.gz *.tar.bz2 *.tar.xz *.tar *.7z'


class ArchiveError(Exception):
    pass


class SevenZipMissing(ArchiveError):
    """Il pannello chiede se scaricarlo e riprova."""

    def __init__(self):
        super().__init__(tr('Per i file .7z serve 7-Zip.', '.7z files need 7-Zip.'))


# --- 7-Zip ---------------------------------------------------------------------
def seven_zip(layout) -> str:
    places = [os.path.join(layout.root, 'Bin', '7-Zip', '7z.exe'), os.path.join(layout.root, 'Lib', '7zip', '7zr.exe')]
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\7-Zip') as key:
                places.append(os.path.join(str(winreg.QueryValueEx(key, 'Path')[0]), '7z.exe'))
        except OSError:
            pass
    places.append(os.path.join(os.environ.get('ProgramFiles', ''), '7-Zip', '7z.exe'))
    return next((p for p in places if os.path.isabs(p) and os.path.isfile(p)), '')


def download_seven_zip(layout, tick: Tick = nothing) -> str:
    from .downloads import fetch
    path = os.path.join(layout.root, 'Lib', '7zip', '7zr.exe')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fetch([SEVEN_URL], path + '.part', SEVEN_SHA256, tick)
    os.replace(path + '.part', path)
    return path


# --- livelli da togliere -------------------------------------------------------
def plan(names: list[str], folder: str = '', strip: str = 'auto') -> dict[str, str]:
    """{nome nell'archivio: percorso da scrivere}.

    folder: solo il contenuto di questa cartella ('*/upload': * vale un nome).
    strip: quanti livelli di cartelle togliere; 'auto' toglie quella che
    contiene tutto il resto, se c'e'."""
    wanted = [p for p in folder.replace('\\', '/').split('/') if p]
    parts = {}
    for name in names:
        p = [x for x in name.replace('\\', '/').split('/') if x not in ('', '.')]
        if not p or name[:1] in '/\\' or any(x == '..' or ':' in x or '\0' in x for x in p):
            raise ArchiveError(tr('Percorso non valido nell\'archivio: ', 'Invalid path in the archive: ') + name)
        if wanted:
            if len(p) <= len(wanted) or not all(fnmatch.fnmatchcase(a.lower(), b.lower()) for a, b in zip(p, wanted)):
                continue
            p = p[len(wanted):]
        parts[name] = p
    if strip == 'auto':
        cut = int(not wanted and bool(parts) and len({p[0] for p in parts.values()}) == 1
                  and all(len(p) > 1 for p in parts.values()))
    else:
        cut = int(strip)
    out = {name: os.path.join(*p[cut:]) for name, p in parts.items() if len(p) > cut}
    if not out:
        raise ArchiveError(tr('Nell\'archivio non c\'è quello che si cercava.', 'The archive does not have what was expected.'))
    if len({v.lower() for v in out.values()}) != len(out):
        raise ArchiveError(tr('Nell\'archivio due file avrebbero lo stesso nome.', 'Two files in the archive would get the same name.'))
    return out


# --- estrazione ----------------------------------------------------------------
def kind(path: str) -> str:
    with open(path, 'rb') as f:
        head = f.read(6)
    if head == b'7z\xbc\xaf\x27\x1c':
        return '7z'
    if head[:2] == b'PK':
        return 'zip'
    if tarfile.is_tarfile(path):
        return 'tar'
    raise ArchiveError(tr('Tipo di archivio non riconosciuto (zip, tgz, 7z): ', 'Unknown archive type (zip, tgz, 7z): ')
                       + os.path.basename(path))


def extract(layout, archive: str, dest: str, tick: Tick = nothing, folder: str = '', strip: str = 'auto') -> list[str]:
    """Estrae in dest, creandola se manca; restituisce i collegamenti saltati."""
    try:
        return {'zip': _zip, 'tar': _tar, '7z': _seven}[kind(archive)](layout, archive, dest, tick, folder, strip)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, RuntimeError) as e:       # RuntimeError: con password
        raise ArchiveError(f'{os.path.basename(archive)}: {e}') from e


def _write(src, dest: str, rel: str) -> None:
    path = long(os.path.join(dest, rel))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with src, open(path, 'wb') as out:
        shutil.copyfileobj(src, out, 1 << 20)


def _zip(layout, archive, dest, tick, folder, strip) -> list[str]:
    with zipfile.ZipFile(archive) as z:
        infos = {i.filename: i for i in z.infolist() if not i.is_dir()}
        links = [n for n, i in infos.items() if i.create_system == 3 and i.external_attr >> 28 == 0xA]
        paths = plan([n for n in infos if n not in links], folder, strip)
        total, done = sum(infos[n].file_size for n in paths), 0
        for name, rel in paths.items():
            _write(z.open(infos[name]), dest, rel)
            done += infos[name].file_size
            tick(done, total)
    return links


def _tar(layout, archive, dest, tick, folder, strip) -> list[str]:
    with tarfile.open(archive) as t:
        members = {m.name: m for m in t if not m.isdir()}
        links = [n for n, m in members.items() if not m.isfile()]
        paths = plan([n for n in members if n not in links], folder, strip)
        total, done = sum(members[n].size for n in paths), 0
        for name, m in members.items():             # nell'ordine del file: si legge una volta sola
            if name in paths:
                _write(t.extractfile(m), dest, paths[name])
                done += m.size
                tick(done, total)
    return links


def _seven(layout, archive, dest, tick, folder, strip) -> list[str]:
    exe = seven_zip(layout)
    if not exe:
        raise SevenZipMissing()
    os.makedirs(layout.tmp, exist_ok=True)
    work = os.path.join(layout.tmp, '7z-' + uuid.uuid4().hex[:8])
    try:
        with tempfile.TemporaryFile() as log:
            p = subprocess.Popen([exe, 'x', '-y', '-bd', '-p', '-o' + work, '--', archive], stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
            try:
                while True:
                    try:
                        p.wait(0.2)
                        break
                    except subprocess.TimeoutExpired:
                        tick(0, 0)
            except BaseException:
                p.kill()
                p.wait()
                raise
            if p.returncode:
                log.seek(0)
                raise ArchiveError('7-Zip: ' + log.read().decode('utf-8', 'replace').strip()[-400:])
        names, links = [], []
        for rel, e in walk(work):
            if e.is_symlink() or e.is_junction():
                links.append(rel)
            elif e.is_file():
                names.append(rel)
        for name, rel in plan(names, folder, strip).items():
            path = long(os.path.join(dest, rel))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.replace(long(os.path.join(work, name)), path)
        return links
    finally:
        remove_tree(work)


# --- siti salvati --------------------------------------------------------------
def save(path: str, trees: list[tuple[str, str]], extra: list[tuple[str, str]], info: dict[str, str],
         tick: Tick = nothing) -> list[str]:
    """Zip con le cartelle (nome, percorso), i file (nome, percorso) e i dati del
    sito in SAVED. Restituisce i collegamenti che portano fuori, non salvati."""
    todo, links, skipped = [(name, p, os.path.getsize(p)) for name, p in extra], [], []
    for name, folder in trees:
        for rel, e in walk(folder):
            inner = name + '/' + rel.replace('\\', '/')
            if e.is_symlink() or e.is_junction():
                inside = link_target(folder, rel)
                if inside:
                    links.append((name, rel, inside))
                else:
                    skipped.append(rel)
            elif e.is_dir():
                todo.append((inner + '/', e.path, 0))
            else:
                todo.append((inner, e.path, e.stat().st_size))
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    ini['Site'] = {'Format': '1', **info}
    ini['Links'] = {str(i): '|'.join(x) for i, x in enumerate(links)}
    text = io.StringIO()
    ini.write(text, space_around_delimiters=False)
    total, done = sum(x[2] for x in todo), 0
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
        z.writestr(SAVED, text.getvalue())
        for inner, source, length in todo:
            tick(done, total)
            z.write(source, inner)
            done += length
    return skipped


def _info(path: str) -> configparser.ConfigParser | None:
    if not os.path.isfile(path) or not zipfile.is_zipfile(path):
        return None
    ini = configparser.ConfigParser(interpolation=None)
    ini.optionxform = str
    try:
        with zipfile.ZipFile(path) as z:
            ini.read_string(z.read(SAVED).decode('utf-8'))
    except (KeyError, OSError, ValueError, RuntimeError, configparser.Error, zipfile.BadZipFile):
        return None
    return ini if ini.has_section('Site') else None


def saved(path: str) -> dict[str, str]:
    """I dati di un sito salvato da py-LAMP; vuoto se e' un altro archivio."""
    ini = _info(path)
    keys = ('Name', 'Kind', 'Public', 'Php', 'Admin', 'Engine', 'Databases', 'Url', 'Folder', 'Https')
    return {k: ini['Site'].get(k, '') for k in keys} if ini else {}


def restore(layout, archive: str, name: str, dest: str, tick: Tick = nothing) -> list[str] | None:
    """Estrae una cartella di un sito salvato, cartelle vuote e collegamenti
    interni compresi; None se nello zip non c'e'."""
    with zipfile.ZipFile(archive) as z:
        inside = [n for n in z.namelist() if n.startswith(name + '/')]
    if not inside:
        return None
    os.makedirs(dest, exist_ok=True)
    if any(not n.endswith('/') for n in inside):
        extract(layout, archive, dest, tick, name, '0')
    folders = [n for n in inside if n.endswith('/')]
    for rel in plan(folders, name, '0').values() if folders else ():
        os.makedirs(long(os.path.join(dest, rel)), exist_ok=True)
    ini, lost = _info(archive), []
    for value in ini['Links'].values() if ini and ini.has_section('Links') else ():
        tree, rel, to = (value.split('|') + ['', ''])[:3]
        if tree == name:
            plan([rel, to], strip='0')          # solo percorsi dentro la cartella
            if not make_link(dest, rel, to):
                lost.append(rel)
    return lost
