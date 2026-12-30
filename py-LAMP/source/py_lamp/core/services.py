# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Avvio e arresto di Apache, PHP e database. Ogni sito ha la sua
versione di PHP e il suo motore SQL: girano tutti insieme, su porte diverse."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time

from . import certs, config
from .database import Client
from .layout import Layout
from .settings import Settings, SiteList
from .versions import engine_label, engines, php_versions
from .winapi import NO_WINDOW, Job, free_port, port_owner, stop_apache
from ..i18n import tr

PHP_CHILDREN = 10       # richieste PHP contemporanee per versione


class ServiceError(Exception):
    pass


class PortBusy(ServiceError):
    def __init__(self, port: int, owner: str, what: str):
        super().__init__(f'{port}: {owner}')
        self.port, self.owner, self.what = port, owner, what


def tail(path: str, size: int = 1500) -> str:
    try:
        with open(path, 'rb') as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            return f.read().decode('utf-8', 'replace').strip()
    except OSError:
        return ''


class Servers:
    def __init__(self, layout: Layout, settings: Settings, sites: SiteList):
        self.layout, self.settings, self.sites = layout, settings, sites
        self.apache: subprocess.Popen | None = None
        self.db: dict[str, subprocess.Popen] = {}       # motore -> processo
        self.php: dict[str, subprocess.Popen] = {}
        self.php_ports: dict[str, int] = {}
        self._php_with: dict[str, tuple] = {}           # serie -> impostazioni con cui e' partito
        self.extra: dict[str, subprocess.Popen] = {}    # 'mail' e 'redis', facoltativi
        self._db_at: dict[str, tuple[str, int]] = {}    # motore -> (cartella, porta)
        self._job: Job | None = None

    # --- processi ---------------------------------------------------------------
    def _start(self, cmd: list[str], log: str, env: dict | None = None,
               cwd: str = '') -> subprocess.Popen:
        if self._job is None:
            self._job = Job()
        with open(os.path.join(self.layout.log, log), 'ab') as out:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                 env=env, cwd=cwd or self.layout.user, creationflags=NO_WINDOW)
        self._job.add(p)
        return p

    @staticmethod
    def _alive(p: subprocess.Popen | None) -> bool:
        return p is not None and p.poll() is None

    @property
    def apache_on(self) -> bool:
        return self._alive(self.apache)

    @property
    def db_on(self) -> bool:
        return any(self._alive(p) for p in self.db.values())

    def engine_on(self, engine: str) -> bool:
        return self._alive(self.db.get(engine))

    def extra_on(self, name: str) -> bool:
        return self._alive(self.extra.get(name))

    @property
    def any_on(self) -> bool:
        return self.apache_on or self.db_on or any(self._alive(p) for p in self.extra.values())

    def client(self, engine: str = '') -> Client:
        engine = engine or self.settings.engine
        if not self.engine_on(engine):
            raise ServiceError(engine_label(engine) + ': spento')
        return Client.tcp(*self._db_at[engine])

    def used_engines(self) -> list[str]:
        """Il motore predefinito e quelli dei siti, se installati."""
        have = engines(self.layout)
        used = [self.settings.engine] + sorted({s.engine for s in self.sites if s.databases and s.engine})
        return [e for e in dict.fromkeys(used) if e in have or e == self.settings.engine]

    # --- database ---------------------------------------------------------------
    def init_data(self, engine: str, folder: str) -> None:
        """Crea la cartella dati la prima volta. Si prepara a parte e si
        rinomina alla fine: se si interrompe non resta una cartella a meta'."""
        data = os.path.join(self.layout.db, engine)
        if os.path.isdir(data):
            return
        new = data + '.new'
        shutil.rmtree(new, ignore_errors=True)
        os.makedirs(self.layout.db, exist_ok=True)
        if engine.startswith('mariadb-'):
            cmd = [os.path.join(folder, 'bin', 'mariadb-install-db.exe'), '--datadir=' + new]
        else:
            cmd = [os.path.join(folder, 'bin', 'mysqld.exe'), '--no-defaults', '--initialize-insecure',
                   '--basedir=' + folder, '--datadir=' + new]
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
        if r.returncode:
            raise ServiceError((r.stdout + r.stderr).decode('utf-8', 'replace').strip()[-1500:])
        for attempt in range(20):           # l'antivirus puo' tenere aperti i file nuovi
            try:
                os.rename(new, data)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.5)

    def start_databases(self) -> None:
        for engine in self.used_engines():
            self.start_db(engine)

    def start_db(self, engine: str = '', timeout: float = 90) -> None:
        engine = engine or self.settings.engine
        if self.engine_on(engine):
            return
        folder = engines(self.layout).get(engine)
        if not folder:
            raise ServiceError(tr(f'{engine_label(engine)} non è installato.', f'{engine_label(engine)} is not installed.'))
        known = dict(self.settings.engine_ports)
        port = self.settings.port_of(engine)
        owner = port_owner(port)
        if owner is not None:
            raise PortBusy(port, owner, engine)
        if known != self.settings.engine_ports:
            self.settings.save(self.layout.settings)
        self.layout.create()
        self.init_data(engine, folder)
        ini = os.path.join(self.layout.conf, engine + '.cnf')
        config.write_text(ini, config.database_ini(self.layout, self.settings, engine, folder))
        exe = 'mariadbd.exe' if engine.startswith('mariadb-') else 'mysqld.exe'
        process = self.db[engine] = self._start(
            [os.path.join(folder, 'bin', exe), '--defaults-file=' + ini, '--console'], engine + '-out.log')
        self._db_at[engine] = (folder, port)
        client, end = Client.tcp(folder, port), time.monotonic() + timeout
        while not client.ready():
            if not self._alive(process) or time.monotonic() > end:
                self._kill(process)
                del self.db[engine]
                raise ServiceError(tail(os.path.join(self.layout.log, engine + '.log')))
            time.sleep(0.2)

    def stop_db(self, engine: str, timeout: float = 60) -> bool:
        """Arresto pulito; False se e' stato necessario interromperlo."""
        process, clean = self.db.pop(engine, None), True
        if self._alive(process):
            clean = Client.tcp(*self._db_at[engine]).shutdown()
            try:
                process.wait(timeout if clean else 1)
            except subprocess.TimeoutExpired:
                clean = False
                self._kill(process)
        return clean

    def stop_databases(self) -> bool:
        return all([self.stop_db(engine) for engine in list(self.db)])

    # --- Mailpit e Redis --------------------------------------------------------
    def extras(self) -> list[str]:
        """Quelli presenti nel pacchetto."""
        return [n for n, exe in (('mail', self.layout.mailpit), ('redis', self.layout.redis)) if os.path.isfile(exe)]

    def start_extras(self) -> None:
        for name in self.extras():
            if getattr(self.settings, name):
                self.start_extra(name)

    def start_extra(self, name: str, timeout: float = 30) -> None:
        if self.extra_on(name):
            return
        s, layout = self.settings, self.layout
        ports = {'mail_port': s.mail_port, 'mail_web_port': s.mail_web_port} if name == 'mail' else {
            'redis_port': s.redis_port}
        for key, port in ports.items():
            owner = port_owner(port)
            if owner is not None:
                raise PortBusy(port, owner, key)
        layout.create()
        env = dict(os.environ)
        if name == 'mail':
            folder, log = layout.mail_data, 'mailpit.log'
            for key in list(env):                   # niente impostazioni di altri Mailpit
                if key.upper().startswith('MP_'):
                    del env[key]
            env.update(MP_DATABASE=os.path.join(folder, 'mailpit.db'), MP_DISABLE_VERSION_CHECK='true',
                       MP_UI_BIND_ADDR=f'127.0.0.1:{s.mail_web_port}', MP_SMTP_BIND_ADDR=f'127.0.0.1:{s.mail_port}')
            cmd = [layout.mailpit]
        else:
            folder, log = layout.redis_data, 'redis.log'
            config.write_text(os.path.join(folder, 'redis.conf'), config.redis_conf(s))
            cmd = [layout.redis, 'redis.conf']
        os.makedirs(folder, exist_ok=True)
        process = self.extra[name] = self._start(cmd, log, env, folder)
        end = time.monotonic() + timeout
        while any(port_owner(port) is None for port in ports.values()):
            if not self._alive(process) or time.monotonic() > end:
                self._kill(self.extra.pop(name))
                raise ServiceError(tail(os.path.join(layout.log, log)))
            time.sleep(0.1)

    def stop_extra(self, name: str) -> None:
        process = self.extra.pop(name, None)
        if name == 'redis' and self._alive(process):
            try:
                with socket.create_connection(('127.0.0.1', self.settings.redis_port), 3) as c:
                    c.sendall(b'SHUTDOWN SAVE\r\n')
                process.wait(20)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._kill(process)

    def set_extra(self, name: str, on: bool) -> None:
        """Accende o spegne; vale anche per i prossimi avvii."""
        setattr(self.settings, name, on)
        self.settings.save(self.layout.settings)
        if not on:
            self.stop_extra(name)
        elif self.apache_on or self.db_on:
            self.start_extra(name)
        self.reload_apache()                # php.ini e variabili dei siti

    def set_extra_port(self, key: str, port: int) -> None:
        name = 'redis' if key == 'redis_port' else 'mail'
        on = self.extra_on(name)
        self.stop_extra(name)
        setattr(self.settings, key, port)
        self.settings.save(self.layout.settings)
        if on:
            self.start_extra(name)
        self.reload_apache()

    # --- PHP e Apache -----------------------------------------------------------
    def used_php(self) -> set[str]:
        return {self.settings.php} | {s.php for s in self.sites if s.php}

    def start_php(self) -> None:
        """Un PHP gia' acceso con le stesse impostazioni resta com'e': puo' essere
        a meta' di un lavoro lungo, come WordPress che si aggiorna da solo."""
        have = php_versions(self.layout)
        wanted = sorted(self.used_php() & set(have))
        for series in set(self.php) - set(wanted):
            self.drop_php(series)
        for series in wanted:
            text, env = config.php_ini(self.layout, have[series], series, self.settings), self.environment(series)
            using = (have[series], text, dict(env))
            if self._alive(self.php.get(series)) and self._php_with.get(series) == using:
                continue
            self.drop_php(series)
            self._php_with[series] = using
            ini = os.path.join(self.layout.conf, f'php-{series}.ini')
            config.write_text(ini, text)
            port = free_port()
            env.update(PHP_FCGI_CHILDREN=str(PHP_CHILDREN), PHP_FCGI_MAX_REQUESTS='0')
            self.php[series] = self._start(
                [os.path.join(have[series], 'php-cgi.exe'), '-b', f'127.0.0.1:{port}', '-c', ini],
                f'php-{series}-out.log', env)
            self.php_ports[series] = port

    def environment(self, series: str = '', engine: str = '') -> dict[str, str]:
        """Ambiente dei processi: PHP del sito, client del database, Node."""
        env = dict(os.environ)
        for name in list(env):
            if name.upper() in ('PHPRC', 'PHP_INI_SCAN_DIR', 'MYSQL_HOME', 'MYSQL_PWD'):
                del env[name]
        path = []
        folder = php_versions(self.layout).get(series or self.settings.php)
        if folder:
            path.append(folder)
            env['PHPRC'] = os.path.join(self.layout.conf, f'php-{series or self.settings.php}.ini')
        engine = engine or self.settings.engine
        folder = engines(self.layout).get(engine)
        if folder:
            path.append(os.path.join(folder, 'bin'))
            env['MYSQL_TCP_PORT'] = str(self.settings.port_of(engine))
        if self.layout.node():
            path.append(self.layout.node())
            # come py-NodeJS: npm scrive nella suite, non nel profilo di Windows
            node = os.path.join(self.layout.root, 'User', 'NodeJS')
            path.append(os.path.join(node, 'global'))
            env['NPM_CONFIG_PREFIX'] = os.path.join(node, 'global')
            env['NPM_CONFIG_CACHE'] = os.path.join(node, 'npm-cache')
            env['NPM_CONFIG_USERCONFIG'] = os.path.join(node, '.npmrc')
        env.update(config.site_env(self.settings))
        env['PATH'] = os.pathsep.join(path + [env.get('PATH', '')])
        env['TMP'] = env['TEMP'] = self.layout.tmp
        return env

    def start_apache(self, timeout: float = 20) -> None:
        if self.apache_on:
            return
        self.layout.create()
        port = self.settings.http_port
        owner = port_owner(port)
        if owner is not None:
            raise PortBusy(port, owner, 'http')
        secure = [s.name for s in self.sites if s.https]
        if secure:
            self.check_https_port()
            certs.prepare(self.layout, secure)
        self.start_php()
        for site in self.sites:
            if site.kind == 'WordPress':
                os.makedirs(self.layout.site_tmp(site.name), exist_ok=True)
        config.write_text(os.path.join(self.layout.conf, 'home', 'index.html'),
                          config.home_page(self.settings, self.sites))
        conf = os.path.join(self.layout.conf, 'httpd.conf')
        config.write_text(conf, config.httpd_conf(self.layout, self.settings, self.sites, self.php_ports))
        exe = os.path.join(self.layout.apache, 'bin', 'httpd.exe')
        check = subprocess.run([exe, '-t', '-f', conf], capture_output=True, stdin=subprocess.DEVNULL,
                               creationflags=NO_WINDOW)
        if check.returncode:
            self.stop_php()
            raise ServiceError(check.stderr.decode('utf-8', 'replace').strip() or f'httpd: {check.returncode}')
        self.apache, end = self._start([exe, '-f', conf], 'apache-out.log'), time.monotonic() + timeout
        while port_owner(port) is None:
            if not self.apache_on or time.monotonic() > end:
                self.stop_apache()
                raise ServiceError(tail(os.path.join(self.layout.log, 'apache-error.log'))
                                   or tail(os.path.join(self.layout.log, 'apache-out.log')))
            time.sleep(0.1)
        # senza questa attesa il primo sito aperto risponde 503
        for series, php_port in self.php_ports.items():
            while (port_owner(php_port) is None and self._alive(self.php.get(series))
                   and time.monotonic() < end):
                time.sleep(0.1)

    def check_https_port(self) -> None:
        """PortBusy se la usa un altro; gia' aperta da questo Apache va bene."""
        port = self.settings.https_port
        if self.apache_on and any(s.https for s in self.sites):
            return
        owner = port_owner(port)
        if owner is not None:
            raise PortBusy(port, owner, 'https')

    def stop_php(self) -> None:
        for series in list(self.php):
            self.drop_php(series)

    def drop_php(self, series: str) -> None:
        self._kill(self.php.pop(series, None))
        self.php_ports.pop(series, None)
        self._php_with.pop(series, None)

    def stop_apache(self, php: bool = True) -> None:
        if self.apache_on:
            if not stop_apache(self.apache.pid):
                self._kill(self.apache)
            try:
                self.apache.wait(15)
            except subprocess.TimeoutExpired:
                self._kill(self.apache)
        self.apache = None
        if php:
            self.stop_php()

    def reload_apache(self) -> None:
        """Dopo una modifica ai siti o alle impostazioni. PHP riparte solo se
        sono cambiate le sue: vedi start_php."""
        if self.apache_on:
            self.stop_apache(php=False)
            self.start_apache()

    @staticmethod
    def _kill(p: subprocess.Popen | None) -> None:
        """Il processo e i suoi figli (php-cgi e httpd ne hanno)."""
        if p is not None and p.poll() is None:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(p.pid)], capture_output=True,
                           stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)

    def start(self) -> None:
        self.start_databases()
        self.start_apache()
        self.start_extras()

    def stop(self) -> None:
        self.stop_apache()
        self.stop_databases()
        for name in list(self.extra):
            self.stop_extra(name)

    def close(self) -> None:
        self.stop()
        if self._job:
            self._job.close()       # chiude anche eventuali processi rimasti
            self._job = None
