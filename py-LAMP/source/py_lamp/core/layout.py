# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Le cartelle di py-LAMP dentro la suite py-PortaPack."""
from __future__ import annotations

import os
import sys


class Layout:
    r"""root e' la cartella py-PortaPack che contiene Bin, Lib e User.

    Bin\LAMP        pannello e versioni incluse (sostituita dagli aggiornamenti)
    Lib\LAMP        versioni scaricate dal pannello
    User\LAMP       impostazioni, configurazioni generate, log e:
        www\<sito>          i file dei siti
        data\<sito>         dati che un programma vuole fuori dal sito (Moodle)
        db\<motore>\<sito>  i database: ogni motore ha la sua cartella
        mailpit, redis      messaggi ricevuti e dati di Redis
        cache               PHP gia' compilato: si puo' cancellare
    """

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.bin = os.path.join(self.root, 'Bin', 'LAMP')
        self.lib = os.path.join(self.root, 'Lib', 'LAMP')
        self.user = os.path.join(self.root, 'User', 'LAMP')
        self.sites = os.path.join(self.user, 'www')
        self.conf = os.path.join(self.user, 'conf')
        self.log = os.path.join(self.user, 'log')
        self.data = os.path.join(self.user, 'data')
        self.db = os.path.join(self.user, 'db')
        self.tmp = os.path.join(self.user, 'tmp')
        self.cache = os.path.join(self.user, 'cache')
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
        for folder in (self.lib, self.user, self.sites, self.conf, self.log, self.data, self.db, self.tmp,
                       self.user_recipes):
            os.makedirs(folder, exist_ok=True)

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
