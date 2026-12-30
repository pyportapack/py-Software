# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Impostazioni (py-LAMP.ini) ed elenco dei siti (sites.ini), in UTF-8."""
from __future__ import annotations

import configparser
import os
import re
from dataclasses import dataclass, field

DEFAULT_PHP = '8.4'
DEFAULT_ENGINE = 'mariadb-11.8'
# Utente e password proteggono un sito dagli altri siti, non dalla rete: i server
# rispondono solo a questo PC. Dalle opzioni se ne puo' scegliere un'altra.
DB_PASSWORD = '1Pa$$w0rd'
ADMIN = 'admin'                 # dei siti creati gia' pronti
OLD_EMAIL = 'admin@example.com'     # la predefinita fino alla 1.0, scritta anche in py-LAMP.ini
NAME_RE = re.compile(r'[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?')


def _parser() -> configparser.ConfigParser:
    p = configparser.ConfigParser(interpolation=None, strict=False)
    p.optionxform = str
    return p


def _save(p: configparser.ConfigParser, path: str) -> None:
    """Scrittura sicura: se manca lo spazio o si toglie la chiavetta resta il
    file di prima."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        p.write(f, space_around_delimiters=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


@dataclass
class Settings:
    http_port: int = 80
    https_port: int = 443           # aperta solo se un sito usa HTTPS
    db_port: int = 3306
    php: str = DEFAULT_PHP
    engine: str = DEFAULT_ENGINE
    mail: bool = True               # Mailpit acceso: riceve la posta di tutti i siti
    redis: bool = True              # Redis acceso
    mail_port: int = 1025           # Mailpit: ricezione (SMTP)
    mail_web_port: int = 8025       # Mailpit: pagina web
    redis_port: int = 6379
    language: str = ''              # vuota: quella di Windows
    start_servers: bool = False     # avvia i server all'apertura del pannello
    db_password: str = field(default='', repr=False)     # vuota: DB_PASSWORD
    unattended: bool = True         # i siti nuovi nascono gia' pronti all'uso
    site_language: str = ''         # lingua dei siti nuovi; vuota: inglese
    admin_user: str = ADMIN
    admin_email: str = ''           # vuota: admin@<sito>.localhost
    backup_dir: str = ''            # ultima cartella dei backup; relativa alla suite se ne fa parte
    engine_ports: dict[str, int] = field(default_factory=dict)      # porte degli altri motori

    _KEYS = {'HttpPort': 'http_port', 'HttpsPort': 'https_port', 'DbPort': 'db_port', 'Php': 'php', 'Engine': 'engine',
             'Mailpit': 'mail', 'Redis': 'redis', 'MailPort': 'mail_port', 'MailWebPort': 'mail_web_port',
             'RedisPort': 'redis_port', 'Language': 'language', 'StartServers': 'start_servers',
             'DbPassword': 'db_password', 'Unattended': 'unattended', 'SiteLanguage': 'site_language',
             'AdminUser': 'admin_user', 'AdminEmail': 'admin_email', 'BackupFolder': 'backup_dir'}

    @classmethod
    def load(cls, path: str) -> 'Settings':
        p, s = _parser(), cls()
        p.read(path, encoding='utf-8-sig')
        if p.has_section('Options'):
            o = p['Options']
            for key, name in cls._KEYS.items():
                if key not in o:
                    continue
                old, raw = getattr(s, name), o[key].strip()
                if isinstance(old, bool):
                    setattr(s, name, raw.lower() in ('true', '1', 'yes', 'si'))
                elif isinstance(old, int):
                    if raw.isdigit() and 0 < int(raw) < 65536:
                        setattr(s, name, int(raw))
                elif name == 'db_password':
                    s.db_password = raw if valid_password(raw) else ''
                elif name in VALID:
                    if VALID[name](raw):
                        setattr(s, name, raw)
                elif raw or name == 'language':
                    setattr(s, name, raw)
        if p.has_section('EnginePorts'):
            for engine, raw in p['EnginePorts'].items():
                if raw.isdigit() and 0 < int(raw) < 65536:
                    s.engine_ports[engine] = int(raw)
        if s.admin_email == OLD_EMAIL:
            s.admin_email = ''
        return s

    def backup_folder(self, root: str) -> str:
        """L'ultima usata, se c'e' ancora; altrimenti Documents\\LAMP."""
        folder = os.path.normpath(os.path.join(root, self.backup_dir)) if self.backup_dir else ''
        if not os.path.isdir(folder):
            folder = os.path.join(root, 'Documents', 'LAMP')
            os.makedirs(folder, exist_ok=True)
        return folder

    def keep_backup_folder(self, root: str, folder: str) -> None:
        """Dentro la suite senza la lettera, che puo' cambiare."""
        folder, root = os.path.abspath(folder), os.path.abspath(root)
        inside = (os.path.normcase(folder) + os.sep).startswith(os.path.normcase(root).rstrip(os.sep) + os.sep)
        self.backup_dir = os.path.relpath(folder, root) if inside else folder

    def email_for(self, name: str) -> str:
        """L'e-mail dell'amministratore di un sito nuovo."""
        return self.admin_email or f'{self.admin_user}@{name}.localhost'

    def site_password(self) -> str:
        """La password del database dei siti nuovi e importati."""
        return self.db_password or DB_PASSWORD

    def port_of(self, engine: str) -> int:
        """La porta di un motore: quella scelta per il predefinito, le successive
        per gli altri. Una volta data non cambia, perche' sta nei file dei siti."""
        if engine == self.engine:
            return self.db_port
        if self.engine_ports.get(engine, self.db_port) == self.db_port:
            used, port = self.ports(), self.db_port + 1
            while port in used:
                port += 1
            self.engine_ports[engine] = port
        return self.engine_ports[engine]

    def ports(self) -> set[int]:
        return {self.http_port, self.https_port, self.db_port, self.mail_port, self.mail_web_port, self.redis_port,
                *self.engine_ports.values()}

    def save(self, path: str) -> None:
        p = _parser()
        p.read(path, encoding='utf-8-sig')
        if not p.has_section('Options'):
            p.add_section('Options')
        for key, name in self._KEYS.items():
            v = getattr(self, name)
            p['Options'][key] = str(v).lower() if isinstance(v, bool) else str(v)
        p['EnginePorts'] = {k: str(v) for k, v in self.engine_ports.items()}
        _save(p, path)


