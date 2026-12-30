# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Finestre del pannello: nuovo sito, importazione, versioni, opzioni, dati
del database."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..core import archives, certs, downloads, recipes
from ..core.files import Cancelled
from ..core.layout import is_downloaded
from ..core.services import ServiceError
from ..core.recipes import key
from ..core.settings import clean_name, free_name, valid_admin, valid_email, valid_name, valid_password
from ..core.sites import Request, Result
from ..core.versions import engine_label, engines, php_versions
from ..importers.database import SourceDatabase, SourceError
from ..importers.source import open_source
from ..i18n import tr

EMPTY, EMPTY_DB, FROM_FILES = 'empty', 'empty-db', 'files'
LANGUAGES = {'': 'English', 'it': 'Italiano', 'fr': 'Français', 'de': 'Deutsch', 'es': 'Español'}


def table(headers: list[str], stretch: int = 0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(34)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    h = t.horizontalHeader()
    h.setHighlightSections(False)
    h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    h.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return t


def cell(text: str, data=None, edit: bool = False) -> QTableWidgetItem:
    i = QTableWidgetItem(text)
    i.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
               | (Qt.ItemFlag.ItemIsEditable if edit else Qt.ItemFlag.NoItemFlags))
    if data is not None:
        i.setData(Qt.ItemDataRole.UserRole, data)
    return i


def buttons(dialog: QDialog, ok: str, cancel: bool = True) -> tuple[QDialogButtonBox, QPushButton]:
    box = QDialogButtonBox()
    main = box.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
    main.setDefault(True)
    if cancel:
        box.addButton(tr('Annulla', 'Cancel'), QDialogButtonBox.ButtonRole.RejectRole)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box, main


def php_combo(panel, value: str = '') -> QComboBox:
    """'' = predefinito, poi le versioni installate e quelle da scaricare."""
    c, have = QComboBox(), php_versions(panel.layout_)
    c.addItem(tr(f'Predefinito ({panel.settings.php})', f'Default ({panel.settings.php})'), '')
    fill(c, [(f'PHP {v}', v, v in have) for v in panel.known('php')], value)
    return c


def engine_combo(panel, value: str) -> QComboBox:
    c, have = QComboBox(), engines(panel.layout_)
    fill(c, [(engine_label(e), e, e in have) for e in panel.known('sql')], value)
    return c


def fill(c: QComboBox, rows, value: str) -> None:
    for label, data, here in sorted(rows, key=lambda r: not r[2]):
        c.addItem(label if here else label + tr(' (da installare)', ' (to install)'), data)
    if c.findData(value) < 0:
        c.addItem(value, value)
    c.setCurrentIndex(c.findData(value))


def language_combo(value: str) -> QComboBox:
    """Lingua dei siti nuovi; resta anche un codice scritto a mano nell'ini."""
    c = QComboBox()
    value = '' if value == 'en' else value
    for code, name in (LANGUAGES if value in LANGUAGES else {**LANGUAGES, value: value}).items():
        c.addItem(name, code)
    c.setCurrentIndex(c.findData(value))
    return c


def browse(parent, edit: QLineEdit, what: str, filters: str = '') -> None:
    path = (QFileDialog.getOpenFileName(parent, what, edit.text(), filters)[0] if filters
            else QFileDialog.getExistingDirectory(parent, what, edit.text()))
    if path:
        edit.setText(os.path.normpath(path))


def name_error(name: str, taken) -> str:
    if not valid_name(name):
        return tr('Nel nome solo lettere minuscole, cifre e trattini.',
                  'The name can only have lowercase letters, digits and hyphens.')
    return tr('Esiste già un sito con questo nome.', 'A site with this name already exists.') if name in taken else ''


class AskName(QDialog):
    """Il nome nuovo di un sito: per rinominarlo o per la sua copia."""

    def __init__(self, panel, title: str, text: str, ok: str, name: str):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.name, self.address, self.note = QLineEdit(name), QLabel(), QLabel()
        label = QLabel(text)
        label.setWordWrap(True)
        self.note.setWordWrap(True)
        form = QFormLayout()
        form.addRow(tr('Nome', 'Name'), self.name)
        form.addRow(tr('Indirizzo', 'Address'), self.address)
        form.addRow(self.note)
        box, self.ok = buttons(self, ok)
        lay = QVBoxLayout(self)
        lay.addWidget(label)
        lay.addLayout(form)
        lay.addWidget(box)
        self.name.selectAll()
        self.name.textChanged.connect(self.check)
        self.check()

    def value(self) -> str:
        return self.name.text().strip()

    def check(self) -> None:
        name = self.value()
        error = name_error(name, self.panel.ops.taken())
        self.address.setText(f'{name}.localhost' if valid_name(name) else '')
        self.note.setText(error)
        self.ok.setEnabled(not error)


