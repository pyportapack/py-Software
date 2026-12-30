# -*- coding: utf-8 -*-
# Parte di py-LAMP (GPL v3 o successiva).
"""Il pannello: server, siti e icona nella tray."""
from __future__ import annotations

import os
import subprocess
import time
import webbrowser

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from .. import NAME, VERSION
from ..core import appconfig, archives, downloads, recipes
from ..core.config import write_text
from ..core.files import Cancelled
from ..core.layout import Layout
from ..core.services import PortBusy, Servers
from ..core.settings import Settings, Site, SiteList
from ..core.sites import AlreadyThere, Missing, Result, Sites
from ..core.versions import engine_label, engines, php_versions
from ..core.winapi import NO_WINDOW, port_owner
from ..i18n import tr
from . import style, worker
from .dialogs import (AskName, DeleteSite, Details, ImportSites, NewSite, Options, RestoreSite, Results, Versions, ask, cell,
                      engine_combo, php_combo, table)

# Serie mostrate anche senza aver aperto l'elenco delle versioni.
KNOWN_PHP = ('8.6', '8.5', '8.4', '8.3', '8.2', '8.1', '8.0', '7.4', '7.3', '7.2', '7.1', '7.0', '5.6')
KNOWN_SQL = ('mariadb-12.3', 'mariadb-11.8', 'mariadb-11.4', 'mariadb-10.11', 'mysql-9.7', 'mysql-8.4', 'mysql-8.0')


