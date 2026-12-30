# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Configurazioni di Apache, PHP e database, rifatte a ogni avvio con i
percorsi attuali: la suite puo' cambiare cartella o lettera di unita'."""
from __future__ import annotations

import hashlib
import html
import os
import re

from . import appconfig
from .layout import Layout
from .settings import Settings, Site, SiteList

MODULES = ('access_compat actions alias allowmethods asis auth_basic authn_core authn_file authz_core '
           'authz_groupfile authz_host authz_user autoindex deflate dir env expires filter headers '
           'include log_config mime negotiation proxy proxy_fcgi proxy_http proxy_wstunnel rewrite '
           'setenvif status').split()

# Estensioni accese se la DLL c'e'. opcache dalla 8.5 e' dentro PHP.
EXTENSIONS = ('bz2 curl exif fileinfo gd gd2 gettext gmp intl ldap mbstring mysqli openssl pdo_mysql '
              'pdo_sqlite soap sockets sodium sqlite3 xsl zip').split()

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data')


def fwd(path: str) -> str:
    return path.replace('\\', '/')


def conf_path(path: str) -> str:
    """Percorso tra virgolette per httpd.conf: % e $ vi hanno un significato."""
    return '"' + fwd(path).replace('$', '\\$') + '"'


def php_ini(layout: Layout, folder: str, series: str, settings: Settings) -> str:
    ext = os.path.join(folder, 'ext')
    cache = os.path.join(layout.cache, 'opcache-' + series)
    os.makedirs(cache, exist_ok=True)        # senza la cartella PHP non parte
    lines = ['; Creato da py-LAMP a ogni avvio: le modifiche si mettono in php-user.ini',
             '[PHP]',
             f'extension_dir="{ext}"',
             'memory_limit=512M', 'upload_max_filesize=256M', 'post_max_size=260M',
             'max_execution_time=300', 'max_input_vars=5000',
             'error_reporting=E_ALL & ~E_DEPRECATED', 'display_errors=On', 'log_errors=On',
             f'error_log="{os.path.join(layout.log, "php-" + series + ".log")}"',
             f'sys_temp_dir="{layout.tmp}"', f'upload_tmp_dir="{layout.tmp}"',
             f'session.save_path="{layout.tmp}"',
             'cgi.force_redirect=0', 'cgi.fix_pathinfo=1',
             'realpath_cache_size=4M', 'short_open_tag=Off',
             'opcache.revalidate_freq=0',         # le modifiche ai file si vedono subito
             'opcache.memory_consumption=256', 'opcache.interned_strings_buffer=32',
             'opcache.max_accelerated_files=50000',
             # Due py-LAMP aperti insieme non devono dividersi la stessa memoria:
             # il secondo PHP si chiuderebbe subito.
             'opcache.cache_id=py-LAMP-' + hashlib.sha1(layout.user.lower().encode()).hexdigest()[:12],
             # Il compilato resta su disco: anche dopo un riavvio le pagine partono pronte.
             f'opcache.file_cache="{cache}"', 'opcache.file_cache_fallback=1']
    # con HTTPS locale: quelle di cacert.pem piu' l'autorita' di py-LAMP
    ca = next((p for p in (layout.ca_bundle, os.path.join(layout.bin, 'cacert.pem')) if os.path.isfile(p)), '')
    if ca:
        lines += [f'curl.cainfo="{ca}"', f'openssl.cafile="{ca}"']
    if settings.mail:
        lines += ['SMTP=127.0.0.1', f'smtp_port={settings.mail_port}', 'sendmail_from=py-lamp@localhost']
    lines.append(f'auto_prepend_file="{os.path.join(DATA, "prepend.php")}"')
    old = tuple(int(x) for x in series.split('.')) < (7, 2)     # vuole il nome del file
    for name in EXTENSIONS:
        if os.path.isfile(os.path.join(ext, f'php_{name}.dll')):
            lines.append(f'extension=php_{name}.dll' if old else f'extension={name}')
    redis = os.path.join(layout.bin, 'php-redis', series, 'php_redis.dll')
    if os.path.isfile(redis):
        lines.append(f'extension="{redis}"')
    if os.path.isfile(os.path.join(ext, 'php_opcache.dll')):
        lines.append(f'zend_extension="{os.path.join(ext, "php_opcache.dll")}"')
    own = os.path.join(layout.user, 'php-user.ini')
    if os.path.isfile(own):
        with open(own, encoding='utf-8-sig', errors='replace') as f:
            lines += ['', '; php-user.ini', f.read().rstrip()]
    return '\n'.join(lines) + '\n'


def document_root(layout: Layout, site: Site) -> str:
    return os.path.normpath(os.path.join(layout.sites, site.name, site.public))


def httpd_conf(layout: Layout, settings: Settings, sites, php_ports: dict[str, int]) -> str:
    """php_ports: {'8.4': porta di php-cgi}. PHP gira a parte (FastCGI): lo
    stesso Apache serve siti con versioni diverse, anche la 5.6. Se la versione
    di un sito non c'e' il sito risponde 503, mai con i sorgenti."""
    folder, port, secure = layout.apache, settings.http_port, any(s.https for s in sites)
    out = ['# Creato da py-LAMP a ogni avvio: non modificare, le aggiunte vanno in httpd-user.conf',
           f'ServerRoot {conf_path(folder)}',
           # Anche ::1: il browser lo prova per primo e su Windows un rifiuto
           # costa fino a 2 secondi per ogni nuova connessione.
           f'Listen 127.0.0.1:{port}', f'Listen [::1]:{port}',
           *([f'Listen {ip}:{settings.https_port} https' for ip in ('127.0.0.1', '[::1]')] if secure else []),
           'ServerName localhost',
           f'PidFile {conf_path(os.path.join(layout.tmp, "httpd.pid"))}',
           f'ErrorLog {conf_path(os.path.join(layout.log, "apache-error.log"))}',
           'LogLevel warn', 'ServerTokens Prod', 'ServerSignature Off',
           'AcceptFilter http none', 'EnableSendfile Off', 'EnableMMAP Off', 'Timeout 600']
    out += [f'LoadModule {m}_module modules/mod_{m}.so' for m in MODULES + (['socache_shmcb', 'ssl'] if secure else [])
            if os.path.isfile(os.path.join(folder, 'modules', f'mod_{m}.so'))]
    if secure:
        out += ['SSLProtocol -all +TLSv1.2 +TLSv1.3', 'SSLSessionCache ' + conf_path(
            'shmcb:' + os.path.join(layout.tmp, 'ssl') + '(512000)')]
    out += ['TypesConfig conf/mime.types', 'DirectoryIndex index.php index.html index.htm',
            'AddType application/x-httpd-php .php', 'ProxyFCGIBackendType GENERIC',
            'LogFormat "%h %t \\"%r\\" %>s %b %v" py',
            f'CustomLog {conf_path(os.path.join(layout.log, "apache-access.log"))} py',
            '<Directory />', '    AllowOverride None', '    Require all denied', '</Directory>',
            '<FilesMatch "^\\.(ht|env|git)">', '    Require all denied', '</FilesMatch>',
            '<DirectoryMatch "/\\.git(/|$)">', '    Require all denied', '</DirectoryMatch>']
    out += [f'SetEnv {name} "{value}"' for name, value in site_env(settings).items()]
    www = conf_path(os.path.join(layout.conf, 'home'))
    out += ['', '# http://localhost: elenco dei siti',
            f'<VirtualHost 127.0.0.1:{port} [::1]:{port}>', '    ServerName localhost', f'    DocumentRoot {www}',
            f'    <Directory {www}>', '        Require all granted', '    </Directory>', '</VirtualHost>']
    if secure:          # il primo risponde a tutti i nomi senza HTTPS
        out += ['', *_secure(layout, settings, ''), '    ServerName localhost', *_send_to('http', port), '</VirtualHost>']
    for site in sites:
        names = [f'    ServerName {site.name}.localhost', f'    ServerAlias *.{site.name}.localhost']
        body = [*names, *_site(layout, site, php_ports.get(site.php or settings.php, 0)), '</VirtualHost>']
        plain = f'<VirtualHost 127.0.0.1:{port} [::1]:{port}>'
        if site.https:
            out += ['', plain, *names, *_send_to('https', settings.https_port), '</VirtualHost>',
                    *_secure(layout, settings, site.name), *body]
        else:
            out += ['', plain, *body]
    own = os.path.join(layout.user, 'httpd-user.conf')
    if os.path.isfile(own):
        out += ['', f'Include {conf_path(own)}']
    return '\n'.join(out) + '\n'


def _secure(layout: Layout, settings: Settings, name: str) -> list[str]:
    folder = os.path.join(layout.cert, 'siti', name) if name else os.path.join(layout.cert, 'localhost')
    return [f'<VirtualHost 127.0.0.1:{settings.https_port} [::1]:{settings.https_port}>', '    SSLEngine on',
            f'    SSLCertificateFile {conf_path(os.path.join(folder, "sito.crt"))}',
            f'    SSLCertificateKeyFile {conf_path(os.path.join(folder, "sito.key"))}']


def _send_to(scheme: str, port: int) -> list[str]:
    """Stessa pagina con l'altro protocollo. Non definitivo (307), altrimenti il
    browser continuerebbe anche dopo aver tolto HTTPS."""
    where = '' if port == (443 if scheme == 'https' else 80) else f':{port}'
    return ['    RewriteEngine On',
            f'    RewriteRule ^ {scheme}://%{{SERVER_NAME}}{where}%{{REQUEST_URI}} [R=307,L,NE]']


def _site(layout: Layout, site: Site, fcgi: int) -> list[str]:
    out = [f'    DocumentRoot {conf_path(document_root(layout, site))}']
    if not fcgi:
        return out + ['    RewriteEngine On', '    RewriteRule ^ - [R=503,L]']
    if site.kind == 'WordPress':        # le legge prepend.php
        if site.no_update:
            out.append('    SetEnv PYLAMP_NO_UPDATE "1"')
        if not appconfig.defines(os.path.join(layout.sites, site.name), 'WP_TEMP_DIR'):
            out.append(f'    SetEnv PYLAMP_TMP "{fwd(layout.site_tmp(site.name))}/"')
    return out + [
        f'    <Directory {conf_path(os.path.join(layout.sites, site.name))}>',
        '        AllowOverride All', '        Options FollowSymLinks Indexes', '        Require all granted',
        '        <FilesMatch "\\.php$">',
        # La barra finale: senza, "N:" del percorso finirebbe nella porta.
        f'            SetHandler "proxy:fcgi://127.0.0.1:{fcgi}/"',
        '        </FilesMatch>', '    </Directory>',
        f'    <Proxy "fcgi://127.0.0.1:{fcgi}/">', '        ProxySet timeout=600', '    </Proxy>',
        '    ProxyFCGISetEnvIf "true" SCRIPT_FILENAME "%{DOCUMENT_ROOT}%{reqenv:SCRIPT_NAME}"']


def database_ini(layout: Layout, settings: Settings, engine: str, folder: str) -> str:
    data = os.path.join(layout.db, engine)
    lines = ['# Creato da py-LAMP a ogni avvio: le aggiunte vanno in database-user.cnf',
             '[mysqld]', f'basedir="{fwd(folder)}"', f'datadir="{fwd(data)}"',
             f'port={settings.port_of(engine)}', 'bind-address=127.0.0.1',
             'character-set-server=utf8mb4', 'max_allowed_packet=256M',
             'innodb_buffer_pool_size=256M', 'innodb_flush_log_at_trx_commit=2',
             f'log-error="{fwd(os.path.join(layout.log, engine + ".log"))}"',
             f'tmpdir="{fwd(layout.tmp)}"']
    if engine.startswith('mysql-'):
        lines += ['mysqlx=OFF', 'skip-log-bin']
    own = os.path.join(layout.user, 'database-user.cnf')
    if os.path.isfile(own):
        with open(own, encoding='utf-8-sig', errors='replace') as f:
            lines += ['', f.read().rstrip()]
    return '\n'.join(lines) + '\n'


def site_env(settings: Settings) -> dict[str, str]:
    """Per i siti: Laravel preferisce queste variabili al suo .env, il
    config.php di Moodle legge PYLAMP_MAIL.
    "null" vuol dire nessun valore: vuoto per Laravel e' un errore."""
    env = {}
    if settings.mail:
        port = str(settings.mail_port)
        env = {'PYLAMP_MAIL': '127.0.0.1:' + port, 'MAIL_MAILER': 'smtp', 'MAIL_DRIVER': 'smtp',
               'MAIL_HOST': '127.0.0.1', 'MAIL_PORT': port, 'MAIL_USERNAME': 'null', 'MAIL_PASSWORD': 'null',
               'MAIL_ENCRYPTION': 'null', 'MAIL_SCHEME': 'smtp', 'MAIL_URL': 'null'}
    if settings.redis:
        env |= {'REDIS_HOST': '127.0.0.1', 'REDIS_PORT': str(settings.redis_port)}
    return env


