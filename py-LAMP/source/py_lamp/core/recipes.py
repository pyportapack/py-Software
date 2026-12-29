# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
r"""Nuovi siti con un programma gia' dentro. Ogni programma e' una ricetta in un
file INI (Bin\LAMP\recipes, piu' quelle dell'utente in User\LAMP\recipes): da
dove si scarica, come si scompatta e i passi per prepararlo. Il formato e'
spiegato in recipes\LEGGIMI.txt."""
from __future__ import annotations

import configparser
import glob
import json
import os
import re
import secrets
import shutil
import string
import subprocess
from dataclasses import dataclass, field

from . import appconfig, archives, config, files
from .database import new_tag
from .downloads import DownloadError, fetch, get_text
from .layout import Layout
from .services import ServiceError
from .settings import Site
from .sites import Report, Result, Sites, quiet
from .versions import clash, engine_label, split_engine
from .winapi import NO_WINDOW
from ..i18n import tr

COMPOSER = 'https://getcomposer.org/download/latest-stable/composer.phar'
# Passi: numero minimo e massimo di argomenti. Per un passo nuovo basta una
# riga qui e il metodo _nome in Steps.
STEPS = {'copy': (2, 2), 'template': (2, 2), 'replace': (3, 3), 'env': (3, 3), 'php': (1, 99)}
RANDOM = string.ascii_letters + string.digits + '!@#%^&*()-_[]<>~+=,.;:/?'


class RecipeError(ServiceError):
    pass


def key(series: str) -> tuple[int, ...]:
    return tuple(int(x) for x in series.split('.'))


@dataclass
class Recipe:
    name: str
    folder: str = ''                # quella del file INI, per i modelli
    kind: str = ''
    public: str = ''
    php: str = ''
    mariadb: str = ''
    mysql: str = ''
    database: bool = False
    ask_database: bool = False
    data_dir: bool = False
    url: str = ''
    hash: str = ''
    github: str = ''
    asset: str = ''
    composer: str = ''
    strip: str = 'auto'
    take: str = ''                  # Folder=: solo questa cartella dell'archivio
    steps: list[tuple[str, list[str]]] = field(default_factory=list)

    @staticmethod
    def _fits(series: str, limits: str) -> bool:
        low, _, high = limits.partition('-')
        return (not low or key(series) >= key(low)) and (not high or key(series) <= key(high))

    def problem(self, php: str, engine: str) -> str:
        """Perche' queste versioni non vanno bene; vuoto se vanno."""
        def wants(what, limits):
            low, _, high = limits.partition('-')
            if high:
                return tr(f'{self.name} chiede {what} da {low} a {high}.', f'{self.name} needs {what} {low} to {high}.')
            return tr(f'{self.name} chiede {what} {low} o successivo.', f'{self.name} needs {what} {low} or later.')
        if not self._fits(php, self.php):
            return wants('PHP', self.php)
        if self.database:
            kind, series = split_engine(engine)
            limits = self.mariadb if kind == 'mariadb' else self.mysql
            if not self._fits(series, limits):
                return wants(engine_label(engine).split()[0], limits)
            if clash(php, engine):
                return tr(f'PHP {php} non si collega a {engine_label(engine)}.',
                          f'PHP {php} cannot connect to {engine_label(engine)}.')
        return ''