class Window(QMainWindow):
    def __init__(self, layout: Layout):
        super().__init__()
        layout.create()
        self.layout_ = layout
        self.settings = Settings.load(layout.settings)
        self.sites = SiteList(layout.sites_ini)
        self.servers = Servers(layout, self.settings, self.sites)
        self.ops = Sites(self.servers)
        self.working = self.quitting = self.told = False
        self.setWindowTitle(NAME)
        self.setWindowIcon(style.app_icon())
        self.resize(980, 600)
        self._build()
        self._build_tray()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.show_state)
        self.timer.start(2000)

    # --- finestra --------------------------------------------------------------
    def _build(self) -> None:
        self.power = QPushButton()
        self.power.setIconSize(QSize(20, 20))
        self.power.setMinimumHeight(36)
        self.power.clicked.connect(self.toggle)
        self.state = QLabel()
        self.state.setTextFormat(Qt.TextFormat.RichText)
        top = QHBoxLayout()
        top.addWidget(self.power)
        top.addWidget(self.state)
        self.extra = {}
        for name in self.servers.extras():
            box = self.extra[name] = QCheckBox()
            box.setIconSize(QSize(12, 12))
            box.setToolTip({'mail': tr('Riceve la posta mandata da tutti i siti, senza spedirla davvero',
                                       'Catches the mail sent by all sites, without delivering it'),
                            'redis': tr('Memoria veloce per i siti che la usano',
                                        'Fast memory for the sites that use it')}[name])
            box.clicked.connect(lambda on, n=name: self.switch(n, on))
            top.addWidget(box)
        top.addStretch(1)
        for text, func in ((tr('Versioni', 'Versions'), self.versions), (tr('Opzioni', 'Options'), self.options)):
            top.addWidget(self._button(text, func))
        more = QToolButton()
        more.setText(tr('Altro', 'More'))
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMinimumHeight(28)
        m = QMenu(more)
        m.addAction(tr('Elenco dei siti nel browser', 'Site list in the browser'), self.open_home)
        m.addAction(tr('Cartella dei siti', 'Sites folder'), lambda: os.startfile(self.layout_.sites))
        m.addAction(tr('Cartella dei log', 'Logs folder'), lambda: os.startfile(self.layout_.log))
        m.addAction(tr('Ricette dei nuovi siti', 'New site recipes'),
                    lambda: os.startfile(recipes.prepare_user_folder(self.layout_)))
        m.addSeparator()
        m.addAction(tr('Informazioni', 'About'), self.about)
        m.addAction(tr('Esci', 'Exit'), self.quit)
        more.setMenu(m)
        top.addWidget(more)

        self.find = QLineEdit()
        self.find.setPlaceholderText(tr('Cerca un sito', 'Find a site'))
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(self.filter)
        bar = QHBoxLayout()
        bar.addWidget(self._button(tr('Nuovo sito', 'New site'), self.new_site))
        bar.addWidget(self._button(tr('Importa', 'Import'), self.import_sites))
        bar.addWidget(self._button(tr('Ripristina sito da backup', 'Restore site from backup'), self.restore_site))
        if 'mail' in self.extra:
            bar.addWidget(self._button(tr('Apri Mailpit', 'Open Mailpit'), self.open_mail))
        bar.addStretch(1)
        bar.addWidget(self.find)

        self.table = table([tr('Sito', 'Site'), tr('Tipo', 'Type'), 'PHP', 'SQL', '', ''], 0)
        head = self.table.horizontalHeader()
        for col, width in ((1, 110), (2, 190), (3, 215), (4, 84), (5, 44)):
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context)
        self.table.cellDoubleClicked.connect(lambda r, c: self.open_site(self.site_at(r)))
        for key, func in ((Qt.Key.Key_Return, self.open_site), (Qt.Key.Key_Delete, self.delete)):
            a = QAction(self.table)
            a.setShortcut(QKeySequence(key))
            a.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            a.triggered.connect(lambda _=0, f=func: self.table.currentRow() >= 0
                                and f(self.site_at(self.table.currentRow())))
            self.table.addAction(a)
        self.empty = QLabel(tr('Nessun sito. Creane uno nuovo oppure importali da Laragon o XAMPP.',
                               'No sites yet. Create a new one or import them from Laragon or XAMPP.'))
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)
        lay.addLayout(top)
        lay.addLayout(bar)
        lay.addWidget(self.empty, 1)
        lay.addWidget(self.table, 1)
        self.setCentralWidget(body)

    def _button(self, text: str, func) -> QPushButton:
        b = QPushButton(text)
        b.setMinimumHeight(28)
        b.clicked.connect(lambda: func())
        return b

    def site_at(self, row: int) -> Site:
        return self.sites.get(self.table.item(row, 0).text())

    def refresh(self) -> None:
        t = self.table
        current = t.item(t.currentRow(), 0).text() if t.currentRow() >= 0 else ''
        t.setRowCount(0)
        for site in self.sites:
            r = t.rowCount()
            t.insertRow(r)
            i = cell(site.name)
            i.setToolTip(site.url(self.settings))
            t.setItem(r, 0, i)
            t.setItem(r, 1, cell(site.kind or tr('da compilare', 'to be built')))
            for col, combo in ((2, php_combo(self, site.php)),
                               (3, engine_combo(self, site.engine) if site.databases else None)):
                if combo is None:
                    t.setItem(r, col, cell(''))
                    continue
                combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                combo.installEventFilter(self)          # la rotella scorre l'elenco, non cambia versione
                combo.activated.connect(lambda _=0, c=combo, s=site, k=col: self.change(s, k, c.currentData()))
                t.setCellWidget(r, col, combo)
            if recipes.lacks_vendor(self.ops, site):
                b = QPushButton(tr('Installa', 'Install'))
                b.setToolTip(tr('Manca la cartella vendor: esegue composer install',
                                'The vendor folder is missing: runs composer install'))
                b.clicked.connect(lambda _=0, s=site: self.composer(s, 'install'))
            else:
                b = QPushButton(tr('Apri', 'Open'))
                b.clicked.connect(lambda _=0, s=site: self.open_site(s))
            t.setCellWidget(r, 4, b)
            b = QToolButton()
            b.setText('⋯')
            b.setToolTip(tr('Altre azioni', 'More actions'))
            b.setAccessibleName(b.toolTip())
            b.clicked.connect(lambda _=0, s=site, w=b: self.site_menu(s, self).exec(w.mapToGlobal(w.rect().bottomLeft())))
            t.setCellWidget(r, 5, b)
            if site.name == current:
                t.setCurrentCell(r, 0)
        self.empty.setVisible(not len(self.sites))
        t.setVisible(bool(len(self.sites)))
        self.filter()
        self._fill_tray()
        self.show_state()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)

    def filter(self) -> None:
        text = self.find.text().lower().strip()
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, text not in self.table.item(r, 0).text())

    def show_state(self) -> None:
        if self.working:
            return
        s, on = self.servers, self.servers.apache_on or self.servers.db_on
        parts = [('Apache', self.settings.http_port, s.apache_on)]
        parts += [(engine_label(e), self.settings.port_of(e), s.engine_on(e)) for e in s.used_engines()]
        text = '&nbsp;&nbsp;'.join(f'<span style="color:{style.GREEN if up else style.GREY}">●</span> {name} '
                                   f'<small>{port}</small>' for name, port, up in parts)
        if text != getattr(self, '_state', ''):
            self._state = text
            self.state.setText('&nbsp;' + text)
        self._show_extras()
        if on != getattr(self, '_on', None):
            self._on = on
            label = tr('Ferma i server', 'Stop the servers') if on else tr('Avvia i server', 'Start the servers')
            self.power.setText(label)
            self.power.setIcon(style.power_icon(style.RED if on else style.GREEN))
            self.act_power.setText(label)
            self.tray.setIcon(style.tray_icon(on))
            self.tray.setToolTip(NAME + ' - ' + (tr('server accesi', 'servers running') if on
                                                 else tr('server spenti', 'servers stopped')))

    def _show_extras(self) -> None:
        for name, box in self.extra.items():
            up, wanted = self.servers.extra_on(name), getattr(self.settings, name)
            port = self.settings.mail_web_port if name == 'mail' else self.settings.redis_port
            state = (up, wanted, port)
            if state == box.property('state'):
                continue
            box.setProperty('state', state)
            label = 'Mailpit' if name == 'mail' else 'Redis'
            box.setText(f'{label} {port}')
            box.setIcon(style.dot(style.GREEN if up else style.GREY))
            box.setChecked(wanted)
            self.act_extra[name].setText(label)
            self.act_extra[name].setChecked(wanted)

    def switch(self, name: str, on: bool) -> None:
        label = 'Mailpit' if name == 'mail' else 'Redis'
        self.attempt(tr(f'Accendo {label}', f'Starting {label}') if on else tr(f'Spengo {label}', f'Stopping {label}'),
                     lambda report: self.servers.set_extra(name, on))
        for box in self.extra.values():         # se non e' andata la spunta torna giusta
            box.setProperty('state', None)
        self.show_state()

    def open_mail(self) -> None:
        def go(report):
            if not self.settings.mail:
                self.servers.set_extra('mail', True)
            self.servers.start_extra('mail')
        if self.servers.extra_on('mail') or self.attempt(tr('Accendo Mailpit', 'Starting Mailpit'), go):
            webbrowser.open(f'http://127.0.0.1:{self.settings.mail_web_port}')

    # --- operazioni ------------------------------------------------------------
    def known(self, kind: str) -> list[str]:
        """Versioni da proporre: installate, note e lette dall'elenco."""
        have = php_versions(self.layout_) if kind == 'php' else engines(self.layout_)
        more = [o.key for o in getattr(self, 'offers', []) if (o.kind == 'php') == (kind == 'php')]
        return list(dict.fromkeys([*have, *(KNOWN_PHP if kind == 'php' else KNOWN_SQL), *more]))

    def busy(self, title: str, func, parent=None, cancel: bool = True):
        """Una alla volta: finche' lavora la finestra non accetta altro."""
        if self.working:
            raise Cancelled()
        self.working = True
        self.act_power.setEnabled(False)
        try:
            return worker.run(parent or self, title, func, cancel)
        finally:
            self.working = False
            self.act_power.setEnabled(True)
            self.show_state()

    def attempt(self, title: str, func, cancel: bool = False) -> bool:
        """Come busy, ma se una porta e' occupata ne propone un'altra e riprova."""
        while True:
            try:
                self.busy(title, func, None, cancel)
                return True
            except Cancelled:
                return False
            except PortBusy as e:
                if not self.other_port(e):
                    return False
            except archives.SevenZipMissing as e:
                if not ask(self, str(e) + ' ' + tr('Vuoi scaricare 7zr.exe dal sito ufficiale in Lib\\7zip?',
                                                   'Download 7zr.exe from the official site into Lib\\7zip?'),
                           tr('Scarica', 'Download')) or not self.attempt(
                               tr('Scarico 7-Zip', 'Downloading 7-Zip'), lambda report: archives.download_seven_zip(
                                   self.layout_, lambda d, t: report(tr('Scarico 7-Zip', 'Downloading 7-Zip'), d, t))):
                    return False
            except Exception as e:
                self.show_error(e)
                return False

    def other_port(self, e: PortBusy) -> bool:
        new = {80: 8080, 443: 8443, 3306: 3307}.get(e.port, e.port + 1)
        used, extra = self.settings.ports(), {'mail_port': 'Mailpit', 'mail_web_port': 'Mailpit', 'redis_port': 'Redis'}
        while new in used or port_owner(new) is not None:
            new += 1
        what = {'http': 'Apache', 'https': 'HTTPS'}.get(e.what) or extra.get(e.what) or engine_label(e.what)
        if not ask(self, tr(f'La porta {e.port}, che serve a {what}, è già usata da {e.owner}.\n\n'
                            f'Puoi chiudere quel programma, oppure usare la porta {new}: '
                            'gli indirizzi nei siti si aggiornano.',
                            f'Port {e.port}, needed by {what}, is already used by {e.owner}.\n\n'
                            f'You can close that program, or use port {new}: '
                            'the addresses in the sites are updated.'),
                   tr(f'Usa la porta {new}', f'Use port {new}')):
            return False
        if e.what in ('http', 'https'):
            http, https = (new, 0) if e.what == 'http' else (self.settings.http_port, new)
            return self.attempt(tr('Cambio la porta', 'Changing the port'),
                                lambda report: self.ops.change_ports(http, self.settings.db_port, https))
        if e.what in extra:
            return self.attempt(tr('Cambio la porta', 'Changing the port'),
                                lambda report: self.servers.set_extra_port(e.what, new))
        return self.attempt(tr('Cambio la porta', 'Changing the port'),
                            lambda report: self.ops.change_engine_port(e.what, new))

    def show_error(self, e: BaseException, parent=None) -> None:
        text = str(e).strip() or type(e).__name__
        box = QMessageBox(QMessageBox.Icon.Warning, NAME, text[:600], QMessageBox.StandardButton.Ok, parent or self)
        if len(text) > 600:
            box.setDetailedText(text)
        box.exec()

    def require(self, needs: list[tuple[str, str]], parent=None) -> bool:
        """Se manca qualche versione chiede se installarla; True se ci sono tutte."""
        have = {**php_versions(self.layout_), **engines(self.layout_)}
        missing = [v for _, v in dict.fromkeys(needs) if v not in have]
        if not missing:
            return True
        names = ', '.join(engine_label(v) if '-' in v else f'PHP {v}' for v in missing)
        if not ask(parent or self, tr(f'{names}: non ancora installato. Vuoi scaricarlo dal sito ufficiale e installarlo?',
                                      f'{names}: not installed yet. Download it from the official site and install it?'),
                   tr('Installa', 'Install')):
            return False

        def go(report):
            offers = {o.key: o for o in downloads.catalog(self.layout_)[0]}
            for v in missing:
                if v not in offers:
                    raise downloads.DownloadError(tr(f'{v}: versione non trovata nei siti ufficiali. Controlla la rete.',
                                                     f'{v}: version not found on the official sites. Check the network.'))
                text = tr(f'Installo {offers[v].label}', f'Installing {offers[v].label}')
                downloads.install(self.layout_, offers[v], lambda d, t: report(text, d, t))
        try:
            self.busy(tr(f'Installo {names}', f'Installing {names}'), go, parent)
            return True
        except Cancelled:
            return False
        except Exception as e:
            self.show_error(e, parent)
            return False

    def toggle(self) -> None:
        if self.servers.apache_on or self.servers.db_on:
            self.attempt(tr('Fermo i server', 'Stopping the servers'), lambda report: self.servers.stop())
        else:
            self.attempt(tr('Avvio i server', 'Starting the servers'), lambda report: self.servers.start())

    def change(self, site: Site, column: int, value: str) -> None:
        """PHP o motore SQL di un sito, scelto nella tabella."""
        php, engine = (value, site.engine) if column == 2 else (site.php, value)
        if (php, engine) != (site.php, site.engine):
            title, replace = tr(f'{site.name}: cambio versione', f'{site.name}: changing version'), False
            while True:
                try:
                    self.busy(title, lambda report: self.ops.set_versions(site, php, engine, replace, report))
                    break
                except Cancelled:
                    break
                except Missing as e:
                    if not self.require([(e.kind, e.version)]):
                        break
                except AlreadyThere as e:
                    if not ask(self, tr(f'{engine_label(e.engine)} ha già un database "{e.names[0]}", di solito la copia '
                                        'di un passaggio precedente.\n\nSostituirlo con quello attuale del sito?',
                                        f'{engine_label(e.engine)} already has a database "{e.names[0]}", usually the '
                                        'copy from a previous change.\n\nReplace it with the current one of the site?'),
                               tr('Sostituisci', 'Replace')):
                        break
                    replace = True
                except PortBusy as e:
                    if not self.other_port(e):
                        break
                except Exception as e:
                    self.show_error(e)
                    break
        QTimer.singleShot(0, self.refresh)

    # --- siti ------------------------------------------------------------------
    def open_site(self, site: Site) -> None:
        if not self.servers.apache_on and not self.attempt(
                tr('Avvio i server', 'Starting the servers'), lambda report: self.servers.start()):
            return
        webbrowser.open(site.url(self.settings))

    def open_home(self) -> None:
        if self.servers.apache_on or self.attempt(
                tr('Avvio i server', 'Starting the servers'), lambda report: self.servers.start()):
            port = self.settings.http_port
            webbrowser.open('http://localhost' + ('' if port == 80 else f':{port}'))

    def site_menu(self, site: Site, parent) -> QMenu:
        m = QMenu(parent)
        m.addAction(tr('Apri nel browser', 'Open in the browser'), lambda: self.open_site(site))
        if site.kind in appconfig.ADMIN_PAGES:
            m.addAction(tr('Apri l\'amministrazione', 'Open the dashboard'), lambda: self.open_admin(site))
        m.addAction(tr('Apri la cartella', 'Open the folder'), lambda: self.open_folder(site))
        a = m.addAction(tr('Apri il terminale', 'Open a terminal'), lambda: self.terminal(site))
        if not self.layout_.git_bash():
            a.setEnabled(False)
            a.setText(a.text() + tr(' (serve py-Git)', ' (needs py-Git)'))
        if recipes.has_composer(self.ops, site):
            m.addAction('composer install' + (tr(' (manca vendor)', ' (vendor is missing)')
                                              if recipes.lacks_vendor(self.ops, site) else ''),
                        lambda: self.composer(site, 'install'))
            m.addAction('composer update...', lambda: self.composer(site, 'update'))
        if site.kind == 'Laravel' and site.databases:
            m.addAction(tr('Crea le tabelle...', 'Create the tables...'), lambda: self.migrate(site))
        if site.databases:
            m.addAction(tr('Dati del database...', 'Database details...'),
                        lambda: Details(self.front(), self.ops.details(site)).exec())
        m.addSeparator()
        if site.kind == 'WordPress':
            a = m.addAction(tr('Aggiornamenti automatici', 'Automatic updates'))
            a.setCheckable(True)
            a.setChecked(not site.no_update)
            a.triggered.connect(lambda on: self.auto_update(site, on))
        a = m.addAction(tr('Usa HTTPS', 'Use HTTPS'))
        a.setCheckable(True)
        a.setChecked(site.https)
        a.triggered.connect(lambda on: self.use_https(site, on))
        m.addAction(tr('Duplica...', 'Duplicate...'), lambda: self.duplicate(site))
        m.addAction(tr('Rinomina...', 'Rename...'), lambda: self.rename(site))
        m.addSeparator()
        m.addAction(tr('Backup sito...', 'Site backup...'), lambda: self.backup_site(site))
        m.addAction(tr('Elimina...', 'Delete...'), lambda: self.delete(site))
        return m

    def _context(self, pos) -> None:
        i = self.table.itemAt(pos)
        if i:
            self.site_menu(self.site_at(i.row()), self).exec(self.table.viewport().mapToGlobal(pos))

    def open_admin(self, site: Site) -> None:
        if self.servers.apache_on or self.attempt(
                tr('Avvio i server', 'Starting the servers'), lambda report: self.servers.start()):
            webbrowser.open(site.url(self.settings) + appconfig.ADMIN_PAGES[site.kind])

    def open_folder(self, site: Site) -> None:
        folder = self.ops.folder(site.name)
        if os.path.isdir(folder):
            os.startfile(folder)
        else:
            self.show_error(FileNotFoundError(tr('La cartella non c\'è più: ', 'The folder is gone: ') + folder))

    def terminal(self, site: Site) -> None:
        """Git Bash di py-Git con PHP, Composer, client SQL e Node del sito."""
        shims, phar = os.path.join(self.layout_.user, 'comandi'), os.path.join(
            self.layout_.bin, 'composer', 'composer.phar')
        if not os.path.isfile(phar):
            try:
                self.busy(tr('Scarico Composer', 'Downloading Composer'),
                          lambda report: recipes.composer(self.layout_, report))
            except Exception:
                pass                # senza rete il terminale si apre lo stesso
        try:
            self.ops.php_cli(site.php)          # aggiorna php.ini con i percorsi attuali
        except Exception as e:
            self.show_error(e)
            return
        write_text(os.path.join(shims, 'composer'), '#!/bin/sh\nexec php "%s" "$@"\n' % phar.replace('\\', '/'))
        env = self.servers.environment(site.php, site.engine)
        env['PATH'] = shims + os.pathsep + env['PATH']
        env['COMPOSER_HOME'] = os.path.join(self.layout_.user, 'composer')
        if os.path.isdir(self.layout_.git_home()):
            env['HOME'] = self.layout_.git_home()
        subprocess.Popen([self.layout_.git_bash(), '--cd=' + self.ops.folder(site.name)], env=env,
                         cwd=self.ops.folder(site.name), creationflags=NO_WINDOW)

    def composer(self, site: Site, command: str) -> None:
        if command == 'update' and not ask(self.front(), tr(
                f'Aggiornare i pacchetti di "{site.name}"?\n\nCambiano la cartella vendor e il file composer.lock. '
                'Per poter tornare indietro fai prima un backup del sito.',
                f'Update the packages of "{site.name}"?\n\nThe vendor folder and the composer.lock file change. '
                'To be able to go back, back up the site first.'), tr('Aggiorna', 'Update')):
            return
        out = []
        if self.attempt(f'composer {command}: {site.name}',
                        lambda report: out.extend(recipes.composer_run(self.ops, site, command, report)), True):
            box = QMessageBox(QMessageBox.Icon.Information, 'py-LAMP', tr(
                f'composer {command} riuscito per "{site.name}".',
                f'composer {command} succeeded for "{site.name}".'), QMessageBox.StandardButton.Ok, self.front())
            box.setDetailedText('\n'.join(out))
            box.exec()
        self.refresh()

    def migrate(self, site: Site) -> None:
        if not ask(self.front(), tr(
                f'Creare nel database di "{site.name}" le tabelle che mancano?\n\nÈ il comando di Laravel '
                '"artisan migrate". Se il sito ha già dei dati fai prima un backup.',
                f'Create the missing tables in the database of "{site.name}"?\n\nThis is the Laravel command '
                '"artisan migrate". If the site already has data, back it up first.'),
                tr('Crea le tabelle', 'Create the tables')):
            return
        out = []
        if self.attempt(tr(f'{site.name}: creo le tabelle', f'{site.name}: creating the tables'),
                        lambda report: out.extend(recipes.migrate(self.ops, site, report)), True):
            box = QMessageBox(QMessageBox.Icon.Information, 'py-LAMP', tr(
                f'Tabelle di "{site.name}" a posto.', f'The tables of "{site.name}" are ready.'),
                QMessageBox.StandardButton.Ok, self.front())
            box.setDetailedText('\n'.join(out))
            box.exec()
        self.refresh()

    def auto_update(self, site: Site, on: bool) -> None:
        self.attempt(tr(f'{site.name}: aggiornamenti automatici', f'{site.name}: automatic updates'),
                     lambda report: self.ops.set_no_update(site, not on))

    def use_https(self, site: Site, on: bool) -> None:
        out = []
        self.attempt(tr(f'{site.name}: cambio indirizzo', f'{site.name}: changing address'),
                     lambda report: out.extend(self.ops.set_https(site, on, report)))
        self.refresh()
        if out:
            Results(self.front(), [Result(site.name, warnings=out)]).exec()

    def _named(self, title: str, text: str, ok: str, name: str, work, func) -> None:
        """Chiede un nome, lavora e mostra l'esito se c'e' qualcosa da dire."""
        d = AskName(self.front(), title, text, ok, name)
        if not d.exec():
            return
        out, new = [], d.value()

        def go(report):
            out[:] = [func(new, report)]
        self.attempt(work, go, True)
        self.refresh()
        if out and out[0].warnings:
            Results(self.front(), out).exec()

    def duplicate(self, site: Site) -> None:
        self._named(tr('Duplica sito', 'Duplicate site'), tr(
            f'Si copiano file, database e impostazioni di "{site.name}". L\'originale non cambia.',
            f'The files, the database and the settings of "{site.name}" are copied. The original does not change.'),
            tr('Duplica', 'Duplicate'), self.ops.free(site.name),
            tr(f'Duplico {site.name}', f'Duplicating {site.name}'),
            lambda name, report: self.ops.duplicate(site, name, report))

    def rename(self, site: Site) -> None:
        self._named(tr('Rinomina sito', 'Rename site'), tr(
            f'Cambiano anche l\'indirizzo, la cartella e il database di "{site.name}".',
            f'The address, the folder and the database of "{site.name}" change too.'),
            tr('Rinomina', 'Rename'), site.name, tr(f'Rinomino {site.name}', f'Renaming {site.name}'),
            lambda name, report: self.ops.rename(site, name, report))

    def new_site(self) -> None:
        self._create(NewSite(self), tr('Creo il sito', 'Creating the site'))

    def _backups(self) -> str:
        return self.settings.backup_folder(self.layout_.root)

    def _keep_backups(self, path: str) -> None:
        self.settings.keep_backup_folder(self.layout_.root, os.path.dirname(path))
        self.settings.save(self.layout_.settings)

    def restore_site(self) -> None:
        path = QFileDialog.getOpenFileName(self, tr('Backup da ripristinare', 'Backup to restore'), self._backups(),
                                           'Zip (*.zip)')[0]
        if not path:
            return
        path = os.path.normpath(path)
        self._keep_backups(path)
        saved = archives.saved(path)
        if not saved:
            self.show_error(archives.ArchiveError(tr(
                'Questo zip non è un backup di py-LAMP. Per crearne un sito usa "Nuovo sito", da un archivio.',
                'This zip is not a py-LAMP backup. To make a site from it use "New site", from an archive.')))
            return
        self._create(RestoreSite(self, path, saved), tr('Ripristino il sito', 'Restoring the site'))

    def _create(self, d, title: str) -> None:
        if not d.exec() or not self.require(d.needs()):
            return
        out = []

        def create(report):
            out[:] = [d.create(report)]
        if self.attempt(title, create, True):
            self.refresh()
            if out[0].warnings:
                Results(self, out).exec()
            self.open_site(self.sites.get(out[0].name))
        self.refresh()

    def import_sites(self) -> None:
        d = ImportSites(self)
        if d.path.text():
            QTimer.singleShot(0, d.search)
        if not d.exec() or not self.require(d.needs()):
            return
        sites, dbs = d.requests()
        out = []

        def go(report):
            self.servers.start_db(d.engine.currentData())
            out[:] = d.run(sites, dbs, report)
        self.attempt(tr('Importo i siti', 'Importing the sites'), go, True)
        self.refresh()
        if out:
            Results(self, out).exec()

    def backup_site(self, site: Site, quiet: bool = False) -> bool:
        """quiet: senza il messaggio finale, se poi il sito si elimina."""
        path = QFileDialog.getSaveFileName(
            self.front(), tr('Backup sito', 'Site backup'),
            os.path.join(self._backups(), f'{site.name}_backup_{time.strftime("%Y%m%d-%H%M")}.zip'), 'Zip (*.zip)')[0]
        if not path:
            return False
        self._keep_backups(path)
        out = []
        if not self.attempt(tr(f'Backup di {site.name}', f'Backing up {site.name}'),
                            lambda report: out.extend(self.ops.save_site(site, os.path.normpath(path), report)), True):
            return False
        if out or not quiet:
            text = tr(f'Backup di "{site.name}" salvato in:\n{os.path.normpath(path)}',
                      f'Backup of "{site.name}" saved to:\n{os.path.normpath(path)}')
            if out:
                text += '\n\n' + tr('Collegamenti non salvati: ', 'Links not saved: ') + ', '.join(out[:5])
            if ask(self.front(), text, tr('Apri la cartella', 'Open the folder'), tr('Chiudi', 'Close')):
                os.startfile(os.path.dirname(os.path.normpath(path)))
        return True

    def delete(self, site: Site) -> None:
        box = DeleteSite(self.front(), site)
        answer, with_db = box.answer(), bool(site.databases) and box.with_db.isChecked()
        # Senza un backup riuscito non si elimina nulla.
        if answer == 'delete' or answer == 'backup' and self.backup_site(site, True):
            self.attempt(tr(f'Elimino {site.name}', f'Deleting {site.name}'),
                         lambda report: self.ops.delete(site, with_db))
            self.refresh()

    def versions(self) -> None:
        try:
            self.offers, errors = self.busy(tr('Leggo le versioni disponibili...', 'Reading the available versions...'),
                                            lambda report: downloads.catalog(self.layout_))
        except Cancelled:
            return
        Versions(self, self.offers, errors).exec()
        self.refresh()

    def options(self) -> None:
        d, s = Options(self), self.settings
        if not d.exec():
            return
        s.start_servers, s.language = d.auto.isChecked(), d.lang.currentData()
        s.db_password = d.password.text() if d.own.isChecked() else ''
        s.unattended, s.site_language = d.ready.isChecked(), d.site_language.currentData()
        s.admin_user, s.admin_email = d.admin.text(), d.email.text()
        s.save(self.layout_.settings)
        ports = (d.http.value(), d.db.value(), d.https.value())
        if ports != (s.http_port, s.db_port, s.https_port):
            self.attempt(tr('Cambio le porte', 'Changing the ports'), lambda report: self.ops.change_ports(*ports))
        self.refresh()

    def about(self) -> None:
        QMessageBox.about(self.front(), NAME, (
            f'<h3>{NAME} {VERSION}</h3><p>' + tr(
                'Apache, PHP, MariaDB, MySQL, Redis e Mailpit portatili per la suite py-PortaPack.',
                'Portable Apache, PHP, MariaDB, MySQL, Redis and Mailpit for the py-PortaPack suite.')
            + '</p><p>Daniele Lolli (UncleDan) feat. Claude Code<br>GPL v3</p>'))

    # --- tray e chiusura -------------------------------------------------------
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(style.tray_icon(False), self)
        self.menu = QMenu(self)
        self.act_power = QAction(self)
        self.act_power.triggered.connect(self.toggle)
        self.act_extra = {}
        for name in self.extra:
            a = self.act_extra[name] = QAction(self)
            a.setCheckable(True)
            a.triggered.connect(lambda on, n=name: self.switch(n, on))
        self.tray.activated.connect(self._tray_clicked)
        self.tray.setContextMenu(self.menu)
        style.style_menu(self.menu, self.palette())
        self.tray.show()

    def _tray_clicked(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.bring_up()

    def _fill_tray(self) -> None:
        m = self.menu
        m.clear()
        header = QWidgetAction(m)
        header.setDefaultWidget(style.menu_header(m, NAME, tr('Esci', 'Exit'), lambda: (m.close(), self.quit())))
        m.addAction(header)
        m.addAction(tr('Apri il pannello', 'Open the panel'), self.bring_up)
        if 'mail' in self.extra:
            m.addAction(tr('Apri Mailpit', 'Open Mailpit'), self.open_mail)
        m.addAction(self.act_power)
        for action in self.act_extra.values():
            m.addAction(action)
        m.addSeparator()
        for site in self.sites:
            sub = self.site_menu(site, m)
            sub.setTitle(site.name)
            style.style_menu(sub)
            m.addMenu(sub)

    def front(self) -> 'Window':
        """La finestra davanti, per le domande che partono dalla tray."""
        if not self.isVisible():
            self.bring_up()
        return self

    def bring_up(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        """La X nasconde la finestra; con i server spenti chiude il programma."""
        if self.quitting:
            event.accept()
            return
        event.ignore()
        if self.working:
            return
        if not self.servers.any_on:
            self.quit()
            return
        self.hide()
        if not self.told:
            self.told = True
            self.tray.showMessage(NAME, tr('I server restano accesi. Per fermarli e uscire usa l\'icona qui.',
                                           'The servers keep running. Use this icon to stop them and exit.'),
                                  style.app_icon(), 5000)

    def quit(self) -> None:
        if self.working:
            return
        self.attempt(tr('Fermo i server', 'Stopping the servers'), lambda report: self.servers.close())
        self.quitting = True
        self.tray.hide()
        QApplication.quit()
