# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
r"""Nuovi siti con un programma gia' dentro. Ogni programma e' una ricetta in un
file INI (Bin\LAMP\recipes, piu' quelle dell'utente in User\LAMP\recipes): da
dove si scarica, come si scompatta e i passi per prepararlo. Il formato e'
spiegato in recipes\LEGGIMI.txt."""
from __future__ import annotations

import configparser
import glob
import html
import http.client
import json
import os
import re
import secrets
import shutil
import string
import subprocess
import urllib.parse
from dataclasses import dataclass, field

from . import appconfig, archives, config, files
from .database import DbError, ident, new_tag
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
STEPS = {'copy': (2, 2), 'template': (2, 2), 'replace': (3, 3), 'env': (3, 3), 'php': (1, 99),
         'web': (1, 99), 'rows': (1, 1), 'remove': (1, 99), 'unpack': (2, 3), 'joomla_language': (1, 1)}
JOOMLA_LANGUAGES = 'https://update.joomla.org/language/translationlist_%s.xml'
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
    version: str = ''               # Version=: indirizzo | espressione che trova l'ultima versione
    steps: list[tuple[str, list[str]]] = field(default_factory=list)
    no_dev: bool = False            # NoDev=: senza i pacchetti per sviluppare il programma
    insecure: bool = False          # Insecure=: anche se ha falle note (versioni non piu' seguite)
    unattended: list['Auto'] = field(default_factory=list)
    clean: str = ''                 # Clean=: file da togliere se l'installazione automatica non riesce
    languages: dict[str, str] = field(default_factory=dict)

    def language(self, code: str) -> str:
        """Il nome che il programma da' a una lingua; vuoto se non la prevede.
        Senza [Languages] vale il codice cosi' com'e'."""
        code = code or 'en'
        return self.languages.get(code, '') if self.languages else code

    def makes_admin(self) -> bool:
        return any(re.search(r'\{(\w+:)?admin\}', t) for t in self.texts())

    def texts(self):
        """Gli argomenti di [Unattended] e i modelli che usa."""
        for s in self.unattended:
            yield from s.args
            path = os.path.join(self.folder, os.path.basename(s.args[0]))
            if s.verb == 'template' and os.path.isfile(path):
                with open(path, encoding='utf-8-sig') as f:
                    yield f.read()

    def uses_web(self) -> bool:
        return any(s.verb == 'web' for s in self.unattended)

    def fits(self, php: str) -> bool:
        return self._fits(php, self.php)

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


@dataclass
class Auto:
    """Un passo di [Unattended]: N=, N.it= (solo in quella lingua), e un ? prima
    del comando se il sito va bene anche senza."""
    verb: str
    args: list[str]
    language: str = ''
    optional: bool = False


def parse(path: str) -> Recipe:
    p = configparser.ConfigParser(interpolation=None, delimiters=('=',))
    p.read(path, encoding='utf-8-sig')
    r, s = (p[n] if p.has_section(n) else {} for n in ('Recipe', 'Source'))

    def yes(name):
        return r.get(name, '').strip().lower() in ('true', '1', 'yes')
    out = Recipe(r.get('Name', '').strip(), os.path.dirname(os.path.abspath(path)), r.get('Kind', ''),
                 r.get('Public', ''), r.get('Php', ''), r.get('MariaDB', ''), r.get('MySQL', ''), yes('Database'),
                 yes('AskDatabase'), yes('DataDir'), s.get('Url', ''), s.get('Hash', ''), s.get('GitHub', ''),
                 s.get('Asset', ''), s.get('Composer', ''), s.get('Strip', '') or 'auto', s.get('Folder', ''),
                 s.get('Version', ''))
    out.no_dev, out.insecure = (s.get(n, '').strip().lower() in ('true', '1', 'yes') for n in ('NoDev', 'Insecure'))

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
    if out.version and len(_split(out.version)) != 2:
        bad('Version non valido', 'invalid Version')

    def step(n, text):
        verb, _, rest = text.strip().partition(' ')
        args = _split(rest)
        low, high = STEPS.get(verb, (0, -1))
        if not low <= len(args) <= high:
            bad(f'passo {n} non valido: {verb}', f'invalid step {n}: {verb}')
        return verb, args
    steps = p['Steps'] if p.has_section('Steps') else {}
    for n in steps:
        if not n.isdigit():
            bad(f'i passi si numerano: {n}', f'steps must be numbered: {n}')
    out.steps = [step(n, steps[n]) for n in sorted(steps, key=int)]
    out.languages = {k.lower(): v.strip() for k, v in p['Languages'].items()} if p.has_section('Languages') else {}
    auto = dict(p['Unattended']) if p.has_section('Unattended') else {}
    out.clean = auto.pop('clean', '')
    for n in auto:
        if not re.fullmatch(r'\d+(\.[a-z]{2,3}([_-][a-z]{2,8})?)?', n):
            bad(f'i passi si numerano: {n}', f'steps must be numbered: {n}')
    for n in sorted(auto, key=lambda x: (int(x.split('.')[0]), x)):
        text = auto[n].strip()
        out.unattended.append(Auto(*step(n, text.lstrip('?')), n.partition('.')[2], text.startswith('?')))
    return out


