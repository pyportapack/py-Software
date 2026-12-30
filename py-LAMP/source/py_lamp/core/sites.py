# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Operazioni sui siti: creazione, importazione, indirizzi, eliminazione,
passaggio dei database a un altro motore. Se una fallisce o si annulla, si
toglie solo quello che aveva creato lei."""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Callable

from . import appconfig, archives, config, files
from .database import Client, DbError, ident, new_tag
from .services import ServiceError, Servers
from .settings import Site, free_name, valid_name
from .versions import clash, engine_label, engines, php_versions
from .winapi import NO_WINDOW
from ..i18n import tr

REPLACE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'replace.php')

DB_PHP = '// Dati del database creati da py-LAMP'

# report(testo, fatto, totale): il pannello mostra l'avanzamento; per annullare
# solleva files.Cancelled.
Report = Callable[[str, int, int], None]


def quiet(message: str, done: int, total: int) -> None:
    pass


class Missing(ServiceError):
    """Versione non installata: il pannello chiede se installarla."""
    def __init__(self, kind: str, version: str):
        label = f'PHP {version}' if kind == 'php' else engine_label(version)
        super().__init__(tr(f'{label} non è installato.', f'{label} is not installed.'))
        self.kind, self.version = kind, version


class AlreadyThere(ServiceError):
    """Nel motore di arrivo c'e' gia' un database con quel nome, di nessun
    altro sito: di solito la copia rimasta da un passaggio precedente."""
    def __init__(self, engine: str, names: list[str]):
        super().__init__(tr(f'{engine_label(engine)} ha già il database "{names[0]}".',
                            f'{engine_label(engine)} already has the database "{names[0]}".'))
        self.engine, self.names = engine, names


@dataclass
class Result:
    name: str
    ok: bool = True
    error: str = ''
    files: int = 0
    tables: int = 0
    rows: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass
class Request:
    """Un sito da importare, con le scelte fatte nell'elenco."""
    folder: str                 # cartella o zip
    name: str
    public: str = ''
    php: str = ''
    database: str = ''          # database dell'origine; vuoto: nessuno
    sql: str = ''               # oppure un file .sql
    urls: list[str] = field(default_factory=list)
    origin: str = ''
    engine: str = ''            # motore di arrivo; vuoto: il predefinito


def base_url(url: str) -> str:
    return re.sub(r'/+$', '', url.strip())


def url_pairs(old: list[str], new: str) -> list[list[str]]:
    """Coppie vecchio-nuovo, http e https, dalle piu' lunghe."""
    out = {}
    for url in old:
        m = re.match(r'https?://(.+)$', base_url(url), re.I)
        if m:
            for scheme in ('http', 'https'):
                out[f'{scheme}://{m[1]}'] = new
    out = {a: b for a, b in out.items() if a.lower() != b.lower()}
    return [[a, b] for a, b in sorted(out.items(), key=lambda x: -len(x[0]))]


