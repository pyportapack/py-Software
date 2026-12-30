# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Copie di cartelle e zip, con avanzamento e annullamento."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

Tick = Callable[[int, int], None]


class Cancelled(Exception):
    pass


def nothing(done: int, total: int) -> None:
    pass


def long(path: str) -> str:
    """Percorsi oltre i 260 caratteri (node_modules, vendor)."""
    path = os.path.abspath(path)
    if path.startswith('\\\\?\\'):
        return path
    return '\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path


def _is_link(entry: os.DirEntry) -> bool:
    return entry.is_symlink() or entry.is_junction()


def walk(folder: str):
    """(percorso relativo, voce) di file, cartelle e collegamenti; nei
    collegamenti non si entra."""
    stack = ['']
    while stack:
        rel = stack.pop()
        with os.scandir(long(os.path.join(folder, rel))) as it:
            for e in it:
                r = os.path.join(rel, e.name)
                if not _is_link(e) and e.is_dir():
                    stack.append(r)
                yield r, e


def size(folder: str) -> tuple[int, int]:
    """(file, byte) di una cartella."""
    files = total = 0
    for _, e in walk(folder):
        if not _is_link(e) and e.is_file():
            files += 1
            total += e.stat().st_size
    return files, total


def copy_tree(source: str, dest: str, tick: Tick = nothing, skip=lambda rel: False) -> list[str]:
    """Copia source in dest, che non deve esistere. I collegamenti verso
    l'interno della cartella (public\\storage di Laravel) si rifanno nella
    copia; gli altri si saltano e tornano nell'elenco restituito."""
    if os.path.exists(long(dest)):
        raise FileExistsError(dest)
    todo, links, total, done = [], [], 0, 0
    os.makedirs(long(dest))
    for rel, e in walk(source):             # le cartelle arrivano prima del contenuto
        if skip(rel):
            continue
        if _is_link(e):
            links.append(rel)
        elif e.is_dir():
            os.makedirs(long(os.path.join(dest, rel)), exist_ok=True)
        else:
            todo.append((e.path, long(os.path.join(dest, rel)), e.stat().st_size))
            total += todo[-1][2]

    def copy(item):
        shutil.copy2(item[0], item[1])
        return item[2]
    # Tanti file piccoli: piu' copie insieme sono molto piu' veloci.
    with ThreadPoolExecutor(8) as pool:
        work = [pool.submit(copy, item) for item in todo]
        try:
            for one in work:
                done += one.result()
                tick(done, total)
        except BaseException:
            pool.shutdown(wait=True, cancel_futures=True)
            raise
    return [rel for rel in links if not _relink(source, dest, rel)]


def _relink(source: str, dest: str, rel: str) -> bool:
    inside = link_target(source, rel)
    return bool(inside) and make_link(dest, rel, inside)


def link_target(folder: str, rel: str) -> str:
    """Dove porta un collegamento, se resta dentro la cartella; altrimenti ''."""
    try:
        inside = os.path.relpath(os.path.realpath(os.path.join(folder, rel)), os.path.realpath(folder))
    except (OSError, ValueError):
        return ''
    return '' if inside.startswith('..') or os.path.isabs(inside) else inside


def make_link(dest: str, rel: str, inside: str) -> bool:
    import _winapi
    try:
        new = os.path.join(dest, inside)
        if not os.path.isdir(new):
            return False
        os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
        _winapi.CreateJunction(os.path.abspath(new), os.path.abspath(os.path.join(dest, rel)))
        return True
    except (OSError, ValueError):       # per esempio una chiavetta exFAT
        return False


def unlink_inside(folder: str) -> dict[str, str]:
    """Toglie i collegamenti che restano dentro la cartella, da rifare con
    make_link dopo averle cambiato nome: portano a un percorso completo."""
    links = {rel: link_target(folder, rel) for rel, e in list(walk(folder)) if e.is_junction()}
    links = {rel: inside for rel, inside in links.items() if inside}
    for rel in links:
        os.rmdir(os.path.join(folder, rel))
    return links


def locked(folder: str, seconds: float = 8) -> list[str]:
    """I file della cartella che un altro programma tiene aperti."""
    import time
    create = ctypes.WinDLL('kernel32', use_last_error=True)
    create.CreateFileW.restype = wt.HANDLE
    create.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
    create.CloseHandle.argtypes = [wt.HANDLE]
    out, end = [], time.monotonic() + seconds
    try:
        for _, e in walk(folder):
            if time.monotonic() > end or len(out) >= 20:
                break
            if _is_link(e) or e.is_dir():
                continue
            # lettura senza condividere il file: riesce solo se nessuno lo usa
            handle = create.CreateFileW(e.path, 0x80000000, 0, None, 3, 0, None)
            if handle == wt.HANDLE(-1).value:
                if ctypes.get_last_error() == 32:
                    out.append(e.path.removeprefix('\\\\?\\'))
            else:
                create.CloseHandle(handle)
    except OSError:
        pass
    return out


def warm(folder: str, tick: Tick = nothing) -> None:
    """Legge una volta i file PHP appena scritti: l'antivirus li controlla alla
    prima lettura e cosi' lo fa qui, a piu' file insieme, e non un file alla
    volta mentre l'utente aspetta la prima pagina."""
    names = [e.path for _, e in walk(folder) if e.name.lower().endswith('.php') and not _is_link(e)]

    def read(path):
        try:
            with open(path, 'rb') as f:
                f.read()
        except OSError:
            pass
    with ThreadPoolExecutor(8) as pool:
        try:
            for i, _ in enumerate(pool.map(read, names)):
                if i % 50 == 0:
                    tick(i, len(names))
        except BaseException:
            pool.shutdown(wait=True, cancel_futures=True)
            raise


def remove_tree(folder: str) -> None:
    """Cancella una cartella creata da py-LAMP, file di sola lettura (.git)
    compresi, senza seguire i collegamenti."""
    if not os.path.isdir(long(folder)):
        return

    def retry(func, path, exc):
        os.chmod(path, 0o700)
        func(path)
    shutil.rmtree(long(folder), onexc=retry)


class _FileOp(ctypes.Structure):
    _fields_ = [('hwnd', wt.HWND), ('wFunc', wt.UINT), ('pFrom', ctypes.c_void_p), ('pTo', ctypes.c_void_p),
                ('fFlags', ctypes.c_uint16), ('fAnyOperationsAborted', wt.BOOL),
                ('hNameMappings', ctypes.c_void_p), ('lpszProgressTitle', wt.LPCWSTR)]


def busy(folder: str) -> bool:
    """Se un programma ha aperto un file della cartella, o ci sta lavorando
    dentro, Windows non la lascia rinominare."""
    probe = folder.rstrip('\\/') + '.busy'
    try:
        os.rename(folder, probe)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    os.rename(probe, folder)
    return False


def recycle(folder: str) -> bool:
    """Nel Cestino. Dove il Cestino non c'e' (chiavette) Windows chiede
    conferma prima di cancellare; False se l'utente rinuncia."""
    buf = ctypes.create_unicode_buffer(os.path.abspath(folder) + '\0')
    op = _FileOp(None, 3, ctypes.addressof(buf), None, 0x40 | 0x10 | 0x4000, False, None, None)
    r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return r == 0 and not op.fAnyOperationsAborted
