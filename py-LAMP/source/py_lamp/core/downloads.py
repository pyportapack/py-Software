# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Versioni di PHP, MariaDB e MySQL scaricabili dai siti ufficiali."""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import time
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field

from .files import Tick, long, nothing, remove_tree
from .layout import Layout, mark_downloaded
from .versions import engine_label, engines, php_versions
from ..i18n import tr

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')
AGENT = 'py-LAMP'
PHP_BASE = 'https://downloads.php.net/~windows/releases/'
MARIADB_API = 'https://downloads.mariadb.org/rest-api/mariadb/'

# Parti degli zip che non servono a far girare i server.
SKIP_DIRS = {'apache': ('include', 'lib', 'manual', 'cgi-bin'),
             'php': ('dev', 'extras', 'lib', 'sasl2'),
             'mariadb': ('include', 'lib\\pkgconfig', 'data'),
             'mailpit': (), 'redis': (), 'php-redis': ('liblzf',),
             'mysql': ('include', 'docs', 'lib\\plugin\\debug')}
SKIP_EXT = ('.pdb', '.lib')
MAX_TEXT = 8 << 20


class DownloadError(Exception):
    pass


@dataclass
class Offer:
    kind: str                   # php, mariadb o mysql
    series: str
    version: str
    urls: list[str]
    sha256: str
    runtime: str = 'vc14'       # DLL di Visual C++ da mettere accanto
    note: str = ''
    installed: str = field(default='', compare=False)

    @property
    def key(self) -> str:
        return self.series if self.kind == 'php' else f'{self.kind}-{self.series}'

    @property
    def label(self) -> str:
        return f'PHP {self.series}' if self.kind == 'php' else engine_label(self.key)


def _open(url: str, timeout: float = 30):
    if not url.startswith('https://'):
        raise DownloadError(tr('Indirizzo non sicuro: ', 'Unsafe address: ') + url)
    r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=timeout)
    if not r.geturl().startswith('https://'):
        r.close()
        raise DownloadError(tr('Indirizzo non sicuro: ', 'Unsafe address: ') + r.geturl())
    return r


def get_text(url: str) -> str:
    try:
        with _open(url) as r:
            return r.read(MAX_TEXT).decode('utf-8')
    except (OSError, ValueError) as e:
        raise DownloadError(f'{url}: {e}') from None


def fetch(urls: list[str], path: str, digest: str, tick: Tick = nothing) -> None:
    """Scarica in path e controlla l'impronta (SHA-256, o SHA-1 se lunga 40).
    Il file resta solo se e' quello giusto; 'none': ricetta senza impronta."""
    digest, errors = digest.lower(), []
    if digest != 'none' and not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', digest):
        raise DownloadError(tr('Impronta mancante.', 'Missing checksum.'))
    for url in urls:
        h, done = hashlib.new('sha1' if len(digest) == 40 else 'sha256'), 0
        try:
            with _open(url, 60) as r, open(path, 'wb') as f:
                total = int(r.headers.get('Content-Length') or 0)
                while block := r.read(1 << 18):
                    f.write(block)
                    h.update(block)
                    done += len(block)
                    tick(done, total)
            if digest in (h.hexdigest(), 'none'):
                return
            errors.append(tr('Il file scaricato è diverso da quello atteso.',
                             'The downloaded file is not the expected one.'))
        except OSError as e:
            errors.append(f'{url}: {e}')
        except BaseException:
            os.path.exists(path) and os.remove(path)
            raise
        os.path.exists(path) and os.remove(path)
    raise DownloadError('\n'.join(errors))


def unpack(archive: str, sub: str, dest: str, kind: str, tick: Tick = nothing) -> int:
    """La cartella sub dello zip in dest, senza le parti inutili."""
    count = done = 0
    with zipfile.ZipFile(archive) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        total = sum(i.file_size for i in infos)
        for info in infos:
            name = info.filename.replace('\\', '/')
            done += info.file_size
            if not name.startswith(sub):
                continue
            rel = os.path.normpath(name[len(sub):])
            if os.path.isabs(rel) or rel.startswith('..') or ':' in rel:
                raise DownloadError(tr('Percorso non valido nello zip: ', 'Invalid path in the zip: ') + name)
            low = rel.lower()
            if low.endswith(SKIP_EXT) or any(low.startswith(d + '\\') for d in SKIP_DIRS[kind]):
                continue
            path = long(os.path.join(dest, rel))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with z.open(info) as src, open(path, 'wb') as out:
                shutil.copyfileobj(src, out, 1 << 20)
            tick(done, total)
            count += 1
    return count