@dataclass
class Site:
    name: str
    public: str = ''            # sottocartella pubblica ('public' per Laravel)
    php: str = ''               # vuota: quella predefinita
    kind: str = ''              # WordPress, Laravel, PHP, HTML...
    engine: str = ''            # motore e serie del suo database
    databases: list[str] = field(default_factory=list)
    user: str = ''              # utente del database creato da py-LAMP
    origin: str = ''            # da dove e' stato importato
    admin: str = ''             # amministratore creato da py-LAMP
    data: bool = False          # ha dati fuori dal sito, in User\\LAMP\\data\\<sito>
    no_update: bool = False     # WordPress: non si aggiorna da solo
    https: bool = False

    def url(self, settings: Settings) -> str:
        scheme, port, usual = (('https', settings.https_port, 443) if self.https
                               else ('http', settings.http_port, 80))
        return f'{scheme}://{self.name}.localhost' + ('' if port == usual else f':{port}')


def valid_password(text: str) -> bool:
    """Finisce nei file dei siti (PHP, .env): niente spazi, virgolette e barre
    rovesciate, che ogni formato scrive a modo suo."""
    return bool(re.fullmatch(r'''[!-~]{1,64}''', text)) and not re.search(r'''["'\\`]''', text)


def valid_admin(text: str) -> bool:
    """Va bene per tutti i programmi: Moodle vuole solo minuscole."""
    return bool(re.fullmatch(r'[a-z][a-z0-9_]{2,19}', text))


def valid_email(text: str) -> bool:
    return bool(re.fullmatch(r'[\w.+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}', text, re.A))


def valid_language(text: str) -> bool:
    return bool(re.fullmatch(r'([a-z]{2,3}([_-][A-Za-z]{2,8})?)?', text))


VALID = {'site_language': valid_language, 'admin_user': valid_admin,
         'admin_email': lambda text: not text or valid_email(text)}


def valid_name(name: str) -> bool:
    """Il nome diventa un indirizzo (nome.localhost) e una cartella."""
    return bool(NAME_RE.fullmatch(name)) and name != 'localhost'


def clean_name(text: str) -> str:
    """Un nome valido ricavato da quello di una cartella; i trattini doppi e
    tripli restano."""
    name = re.sub(r'[^a-z0-9-]', '-', text.strip().lower()).strip('-')[:63].strip('-')
    return name if valid_name(name) else 'sito'


def free_name(wanted: str, taken, limit: int = 63) -> str:
    """wanted, oppure wanted-1, wanted-2... se e' gia' preso."""
    taken = {t.lower() for t in taken}
    name, n = wanted[:limit].rstrip('-'), 1
    while name.lower() in taken:
        tail = f'-{n}'
        name, n = wanted[:limit - len(tail)].rstrip('-') + tail, n + 1
    return name


class SiteList:
    def __init__(self, path: str):
        self.path = path
        self.sites: dict[str, Site] = {}
        p = _parser()
        p.read(path, encoding='utf-8-sig')
        for name in p.sections():
            if not valid_name(name):
                continue
            o = p[name]
            self.sites[name] = Site(
                name, o.get('Public', ''), o.get('Php', ''), o.get('Kind', ''), o.get('Engine', ''),
                [d for d in o.get('Databases', '').split('|') if d], o.get('User', ''), o.get('Origin', ''),
                o.get('Admin', ''), *(o.get(key, '') == 'true' for key in ('Data', 'NoUpdate', 'Https')))

    def __iter__(self):
        return iter(sorted(self.sites.values(), key=lambda s: s.name))

    def __len__(self):
        return len(self.sites)

    def get(self, name: str) -> Site | None:
        return self.sites.get(name)

    def put(self, site: Site) -> None:
        if not valid_name(site.name):
            raise ValueError(site.name)
        self.sites[site.name] = site
        self.save()

    def remove(self, name: str) -> None:
        self.sites.pop(name, None)
        self.save()

    def save(self) -> None:
        p = _parser()
        for s in self:
            p[s.name] = {'Public': s.public, 'Php': s.php, 'Kind': s.kind, 'Engine': s.engine,
                         'Databases': '|'.join(s.databases), 'User': s.user, 'Origin': s.origin, 'Admin': s.admin,
                         'Data': 'true' if s.data else '', 'NoUpdate': 'true' if s.no_update else '',
                         'Https': 'true' if s.https else ''}
        _save(p, self.path)