def _split(text: str) -> list[str]:
    return re.split(r'\s+\|\s+', text.strip()) if text.strip() else []


def load(layout: Layout, errors: list[str] | None = None) -> dict[str, Recipe]:
    """Incluse e poi dell'utente; quelle sbagliate si saltano e finiscono in errors."""
    out: dict[str, Recipe] = {}
    order = {n: i for i, n in enumerate((
        'wordpress', 'joomla', 'moodle', 'moodle-4.5', 'moodle-4.1', 'moodle-4.0.5', 'e107', 'phpbb', 'mediawiki',
        'laravel', 'laravel-12', 'laravel-10'))}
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
    url, digest = recipe.url, recipe.hash
    if recipe.version:
        page, pattern = _split(recipe.version)
        m = re.search(pattern, get_text(page))
        if not m:
            raise DownloadError(tr(f'{recipe.name}: versione attuale non trovata.',
                                   f'{recipe.name}: current version not found.'))
        # {series}: le prime due cifre
        for a, b in (('{version}', m[1]), ('{series}', '.'.join(m[1].split('.')[:2]))):
            url, digest = url.replace(a, b), digest.replace(a, b)
    if digest.lower() == 'none':
        return url, 'none'
    if digest.startswith('https://'):
        return url, find_hash(get_text(digest))
    return url, digest


def find_hash(text: str) -> str:
    m = re.search(r'\b([0-9a-f]{64}|[0-9a-f]{40})\b', text, re.I)
    return m[1] if m else ''


def install(sites: Sites, recipe: Recipe, name: str, php: str = '', engine: str = '',
            report: Report = quiet, unattended: bool | None = None, language: str | None = None) -> Result:
    """Crea il sito. In result.warnings cio' che resta da fare all'utente.
    unattended e language: None per i valori delle impostazioni."""
    sites.check_name(name)
    settings, layout = sites.settings, sites.layout
    unattended = bool(recipe.unattended) and (settings.unattended if unattended is None else unattended)
    language = settings.site_language if language is None else language
    engine = engine or settings.engine
    problem = recipe.problem(php or settings.php, engine)
    if problem:
        raise ServiceError(problem)
    layout.create()
    if unattended and recipe.uses_web():        # porta occupata: si sa prima di scaricare
        sites.servers.start_apache()
    result = Result(name)
    site = Site(name, php=php, engine=engine if recipe.database else '')
    archive = os.path.join(layout.tmp, 'ricetta-' + new_tag())
    try:
        with sites._undo(site) as made:
            folder = made['folder'] = sites.folder(name)
            if recipe.composer:
                _composer(sites, recipe, site, report)
                if recipe.insecure:
                    result.warnings.append(tr(
                        f'{recipe.name} non riceve più correzioni di sicurezza e ha falle note: va bene per provare su '
                        'questo PC, non per pubblicare.',
                        f'{recipe.name} no longer gets security fixes and has known flaws: fine for testing on this '
                        'PC, not for publishing.'))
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
            steps = Steps(sites, site, recipe, password, report, language)
            steps.run()
            done = unattended and _unattended(sites, site, steps, result)
            if recipe.database and ((recipe.ask_database and not done) or not appconfig.read(folder, site.kind)):
                sites._write_details(site, password)
            if recipe.ask_database and not done:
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


def _unattended(sites: Sites, site: Site, steps: 'Steps', result: Result) -> bool:
    """Installa anche il programma. Se non riesce rimette tutto come prima: il
    sito resta e la procedura si finisce nel browser."""
    recipe = steps.recipe
    sites.list.put(site)                # Apache deve gia' conoscerlo
    try:
        if recipe.uses_web():
            sites.servers.reload_apache()
        result.warnings += steps.run_unattended()
        site.admin = sites.settings.admin_user if recipe.makes_admin() else ''
        return True
    except (ServiceError, DbError) as e:
        result.warnings.append(tr('Installazione automatica non riuscita, si finisce nel browser: ',
                                  'The automatic setup failed, finish it in the browser: ') + str(e))
        for name in _split(recipe.clean):
            path = steps.path(name)
            if os.path.isfile(path):
                os.remove(path)
        client = sites.servers.client(site.engine)
        for db in site.databases:       # i permessi dell'utente restano
            client.drop(db)
            client.create(db)
        return False