def redis_conf(settings: Settings) -> str:
    """Solo da questo PC. I dati si salvano quando si ferma; con la memoria
    piena si tolgono le chiavi con scadenza usate meno di recente."""
    return '\n'.join(['# Creato da py-LAMP a ogni avvio', 'bind 127.0.0.1 ::1', 'protected-mode yes',
                      f'port {settings.redis_port}', 'databases 16', 'save ""', 'appendonly no',
                      'maxmemory 256mb', 'maxmemory-policy volatile-lru', 'dir ./']) + '\n'


def home_page(settings: Settings, sites: SiteList) -> str:
    rows = ''.join(f'<li><a href="{html.escape(s.url(settings))}">{html.escape(s.name)}</a>'
                   f' <small>{html.escape(s.kind)}</small></li>' for s in sites)
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>py-LAMP</title><style>'
            'body{font:16px "Segoe UI",sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;color:#1b2b30}'
            'h1{color:#125C6C}a{color:#125C6C}li{margin:.4rem 0}small{color:#667}'
            '@media(prefers-color-scheme:dark){body{background:#1b1f20;color:#dde}h1,a{color:#4F98A6}}'
            f'</style></head><body><h1>py-LAMP</h1><ul>{rows}</ul></body></html>\n')


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def needs_build(folder: str) -> bool:
    """Un sito senza pagine pronte ma con i sorgenti da compilare."""
    return any(os.path.isfile(os.path.join(folder, n)) for n in (
        'package.json', '_config.yml', 'Gemfile', 'hugo.toml', 'mkdocs.yml'))