def parse(path: str) -> Recipe:
    p = configparser.ConfigParser(interpolation=None, delimiters=('=',))
    p.read(path, encoding='utf-8-sig')
    r, s = (p[n] if p.has_section(n) else {} for n in ('Recipe', 'Source'))

    def yes(name):
        return r.get(name, '').strip().lower() in ('true', '1', 'yes')
    out = Recipe(r.get('Name', '').strip(), os.path.dirname(os.path.abspath(path)), r.get('Kind', ''),
                 r.get('Public', ''), r.get('Php', ''), r.get('MariaDB', ''), r.get('MySQL', ''), yes('Database'),
                 yes('AskDatabase'), yes('DataDir'), s.get('Url', ''), s.get('Hash', ''), s.get('GitHub', ''),
                 s.get('Asset', ''), s.get('Composer', ''), s.get('Strip', '') or 'auto', s.get('Folder', ''))

    def bad(it, en):
        raise RecipeError(tr(it, en))
    if not out.name:
        bad('manca Name', 'Name is missing')
    if sum(map(bool, (out.url, out.github, out.composer))) != 1:
        bad('in [Source] serve uno fra Url, GitHub e Composer', '[Source] needs one of Url, GitHub, Composer')
    if out.url and not out.hash:
        bad('manca Hash (none per non controllare)', 'Hash is missing (none to skip the check)')
    if out.github and not out.asset:
        bad('manca Asset', 'Asset is missing')
    for limits in (out.php, out.mariadb, out.mysql):
        if limits and not re.fullmatch(r'\d+(\.\d+)*(-\d+(\.\d+)*)?', limits):
            bad(f'versione non valida: {limits}', f'invalid version: {limits}')
    if not re.fullmatch(r'auto|\d', out.strip):
        bad(f'Strip non valido: {out.strip}', f'invalid Strip: {out.strip}')
    if out.public and not re.fullmatch(r'[\w.-]*\w(/[\w.-]*\w)*', out.public):
        bad(f'Public non valido: {out.public}', f'invalid Public: {out.public}')
    steps = p['Steps'] if p.has_section('Steps') else {}
    for n in steps:
        if not n.isdigit():
            bad(f'i passi si numerano: {n}', f'steps must be numbered: {n}')
    for n in sorted(steps, key=int):
        verb, _, rest = steps[n].strip().partition(' ')
        args = re.split(r'\s+\|\s+', rest.strip()) if rest.strip() else []
        low, high = STEPS.get(verb, (0, -1))
        if not low <= len(args) <= high:
            bad(f'passo {n} non valido: {verb}', f'invalid step {n}: {verb}')
        out.steps.append((verb, args))
    return out


def load(layout: Layout, errors: list[str] | None = None) -> dict[str, Recipe]:
    """Incluse e poi dell'utente; quelle sbagliate si saltano e finiscono in errors."""
    out: dict[str, Recipe] = {}
    order = {n: i for i, n in enumerate(('wordpress', 'joomla', 'moodle', 'e107', 'laravel'))}
    for folder in (layout.recipes, layout.user_recipes):
        paths = glob.glob(os.path.join(glob.escape(folder), '*.ini'))
        for path in sorted(paths, key=lambda p: (order.get(os.path.basename(p)[:-4].lower(), 99), p.lower())):
            try:
                recipe = parse(path)
                out[recipe.name] = recipe
            except (configparser.Error, UnicodeError, ServiceError, OSError) as e:
                if errors is not None:
                    errors.append(f'{os.path.basename(path)}: {e}')
    return out


def prepare_user_folder(layout: Layout) -> str:
    """La cartella delle ricette dell'utente, con le istruzioni."""
    os.makedirs(layout.user_recipes, exist_ok=True)
    shutil.copyfile(os.path.join(layout.recipes, 'LEGGIMI.txt'), os.path.join(layout.user_recipes, 'LEGGIMI.txt'))
    return layout.user_recipes


def source(recipe: Recipe) -> tuple[str, str]:
    """(indirizzo, impronta) della versione attuale."""
    if recipe.github:
        data = json.loads(get_text(f'https://api.github.com/repos/{recipe.github}/releases/latest'))
        for a in data.get('assets', ()):
            if re.fullmatch(recipe.asset, a['name']) and (a.get('digest') or '').startswith('sha256:'):
                return a['browser_download_url'], a['digest'][7:]
        raise DownloadError(tr(f'{recipe.name}: file non trovato nella versione attuale.',
                               f'{recipe.name}: file not found in the current release.'))
    if recipe.hash.lower() == 'none':
        return recipe.url, 'none'
    if recipe.hash.startswith('https://'):
        return recipe.url, find_hash(get_text(recipe.hash))
    return recipe.url, recipe.hash