# --- passi ---------------------------------------------------------------------
class Steps:
    def __init__(self, sites: Sites, site: Site, recipe: Recipe, password: str, report: Report,
                 language: str = ''):
        self.sites, self.site, self.recipe, self.report = sites, site, recipe, report
        self.folder, self.password = sites.folder(site.name), password
        self.data = sites.data_folder(site) if site.data else ''
        self.language = (language or 'en').lower()
        settings, url = sites.settings, site.url(sites.settings)
        self.values = {'title': site.name, 'empty': '', 'admin': settings.admin_user,
                       'admin_email': settings.email_for(site.name),
                       'admin_password': password, 'lang': recipe.language(self.language) or recipe.language('en'),
                       'name': site.name, 'url': url, 'host': url.split('//')[1],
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
            if how == 'hex' and name.isdigit():
                return secrets.token_hex(int(name))[:int(name)]
            if name in self.values and how in FILTERS:
                return FILTERS[how](self.values[name])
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
            self._step(n, len(self.recipe.steps), verb, args)

    def run_unattended(self) -> list[str]:
        """I passi di [Unattended]; restituisce gli avvisi di quelli facoltativi."""
        warnings, english = [], self.recipe.language('en')
        if not self.recipe.language(self.language):
            warnings.append(tr(f'{self.recipe.name}: lingua "{self.language}" non prevista, il sito è in inglese.',
                               f'{self.recipe.name}: language "{self.language}" not available, the site is in English.'))
        for n, s in enumerate(self.recipe.unattended, 1):
            if s.language and s.language != self.language:
                continue
            try:
                self._step(n, len(self.recipe.unattended), s.verb, s.args)
            except RecipeError as e:
                if not s.optional:
                    raise
                warnings.append(str(e) + (tr(' - il sito è in inglese.', ' - the site is in English.') if s.language else ''))
                if s.language:          # senza la sua lingua si va avanti in inglese
                    self.language, self.values['lang'] = 'en', english
        return warnings

    def _step(self, n: int, total: int, verb: str, args: list[str]) -> None:
        self.report(tr(f'{self.recipe.name}: passo {n} di {total}', f'{self.recipe.name}: step {n} of {total}'), 0, 0)
        try:
            getattr(self, '_' + verb)(*args)
        except (ServiceError, OSError, UnicodeError, DownloadError, DbError, archives.ArchiveError) as e:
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

    def _web(self, path, *fields):
        """Una richiesta al sito: con dei campi e' un modulo inviato (POST)."""
        self.report(tr('Installazione in corso', 'Installing'), 0, 0)
        data = urllib.parse.urlencode([tuple(self.fill(f).split('=', 1)) for f in fields])
        port = self.sites.settings.http_port
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=600)
        try:
            c.request('POST' if fields else 'GET', self.fill(path), data or None, {
                'Host': self.values['host'],
                **({'Content-Type': 'application/x-www-form-urlencoded'} if fields else {})})
            status = c.getresponse().status
        except http.client.HTTPException as e:
            raise RecipeError(repr(e)) from None
        finally:
            c.close()
        if status >= 400:
            raise RecipeError(f'HTTP {status}')

    def _rows(self, table):
        """Controlla che una tabella abbia delle righe: il programma c'e' davvero."""
        client = self.sites.servers.client(self.site.engine)
        if client.sql(f'SELECT COUNT(*) FROM {ident(self.fill(table))}', self.site.databases[0]) == [['0']]:
            raise RecipeError(tr(f'tabella vuota: {table}', f'empty table: {table}'))

    def _remove(self, *names):
        for path in map(self.path, names):
            if os.path.isdir(path):
                files.remove_tree(path)
            elif os.path.exists(path):
                os.remove(path)

    def _unpack(self, source, digest, take=''):
        """Un archivio sopra i file del sito: un indirizzo, o un file messo
        dall'utente accanto alle sue ricette."""
        layout, source = self.sites.layout, self.fill(source)
        tag = os.path.join(layout.tmp, 'aggiunta-' + new_tag())
        archive = tag + '.zip'
        try:
            if source.startswith('https://'):
                fetch([source], archive, digest, lambda d, t: self.report(tr('Scarico', 'Downloading'), d, t))
            else:
                path = os.path.join(layout.user_recipes, os.path.basename(source))
                if not os.path.isfile(path):
                    raise RecipeError(tr(f'manca {path}', f'{path} is missing'))
                shutil.copyfile(path, archive)
            archives.extract(layout, archive, tag, lambda d, t: self.report(
                tr('Estraggo', 'Extracting'), d, t), take, 'auto')
            shutil.copytree(tag, self.folder, dirs_exist_ok=True)
        finally:
            os.path.exists(archive) and os.remove(archive)
            files.remove_tree(tag)

    def _joomla_language(self, lang):
        """Il pacchetto ufficiale per questa versione di Joomla, reso predefinito."""
        lang = self.fill(lang)
        if lang == 'en-GB':
            return
        with open(os.path.join(self.folder, 'administrator', 'manifests', 'files', 'joomla.xml'), encoding='utf-8') as f:
            version = _tag(f.read(), 'version')
        m = re.search(r'element="pkg_' + re.escape(lang) + r'"[^>]*detailsurl="(https://update\.joomla\.org/[^"]+)"',
                      get_text(JOOMLA_LANGUAGES % version.split('.')[0]))
        updates = re.findall(r'<update>.*?</update>', get_text(m[1]), re.S) if m else []
        if not updates:
            raise RecipeError(tr(f'lingua non trovata: {lang}', f'language not found: {lang}'))
        # la traduzione di questa versione, oppure la piu' recente
        found = next((u for u in updates if _tag(u, 'version').startswith(version + '.')), updates[0])
        path = os.path.join(self.folder, 'tmp', f'{lang}.zip')
        fetch([_tag(found, 'downloadurl')], path, _tag(found, 'sha256'),
              lambda d, t: self.report(tr('Scarico la lingua', 'Downloading the language'), d, t))
        try:
            self._php('cli/joomla.php', 'extension:install', '--path=' + path.replace('{', '{{').replace('}', '}}'))
        finally:
            os.path.exists(path) and os.remove(path)     # di solito lo toglie Joomla
        cfg = appconfig.read(self.folder, 'Joomla')
        value = json.dumps({'administrator': lang, 'site': lang}).replace("'", '')
        self.sites.servers.client(self.site.engine).sql(
            f"UPDATE {ident(cfg.prefix + 'extensions')} SET params='{value}' WHERE element='com_languages'", cfg.name)


