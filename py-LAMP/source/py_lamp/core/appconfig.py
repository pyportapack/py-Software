# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Lettura e modifica dei file con i dati del database: wp-config.php di
WordPress, .env di Laravel, configuration.php di Joomla, config.php di Moodle
e di phpBB, e107_config.php di e107, LocalSettings.php di MediaWiki."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass
class DbConfig:
    name: str = ''
    user: str = ''
    password: str = ''
    host: str = ''
    prefix: str = ''
    file: str = ''

    def __repr__(self):         # mai la password nei log
        return f'DbConfig({self.name!r}, {self.user!r})'


FILES = {'WordPress': 'wp-config.php', 'Laravel': '.env', 'Joomla': 'configuration.php',
         'Moodle': 'config.php', 'e107': 'e107_config.php', 'phpBB': 'config.php',
         'MediaWiki': 'LocalSettings.php'}
# Nei database degli altri gli indirizzi si cambiano; qui no: Laravel e' codice
# dell'utente, MediaWiki controlla l'impronta delle pagine.
NO_REPLACE = ('Laravel', 'MediaWiki')
ADMIN_PAGES = {'WordPress': '/wp-admin/', 'Joomla': '/administrator/', 'Moodle': '/login/index.php',
               'e107': '/e107_admin/admin.php', 'phpBB': '/ucp.php?mode=login',
               'MediaWiki': '/index.php?title=Special:UserLogin'}
_STR = r"""(?:'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")"""


def _read(path: str) -> str:
    with open(path, encoding='utf-8', errors='surrogateescape', newline='') as f:
        return f.read()