def find_hash(text: str) -> str:
    m = re.search(r'\b([0-9a-f]{64}|[0-9a-f]{40})\b', text, re.I)
    return m[1] if m else ''


def install(sites: Sites, recipe: Recipe, name: str, php: str = '', engine: str = '',
            report: Report = quiet) -> Result:
    """Crea il sito. In result.warnings cio' che resta da fare all'utente."""
    sites.check_name(name)
    settings, layout = sites.settings, sites.layout
    engine = engine or settings.engine
    problem = recipe.problem(php or settings.php, engine)
    if problem:
        raise ServiceError(problem)
    layout.create()
    result = Result(name)
    site = Site(name, php=php, engine=engine if recipe.database else '')
    archive = os.path.join(layout.tmp, 'ricetta-' + new_tag())
    try:
        with sites._undo(site) as made:
            folder = made['folder'] = sites.folder(name)
            if recipe.composer:
                _composer(sites, recipe, site, report)
            else:
                url, digest = source(recipe)
                if digest == 'none':
                    result.warnings.append(tr('Archivio scaricato senza controllare l\'impronta (Hash=none).',
                                              'The archive was downloaded without a checksum (Hash=none).'))
                fetch([url], archive, digest, lambda d, t: report(
                    tr(f'Scarico {recipe.name}', f'Downloading {recipe.name}'), d, t))
                skipped = archives.extract(layout, archive, folder, lambda d, t: report(
                    tr(f'Estraggo {recipe.name}', f'Extracting {recipe.name}'), d, t), recipe.take, recipe.strip)
                if skipped:
                    result.warnings.append(tr('Collegamenti non copiati: ', 'Links not copied: ')
                                           + ', '.join(skipped[:5]))
                files.warm(folder, lambda d, t: report(tr('Controllo dei file', 'Checking files'), d, t))
            kind, public = config.detect(folder)
            site.kind, site.public = recipe.kind or kind, recipe.public or public
            if not os.path.isdir(os.path.join(folder, site.public)):
                raise RecipeError(tr(f'{recipe.name}: manca la cartella {site.public}.',
                                     f'{recipe.name}: folder {site.public} is missing.'))
            password = ''
            if recipe.data_dir:
                site.data = True
                data = sites.data_folder(site)
                os.makedirs(data)
                made['extra'] = data
            if recipe.database:
                report(tr('Preparo il database', 'Preparing the database'), 0, 0)
                password = sites.create_db(site, made)[2]
            Steps(sites, site, recipe, password, report).run()
            if recipe.database and (recipe.ask_database or not appconfig.read(folder, site.kind)):
                sites._write_details(site, password)
            if recipe.ask_database:
                result.warnings.append(tr('Nella procedura iniziale servono i dati del database: '
                                          'sono in "Dati del database".',
                                          'The setup asks for the database details: see "Database details".'))
            result.files = files.size(folder)[0]
            sites.list.put(site)
    finally:
        if os.path.exists(archive):
            os.remove(archive)
    sites.servers.reload_apache()
    return result