class NewSite(QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.recipes = panel, recipes.load(panel.layout_, wrong := [])
        self.setWindowTitle(tr('Nuovo sito', 'New site'))
        self.setMinimumWidth(480)
        self.kind = QComboBox()
        self.kind.addItem(tr('Vuoto', 'Empty'), EMPTY)
        self.kind.addItem(tr('Vuoto con database', 'Empty with a database'), EMPTY_DB)
        for name in self.recipes:
            self.kind.addItem(name, name)
        self.kind.addItem(tr('Da un archivio (zip, tgz, 7z) o da una cartella', 'From an archive (zip, tgz, 7z) or a folder'), FROM_FILES)
        self.name = QLineEdit()
        self.php = php_combo(panel)
        self.engine = engine_combo(panel, panel.settings.engine)
        self.ready = QCheckBox(tr('Crea già pronto all\'uso', 'Create it ready to use'))
        self.ready.setChecked(panel.settings.unattended)
        self.language = language_combo(panel.settings.site_language)
        self.path, self.sql = QLineEdit(), QLineEdit()
        self.address, self.note = QLabel(), QLabel()
        self.note.setWordWrap(True)
        form = self.form = QFormLayout()
        form.addRow(tr('Tipo', 'Type'), self.kind)
        form.addRow(tr('Nome', 'Name'), self.name)
        form.addRow(tr('Indirizzo', 'Address'), self.address)
        self.path_row = self._file_row(self.path, True)
        self.sql_row = self._file_row(self.sql, False)
        form.addRow(tr('Archivio o cartella', 'Archive or folder'), self.path_row)
        form.addRow(tr('Database (.sql)', 'Database (.sql)'), self.sql_row)
        form.addRow('PHP', self.php)
        form.addRow('SQL', self.engine)
        form.addRow(self.ready)
        form.addRow(tr('Lingua del sito', 'Site language'), self.language)
        form.addRow(self.note)
        box, self.ok = buttons(self, tr('Crea', 'Create'))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        if wrong:
            text = QLabel(tr('Ricette non valide:\n', 'Invalid recipes:\n') + '\n'.join(wrong))
            text.setWordWrap(True)
            lay.addWidget(text)
        lay.addWidget(box)
        self.kind.currentIndexChanged.connect(self._kind)
        self.ready.toggled.connect(self.check)
        for s in (self.name.textChanged, self.path.textChanged, self.sql.textChanged,
                  self.php.currentIndexChanged, self.engine.currentIndexChanged):
            s.connect(self.check)
        self._auto = ''
        self._kind()

    def _file_row(self, edit: QLineEdit, folder: bool) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        zips = f"{tr('Archivi', 'Archives')} ({archives.FILTER})" if folder else 'SQL (*.sql)'
        b = QPushButton(tr('Archivio...', 'Archive...') if folder else tr('Sfoglia...', 'Browse...'))
        b.clicked.connect(lambda: browse(self, edit, tr('Archivio', 'Archive') if folder else 'SQL', zips))
        row.addWidget(b)
        if folder:
            b = QPushButton(tr('Cartella...', 'Folder...'))
            b.clicked.connect(lambda: browse(self, edit, tr('Cartella del sito', 'Site folder')))
            row.addWidget(b)
        return w

    def _kind(self) -> None:
        kind = self.kind.currentData()
        for row in (self.path_row, self.sql_row):
            self.form.setRowVisible(row, kind == FROM_FILES)
        with_db = self.recipes[kind].database if kind in self.recipes else kind != EMPTY
        self.form.setRowVisible(self.engine, with_db)
        self.form.setRowVisible(self.ready, bool(self._auto_steps()))
        self._fit()
        self._suggest(kind.lower() if kind in self.recipes else tr('sito', 'site'))
        self.check()

    def _auto_steps(self) -> list:
        recipe = self.recipes.get(self.kind.currentData())
        return recipe.unattended if recipe else []

    def _fit(self) -> None:
        """Se le versioni predefinite non vanno bene per la ricetta sceglie la piu'
        nuova che va, prima fra quelle installate."""
        recipe = self.recipes.get(self.kind.currentData())
        engine = self.panel.settings.engine
        self.php.setCurrentIndex(0)
        self.engine.setCurrentIndex(max(0, self.engine.findData(engine)))
        if not recipe:
            return
        layout = self.panel.layout_
        if not recipe.fits(self.panel.settings.php):
            have = php_versions(layout)
            good = [v for v in self.panel.known('php') if recipe.fits(v)]
            if good:
                self.php.setCurrentIndex(self.php.findData(max(good, key=lambda v: (v in have, key(v)))))
        php = self.php.currentData() or self.panel.settings.php
        if recipe.database and recipe.fits(php) and recipe.problem(php, engine):
            have = engines(layout)
            good = [e for e in self.panel.known('sql') if not recipe.problem(php, e)]
            if good:
                self.engine.setCurrentIndex(self.engine.findData(max(good, key=lambda e: (
                    e in have, e.split('-')[0] == engine.split('-')[0], key(e.split('-')[1])))))

    def _suggest(self, name: str) -> None:
        """Propone un nome finche' l'utente non ne scrive uno."""
        if self.name.text() == self._auto:
            self._auto = self.panel.ops.free(clean_name(name))
            self.name.setText(self._auto)

    def check(self) -> None:
        name, kind = self.name.text().strip(), self.kind.currentData()
        if kind == FROM_FILES and self.sender() is self.path and self.path.text():
            self._suggest(re.sub(r'(?i)(\.tar)?\.(zip|7z|tgz|tar|gz|bz2|xz)$', '', os.path.basename(self.path.text())))
            name = self.name.text().strip()
        error = name_error(name, self.panel.ops.taken())
        if error:
            pass
        elif kind in self.recipes:
            error = self.recipes[kind].problem(self.php.currentData() or self.panel.settings.php,
                                               self.engine.currentData())
        elif kind == FROM_FILES and not os.path.exists(self.path.text()):
            error = tr('Scegli l\'archivio o la cartella: si copia, l\'originale non si tocca.',
                       'Choose the archive or the folder: it is copied, the original is left alone.')
        elif kind == FROM_FILES and archives.saved(self.path.text()):
            error = tr('È il backup di un sito: usa "Ripristina sito da backup".',
                       'This is a site backup: use "Restore site from backup".')
        elif kind == FROM_FILES and self.sql.text() and not os.path.isfile(self.sql.text()):
            error = tr('Il file .sql non esiste.', 'The .sql file does not exist.')
        self.address.setText(f'http://{name}.localhost' if valid_name(name) else '')
        ready = bool(self._auto_steps()) and self.ready.isChecked()
        self.form.setRowVisible(self.language, ready)
        s = self.panel.settings
        self.note.setText(error or (tr(
            f'Al primo accesso: utente "{s.admin_user}", stessa password del database. Si cambiano nelle Opzioni.',
            f'First login: user "{s.admin_user}", same password as the database. Change them in the Options.')
            if ready and self.recipes[kind].makes_admin() else ''))
        self.ok.setEnabled(not error)

    def needs(self) -> list[tuple[str, str]]:
        """Versioni scelte: il pannello chiede di installare quelle che mancano."""
        out = [('php', self.php.currentData() or self.panel.settings.php)]
        if self.form.isRowVisible(self.engine):
            out.append(('sql', self.engine.currentData()))
        return out

    def create(self, report) -> Result:
        ops, kind, name = self.panel.ops, self.kind.currentData(), self.name.text().strip()
        php, engine = self.php.currentData(), self.engine.currentData()
        if kind in (EMPTY, EMPTY_DB):
            ops.new_empty(name, kind == EMPTY_DB, php, engine)
            return Result(name)
        if kind == FROM_FILES:
            r = ops.import_site(Request(self.path.text(), name, php=php, sql=self.sql.text(), engine=engine,
                                        origin='file'), None, report)
            ops.servers.reload_apache()
            return r
        return recipes.install(ops, self.recipes[kind], name, php, engine, report,
                               self.ready.isChecked(), self.language.currentData())


class RestoreSite(QDialog):
    """Un sito dal suo backup, con lo stesso nome o con un altro."""

    def __init__(self, panel, path: str, saved: dict[str, str]):
        super().__init__(panel)
        self.panel, self.path = panel, path
        self.setWindowTitle(tr('Ripristina sito da backup', 'Restore site from backup'))
        self.setMinimumWidth(480)
        self.name = QLineEdit(panel.ops.free(clean_name(saved['Name'])))
        self.php = php_combo(panel, saved['Php'])
        self.engine = engine_combo(panel, saved['Engine'] or panel.settings.engine)
        self.address, self.note = QLabel(), QLabel()
        self.note.setWordWrap(True)
        form = self.form = QFormLayout()
        form.addRow('Backup', QLabel(os.path.basename(path)))
        form.addRow(tr('Sito', 'Site'), QLabel(saved['Name'] + (f" ({saved['Kind']})" if saved['Kind'] else '')))
        form.addRow(tr('Nome', 'Name'), self.name)
        form.addRow(tr('Indirizzo', 'Address'), self.address)
        form.addRow('PHP', self.php)
        form.addRow('SQL', self.engine)
        form.setRowVisible(self.engine, bool(saved['Databases']))
        form.addRow(self.note)
        box, self.ok = buttons(self, tr('Ripristina', 'Restore'))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(box)
        self.name.textChanged.connect(self.check)
        self.check()

    def check(self) -> None:
        name = self.name.text().strip()
        error = name_error(name, self.panel.ops.taken())
        self.address.setText(f'http://{name}.localhost' if valid_name(name) else '')
        self.note.setText(error)
        self.ok.setEnabled(not error)

    def needs(self) -> list[tuple[str, str]]:
        out = [('php', self.php.currentData() or self.panel.settings.php)]
        if self.form.isRowVisible(self.engine):
            out.append(('sql', self.engine.currentData()))
        return out

    def create(self, report) -> Result:
        r = self.panel.ops.import_site(Request(self.path, self.name.text().strip(), php=self.php.currentData(),
                                               engine=self.engine.currentData(), origin='backup'), None, report)
        self.panel.ops.servers.reload_apache()
        return r


class DeleteSite(QMessageBox):
    """Chiede prima il backup; answer: 'backup', 'delete' oppure ''."""

    def __init__(self, parent, site):
        text = tr(f'Eliminare il sito "{site.name}"? ', f'Delete the site "{site.name}"? ') + (
            tr('Le cartelle www e data vanno nel Cestino.', 'The www and data folders go to the Recycle Bin.')
            if site.data else tr('La cartella va nel Cestino.', 'The folder goes to the Recycle Bin.'))
        super().__init__(QMessageBox.Icon.Question, 'py-LAMP', text + '\n\n' + tr(
            'Vuoi fare prima il backup del sito?', 'Back up the site first?'),
            QMessageBox.StandardButton.NoButton, parent)
        self.first = self.addButton(tr('Backup ed elimina', 'Back up and delete'), QMessageBox.ButtonRole.AcceptRole)
        self.only = self.addButton(tr('Elimina senza backup', 'Delete without backup'),
                                   QMessageBox.ButtonRole.DestructiveRole)
        cancel = self.addButton(tr('Annulla', 'Cancel'), QMessageBox.ButtonRole.RejectRole)
        self.setDefaultButton(self.first)
        self.setEscapeButton(cancel)
        self.with_db = QCheckBox(tr('Elimina anche il database (si recupera solo dal backup)',
                                    'Also delete the database (only a backup can bring it back)'))
        if site.databases:
            self.setCheckBox(self.with_db)

    def answer(self) -> str:
        self.exec()
        return {self.first: 'backup', self.only: 'delete'}.get(self.clickedButton(), '')


class ImportSites(QDialog):
    """Siti e database di Laragon o XAMPP: si sceglie, poi si copia."""
    COLS = 5

    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.source = panel, None
        self.setWindowTitle(tr('Importa da Laragon o XAMPP', 'Import from Laragon or XAMPP'))
        self.resize(820, 560)
        self.path = QLineEdit(next((p for p in ('C:\\laragon', 'C:\\xampp') if os.path.isdir(p)), ''))
        b = QPushButton(tr('Sfoglia...', 'Browse...'))
        b.clicked.connect(lambda: browse(self, self.path, tr('Cartella di Laragon o XAMPP', 'Laragon or XAMPP folder')))
        find = QPushButton(tr('Cerca siti', 'Find sites'))
        find.clicked.connect(self.search)
        self.path.returnPressed.connect(self.search)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr('Cartella', 'Folder')))
        row.addWidget(self.path, 1)
        row.addWidget(b)
        row.addWidget(find)
        self.table = table([tr('Sito', 'Site'), tr('Nome nuovo', 'New name'), tr('Tipo', 'Type'), 'Database', 'PHP'], 0)
        self.table.itemChanged.connect(self.check)
        self.engine = engine_combo(panel, panel.settings.engine)
        self.usual = tr('I siti si copiano: nella cartella di origine non cambia nulla.',
                        'Sites are copied: nothing changes in the source folder.')
        self.note = QLabel(self.usual)
        self.note.setWordWrap(True)
        low = QHBoxLayout()
        low.addWidget(QLabel(tr('Metti i database in', 'Put the databases in')))
        low.addWidget(self.engine)
        low.addStretch(1)
        box, self.ok = buttons(self, tr('Importa', 'Import'))
        find.setAutoDefault(False)
        b.setAutoDefault(False)
        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(self.table, 1)
        lay.addLayout(low)
        lay.addWidget(self.note)
        lay.addWidget(box)
        self.ok.setEnabled(False)

    def search(self) -> None:
        try:
            self.source = self.panel.busy(tr('Cerco i siti...', 'Looking for sites...'),
                                          lambda report: open_source(self.path.text()), self)
        except Exception as e:
            self.panel.show_error(e, self)
            return
        self.fill()

    def fill(self) -> None:
        src, t = self.source, self.table
        t.blockSignals(True)
        t.setRowCount(0)
        self.php = []
        if src is None:
            self.usual = tr('Qui non c\'è né Laragon né XAMPP.', 'There is no Laragon or XAMPP here.')
            t.blockSignals(False)
            self.check()
            return
        taken = set(self.panel.ops.taken())
        for s in src.sites:
            name = free_name(s.name, taken)
            taken.add(name)
            r = t.rowCount()
            t.insertRow(r)
            i = cell(os.path.basename(s.folder), s)
            i.setFlags(i.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            i.setCheckState(Qt.CheckState.Checked)
            i.setToolTip(s.folder)
            t.setItem(r, 0, i)
            t.setItem(r, 1, cell(name, edit=True))
            t.setItem(r, 2, cell(s.kind or tr('da compilare', 'to be built')))
            db, found = s.db.name if s.db else '', src.database_of(s)
            if db and not found:
                found = (tr(f'{db} (non trovato: nuovo, vuoto)', f'{db} (not found: new, empty)')
                         if s.kind == 'Laravel' else tr(f'{db} (non trovato)', f'{db} (not found)'))
            i = cell(found)
            i.setToolTip(found if found.lower() == db.lower() or found.startswith(db + ' (')
                         else tr(f'Nel .env è indicato "{db}", che non c\'è', f'.env says "{db}", which is missing'))
            t.setItem(r, 3, i)
            c = php_combo(self.panel, self.propose(s))
            t.setCellWidget(r, 4, c)
        for db in src.orphan_databases():
            r = t.rowCount()
            t.insertRow(r)
            i = cell(tr('Solo database', 'Database only'), db)
            i.setFlags(i.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            i.setCheckState(Qt.CheckState.Unchecked)
            t.setItem(r, 0, i)
            for c in (1, 2, 4):
                t.setItem(r, c, cell(''))
            t.setItem(r, 3, cell(db))
        t.blockSignals(False)
        self.usual = tr(f'{src.kind}: {len(src.sites)} siti, {len(src.databases)} database. Si copiano: '
                        'nella cartella di origine non cambia nulla.',
                        f'{src.kind}: {len(src.sites)} sites, {len(src.databases)} databases. They are copied: '
                        'nothing changes in the source folder.')
        self.check()

    def propose(self, s) -> str:
        """Il predefinito, tranne per i siti nati con un PHP precedente all'8."""
        if s.php and int(s.php.split('.')[0]) < 8 and not s.min_php.startswith('8'):
            return s.php
        if s.min_php and recipes.key(s.min_php) > recipes.key(self.panel.settings.php):
            return s.min_php
        return ''

    def rows(self):
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).checkState() == Qt.CheckState.Checked:
                yield r

    def check(self) -> None:
        names, bad, n = set(self.panel.ops.taken()), '', 0
        for r in self.rows():
            n += 1
            if isinstance(self.table.item(r, 0).data(Qt.ItemDataRole.UserRole), str):
                continue
            name = self.table.item(r, 1).text().strip()
            if not bad and (error := name_error(name, names)):
                bad = f'"{name}": {error}' if name else error
            names.add(name)
        self.note.setText(bad or self.usual)
        self.ok.setEnabled(bool(n) and not bad)

    def needs(self) -> list[tuple[str, str]]:
        out = [('sql', self.engine.currentData())]
        for r in self.rows():
            c = self.table.cellWidget(r, 4)
            if c:
                out.append(('php', c.currentData() or self.panel.settings.php))
        return list(dict.fromkeys(out))

    def requests(self) -> tuple[list[Request], list[str]]:
        sites, dbs = [], []
        for r in self.rows():
            s = self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            if isinstance(s, str):
                dbs.append(s)
                continue
            sites.append(Request(s.folder, self.table.item(r, 1).text().strip(), s.public,
                                 self.table.cellWidget(r, 4).currentData(),
                                 self.source.database_of(s), urls=s.urls,
                                 origin=self.source.kind, engine=self.engine.currentData()))
        return sites, dbs

    def run(self, sites: list[Request], dbs: list[str], report) -> list[Result]:
        """Un sito che fallisce non ferma gli altri; Annulla tiene quelli finiti."""
        ops, out = self.panel.ops, []

        def one(name, func):
            try:
                out.append(func())
            except Cancelled:
                out.append(Result(name, False, tr('annullato', 'cancelled')))
                raise
            except Exception as e:
                out.append(Result(name, False, str(e) or type(e).__name__))

        def everything(client):
            for req in sites:
                one(req.name, lambda: ops.import_site(req, client, report))
            for db in dbs:
                report(db, 0, 0)
                one(db, lambda: Result(ops.import_database(client, db, self.engine.currentData()),
                                       warnings=[tr('solo database', 'database only')]))
        try:
            if dbs or any(r.database for r in sites):
                report(tr('Avvio una copia del database di origine', 'Starting a copy of the source database'), 0, 0)
                with SourceDatabase(self.source, ops.layout.tmp) as client:
                    everything(client)
            else:
                everything(None)
        except Cancelled:
            pass
        ops.servers.reload_apache()
        return out


class Results(QDialog):
    def __init__(self, parent, results: list[Result]):
        super().__init__(parent)
        self.setWindowTitle(tr('Esito', 'Result'))
        self.resize(640, 380)
        lines = []
        for r in results:
            if r.ok:
                text = f'✔ {r.name}'
                if r.files:
                    text += tr(f': {r.files} file', f': {r.files} files')
                if r.tables:
                    text += tr(f', {r.tables} tabelle, {r.rows} righe', f', {r.tables} tables, {r.rows} rows')
                lines.append(text)
            else:
                lines.append(f'✘ {r.name}: {r.error}')
            lines += ['     ' + w for w in r.warnings]
        text = QPlainTextEdit('\n'.join(lines))
        text.setReadOnly(True)
        lay = QVBoxLayout(self)
        lay.addWidget(text)
        lay.addWidget(buttons(self, tr('Chiudi', 'Close'), False)[0])


class Versions(QDialog):
    """Versioni di PHP e SQL: scarica, elimina, predefinite."""

    def __init__(self, panel, offers, errors):
        super().__init__(panel)
        self.panel, self.offers = panel, offers
        self.setWindowTitle(tr('Versioni di PHP e SQL', 'PHP and SQL versions'))
        self.resize(620, 620)
        self.table = table([tr('Versione', 'Version'), '', tr('Stato', 'Status'), '', ''], 2)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        if errors:
            note = QLabel(tr('Elenco aggiornato non disponibile: ', 'Updated list not available: ') + ' '.join(errors)[:300])
            note.setWordWrap(True)
            lay.addWidget(note)
        lay.addWidget(buttons(self, tr('Chiudi', 'Close'), False)[0])
        self.refresh()

    def refresh(self) -> None:
        php, sql = php_versions(self.panel.layout_), engines(self.panel.layout_)
        have, s, t = {**php, **sql}, self.panel.settings, self.table
        t.setRowCount(0)
        for o in self.offers:
            r, folder = t.rowCount(), have.get(o.key, '')
            t.insertRow(r)
            own = bool(folder) and not is_downloaded(folder)
            default = o.key in (s.php, s.engine)
            used = [x.name for x in self.panel.sites if o.key == (x.php if o.kind == 'php' else x.engine)]
            t.setItem(r, 0, cell(o.label))
            t.setItem(r, 1, cell(o.version + (f'  {o.note}' if o.note else '')))
            state = [] if folder else [tr('non installato', 'not installed')]
            if default:
                state.append(tr('predefinito', 'default'))
            if own:
                state.append(tr('incluso', 'included'))
            elif folder and not default:
                state.append(tr('installato', 'installed'))
            if used:
                state.append(tr('siti: ', 'sites: ') + str(len(used)))
            t.setItem(r, 2, cell(', '.join(state)))
            if not folder:
                self._button(r, 3, tr('Installa', 'Install'), lambda _=0, o=o: self.install(o))
                continue
            if not default:
                self._button(r, 3, tr('Predefinito', 'Make default'), lambda _=0, o=o: self.default(o))
            if not own and not default and not used:
                self._button(r, 4, tr('Elimina', 'Remove'), lambda _=0, o=o, f=folder: self.remove(o, f))

    def _button(self, row: int, col: int, text: str, func) -> None:
        b = QPushButton(text)
        b.setAutoDefault(False)
        b.clicked.connect(func)
        self.table.setCellWidget(row, col, b)

    def _do(self, title: str, func, cancel: bool = False) -> None:
        try:
            self.panel.busy(title, func, self, cancel)
        except Cancelled:
            pass
        except Exception as e:
            self.panel.show_error(e, self)
        self.refresh()
        self.panel.refresh()

    def install(self, o) -> None:
        self._do(tr(f'Installo {o.label}', f'Installing {o.label}'), lambda report: downloads.install(
            self.panel.layout_, o, lambda d, t: report(tr(f'Installo {o.label}', f'Installing {o.label}'), d, t)), True)

    def default(self, o) -> None:
        self._do(tr('Cambio il predefinito', 'Changing the default'), lambda report: self.panel.ops.set_default(o.key))

    def remove(self, o, folder: str) -> None:
        if not ask(self, tr(f'Eliminare {o.label}? Si può scaricare di nuovo. I dati dei database restano.',
                            f'Remove {o.label}? You can download it again. Database data is kept.'),
                   tr('Elimina', 'Remove')):
            return

        def go(report):
            servers = self.panel.servers
            if o.kind == 'php':
                servers.drop_php(o.key)
            else:
                servers.stop_db(o.key)
            downloads.remove_tree(folder)
        self._do(tr(f'Elimino {o.label}', f'Removing {o.label}'), go)


class Options(QDialog):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel, s = panel, panel.settings
        self.setWindowTitle(tr('Opzioni', 'Options'))
        self.http, self.https, self.db = QSpinBox(), QSpinBox(), QSpinBox()
        for box, value in ((self.http, s.http_port), (self.https, s.https_port), (self.db, s.db_port)):
            box.setRange(1, 65535)
            box.setValue(value)
        self.auto = QCheckBox(tr('Avvia i server all\'apertura', 'Start the servers when py-LAMP opens'))
        self.auto.setChecked(s.start_servers)
        self.lang = QComboBox()
        for text, data in ((tr('Come Windows', 'Same as Windows'), ''), ('Italiano', 'it'), ('English', 'en')):
            self.lang.addItem(text, data)
        self.lang.setCurrentIndex(max(0, self.lang.findData(s.language)))
        self.own = QCheckBox(tr('Un\'altra password predefinita per i database', 'Use another default database password'))
        self.own.setChecked(bool(s.db_password))
        self.password = QLineEdit(s.db_password)
        self.password.setMaxLength(64)
        self.password.setEnabled(self.own.isChecked())
        self.own.toggled.connect(self.password.setEnabled)
        self.ready = QCheckBox(tr('Crea i siti già pronti all\'uso', 'Create the sites ready to use'))
        self.ready.setChecked(s.unattended)
        self.site_language = language_combo(s.site_language)
        self.admin, self.email = QLineEdit(s.admin_user), QLineEdit(s.admin_email)
        self.email.setPlaceholderText(s.admin_user + tr('@<sito>.localhost', '@<site>.localhost'))
        self.cert, self.cert_button = QLabel(), QPushButton()
        self.cert.setWordWrap(True)
        self.cert_button.setAutoDefault(False)
        self.cert_button.clicked.connect(self.change_trust)
        form = QFormLayout()
        form.addRow(tr('Porta dei siti', 'Web port'), self.http)
        form.addRow(tr('Porta HTTPS', 'HTTPS port'), self.https)
        form.addRow(self.cert)
        form.addRow(self.cert_button)
        form.addRow(tr(f'Porta di {engine_label(s.engine)}', f'{engine_label(s.engine)} port'), self.db)
        form.addRow(self.own)
        form.addRow('Password', self.password)
        form.addRow(self.ready)
        form.addRow(tr('Lingua dei siti nuovi', 'New sites language'), self.site_language)
        form.addRow(tr('Amministratore dei siti', 'Sites administrator'), self.admin)
        form.addRow(tr('E-mail dell\'amministratore', 'Administrator e-mail'), self.email)
        form.addRow(self.auto)
        form.addRow(tr('Lingua di py-LAMP', 'py-LAMP language'), self.lang)
        note = QLabel(tr('Cambiando porta si aggiornano anche gli indirizzi nei siti. '
                         'La password predefinita vale per i siti creati o importati da ora in poi: '
                         'niente spazi, virgolette e barre rovesciate. '
                         'L\'amministratore dei siti nuovi ha la stessa password; nel nome solo minuscole, cifre e _ . '
                         'La lingua cambia alla prossima apertura.',
                         'Changing a port also updates the addresses in the sites. '
                         'The default password applies to the sites created or imported from now on: '
                         'no spaces, quotes or backslashes. '
                         'The administrator of the new sites has the same password; its name can only have lowercase letters, digits and _ . '
                         'The language changes the next time you open py-LAMP.'))
        note.setWordWrap(True)
        box, self.ok = buttons(self, tr('Salva', 'Save'))
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(box)
        self.show_trust()
        for w in (self.http, self.https, self.db):
            w.valueChanged.connect(self.check)
        self.own.toggled.connect(self.check)
        for w in (self.password, self.admin, self.email):
            w.textChanged.connect(self.check)

    def check(self) -> None:
        self.ok.setEnabled(valid_admin(self.admin.text())
                           and (not self.email.text() or valid_email(self.email.text()))
                           and len({self.http.value(), self.https.value(), self.db.value()}) == 3
                           and (not self.own.isChecked() or valid_password(self.password.text())))

    def show_trust(self) -> None:
        on = certs.trusted(self.panel.layout_)
        self.cert.setText(tr('HTTPS: Windows riconosce il certificato di py-LAMP.',
                             'HTTPS: Windows recognises the py-LAMP certificate.') if on else
                          tr('HTTPS: il browser avvisa che i siti non sono sicuri, finché Windows non riconosce il '
                             'certificato di py-LAMP.',
                             'HTTPS: the browser warns that the sites are not secure, until Windows recognises the '
                             'py-LAMP certificate.'))
        self.cert_button.setText(tr('Togli il certificato da Windows...', 'Remove the certificate from Windows...')
                                 if on else tr('Fai riconoscere il certificato a Windows...',
                                               'Make Windows recognise the certificate...'))

    def change_trust(self) -> None:
        layout, on = self.panel.layout_, certs.trusted(self.panel.layout_)
        if on:
            text, yes = tr('Togliere da Windows il certificato di py-LAMP? I siti con HTTPS si aprono ancora, ma il '
                           'browser avvisa che non sono sicuri.\n\nWindows chiede conferma.',
                           'Remove the py-LAMP certificate from Windows? Sites with HTTPS still open, but the browser '
                           'warns that they are not secure.\n\nWindows asks for confirmation.'), tr('Togli', 'Remove')
        else:
            text, yes = tr('Il certificato di questa suite si aggiunge alle autorità riconosciute dal tuo utente di '
                           'Windows, senza essere amministratore. Vale solo per gli indirizzi .localhost, cioè per i '
                           'siti di questo PC: non può essere usato per imitare un sito di Internet.\n\nWindows chiede '
                           'conferma. Su un altro PC va fatto di nuovo; prima di lasciare un PC non tuo, toglilo da qui.',
                           'The certificate of this suite is added to the authorities recognised by your Windows user, '
                           'without administrator rights. It is only valid for .localhost addresses, the sites of this '
                           'PC: it cannot be used to imitate an Internet site.\n\nWindows asks for confirmation. On '
                           'another PC it must be done again; before leaving a PC that is not yours, remove it here.'
                           ), tr('Continua', 'Continue')
        if ask(self, text, yes):
            try:
                (certs.untrust if on else certs.trust)(layout)
            except (certs.CertError, OSError) as e:
                self.panel.show_error(e, self)
            self.show_trust()


class Details(QDialog):
    """Dati per collegarsi; la password si copia senza mostrarla."""

    def __init__(self, parent, data: dict[str, str]):
        super().__init__(parent)
        self.setWindowTitle(tr('Dati del database', 'Database details'))
        self.setMinimumWidth(420)
        form = QFormLayout()
        for key, label in (('host', 'Host'), ('port', tr('Porta', 'Port')), ('database', 'Database'),
                           ('user', tr('Utente', 'User')), ('password', 'Password')):
            edit = QLineEdit(data[key])
            edit.setReadOnly(True)
            if key == 'password':
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            b = QPushButton(tr('Copia', 'Copy'))
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=0, v=data[key]: QApplication.clipboard().setText(v))
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(b)
            form.addRow(label, row)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        if data.get('admin'):
            note = QLabel(tr(f'Amministratore del sito: "{data["admin"]}"; la password iniziale è quella del database.',
                             f'Site administrator: "{data["admin"]}"; the initial password is the database one.'))
            note.setWordWrap(True)
            lay.addWidget(note)
        lay.addWidget(buttons(self, tr('Chiudi', 'Close'), False)[0])


def ask(parent, text: str, yes: str, no: str = '', check: str = '') -> bool | tuple[bool, bool]:
    """Domanda con i verbi sui pulsanti; con check restituisce (risposta, spunta)."""
    box = QMessageBox(QMessageBox.Icon.Question, 'py-LAMP', text, QMessageBox.StandardButton.NoButton, parent)
    ok = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(no or tr('Annulla', 'Cancel'), QMessageBox.ButtonRole.RejectRole)
    tick = QCheckBox(check, box) if check else None
    if tick:
        box.setCheckBox(tick)
    box.exec()
    answer = box.clickedButton() is ok
    return (answer, tick.isChecked()) if tick else answer


ERRORS = (ServiceError, SourceError, downloads.DownloadError)