FILTERS = {'': str, 'php': appconfig.php_quote, 'url': lambda v: urllib.parse.quote(v, safe=''),
           'yaml': lambda v: "'" + v.replace("'", "''") + "'"}


def _tag(xml: str, name: str) -> str:
    m = re.search(rf'<{name}\b[^>]*>\s*([^<]*?)\s*</{name}>', xml)
    return html.unescape(m[1]) if m else ''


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


def migrate(sites: Sites, site: Site, report: Report = quiet) -> list[str]:
    """Laravel: crea le tabelle che mancano, prima i pacchetti se serve."""
    if lacks_vendor(sites, site):
        composer_run(sites, site, 'install', report)
    if site.databases:
        report(tr('Avvio del database', 'Starting the database'), 0, 0)
        sites.servers.start_db(site.engine)
    return run(sites, site, ['artisan', 'migrate', '--force', '--no-interaction', '--no-ansi'],
               sites.folder(site.name), report)


def _composer(sites: Sites, recipe: Recipe, site: Site, report: Report) -> None:
    """create-project a passi: l'autoloader rilegge tutti i file uno per uno,
    quindi prima li si fa controllare dall'antivirus in parallelo (files.warm)."""
    phar, folder = composer(sites.layout, report), sites.folder(site.name)
    os.makedirs(sites.layout.sites, exist_ok=True)

    def step(cwd: str, *args: str) -> None:
        run(sites, site, [phar, *args, '--no-interaction', '--no-ansi'], cwd, report)
    step(sites.layout.sites, 'create-project', '--prefer-dist', '--no-install', '--no-scripts', '--no-progress',
         recipe.composer, site.name)
    if recipe.insecure:                 # altrimenti Composer rifiuta i pacchetti con falle note
        step(folder, 'config', 'policy.advisories.block', 'false')
    dev = ['--no-dev'] if recipe.no_dev else []
    step(folder, 'install', '--prefer-dist', '--no-autoloader', '--no-scripts', '--no-progress', *dev)
    files.warm(folder, lambda d, t: report(tr('Controllo dei file', 'Checking files'), d, t))
    with open(os.path.join(folder, 'composer.json'), encoding='utf-8') as f:
        scripts = json.load(f).get('scripts', {})
    if 'post-root-package-install' in scripts:
        step(folder, 'run-script', 'post-root-package-install')
    step(folder, 'dump-autoload', *dev)
    # Se la ricetta ha dei passi li fa lei, con il database vero (Laravel).
    if not recipe.steps and 'post-create-project-cmd' in scripts:
        step(folder, 'run-script', 'post-create-project-cmd')
