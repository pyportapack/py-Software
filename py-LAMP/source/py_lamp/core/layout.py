# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Le cartelle di py-LAMP dentro la suite py-PortaPack."""
from __future__ import annotations

import os
import sys


DOWNLOADED = '.scaricata'       # nella cartella di una versione installata dal pannello


def mark_downloaded(folder: str) -> None:
    open(os.path.join(folder, DOWNLOADED), 'w').close()


def is_downloaded(folder: str) -> bool:
    """False per le versioni incluse nel pacchetto, che non si eliminano."""
    return os.path.isfile(os.path.join(folder, DOWNLOADED))


class Layout:
    r"""root e' la cartella py-PortaPack che contiene Bin e User.

    Bin\LAMP        pannello, versioni incluse e versioni scaricate dal pannello
                    (un aggiornamento aggiunge e sostituisce i suoi file, non
                    svuota la cartella)
    User\LAMP       impostazioni, configurazioni generate, log e:
        www\<sito>          i file dei siti
        data\<sito>         dati che un programma vuole fuori dal sito (Moodle)
        db\<motore>\<sito>  i database: ogni motore ha la sua cartella
        mailpit, redis      messaggi ricevuti e dati di Redis
        cert                autorita' e certificati per HTTPS, diversi in ogni suite
        cache               PHP gia' compilato: si puo' cancellare
    """

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.bin = os.path.join(self.root, 'Bin', 'LAMP')
        self.user = os.path.join(self.root, 'User', 'LAMP')
        self.sites = os.path.join(self.user, 'www')
        self.conf = os.path.join(self.user, 'conf')
        self.log = os.path.join(self.user, 'log')
        self.data = os.path.join(self.user, 'data')
        self.db = os.path.join(self.user, 'db')
        self.tmp = os.path.join(self.user, 'tmp')
        self.cache = os.path.join(self.user, 'cache')
        self.cert = os.path.join(self.user, 'cert')
        self.ca_bundle = os.path.join(self.cert, 'ca-bundle.crt')
        self.settings = os.path.join(self.user, 'py-LAMP.ini')
        self.sites_ini = os.path.join(self.user, 'sites.ini')
        self.apache = os.path.join(self.bin, 'apache')
        self.mailpit = os.path.join(self.bin, 'mailpit', 'mailpit.exe')
        self.redis = os.path.join(self.bin, 'redis', 'redis-server.exe')
        self.mail_data = os.path.join(self.user, 'mailpit')
        self.redis_data = os.path.join(self.user, 'redis')
        self.recipes = os.path.join(self.bin, 'recipes')
        if not getattr(sys, 'frozen', False):       # dai sorgenti: quelle del repository
            self.recipes = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                        'recipes')
        self.user_recipes = os.path.join(self.user, 'recipes')

    @classmethod
    def find(cls, root: str | None = None) -> 'Layout':
        """La suite del programma compilato (Bin\\LAMP\\py-LAMP.exe), oppure
        quella indicata da --root o dalla variabile PYLAMP_ROOT."""
        root = root or os.environ.get('PYLAMP_ROOT')
        if root:
            return cls(root)
        if not getattr(sys, 'frozen', False):
            raise SystemExit('Dai sorgenti serve --root oppure PYLAMP_ROOT.')
        folder = os.path.dirname(os.path.abspath(sys.executable))   # Bin\\LAMP
        return cls(os.path.dirname(os.path.dirname(folder)))

    def create(self) -> None:
        for folder in (self.user, self.sites, self.conf, self.log, self.data, self.db, self.tmp,
                       self.user_recipes):
            os.makedirs(folder, exist_ok=True)
        self._from_lib()

    def _from_lib(self) -> None:
        """Fino alla 1.0b1 le versioni scaricate e Composer stavano in Lib\\LAMP:
        si spostano in Bin\\LAMP. Cio' che in Bin c'e' gia' resta dov'e'."""
        old = os.path.join(self.root, 'Lib', 'LAMP')
        if not os.path.isdir(old):
            return
        moves = [('composer',)] + [(kind, name) for kind in ('php', 'mariadb', 'mysql')
                                   if os.path.isdir(os.path.join(old, kind))
                                   for name in os.listdir(os.path.join(old, kind)) if not name.startswith('.')]
        for parts in moves:
            source, target = os.path.join(old, *parts), os.path.join(self.bin, *parts)
            if not os.path.isdir(source) or os.path.exists(target):
                continue
            try:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.rename(source, target)
                if len(parts) == 2:
                    mark_downloaded(target)
            except OSError:
                pass                    # in uso: si riprova al prossimo avvio
        for folder in [os.path.join(old, k) for k in ('php', 'mariadb', 'mysql')] + [old]:
            try:
                os.rmdir(folder)        # solo se e' vuota
            except OSError:
                pass

    def site_tmp(self, name: str) -> str:
        """Cartella provvisoria di un WordPress: due che si aggiornano insieme
        non devono usare gli stessi file."""
        return os.path.join(self.tmp, 'siti', name)

    def git_bash(self) -> str:
        """Git Bash di py-Git, il terminale della suite; vuoto se non c'e'."""
        exe = os.path.join(self.root, 'Bin', 'Git', 'git-bash.exe')
        return exe if os.path.isfile(exe) else ''

    def git_home(self) -> str:
        return os.path.join(self.root, 'User', 'Git')

    def node(self) -> str:
        """Cartella di node.exe di py-NodeJS; vuota se non c'e'."""
        folder = os.path.join(self.root, 'Bin', 'NodeJS')
        return folder if os.path.isfile(os.path.join(folder, 'node.exe')) else ''