class Sites:
    def __init__(self, servers: Servers):
        self.servers, self.layout = servers, servers.layout
        self.settings, self.list = servers.settings, servers.sites

    # --- nomi ------------------------------------------------------------------
    def folder(self, name: str) -> str:
        return os.path.join(self.layout.sites, name)

    def data_folder(self, site: Site) -> str:
        """I dati che un programma tiene fuori dal sito (moodledata)."""
        return os.path.join(self.layout.data, site.name)

    def taken(self) -> set[str]:
        names = {s.name for s in self.list}
        if os.path.isdir(self.layout.sites):
            names |= {n.lower() for n in os.listdir(self.layout.sites)}
        if os.path.isdir(self.layout.data):
            names |= {n.lower() for n in os.listdir(self.layout.data)}
        return names

    def free(self, wanted: str) -> str:
        return free_name(wanted, self.taken())

    def check_name(self, name: str) -> None:
        if not valid_name(name):
            raise ServiceError(tr('Nome non valido: solo lettere minuscole, cifre e trattini.',
                                  'Invalid name: only lowercase letters, digits and hyphens.'))
        if name in self.taken():
            raise ServiceError(tr(f'Esiste già un sito o una cartella "{name}".',
                                  f'A site or folder "{name}" already exists.'))

    # --- database --------------------------------------------------------------
    def _names(self, client: Client, name: str) -> tuple[str, str]:
        client.close_test()
        # Il "test" di MariaDB, se e' vuoto e di nessun sito, lascia il posto.
        if (name == 'test' and 'test' in client.databases() and not client.counts('test')
                and not any('test' in s.databases for s in self.list)):
            client.drop('test')
        return self._free_names(client, name)

    @staticmethod
    def _free_names(client: Client, name: str) -> tuple[str, str]:
        """(database, utente) con il nome del sito, uguali tra loro; se e' gia'
        preso nome-1, nome-2... Solo oltre i 32 caratteri, che sono il massimo
        di MySQL per gli utenti, quello dell'utente si accorcia."""
        dbs = {r[0] for r in client.sql('SHOW DATABASES')}
        users = {r[0] for r in client.sql('SELECT user FROM mysql.user') if r}
        if len(name) <= 32:
            both = free_name(name, dbs | users, 32)
            return both, both
        return free_name(name, dbs, 64), free_name(name, users, 32)

    @contextmanager
    def _undo(self, site: Site):
        """Toglie cartella, database e utente creati qui se qualcosa va storto."""
        made = {'folder': '', 'dbs': [], 'user': '', 'extra': ''}
        try:
            yield made
        except BaseException:
            if made['dbs'] or made['user']:
                try:
                    client = self.servers.client(site.engine)
                    for db in made['dbs']:
                        client.drop(db)
                    if made['user']:
                        client.drop_user(made['user'])
                except (DbError, ServiceError):
                    pass
            for key in ('folder', 'extra'):
                if made[key]:
                    files.remove_tree(made[key])
            if self.list.get(site.name) is site:
                self.list.remove(site.name)
            raise

    def create_db(self, site: Site, made: dict) -> tuple[str, str, str]:
        """Database vuoto di un sito, con il suo nome, e utente uguale che puo'
        tutto ma solo li': (database, utente, password)."""
        engine = site.engine = site.engine or self.settings.engine
        self.servers.start_db(engine)
        client = self.servers.client(engine)
        (db, user), password = self._names(client, site.name), self.settings.site_password()
        client.create(db)
        made['dbs'].append(db)
        made['user'] = user
        client.grant(user, password, [db])
        site.databases, site.user = [db], user
        return db, user, password

    # --- siti nuovi ------------------------------------------------------------
    def new_empty(self, name: str, with_db: bool = False, php: str = '', engine: str = '') -> Site:
        self.check_name(name)
        site = Site(name, php=php, kind='PHP', engine=engine if with_db else '')
        with self._undo(site) as made:
            folder = made['folder'] = self.folder(name)
            os.makedirs(folder)
            page = ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"><title>%s</title></head>\n<body>\n"
                    "<h1>%s</h1>\n<p>PHP <?= PHP_VERSION ?></p>\n") % (html.escape(name), html.escape(name))
            if with_db:
                self._write_db_php(site, self.create_db(site, made)[2])
                # Fuori dalla cartella pubblica del server: .htaccess nega db.php.
                config.write_text(os.path.join(folder, '.htaccess'),
                                  '<Files "db.php">\n    Require all denied\n</Files>\n')
                page += "<?php $db = require 'db.php'; ?>\n<p>Database: <?= $db->server_info ?></p>\n"
            config.write_text(os.path.join(folder, 'index.php'), page + '</body></html>\n')
            self.list.put(site)
        self.servers.reload_apache()
        return site

    def _write_db_php(self, site: Site, password: str) -> None:
        """Il collegamento dei siti vuoti con database."""
        config.write_text(os.path.join(self.folder(site.name), 'db.php'),
                          f"<?php\n{DB_PHP}\nreturn new mysqli('127.0.0.1', "
                          f"{appconfig.php_quote(site.user)}, {appconfig.php_quote(password)}, "
                          f"{appconfig.php_quote(site.databases[0])}, {self.port(site)});\n")

    def _has_db_php(self, site: Site) -> bool:
        path = os.path.join(self.folder(site.name), 'db.php')
        if not os.path.isfile(path):
            return False
        with open(path, encoding='utf-8', errors='replace') as f:
            return DB_PHP in f.read(200)

    # --- salvataggio -----------------------------------------------------------
    def save_site(self, site: Site, path: str, report: Report = quiet) -> list[str]:
        """Tutto il sito in uno zip: www, data, database e impostazioni. Si
        ripristina con import_site. Restituisce i collegamenti non salvati."""
        trees = [('www', self.folder(site.name))]
        if site.data and os.path.isdir(self.data_folder(site)):
            trees.append(('data', self.data_folder(site)))
        for _, folder in trees:
            if (os.path.abspath(path) + os.sep).lower().startswith(os.path.abspath(folder).lower() + os.sep):
                raise ServiceError(tr('Il backup va salvato fuori dalle cartelle del sito.',
                                      'Save the backup outside the site folders.'))
        if not os.path.isdir(trees[0][1]):
            raise ServiceError(tr('La cartella del sito non c\'è più.', 'The site folder is gone.'))
        dumps, part = [], path + '.part'
        try:
            if site.databases:
                report(tr(f'{site.name}: database', f'{site.name}: database'), 0, 0)
                self.servers.start_db(site.engine)
                client = self.servers.client(site.engine)
                for db in site.databases:
                    dumps.append((db, os.path.join(self.layout.tmp, f'salva-{new_tag()}.sql')))
                    client.dump(*dumps[-1])
            skipped = archives.save(part, trees, [(f'db/{db}.sql', p) for db, p in dumps], {
                'Name': site.name, 'Kind': site.kind, 'Public': site.public, 'Php': site.php, 'Admin': site.admin,
                'Engine': site.engine if site.databases else '', 'Databases': '|'.join(site.databases),
                'Url': site.url(self.settings.http_port), 'Folder': self.folder(site.name)},
                lambda d, t: report(tr(f'{site.name}: backup', f'{site.name}: backup'), d, t))
            os.replace(part, path)
        finally:
            for p in (part, *(p for _, p in dumps)):
                if os.path.exists(p):
                    os.remove(p)
        return skipped

    # --- importazione ----------------------------------------------------------
    def import_site(self, req: Request, source_db: Client | None = None, report: Report = quiet) -> Result:
        """Copia un sito (cartella, archivio o sito salvato) e il suo database, e
        li adatta."""
        self.check_name(req.name)
        saved = archives.saved(req.folder)
        sql = os.path.join(self.layout.tmp, f'ripristina-{new_tag()}.sql')
        try:
            if saved:
                req = replace(req, public=saved['Public'], urls=[*req.urls, saved['Url']], database='', sql='')
                if saved['Databases']:
                    with zipfile.ZipFile(req.folder) as z, open(sql, 'wb') as out:
                        with z.open(f"db/{saved['Databases'].split('|')[0]}.sql") as src:
                            shutil.copyfileobj(src, out, 1 << 20)
                    req.sql = sql
            return self._import_site(req, saved, source_db, report)
        finally:
            if os.path.exists(sql):
                os.remove(sql)

    def _import_site(self, req: Request, saved: dict[str, str], source_db: Client | None, report: Report) -> Result:
        result = Result(req.name)
        site = Site(req.name, php=req.php, origin=req.origin, engine=req.engine)

        def tick(done, total):
            report(tr(f'{req.name}: copia dei file', f'{req.name}: copying files'), done, total)

        with self._undo(site) as made:
            folder = made['folder'] = self.folder(req.name)
            if saved:
                skipped = archives.restore(self.layout, req.folder, 'www', folder, tick)
                if archives.restore(self.layout, req.folder, 'data', self.data_folder(site), tick) is not None:
                    site.data, made['extra'] = True, self.data_folder(site)
            elif os.path.isfile(req.folder):
                skipped = archives.extract(self.layout, req.folder, folder, tick)
            else:
                skipped = files.copy_tree(req.folder, folder, tick)
            if skipped:
                result.warnings.append(tr('Collegamenti non copiati: ', 'Links not copied: ')
                                       + ', '.join(skipped[:5]))
            result.files = files.size(folder)[0]
            kind, public = config.detect(folder)
            site.kind, site.public = saved.get('Kind') or kind, req.public or public
            site.admin = saved.get('Admin', '')
            changed = appconfig.fix_server_files(folder, site.public, saved.get('Folder') or req.folder)
            if changed:
                result.warnings.append(tr('Adattati nella copia: ', 'Adapted in the copy: ') + ', '.join(changed))
            cfg = appconfig.read(folder, site.kind)
            old_urls = list(req.urls)
            if req.database or req.sql:
                old_urls += self._import_db(site, req, cfg, source_db, made, result, report)
            elif cfg and site.kind == 'Laravel':
                self._laravel_db(site, cfg, made, result)
            elif cfg:
                result.warnings.append(tr(f'Database "{cfg.name}" non importato.',
                                          f'Database "{cfg.name}" not imported.'))
            if site.kind == 'Moodle':
                self._moodledata(site, folder, made, result, report)
            self._address(site, folder, old_urls, result, report)
            if site.kind == 'Jekyll' and not site.public or not site.kind:
                result.warnings.append(tr('Il sito va compilato (Jekyll, npm...) prima di aprirlo.',
                                          'The site must be built (Jekyll, npm...) before opening it.'))
            files.warm(folder, lambda d, t: report(tr(f'{req.name}: controllo dei file',
                                                      f'{req.name}: checking files'), d, t))
            self.list.put(site)
        return result

    def _laravel_db(self, site, cfg, made, result) -> None:
        """Un Laravel per MySQL o MariaDB arrivato senza il suo database ne riceve
        uno vuoto, gia' scritto in .env: le tabelle le crea il suo codice."""
        db, user, password = self.create_db(site, made)
        appconfig.update(self.folder(site.name), site.kind, {'name': db, 'user': user, 'password': password},
                         self.port(site))
        result.warnings.append(tr(
            f'Database "{cfg.name}" non trovato: creato "{db}", vuoto. Per le tabelle, da "Apri il terminale" '
            'del sito: php artisan migrate',
            f'Database "{cfg.name}" not found: "{db}" was created, empty. For the tables, from the site\'s '
            '"Open a terminal": php artisan migrate'))

    def _import_db(self, site, req, cfg, source_db, made, result, report) -> list[str]:
        report(tr(f'{req.name}: database', f'{req.name}: database'), 0, 0)
        engine = site.engine = site.engine or self.settings.engine
        self.servers.start_db(engine)
        client = self.servers.client(engine)
        (db, user), password = self._names(client, site.name), self.settings.site_password()
        client.create(db)
        made['dbs'].append(db)
        dump = os.path.join(self.layout.tmp, 'importa-' + new_tag() + '.sql')
        try:
            if req.database:
                source_db.dump(req.database, dump)
                clean_dump(dump, engine)
                client.load(db, dump)
                before, after = source_db.counts(req.database), client.counts(db)
                if before != after:
                    raise ServiceError(tr('Le righe copiate non corrispondono a quelle di origine.',
                                          'The copied rows do not match the source.'))
            else:
                shutil.copyfile(req.sql, dump)
                clean_dump(dump, engine, True)
                client.load(db, dump)
                after = client.counts(db)
        finally:
            if os.path.exists(dump):
                os.remove(dump)
        result.tables, result.rows = len(after), sum(after.values())
        made['user'] = user
        client.grant(user, password, [db])
        site.databases, site.user = [db], user
        folder = self.folder(site.name)
        written = appconfig.update(folder, site.kind, {'name': db, 'user': user, 'password': password},
                                   self.port(site))
        if not written and self._has_db_php(site):
            self._write_db_php(site, password)
        elif not written:
            path = self._write_details(site, password)
            result.warnings.append(tr(f'Dati del database da scrivere a mano nel sito: {path}',
                                      f'Database details to enter in the site by hand: {path}'))
        if site.kind == 'WordPress' and cfg:
            table = ident(cfg.prefix + 'options')
            try:
                return [r[1] for r in client.sql(
                    f"SELECT option_name, option_value FROM {table} WHERE option_name IN ('siteurl','home')", db)
                    if len(r) > 1]
            except DbError:
                result.warnings.append(tr('Tabella delle opzioni di WordPress non trovata.',
                                          'WordPress options table not found.'))
        return []

    def port(self, site: Site) -> int:
        return self.settings.port_of(site.engine or self.settings.engine)

    def _details_file(self, site: Site) -> str:
        return os.path.join(self.layout.user, 'access', site.name + '.txt')

    def _write_details(self, site: Site, password: str) -> str:
        """Dati del database di un sito che non ha un file conosciuto."""
        path = self._details_file(site)
        config.write_text(path, f'database={site.databases[0]}\nuser={site.user}\npassword={password}\n'
                                f'host=127.0.0.1\nport={self.port(site)}\n')
        return path

    def _moodledata(self, site, folder, made, result, report) -> None:
        site.data = True
        new = self.data_folder(site)
        old = appconfig.set_moodledata(folder, site.name)
        if made['extra']:               # gia' ripristinata da un sito salvato
            pass
        elif old and os.path.isdir(old):
            if not os.path.exists(new):
                made['extra'] = new
                files.copy_tree(old, new, lambda d, t: report('moodledata', d, t))
        else:
            os.makedirs(new, exist_ok=True)
            result.warnings.append(tr('Cartella dei dati di Moodle non trovata nell\'origine.',
                                      'Moodle data folder not found in the source.'))

    def _address(self, site, folder, old: list[str], result, report) -> None:
        url = site.url(self.settings.http_port)
        appconfig.set_url(folder, site.kind, url)
        if site.databases and site.kind in appconfig.FILES and site.kind not in appconfig.NO_REPLACE:
            report(tr(f'{site.name}: indirizzi', f'{site.name}: addresses'), 0, 0)
            out = self.replace(site, url_pairs(old, url))
            if out.get('warnings'):
                result.warnings.append(tr('Celle non aggiornate: ', 'Cells not updated: ') + str(len(out['warnings'])))
        if site.kind == 'WordPress' and appconfig.is_multisite(folder):
            result.warnings.append(tr('WordPress multisito: controlla i domini dei singoli siti.',
                                      'WordPress multisite: check the domains of the single sites.'))

    def replace(self, site: Site, pairs: list[list[str]]) -> dict:
        """Sostituisce gli indirizzi in tutti i database del sito."""
        total = {'cells': 0, 'warnings': []}
        for db in site.databases if pairs else ():
            data = {'host': '127.0.0.1', 'port': self.port(site), 'user': 'root', 'password': '',
                    'db': db, 'pairs': pairs}
            r = subprocess.run(self.php_cli() + [REPLACE], input=json.dumps(data).encode(), capture_output=True,
                               creationflags=NO_WINDOW)
            try:
                out = json.loads(r.stdout)
            except ValueError:
                raise ServiceError(r.stderr.decode('utf-8', 'replace').strip()[-800:] or 'replace.php') from None
            total['cells'] += out['cells']
            total['warnings'] += out['warnings']
        if site.kind == 'phpBB':
            try:
                self._phpbb_host(site)
            except DbError as e:        # tabelle diverse: il resto va avanti
                total['warnings'].append(str(e))
        return total

    def _phpbb_host(self, site: Site) -> None:
        """Con nome del server e dominio vuoti phpBB usa l'indirizzo con cui lo si
        apre; le impostazioni stanno anche nella sua cache, che si rifa' da sola."""
        folder = self.folder(site.name)
        cfg = appconfig.read(folder, site.kind)
        if cfg and cfg.name in site.databases:
            self.servers.client(site.engine).sql(
                f'UPDATE {ident(cfg.prefix + "config")} SET config_value = \'\' WHERE config_name IN '
                "('server_name', 'cookie_domain', 'force_server_vars')", cfg.name)
            files.remove_tree(os.path.join(folder, 'cache', 'production'))

    def php_cli(self, series: str = '') -> list[str]:
        have = php_versions(self.layout)
        series = series or self.settings.php
        if series not in have:
            raise ServiceError(tr(f'PHP {series} non installato.', f'PHP {series} is not installed.'))
        ini = os.path.join(self.layout.conf, f'php-{series}.ini')
        config.write_text(ini, config.php_ini(self.layout, have[series], series, self.settings))
        return [os.path.join(have[series], 'php.exe'), '-c', ini]

    # --- modifiche -------------------------------------------------------------
    def change_ports(self, http: int, db: int) -> None:
        """Le porte stanno anche negli indirizzi e nella configurazione dei siti."""
        old = {s.name: s.url(self.settings.http_port) for s in self.list}
        apache, database = self.servers.apache_on, self.servers.db_on
        extras = [n for n in self.servers.extras() if self.servers.extra_on(n)]
        need = http != self.settings.http_port and any(s.databases for s in self.list)
        self.servers.stop()
        self.settings.http_port, self.settings.db_port = http, db
        self.settings.save(self.layout.settings)
        if need or database:
            self.servers.start_databases()
        for site in self.list:
            folder = self.folder(site.name)
            if site.databases:
                self._write_port(site)
            url = site.url(http)
            if url != old[site.name]:
                appconfig.set_url(folder, site.kind, url)
                if site.databases and self.servers.engine_on(site.engine) \
                        and site.kind not in appconfig.NO_REPLACE:
                    self.replace(site, url_pairs([old[site.name]], url))
        if need and not database:
            self.servers.stop_databases()
        if apache:
            self.servers.start_apache()
        for name in extras:
            self.servers.start_extra(name)

    def _write_port(self, site: Site) -> None:
        folder, port = self.folder(site.name), str(self.port(site))
        if not appconfig.update(folder, site.kind, {}, int(port)):
            for path, pattern in ((os.path.join(folder, 'db.php'), r"(?m)('127\.0\.0\.1', .*, )\d+(\);)"),
                                  (self._details_file(site), r'(?m)^(port=)\d+()$')):
                if os.path.isfile(path):
                    with open(path, encoding='utf-8') as f:
                        old = f.read()
                    config.write_text(path, re.sub(pattern, lambda m: m[1] + port + m[2], old))

    def delete(self, site: Site, with_db: bool) -> bool:
        """Cartella nel Cestino, database eliminati solo se richiesto."""
        if with_db and site.databases:
            self.servers.start_db(site.engine)          # prima di togliere i file
        apache = self.servers.apache_on
        folder = self.folder(site.name)
        self.servers.stop_apache(php=False)             # tiene aperti i file del sito
        # PHP serve anche altri siti: si ferma solo se sta lavorando in questo
        if files.busy(folder) or site.data and files.busy(self.data_folder(site)):
            self.servers.drop_php(site.php or self.servers.settings.php)
        try:
            if os.path.isdir(folder) and (not files.recycle(folder) or os.path.isdir(folder)):
                return False
            if site.data and os.path.isdir(self.data_folder(site)):
                files.recycle(self.data_folder(site))
            if with_db and site.databases:
                client = self.servers.client(site.engine)
                for db in site.databases:
                    client.drop(db)
                if site.user:
                    client.drop_user(site.user)
                if os.path.isfile(self._details_file(site)):
                    os.remove(self._details_file(site))
            self.list.remove(site.name)
        finally:
            if apache:
                self.servers.start_apache()
        return True

    def set_versions(self, site: Site, php: str, engine: str = '', replace: bool = False,
                     report: Report = quiet) -> None:
        """Cambia PHP ('' = predefinito) e motore SQL di un sito. Se la versione
        c'e' cambia il collegamento (e porta i database), altrimenti Missing."""
        series, engine = php or self.settings.php, engine or site.engine
        if series not in php_versions(self.layout):
            raise Missing('php', series)
        if site.databases:
            if engine != site.engine and engine not in engines(self.layout):
                raise Missing('sql', engine)
            if clash(series, engine):
                raise ServiceError(tr(f'PHP {series} non si collega a {engine_label(engine)}: serve PHP 7.4 o successivo.',
                                      f'PHP {series} cannot connect to {engine_label(engine)}: PHP 7.4 or later is needed.'))
            self.move_site(site, engine, report, replace)
        if site.php != php:
            site.php = php
            self.list.save()
            self.servers.reload_apache()

    def move_site(self, site: Site, target: str, report: Report = quiet, replace: bool = False) -> None:
        """Porta i database di un sito in un altro motore o serie. Quelli di
        partenza restano dove sono: si torna indietro senza perdere nulla."""
        source = site.engine
        if target == source or not site.databases:
            return
        self.servers.start_db(source)
        self.servers.start_db(target)
        old, new = self.servers.client(source), self.servers.client(target)
        have = {d.lower() for d in new.databases()}
        busy = [d for d in site.databases if d.lower() in have]
        others = [s for s in self.list if s is not site and s.engine == target]
        used = {d.lower() for s in others for d in s.databases}
        if any(d.lower() in used for d in busy) or site.user in {s.user for s in others}:
            raise ServiceError(tr(f'In {engine_label(target)} il database o l\'utente è già di un altro sito.',
                                  f'In {engine_label(target)} the database or the user belongs to another site.'))
        if busy and not replace:
            raise AlreadyThere(target, busy)
        users = {r[0].lower() for r in new.sql('SELECT user FROM mysql.user')}
        if site.user.lower() in users and not busy:
            raise ServiceError(tr(f'{engine_label(target)} ha già un utente "{site.user}".',
                                  f'{engine_label(target)} already has a user "{site.user}".'))
        cfg = appconfig.read(self.folder(site.name), site.kind)
        password = cfg.password if cfg and cfg.user == site.user else self._saved_password(site)
        if not password:
            raise ServiceError(tr('Password del database non trovata nei file del sito.',
                                  'Database password not found in the site files.'))
        tag = new_tag()
        dump, saved, made = os.path.join(self.layout.tmp, f'porta-{tag}.sql'), {}, []
        try:
            for i, db in enumerate(busy):       # la copia vecchia si mette da parte
                saved[db] = path = os.path.join(self.layout.tmp, f'porta-{tag}-{i}.sql')
                new.dump(db, path)
            for i, db in enumerate(site.databases):
                report(tr(f'Copia di {db}', f'Copying {db}'), i, len(site.databases))
                old.dump(db, dump)
                clean_dump(dump, target)
                made.append(db)
                if db in saved:
                    new.drop(db)
                new.create(db)
                new.load(db, dump)
                if new.counts(db) != old.counts(db):
                    raise ServiceError(tr(f'{db}: righe diverse dopo la copia.', f'{db}: different rows after the copy.'))
            new.grant(site.user, password, site.databases)
        except BaseException:
            for db in made:
                new.drop(db)
                if db in saved:
                    new.create(db)
                    new.load(db, saved[db])
            if not busy:
                new.drop_user(site.user)
            raise
        finally:
            for path in (dump, *saved.values()):
                if os.path.exists(path):
                    os.remove(path)
        site.engine = target
        self._write_port(site)
        self.list.save()

    def set_default(self, key: str) -> None:
        """Versione predefinita: '8.4' per PHP, 'mysql-8.4' per il motore."""
        if '-' in key:
            self.set_default_engine(key)
        elif key != self.settings.php:
            self.settings.php = key
            self.settings.save(self.layout.settings)
            self.servers.reload_apache()

    def set_default_engine(self, engine: str) -> None:
        """Il motore dei siti nuovi. Ogni motore tiene la sua porta, scritta nei
        siti: qui si scambiano, e i siti dei due motori si aggiornano."""
        old = self.settings.engine
        if engine == old:
            return
        self.settings.port_of(engine)
        running = [e for e in (old, engine) if self.servers.engine_on(e)]
        for e in running:
            self.servers.stop_db(e)
        self.settings.engine_ports[old] = self.settings.engine_ports.pop(engine)
        self.settings.engine = engine
        self.settings.save(self.layout.settings)
        for site in self.list:
            if site.databases and site.engine in (old, engine):
                self._write_port(site)
        if running:
            self.servers.start_databases()

    def change_engine_port(self, engine: str, port: int) -> None:
        """Un'altra porta per un motore (occupata da un altro programma)."""
        on = self.servers.engine_on(engine)
        self.servers.stop_db(engine)
        if engine == self.settings.engine:
            self.settings.db_port = port
        else:
            self.settings.engine_ports[engine] = port
        self.settings.save(self.layout.settings)
        for site in self.list:
            if site.databases and site.engine == engine:
                self._write_port(site)
        if on:
            self.servers.start_db(engine)

    def import_database(self, source_db: Client, name: str, engine: str = '') -> str:
        """Un database che nessun sito usa; restituisce il nome dato alla copia."""
        engine = engine or self.settings.engine
        self.servers.start_db(engine)
        client = self.servers.client(engine)
        db = free_name(name, {r[0] for r in client.sql('SHOW DATABASES')}, 64)
        dump = os.path.join(self.layout.tmp, 'importa-' + new_tag() + '.sql')
        try:
            source_db.dump(name, dump)
            clean_dump(dump, engine)
            client.create(db)
            try:
                client.load(db, dump)
                if client.counts(db) != source_db.counts(name):
                    raise ServiceError(tr('Le righe copiate non corrispondono a quelle di origine.',
                                          'The copied rows do not match the source.'))
            except BaseException:
                client.drop(db)
                raise
        finally:
            if os.path.exists(dump):
                os.remove(dump)
        return db

    def details(self, site: Site) -> dict[str, str]:
        """Dati per collegarsi al database di un sito."""
        cfg = appconfig.read(self.folder(site.name), site.kind)
        return {'host': '127.0.0.1', 'port': str(self.port(site)), 'database': ', '.join(site.databases),
                'user': site.user, 'password': cfg.password if cfg and cfg.user == site.user
                else self._saved_password(site), 'admin': site.admin}

    def _saved_password(self, site: Site) -> str:
        """Dai file scritti da py-LAMP per i siti senza un file conosciuto."""
        for path, pattern in ((self._details_file(site), r'(?m)^password=(.*)$'),
                              (os.path.join(self.folder(site.name), 'db.php'), r"'127\.0\.0\.1', '[^']*', '([^']*)'")):
            if os.path.isfile(path):
                with open(path, encoding='utf-8') as f:
                    m = re.search(pattern, f.read())
                if m:
                    return m[1]
        return ''


