# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Certificati per HTTPS locale, fatti con l'openssl.exe di Apache.

Ogni suite ha la sua autorita', valida solo per i nomi .localhost: anche se
qualcuno ne copiasse le chiavi non potrebbe imitare un sito vero. Quella che si
fa riconoscere a Windows (ca.crt) firma una sola volta un'autorita' intermedia
e la sua chiave si butta via; i certificati dei siti li firma l'intermedia."""
from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import ssl
import subprocess
from ctypes import wintypes as wt

from .config import write_text
from .database import new_tag
from .files import remove_tree
from .layout import Layout
from .winapi import NO_WINDOW
from ..i18n import tr

DAYS_CA, DAYS_SITE, RENEW = 3650, 800, 30 * 86400
# Solo .localhost, nessun indirizzo IP. Nei certificati dei siti mai un IP: con
# questi vincoli il controllo di Windows va in errore.
LIMITS = ('nameConstraints=critical,permitted;DNS:localhost,excluded;IP:0.0.0.0/0.0.0.0,'
          'excluded;IP:0:0:0:0:0:0:0:0/0:0:0:0:0:0:0:0')
AUTHORITY = '\n'.join(['basicConstraints=critical,CA:TRUE,pathlen:%d', 'keyUsage=critical,keyCertSign,cRLSign',
                       'extendedKeyUsage=serverAuth', 'subjectKeyIdentifier=hash', LIMITS])


class CertError(Exception):
    pass


def _openssl(layout: Layout, cwd: str, *args: str) -> bool:
    exe = os.path.join(layout.apache, 'bin', 'openssl.exe')
    if not os.path.isfile(exe):
        raise CertError(tr(f'Manca {exe}', f'{exe} is missing'))
    p = subprocess.run([exe, *args], cwd=cwd, env={**os.environ, 'OPENSSL_CONF': os.path.join(cwd, 'req.cnf')},
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    if p.returncode and args[0] != 'x509' or p.returncode and '-checkend' not in args:
        raise CertError('openssl: ' + p.stderr.decode('utf-8', 'replace').strip()[-600:])
    return not p.returncode


def _request(layout: Layout, cwd: str, key: str, name: str, *more: str) -> None:
    """Una chiave nuova con la sua richiesta (o, con -x509, il certificato)."""
    _openssl(layout, cwd, 'req', '-new', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes',
             '-sha256', '-config', 'req.cnf', '-subj', f'/CN={name}', '-keyout', key, *more)


def _sign(layout: Layout, cwd: str, csr: str, out: str, ca: str, key: str, days: int, extensions: str) -> None:
    write_text(os.path.join(cwd, 'ext.cnf'), extensions + '\nauthorityKeyIdentifier=keyid\n')
    _openssl(layout, cwd, 'x509', '-req', '-sha256', '-in', csr, '-CA', ca, '-CAkey', key,
             '-set_serial', str(int.from_bytes(os.urandom(15), 'big') + 1), '-days', str(days),
             '-extfile', 'ext.cnf', '-out', out)


def _work(layout: Layout) -> str:
    folder = os.path.join(layout.cert, 'nuovo-' + new_tag())
    os.makedirs(folder)
    write_text(os.path.join(folder, 'req.cnf'), '[req]\ndistinguished_name=dn\nx509_extensions=ca\n[dn]\n[ca]\n'
               + AUTHORITY % 1 + '\n')
    return folder


def authority(layout: Layout) -> str:
    """Il certificato dell'autorita' di questa suite, creato la prima volta."""
    path = os.path.join(layout.cert, 'ca.crt')
    if all(os.path.isfile(os.path.join(layout.cert, n)) for n in ('ca.crt', 'intermedia.crt', 'intermedia.key')):
        return path
    work = _work(layout)
    try:
        name = 'py-LAMP localhost ' + new_tag()
        _request(layout, work, 'ca.key', name, '-x509', '-days', str(DAYS_CA), '-out', 'ca.crt')
        _request(layout, work, 'intermedia.key', name + ' siti', '-out', 'intermedia.csr')
        _sign(layout, work, 'intermedia.csr', 'intermedia.crt', 'ca.crt', 'ca.key', DAYS_CA, AUTHORITY % 0)
        os.remove(os.path.join(work, 'ca.key'))
        for old in ('siti', 'localhost'):           # firmati da un'altra autorita'
            remove_tree(os.path.join(layout.cert, old))
        for n in ('intermedia.key', 'intermedia.crt', 'ca.crt'):
            os.replace(os.path.join(work, n), os.path.join(layout.cert, n))
    finally:
        remove_tree(work)
    return path


def site_folder(layout: Layout, name: str) -> str:
    """name vuoto: http://localhost, l'elenco dei siti."""
    return os.path.join(layout.cert, 'siti', name) if name else os.path.join(layout.cert, 'localhost')


def _site(layout: Layout, name: str) -> None:
    folder, host = site_folder(layout, name), f'{name}.localhost' if name else 'localhost'
    crt, key = os.path.join(folder, 'sito.crt'), os.path.join(folder, 'sito.key')
    if os.path.isfile(crt) and os.path.isfile(key) and _openssl(
            layout, folder, 'x509', '-checkend', str(RENEW), '-noout', '-in', 'sito.crt'):
        return
    work = _work(layout)
    try:
        # nel nome comune al massimo 64 caratteri: quello vero e' in subjectAltName
        _request(layout, work, 'sito.key', host if len(host) <= 64 else 'py-LAMP', '-out', 'sito.csr')
        _sign(layout, work, 'sito.csr', 'sito.crt', os.path.join(layout.cert, 'intermedia.crt'),
              os.path.join(layout.cert, 'intermedia.key'), DAYS_SITE, '\n'.join([
                  'basicConstraints=critical,CA:FALSE', 'keyUsage=critical,digitalSignature',
                  'extendedKeyUsage=serverAuth',
                  f'subjectAltName=DNS:{host}' + (f',DNS:*.{host}' if name else '')]))
        with open(os.path.join(work, 'sito.crt'), 'ab') as out, open(
                os.path.join(layout.cert, 'intermedia.crt'), 'rb') as f:
            shutil.copyfileobj(f, out)
        os.makedirs(folder, exist_ok=True)
        for n in ('sito.key', 'sito.crt'):
            os.replace(os.path.join(work, n), os.path.join(folder, n))
    finally:
        remove_tree(work)


def prepare(layout: Layout, names: list[str]) -> None:
    """Prima di avviare Apache: i certificati che mancano o stanno per scadere e
    l'elenco delle autorita' per PHP e curl."""
    os.makedirs(layout.cert, exist_ok=True)
    ca = authority(layout)
    for name in ['', *names]:
        _site(layout, name)
    text = ''
    for path in (os.path.join(layout.bin, 'cacert.pem'), ca):
        if os.path.isfile(path):
            with open(path, encoding='utf-8') as f:
                text += f.read().rstrip() + '\n\n'
    write_text(layout.ca_bundle, text)


# --- Windows -------------------------------------------------------------------
class _Blob(ctypes.Structure):
    _fields_ = [('size', wt.DWORD), ('data', ctypes.c_char_p)]


def _store():
    """Le autorita' riconosciute dall'utente di Windows (niente amministratore)."""
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    api.CertOpenStore.restype = api.CertFindCertificateInStore.restype = ctypes.c_void_p
    api.CertOpenStore.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.LPCWSTR]
    api.CertFindCertificateInStore.argtypes = [ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_void_p,
                                               ctypes.c_void_p]
    api.CertAddEncodedCertificateToStore.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_char_p, wt.DWORD, wt.DWORD,
                                                     ctypes.c_void_p]
    api.CertDeleteCertificateFromStore.argtypes = api.CertFreeCertificateContext.argtypes = [ctypes.c_void_p]
    api.CertCloseStore.argtypes = [ctypes.c_void_p, wt.DWORD]
    store = api.CertOpenStore(10, 0, None, 0x10000, 'ROOT')
    if not store:
        raise CertError(ctypes.FormatError(ctypes.get_last_error()))
    return api, store