# --- elenco --------------------------------------------------------------------
def fixed() -> list[Offer]:
    p = configparser.ConfigParser(interpolation=None)
    p.read(os.path.join(DATA, 'versions.ini'), encoding='utf-8')
    out = []
    for name in p.sections():
        kind, _, series = name.partition('-')
        s = p[name]
        out.append(Offer(kind, series, s['Version'], s['Url'].split(), s['Sha256'], s.get('Runtime', 'vc14')))
    return out


def parse_php(text: str) -> list[Offer]:
    out = []
    for series, data in json.loads(text).items():
        for key, build in data.items():
            if re.fullmatch(r'nts-v[cs]\d+-x64', key) and 'zip' in build:
                name = build['zip']['path']
                if re.fullmatch(r'[\w.-]+\.zip', name) and re.fullmatch(r'\d+\.\d+', series):
                    out.append(Offer('php', series, data['version'], [PHP_BASE + name, PHP_BASE + 'archives/' + name],
                                     build['zip']['sha256']))
    return out


def parse_mariadb(series: str, text: str) -> Offer | None:
    for version, data in json.loads(text).get('releases', {}).items():
        for f in data.get('files', ()):
            name = f.get('file_name', '')
            if name == f'mariadb-{version}-winx64.zip':
                return Offer('mariadb', series, version, [
                    f'{MARIADB_API}{version}/{name}',
                    f'https://archive.mariadb.org/mariadb-{version}/winx64-packages/{name}'],
                    f['checksum']['sha256sum'])
    return None


def catalog(layout: Layout) -> tuple[list[Offer], list[str]]:
    """(versioni scaricabili, errori). Senza rete resta l'elenco fisso."""
    offers, errors = {o.key: o for o in fixed()}, []
    try:
        for o in parse_php(get_text(PHP_BASE + 'releases.json')):
            offers[o.key] = o
    except (DownloadError, ValueError, KeyError, AttributeError) as e:
        errors.append(f'PHP: {e}')
    try:
        for r in json.loads(get_text(MARIADB_API))['major_releases']:
            series = r['release_id']
            if r['release_status'] == 'Stable' and re.fullmatch(r'\d+\.\d+', series):
                o = parse_mariadb(series, get_text(f'{MARIADB_API}{series}/latest/'))
                if o:
                    o.note = 'LTS' if 'Long' in (r['release_support_type'] or '') else ''
                    offers[o.key] = o
    except (DownloadError, ValueError, KeyError, AttributeError) as e:
        errors.append(f'MariaDB: {e}')
    have = {**php_versions(layout), **engines(layout)}
    for o in offers.values():
        o.installed = have.get(o.key, '')
    order = {'php': 0, 'mariadb': 1, 'mysql': 2}
    return sorted(offers.values(), key=lambda o: (order[o.kind], [-int(x) for x in o.series.split('.')])), errors


def install(layout: Layout, offer: Offer, tick: Tick = nothing) -> str:
    """Scarica e prepara una versione in Bin\\LAMP. Si lavora a parte e si
    rinomina alla fine: una versione a meta' non si vede mai."""
    layout.create()
    folder = os.path.join(layout.bin, offer.kind, offer.series)
    if os.path.exists(folder):
        raise DownloadError(tr(f'{offer.label} è già installato.', f'{offer.label} is already installed.'))
    work = os.path.join(layout.bin, offer.kind, '.nuova-' + uuid.uuid4().hex[:8])
    archive = work + '.zip'
    os.makedirs(work)
    try:
        fetch(offer.urls, archive, offer.sha256, tick)
        with zipfile.ZipFile(archive) as z:
            tops = {n.replace('\\', '/').split('/')[0] for n in z.namelist()}
        unpack(archive, '' if offer.kind == 'php' else tops.pop() + '/', work, offer.kind, tick)
        runtime = os.path.join(layout.bin, 'runtime', offer.runtime)
        target = work if offer.kind == 'php' else os.path.join(work, 'bin')
        for name in os.listdir(runtime):
            if not os.path.exists(os.path.join(target, name)):
                shutil.copy2(os.path.join(runtime, name), target)
        mark_downloaded(work)
        for attempt in range(20):           # l'antivirus puo' tenere aperti i file nuovi
            try:
                os.rename(work, folder)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.5)
        return folder
    finally:
        if os.path.exists(archive):
            os.remove(archive)
        remove_tree(work)