def detect(folder: str) -> tuple[str, str]:
    """(tipo, cartella pubblica) di un sito dai suoi file."""
    def has(*parts):
        return os.path.exists(os.path.join(folder, *parts))
    public = 'public' if has('public', 'index.php') else ''
    if has('artisan'):
        return 'Laravel', public
    if has('wp-config.php') or has('wp-includes', 'version.php'):
        return 'WordPress', ''
    if has('administrator', 'manifests') or (has('configuration.php') and has('administrator')):
        return 'Joomla', ''
    if has('lib', 'moodlelib.php') or has('public', 'lib', 'moodlelib.php'):
        return 'Moodle', public
    if has('e107_admin') or has('e107_config.php'):
        return 'e107', ''
    if has('viewtopic.php') and has('ucp.php'):
        return 'phpBB', ''
    if has('LocalSettings.php') or (has('api.php') and has('load.php') and has('maintenance')):
        return 'MediaWiki', ''
    if has('_config.yml') and not has('index.php'):
        return 'Jekyll', '_site' if has('_site') else ''
    if public or has('index.php'):
        return 'PHP', public
    if has('index.html') or has('index.htm'):
        return 'HTML', ''
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    return ('PHP' if any(re.search(r'\.php$', n, re.I) for n in names) else ''), ''