def _write(path: str, text: str) -> None:
    with open(path, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
        f.write(text)


def _blank(text: str) -> str:
    """Il testo con i commenti PHP sostituiti da spazi, a parita' di posizioni."""
    pat = re.compile(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|(/\*.*?\*/|//[^\r\n]*|\#[^\r\n]*)""", re.S)
    return pat.sub(lambda m: m[1] or re.sub(r'[^\r\n]', ' ', m[2]), text)


def _php_value(m: re.Match) -> str:
    if m[1] is not None:
        return re.sub(r"\\(['\\])", r'\1', m[1])
    return re.sub(r'\\(["\\$])', r'\1', m[2])


def php_quote(value: str) -> str:
    return "'" + value.replace('\\', '\\\\').replace("'", "\\'") + "'"


def _define(name: str) -> re.Pattern:
    return re.compile(r"""define\s*\(\s*['"]""" + name + r"""['"]\s*,\s*""" + _STR)


def _joomla(name: str) -> re.Pattern:
    return re.compile(r'(?:public|var)\s+\$' + name + r'\s*=\s*' + _STR)


def _moodle(name: str) -> re.Pattern:
    return re.compile(r'\$CFG->' + name + r'\s*=\s*' + _STR)


def _var(name: str) -> re.Pattern:
    return re.compile(r'\$' + name + r'\s*=\s*' + _STR)


def _e107(name: str) -> re.Pattern:
    """$mySQLuser = '...' oppure, nelle versioni nuove, 'user' => '...'."""
    old, new = name.split('|')
    return re.compile(r'''(?:\$''' + old + r'''\s*=|['"]''' + new + r'''['"]\s*=>)\s*''' + _STR)


MOODLE = {'name': 'dbname', 'user': 'dbuser', 'password': 'dbpass', 'host': 'dbhost', 'prefix': 'prefix'}
E107 = {'name': 'mySQLdefaultdb|db', 'user': 'mySQLuser|user', 'password': 'mySQLpassword|password',
        'host': 'mySQLserver|server', 'prefix': 'mySQLprefix|prefix'}
WP = {'name': 'DB_NAME', 'user': 'DB_USER', 'password': 'DB_PASSWORD', 'host': 'DB_HOST'}
JOOMLA = {'name': 'db', 'user': 'user', 'password': 'password', 'host': 'host', 'prefix': 'dbprefix'}
PHPBB = {'name': 'dbname', 'user': 'dbuser', 'password': 'dbpasswd', 'host': 'dbhost', 'prefix': 'table_prefix'}
MEDIAWIKI = {'name': 'wgDBname', 'user': 'wgDBuser', 'password': 'wgDBpassword', 'host': 'wgDBserver',
             'prefix': 'wgDBprefix'}
ENV = {'name': 'DB_DATABASE', 'user': 'DB_USERNAME', 'password': 'DB_PASSWORD', 'host': 'DB_HOST'}


PHP_KINDS = {'WordPress': (_define, WP), 'Joomla': (_joomla, JOOMLA),
             'Moodle': (_moodle, MOODLE), 'e107': (_e107, E107),
             'phpBB': (_var, PHPBB), 'MediaWiki': (_var, MEDIAWIKI)}


def _patterns(kind: str) -> dict[str, re.Pattern]:
    make, names = PHP_KINDS[kind]
    return {key: make(name) for key, name in names.items()}


def _php_edit(text: str, patterns: dict[str, re.Pattern], values: dict[str, str]) -> str:
    for key, value in values.items():
        m = patterns[key].search(_blank(text))
        if m:
            start = m.start(1) - 1 if m[1] is not None else m.start(2) - 1
            text = text[:start] + php_quote(value) + text[m.end():]
    return text


def env_get(text: str, key: str) -> str | None:
    m = None
    for m in re.finditer(r'(?m)^[ \t]*(?:export[ \t]+)?' + re.escape(key) + r'[ \t]*=[ \t]*([^\r\n]*)', text):
        pass
    if m is None:
        return None
    raw = m[1].strip()
    if raw[:1] == '"':
        q = re.match(r'"((?:[^"\\]|\\.)*)"', raw)
        return re.sub(r'\\(["\\$])', r'\1', q[1]) if q else raw
    if raw[:1] == "'":
        q = re.match(r"'([^']*)'", raw)
        return q[1] if q else raw
    return re.sub(r'\s+#.*$', '', raw)


def env_set(text: str, key: str, value: str) -> str:
    if re.search(r'[^\w./:@+-]', value):
        value = '"' + re.sub(r'(["\\$])', r'\\\1', value) + '"'
    pat = re.compile(r'(?m)^[ \t]*(?:export[ \t]+)?' + re.escape(key) + r'[ \t]*=[^\r\n]*')
    line = f'{key}={value}'
    if pat.search(text):
        return pat.sub(lambda _: line, text)
    nl = '\r\n' if '\r\n' in text else '\n'
    return text + ('' if not text or text.endswith('\n') else nl) + line + nl


def read(folder: str, kind: str) -> DbConfig | None:
    """Dati del database di un sito; None se il file non c'e' o non ne ha."""
    name = FILES.get(kind)
    path = os.path.join(folder, name) if name else ''
    if not name or not os.path.isfile(path):
        return None
    text, cfg = _read(path), DbConfig(file=path)
    if kind == 'Laravel':
        if (env_get(text, 'DB_CONNECTION') or 'mysql') not in ('mysql', 'mariadb'):
            return None
        for key, var in ENV.items():
            setattr(cfg, key, env_get(text, var) or '')
    else:
        code = _blank(text)
        for key, pattern in _patterns(kind).items():
            m = pattern.search(code)
            setattr(cfg, key, _php_value(m) if m else '')
        if kind == 'WordPress':
            m = re.search(r'\$table_prefix\s*=\s*' + _STR, code)
            cfg.prefix = _php_value(m) if m else 'wp_'
    return cfg if cfg.name else None


def update(folder: str, kind: str, values: dict[str, str], port: int = 3306) -> bool:
    """Scrive nome, utente e password; l'host diventa sempre 127.0.0.1 (con
    "localhost" PHP su Windows prova prima ::1 e perde tempo)."""
    name = FILES.get(kind)
    path = os.path.join(folder, name) if name else ''
    if not name or not os.path.isfile(path):
        return False
    text = _read(path)
    if kind == 'Laravel':
        new = text
        for key, value in values.items():
            new = env_set(new, ENV[key], value)
        new = env_set(env_set(new, 'DB_HOST', '127.0.0.1'), 'DB_PORT', str(port))
    else:
        host = '127.0.0.1' if port == 3306 or kind == 'phpBB' else f'127.0.0.1:{port}'
        new = _php_edit(text, _patterns(kind), {**values, 'host': host})
        if kind == 'Moodle':        # la porta e' un'opzione a parte, che vince sull'host
            new = re.sub(r'''(['"]dbport['"]\s*=>\s*)(?:'[^']*'|"[^"]*"|\d+)''', lambda m: m[1] + str(port), new)
        elif kind == 'phpBB':
            new = _php_edit(new, {'x': _var('dbport')}, {'x': str(port)})
    if new != text:
        _write(path, new)
    return True


def set_url(folder: str, kind: str, url: str) -> None:
    """L'indirizzo scritto nei file (quello nel database lo cambia replace.php)."""
    name = FILES.get(kind)
    path = os.path.join(folder, name) if name else ''
    if not name or not os.path.isfile(path):
        return
    text = new = _read(path)
    if kind == 'Laravel':
        new = env_set(text, 'APP_URL', url)
    elif kind == 'WordPress':
        for const in ('WP_HOME', 'WP_SITEURL'):
            m = _define(const).search(_blank(new))
            if m:
                old = _php_value(m)
                path_part = re.sub(r'^https?://[^/]*', '', old)
                new = _php_edit(new, {'x': _define(const)}, {'x': url + path_part})
    elif kind == 'Joomla':
        m = _joomla('live_site').search(_blank(text))
        if m and _php_value(m):
            new = _php_edit(text, {'x': _joomla('live_site')}, {'x': url})
    elif kind == 'Moodle':
        new = _php_edit(text, {'x': _moodle('wwwroot')}, {'x': url})
    elif kind == 'MediaWiki':
        new = _php_edit(text, {'x': _var('wgServer')}, {'x': url})
    if new != text:
        _write(path, new)


def set_moodledata(folder: str, name: str) -> str:
    """Dati di Moodle in data\\<sito>, accanto a www: percorso relativo, vale anche
    se la chiavetta cambia lettera. Restituisce la cartella di prima."""
    path = os.path.join(folder, 'config.php')
    text = _read(path)
    m = _moodle('dataroot').search(_blank(text))
    if not m:               # gia' di py-LAMP, forse con un altro nome
        _write(path, re.sub(r"""(\$CFG->dataroot\s*=\s*dirname\([^;]*\)\s*\.\s*)'/data/[^']*'""",
                            lambda x: x[1] + php_quote('/data/' + name), text))
        return ''
    mark = '@py-LAMP@'
    _write(path, _php_edit(text, {'x': _moodle('dataroot')}, {'x': mark}).replace(
        php_quote(mark), "dirname(dirname(__DIR__)) . " + php_quote('/data/' + name)))
    return _php_value(m)


def is_multisite(folder: str) -> bool:
    path = os.path.join(folder, 'wp-config.php')
    return os.path.isfile(path) and bool(re.search(
        r"""define\s*\(\s*['"]MULTISITE['"]\s*,\s*true""", _blank(_read(path)), re.I))


def defines(folder: str, const: str) -> bool:
    """Se wp-config.php definisce gia' una costante."""
    path = os.path.join(folder, 'wp-config.php')
    return os.path.isfile(path) and bool(re.search(
        r"""define\s*\(\s*['"]""" + const + r"""['"]""", _blank(_read(path))))


def path_pairs(old: str, new: str) -> list[list[str]]:
    """Una cartella e la nuova, come si scrivono con /, con \\ e con \\\\."""
    old, new = old.rstrip('\\/'), new.rstrip('\\/')
    out = {old.replace('\\', '/'): new.replace('\\', '/')}
    if re.match(r'[A-Za-z]:|\\\\', old):        # non i percorsi di un server Linux
        a, b = old.replace('/', '\\'), new.replace('/', '\\')
        out |= {a.replace('\\', '\\\\'): b.replace('\\', '\\\\'), a: b}
    return [[a, b] for a, b in out.items() if a and a.lower() != b.lower()]


def server_files(folder: str, public: str, kind: str = '') -> list[str]:
    """I file con percorsi o impostazioni del server, relativi alla cartella:
    .htaccess e .user.ini a ogni livello e la configurazione del programma."""
    found = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in ('vendor', 'node_modules', '.git')]
        found += [os.path.relpath(os.path.join(base, n), folder) for n in names if n.lower() in ('.htaccess', '.user.ini')]
    for base in dict.fromkeys(('', public)):
        for name in dict.fromkeys(('wp-config.php', '.env', FILES.get(kind, ''))):
            if name and os.path.isfile(os.path.join(folder, base, name)):
                found.append(os.path.join(base, name))
    return list(dict.fromkeys(found))


def fix_server_files(folder: str, public: str, old: str, kind: str = '') -> list[str]:
    """Nella copia: i percorsi della vecchia cartella diventano quelli nuovi, e
    le righe php_value di .htaccess (solo per mod_php) si disattivano, perche'
    qui darebbero errore 500. Restituisce i file cambiati."""
    changed = []
    for name in server_files(folder, public, kind):
        path = os.path.join(folder, name)
        text = new = _read(path)
        for a, b in path_pairs(old, folder):
            new = re.sub(re.escape(a) + r'(?=[\\/\'"\s]|$)', lambda _: b, new, flags=re.I)
        if name.lower().endswith('.htaccess'):
            new = _disable_php_value(new)
        if new != text:
            _write(path, new)
            changed.append(name)
    return changed


def fix_auth_files(folder: str) -> tuple[list[str], list[str]]:
    """AuthUserFile vuole un percorso completo: se il file non c'e' si cerca
    nella copia con la stessa posizione. (file corretti, file da sistemare)"""
    fixed, missing = [], []
    for name in server_files(folder, ''):
        if not name.lower().endswith('.htaccess'):
            continue
        path = os.path.join(folder, name)
        text = _read(path)

        def one(m):
            target = m[2].strip('"\'')
            if os.path.isabs(target) and os.path.isfile(target):
                return m[0]
            parts = [p for p in re.split(r'[\\/]', target) if p]
            places = [os.path.join(folder, *parts[i:]) for i in range(1, len(parts))]
            places.append(os.path.join(os.path.dirname(path), parts[-1] if parts else ''))
            found = next((p for p in places if os.path.isfile(p)), '')
            if not found:
                missing.append(name)
                return m[0]
            return m[1] + '"' + os.path.abspath(found).replace('\\', '/') + '"'
        new = re.sub(r'(?im)^([ \t]*AuthUserFile[ \t]+)("[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s"\']+)', one, text)
        if new != text:
            _write(path, new)
            fixed.append(name)
    return fixed, list(dict.fromkeys(missing))


def _disable_php_value(text: str) -> str:
    out, depth = [], 0
    for line in text.splitlines(keepends=True):
        s = line.strip().lower()
        if re.match(r'<ifmodule\s+!?mod_php', s) or (depth and s.startswith('<ifmodule')):
            depth += 1
        elif depth and s.startswith('</ifmodule'):
            depth -= 1
        elif not depth and re.match(r'php_(value|flag|admin_value|admin_flag)\b', s):
            line = '# py-LAMP: ' + line.lstrip()
        out.append(line)
    return ''.join(out)
