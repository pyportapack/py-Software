# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
r"""Prepara Bin\LAMP (Apache, MariaDB, PHP, Mailpit, Redis) dagli zip ufficiali.

    make_bin.py CARTELLA_DEGLI_ZIP CARTELLA_DI_USCITA

Le versioni e le impronte SHA-256 stanno in tools\bin.ini. Accanto agli exe si
mettono le DLL del runtime Microsoft Visual C++ (ridistribuibili) del PC che
costruisce: cosi' sul PC di chi usa la suite non serve installare nulla.
"""
from __future__ import annotations

import configparser
import hashlib
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from py_lamp.core.downloads import unpack  # noqa: E402

RUNTIME = ('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    source, out = argv
    if os.path.isdir(out) and os.listdir(out):
        print('La cartella di uscita non e\' vuota: ' + out)
        return 1
    p = configparser.ConfigParser(interpolation=None)
    p.read(os.path.join(HERE, 'bin.ini'), encoding='utf-8')
    for section in p.sections():
        s = p[section]
        archive = os.path.join(source, s['File'])
        if sha256(archive) != s['Sha256'].lower():
            print('Impronta diversa: ' + archive)
            return 1
        dest = os.path.join(out, s['Dest'])
        print('%-8s %-45s %d file' % (section, s['File'], unpack(archive, s['Sub'], dest, s['Kind'])))
        for name in s.get('Remove', '').split():
            os.remove(os.path.join(dest, name))
        if s['Kind'] == 'redis':
            shutil.copy2(os.path.join(os.path.dirname(HERE), 'licenses', 'redis-LICENSE.txt'),
                         os.path.join(dest, 'LICENSE.txt'))
        if s['Kind'] not in ('apache', 'mariadb', 'php'):       # non usano il runtime Microsoft
            continue
        target = os.path.join(dest, 'bin') if s['Kind'] != 'php' else dest
        for dll in RUNTIME:
            shutil.copy2(os.path.join(os.environ['SystemRoot'], 'System32', dll), target)
    # Runtime per le versioni scaricate dopo: vc14 (dal 2015) e vc11 (PHP 5.6).
    for name, folder, dlls in (('vc14', os.path.join(os.environ['SystemRoot'], 'System32'), RUNTIME),
                               ('vc11', os.path.join(source, 'runtime-vc11'), ('msvcr110.dll', 'msvcp110.dll'))):
        dest = os.path.join(out, 'runtime', name)
        os.makedirs(dest)
        for dll in dlls:
            shutil.copy2(os.path.join(folder, dll), dest)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