def _find(api, store, der: bytes):
    digest = hashlib.sha1(der).digest()
    return api.CertFindCertificateInStore(store, 1, 0, 0x10000, ctypes.byref(_Blob(len(digest), digest)), None)


def _der(layout: Layout) -> bytes:
    try:
        with open(os.path.join(layout.cert, 'ca.crt'), encoding='ascii') as f:
            return ssl.PEM_cert_to_DER_cert(f.read())
    except (OSError, ValueError):
        return b''


def trusted(layout: Layout) -> bool:
    der = _der(layout)
    if not der:
        return False
    api, store = _store()
    try:
        found = _find(api, store, der)
        if found:
            api.CertFreeCertificateContext(found)
        return bool(found)
    finally:
        api.CertCloseStore(store, 0)


def _done(ok: int) -> bool:
    """False se l'utente ha detto di no alla domanda di Windows."""
    if not ok and (error := ctypes.get_last_error()) & 0xFFFF != 1223:
        raise CertError(ctypes.FormatError(error))
    return bool(ok)


def trust(layout: Layout) -> bool:
    """Windows mostra la sua domanda di conferma."""
    os.makedirs(layout.cert, exist_ok=True)
    authority(layout)
    der, (api, store) = _der(layout), _store()
    try:
        return _done(api.CertAddEncodedCertificateToStore(store, 1, der, len(der), 3, None))
    finally:
        api.CertCloseStore(store, 0)


def untrust(layout: Layout) -> bool:
    der, (api, store) = _der(layout), _store()
    try:
        found = _find(api, store, der) if der else None
        return _done(api.CertDeleteCertificateFromStore(found)) if found else True
    finally:
        api.CertCloseStore(store, 0)