# --- passi ---------------------------------------------------------------------
class Steps:
    def __init__(self, sites: Sites, site: Site, recipe: Recipe, password: str, report: Report):
        self.sites, self.site, self.recipe, self.report = sites, site, recipe, report
        self.folder, self.password = sites.folder(site.name), password
        self.data = sites.data_folder(site) if site.data else ''
        url = site.url(sites.settings.http_port)
        self.values = {'name': site.name, 'url': url, 'host': url.split('//')[1],
                       'folder': self.folder.replace('\\', '/'), 'data': self.data.replace('\\', '/')}
        if site.databases:
            self.values |= {'db': site.databases[0], 'db_user': site.user, 'db_password': password,
                            'db_host': '127.0.0.1', 'db_port': str(sites.port(site)),
                            'db_type': split_engine(site.engine)[0]}

    def fill(self, text: str, strict: bool = True) -> str:
        """Mette i valori ai segnaposto. strict (passi): uno sconosciuto e' un
        errore e {{ }} sono graffe vere; nei modelli il resto non si tocca."""
        def one(m):
            if m[0] in ('{{', '}}'):
                return m[0][0]
            how, _, name = m[1].rpartition(':')
            if how == 'random' and name.isdigit():
                return ''.join(secrets.choice(RANDOM) for _ in range(int(name)))
            if name in self.values and how in ('', 'php'):
                return appconfig.php_quote(self.values[name]) if how else self.values[name]
            if strict:
                raise RecipeError(tr(f'segnaposto sconosciuto: {m[0]}', f'unknown placeholder: {m[0]}'))
            return m[0]
        return re.sub((r'\{\{|\}\}|' if strict else '') + r'\{([\w:]+)\}', one, text)

    def path(self, text: str) -> str:
        """Un percorso dentro il sito o la cartella dei dati."""
        full = os.path.abspath(os.path.join(self.folder, self.fill(text)))
        for base in filter(None, (self.folder, self.data)):
            if full.lower().startswith(os.path.abspath(base).lower() + os.sep):
                return full
        raise RecipeError(tr(f'percorso fuori dal sito: {text}', f'path outside the site: {text}'))

    def run(self) -> None:
        for n, (verb, args) in enumerate(self.recipe.steps, 1):
            self.report(tr(f'{self.recipe.name}: passo {n} di {len(self.recipe.steps)}',
                           f'{self.recipe.name}: step {n} of {len(self.recipe.steps)}'), 0, 0)
            try:
                getattr(self, '_' + verb)(*args)
            except (ServiceError, OSError, UnicodeError) as e:
                text = str(e).replace(self.password, '***') if self.password else str(e)
                raise RecipeError(f'{self.recipe.name}, {verb} ({n}): {text}') from None

    def _file(self, name: str) -> tuple[str, str]:
        path = self.path(name)
        with open(path, encoding='utf-8', newline='') as f:
            return path, f.read()

    @staticmethod
    def _save(path: str, text: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(text)

    def _copy(self, a, b):
        a, b = self.path(a), self.path(b)
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy2(a, b)

    def _template(self, name, b):
        if name != os.path.basename(name):
            raise RecipeError(tr(f'il modello va accanto alla ricetta: {name}',
                                 f'the template must be next to the recipe: {name}'))
        with open(os.path.join(self.recipe.folder, name), encoding='utf-8-sig') as f:
            self._save(self.path(b), self.fill(f.read(), False))

    def _replace(self, name, old, new):
        path, text = self._file(name)
        nl = '\r\n' if '\r\n' in text else '\n'
        old, new = (s.replace('\\n', nl).replace('\\t', '\t') for s in (old, new))
        old = self.fill(old)
        if old not in text:
            raise RecipeError(tr(f'testo non trovato in {name}: {old}', f'text not found in {name}: {old}'))
        first, *rest = text.split(old)
        self._save(path, first + ''.join(self.fill(new) + part for part in rest))   # {random:N} sempre diverso

    def _env(self, name, var, value):
        path, text = self._file(name)
        text = re.sub(r'(?m)^#\s*(' + re.escape(var) + r'=)', r'\1', text)          # riga commentata
        self._save(path, appconfig.env_set(text, var, self.fill(value)))

    def _php(self, *args):
        run(self.sites, self.site, [self.fill(a) for a in args], self.folder, self.report)


# --- Composer ------------------------------------------------------------------
def composer(layout: Layout, report: Report = quiet) -> str:
    """composer.phar, scaricato la prima volta."""
    path = os.path.join(layout.bin, 'composer', 'composer.phar')
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fetch([COMPOSER], path + '.tmp', find_hash(get_text(COMPOSER + '.sha256sum')),
              lambda d, t: report(tr('Scarico Composer', 'Downloading Composer'), d, t))
        os.replace(path + '.tmp', path)
    return path


def run(sites: Sites, site: Site, args: list[str], cwd: str, report: Report | None = None) -> list[str]:
    """php con gli argomenti dati e l'ambiente del sito; ServiceError se fallisce.
    Restituisce le ultime righe scritte."""
    env = sites.servers.environment(site.php, site.engine)
    env['COMPOSER_HOME'] = os.path.join(sites.layout.user, 'composer')
    env['COMPOSER_CACHE_DIR'] = os.path.join(sites.layout.user, 'composer', 'cache')
    p = subprocess.Popen(sites.php_cli(site.php) + args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    tail = []
    try:
        for raw in p.stdout:
            line = raw.decode('utf-8', 'replace').strip()
            if line:
                tail = tail[-14:] + [line]
                if report:
                    report(line[:100], 0, 0)
    except BaseException:
        p.kill()
        p.wait()
        raise
    finally:
        p.stdout.close()
    if p.wait():
        raise ServiceError('\n'.join(tail) or f'php: {p.returncode}')
    return tail


def has_composer(sites: Sites, site: Site) -> bool:
    return os.path.isfile(os.path.join(sites.folder(site.name), 'composer.json'))


def lacks_vendor(sites: Sites, site: Site) -> bool:
    """Il sito chiede dei pacchetti ma l'autoloader di Composer non c'e'. PHP e
    le estensioni non contano. Moodle i pacchetti li ha gia' in public/lib."""
    if site.kind == 'Moodle':
        return False
    folder = sites.folder(site.name)
    try:
        with open(os.path.join(folder, 'composer.json'), encoding='utf-8-sig') as f:
            data = json.load(f)
        vendor = (data.get('config') or {}).get('vendor-dir') or 'vendor'
        return any('/' in name for name in data.get('require') or {}) and not os.path.isfile(
            os.path.join(folder, vendor, 'autoload.php'))
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def composer_run(sites: Sites, site: Site, command: str, report: Report = quiet) -> list[str]:
    """composer install o update nella cartella del sito. Due volte: la prima
    solo i pacchetti, da far controllare in parallelo all'antivirus come in
    _composer; la seconda completa, con autoloader e script del sito."""
    phar, folder = composer(sites.layout, report), sites.folder(site.name)
    if site.databases:                  # gli script possono usare il database
        report(tr('Avvio del database', 'Starting the database'), 0, 0)
        sites.servers.start_db(site.engine)
    args = [phar, command, '--prefer-dist', '--no-progress', '--no-interaction', '--no-ansi']
    run(sites, site, args + ['--no-autoloader', '--no-scripts'], folder, report)
    files.warm(folder, lambda d, t: report(tr('Controllo dei file', 'Checking files'), d, t))
    return run(sites, site, args, folder, report)


def _composer(sites: Sites, recipe: Recipe, site: Site, report: Report) -> None:
    """create-project a passi: l'autoloader rilegge tutti i file uno per uno,
    quindi prima li si fa controllare dall'antivirus in parallelo (files.warm)."""
    phar, folder = composer(sites.layout, report), sites.folder(site.name)
    os.makedirs(sites.layout.sites, exist_ok=True)

    def step(cwd: str, *args: str) -> None:
        run(sites, site, [phar, *args, '--no-interaction', '--no-ansi'], cwd, report)
    step(sites.layout.sites, 'create-project', '--prefer-dist', '--no-install', '--no-scripts', '--no-progress',
         recipe.composer, site.name)
    step(folder, 'install', '--prefer-dist', '--no-autoloader', '--no-scripts', '--no-progress')
    files.warm(folder, lambda d, t: report(tr('Controllo dei file', 'Checking files'), d, t))
    with open(os.path.join(folder, 'composer.json'), encoding='utf-8') as f:
        scripts = json.load(f).get('scripts', {})
    if 'post-root-package-install' in scripts:
        step(folder, 'run-script', 'post-root-package-install')
    step(folder, 'dump-autoload')
    # Se la ricetta ha dei passi li fa lei, con il database vero (Laravel).
    if not recipe.steps and 'post-create-project-cmd' in scripts:
        step(folder, 'run-script', 'post-create-project-cmd')