def clean_dump(path: str, engine: str, foreign: bool = False) -> None:
    """Adatta un'esportazione al motore di arrivo. Si toccano solo le righe di
    struttura, mai i dati (INSERT). foreign: file .sql dell'utente, dal quale
    si tolgono anche CREATE DATABASE e USE."""
    maria = engine.startswith('mariadb-')
    tmp = path + '.new'
    with open(path, 'rb') as src, open(tmp, 'wb') as out:
        first, insert = True, False
        for line in src:
            if first and line.startswith(b'\xef\xbb\xbf'):
                line = line[3:]
            first = False
            start = line[:40].lstrip().upper()
            if insert or start.startswith((b'INSERT ', b'REPLACE ')):
                insert = not line.rstrip().endswith(b';')       # INSERT su piu' righe
            else:
                line = re.sub(rb'DEFINER\s*=\s*`[^`]*`@`[^`]*`', b'', line)
                if foreign and re.match(rb'\s*(CREATE DATABASE|USE |DROP DATABASE)', line, re.I):
                    line = b'-- ' + line
                if maria:
                    line = re.sub(rb'utf8mb4_0900_bin', b'utf8mb4_bin', line)
                    line = re.sub(rb'utf8mb4_(?:\w+_)?0900_\w+', b'utf8mb4_unicode_520_ci', line)
                    line = re.sub(rb'/\*!80\d{3} (?:INVISIBLE|SRID \d+) \*/', b'', line)
                else:
                    if line.startswith(b'/*M!'):                # commento solo per MariaDB
                        line = b'\n'
                    line = re.sub(rb'\b(utf8mb4|utf8mb3|utf8)_uca1400_\w+', rb'\1_unicode_520_ci', line)
                    line = line.replace(b'utf8_unicode_520_ci', b'utf8mb3_unicode_520_ci')
                    line = re.sub(rb'\s(?:PAGE_CHECKSUM|TRANSACTIONAL)=\d', b'', line)
                    line = line.replace(b'DEFAULT current_timestamp()', b'DEFAULT CURRENT_TIMESTAMP')
                    line = line.replace(b'ON UPDATE current_timestamp()', b'ON UPDATE CURRENT_TIMESTAMP')
                    # MySQL accetta i predefiniti di TEXT e JSON solo come espressioni.
                    line = re.sub(rb"^(\s+`[^`]+` (?:tiny|medium|long)?(?:text|blob)\b.*?) DEFAULT ((?:_utf8(?:mb[34])?\s?)?'(?:[^'\\]|\\.|'')*')",
                                  rb'\1 DEFAULT (\2)', line)
            out.write(line)
    os.replace(tmp, path)
