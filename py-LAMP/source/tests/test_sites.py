# -*- coding: utf-8 -*-
"""File dei siti, esportazioni, origini da importare, sostituzione indirizzi."""
import json
import os
import subprocess
import unittest

from py_lamp.core import appconfig, archives, files, recipes
from py_lamp.core.services import ServiceError, Servers
from py_lamp.core.settings import DB_PASSWORD, Settings, Site, SiteList, valid_password
from py_lamp.core.sites import REPLACE, Missing, Request, Sites, clean_dump, url_pairs
from py_lamp.importers.source import Source as SourceKind, SourceSite, open_source

from .test_core import Base, touch

PHP = os.environ.get('PYLAMP_PHP', '')      # php.exe per provare replace.php
SECRET = "p'a\\s$s\"#1"


def read(*parts):
    with open(os.path.join(*parts), encoding='utf-8', newline='') as f:
        return f.read()


class AppConfig(Base):
    SAMPLES = {
        'WordPress': "<?php\n// define('DB_NAME', 'no');\ndefine( 'DB_NAME', 'old' );\ndefine('DB_USER', \"root\");\n"
                     "define('DB_PASSWORD', '');\ndefine('DB_HOST', 'localhost');\n$table_prefix = 'x_';\n",
        'Joomla': "<?php\nclass JConfig {\n\tpublic $host = 'localhost';\n\tpublic $user = 'root';\n"
                  "\tpublic $password = '';\n\tpublic $db = 'old';\n\tpublic $dbprefix = 'x_';\n}\n",
        'Moodle': "<?php\n$CFG->dbhost = 'localhost';\n$CFG->dbname = 'old';\n$CFG->dbuser = 'root';\n"
                  "$CFG->dbpass = '';\n$CFG->prefix = 'x_';\n$CFG->dboptions = array('dbport' => '');\n",
        'e107': "<?php\n$mySQLserver = 'localhost';\n$mySQLuser = 'root';\n$mySQLpassword = '';\n"
                "$mySQLdefaultdb = 'old';\n$mySQLprefix = 'x_';\n",
        'Laravel': 'APP_URL=http://old.test\nDB_CONNECTION=mysql\nDB_HOST=localhost\nDB_DATABASE=old\n'
                   'DB_USERNAME=root\nDB_PASSWORD=\n'}

    def test_round_trip(self):
        for kind, text in self.SAMPLES.items():
            with self.subTest(kind):
                touch(self.dir, kind, appconfig.FILES[kind], text=text)
                folder = os.path.join(self.dir, kind)
                cfg = appconfig.read(folder, kind)
                self.assertEqual((cfg.name, cfg.user, cfg.password), ('old', 'root', ''))
                self.assertTrue(appconfig.update(folder, kind, {'name': 'n1', 'user': 'u1', 'password': SECRET}, 3307))
                cfg = appconfig.read(folder, kind)
                self.assertEqual((cfg.name, cfg.user, cfg.password), ('n1', 'u1', SECRET))
                self.assertIn('3307', read(cfg.file))
                self.assertNotIn(SECRET, repr(cfg))

    def test_php_value(self):
        touch(self.dir, 's', '.htaccess', text='php_value a 1\n<IfModule mod_php5.c>\nphp_flag b on\n</IfModule>\n')
        appconfig.fix_server_files(os.path.join(self.dir, 's'), '', 'C:\\old')
        self.assertEqual(read(self.dir, 's', '.htaccess'),
                         '# py-LAMP: php_value a 1\n<IfModule mod_php5.c>\nphp_flag b on\n</IfModule>\n')


class Dump(Base):
    def clean(self, text, engine, foreign=False):
        path = os.path.join(self.dir, 'd.sql')
        with open(path, 'wb') as f:
            f.write(text.encode())
        clean_dump(path, engine, foreign)
        return read(path)

    def test_to_mariadb(self):
        out = self.clean("  `a` varchar(9) COLLATE utf8mb4_0900_ai_ci,\nINSERT INTO t VALUES ('utf8mb4_0900_ai_ci');\n",
                         'mariadb-11.8')
        self.assertIn('COLLATE utf8mb4_unicode_520_ci', out)
        self.assertIn("('utf8mb4_0900_ai_ci')", out)            # i dati non si toccano

    def test_to_mysql(self):
        out = self.clean("  `a` text DEFAULT 'x',\n  `b` text DEFAULT _utf8mb4'it''s',\n  `c` text DEFAULT NULL,\n"
                         "  `d` varchar(3) DEFAULT 'x' COLLATE utf8mb4_uca1400_ai_ci,\n", 'mysql-8.4')
        self.assertIn("`a` text DEFAULT ('x'),", out)
        self.assertIn("`b` text DEFAULT (_utf8mb4'it''s'),", out)
        self.assertIn('`c` text DEFAULT NULL,', out)
        self.assertIn("`d` varchar(3) DEFAULT 'x' COLLATE utf8mb4_unicode_520_ci", out)

    def test_foreign(self):
        out = self.clean('\ufeffCREATE DATABASE x;\nUSE x;\nINSERT INTO t VALUES (\n\'\nUSE y;\n\');\n', 'mariadb-11.8', True)
        self.assertTrue(out.startswith('-- CREATE DATABASE x;\n-- USE x;\n'))
        self.assertIn('\nUSE y;\n', out)


class Source(Base):
    def test_laragon_renamed(self):
        root = os.path.join(self.dir, 'laragon.OLD')
        touch(root, 'usr', 'laragon.ini', text='[preferences]\nDataDir=C:\\laragon\\data\nHostname={name}.test\n'
                                               '[mysql]\nVersion=mysql-8.0.1-winx64\n[php]\nVersion=php-8.3.1-Win32\n')
        touch(root, 'www', 'Mio Sito', 'index.php')
        touch(root, 'www', 'app', 'artisan')
        touch(root, 'www', 'app', 'public', 'index.php')
        os.makedirs(os.path.join(root, 'www', 'vuota'))
        for d in ('mysql', 'mio@002dsito'):
            os.makedirs(os.path.join(root, 'data', 'mysql-8', d))
        touch(root, 'data', 'mysql-8', 'ibdata1')
        touch(root, 'bin', 'mysql', 'mysql-8.0.1-winx64', 'bin', 'mysqld.exe')
        src = open_source(root)
        self.assertEqual([(s.name, s.kind, s.public) for s in src.sites], [('app', 'Laravel', 'public'), ('mio-sito', 'PHP', '')])
        self.assertEqual((src.kind, src.databases, len(src.servers)), ('Laragon', ['mio-sito'], 1))
        self.assertEqual(src.orphan_databases(), ['mio-sito'])
        self.assertEqual(src.sites[0].php, '8.3')
        self.assertEqual(os.path.dirname(src.data), os.path.join(root, 'data'))

    def test_laravel_database(self):
        L, db = 'Laravel', appconfig.DbConfig
        def src(dbs, *sites):
            return SourceKind('Laragon', '', databases=dbs, sites=[SourceSite(f, kind=k, db=d and db(name=d)) for f, k, d in sites])
        s = src(['App', 'vecchio'], ('x/app', L, 'laravel'))
        self.assertEqual((s.database_of(s.sites[0]), s.orphan_databases()), ('App', ['vecchio']))
        s = src(['laravel', 'app'], ('x/app', L, 'laravel'))        # quello scritto vince
        self.assertEqual((s.database_of(s.sites[0]), s.orphan_databases()), ('laravel', ['app']))
        s = src(['app'], ('x/app', L, 'laravel'), ('x/altro', L, 'app'))        # e' di un altro
        self.assertEqual([s.database_of(x) for x in s.sites], ['', 'app'])
        s = src(['app'], ('x/app', 'WordPress', 'wp'))
        self.assertEqual(s.database_of(s.sites[0]), '')

    def test_xampp(self):
        root = os.path.join(self.dir, 'xampp')
        touch(root, 'apache', 'conf', 'extra', 'httpd-vhosts.conf',
              text='<VirtualHost *:80>\nDocumentRoot "/xampp/htdocs/uno/web"\nServerName uno.local\n</VirtualHost>\n')
        touch(root, 'htdocs', 'uno', 'web', 'index.php')
        touch(root, 'htdocs', 'dashboard', 'index.html')
        src = open_source(self.dir)
        self.assertEqual([(s.name, s.public) for s in src.sites], [('uno', 'web')])
        self.assertIn('http://uno.local', src.sites[0].urls)

    def test_other(self):
        self.assertIsNone(open_source(self.dir))


class Operations(Base):
    def setUp(self):
        super().setUp()
        self.layout.create()
        self.list = SiteList(self.layout.sites_ini)
        self.sites = Sites(Servers(self.layout, Settings(), self.list))

    def source(self):
        touch(self.dir, 'src', 'index.php', text='<?php')
        return os.path.join(self.dir, 'src')

    def test_import_copies(self):
        src = self.source()
        r = self.sites.import_site(Request(src, 'uno'))
        self.assertTrue(r.ok)
        self.assertEqual(read(self.sites.folder('uno'), 'index.php'), read(src, 'index.php'))
        self.assertEqual(self.sites.free('uno'), 'uno-1')
        with self.assertRaises(ServiceError):
            self.sites.import_site(Request(src, 'uno'))
        self.assertTrue(os.path.isfile(os.path.join(self.sites.folder('uno'), 'index.php')))

    def test_cancel_undoes(self):
        def stop(*_):
            raise files.Cancelled()
        src = self.source()
        with self.assertRaises(files.Cancelled):
            self.sites.import_site(Request(src, 'uno'), report=stop)
        self.assertFalse(os.path.exists(self.sites.folder('uno')))
        self.assertIsNone(self.list.get('uno'))
        self.assertTrue(os.path.isfile(os.path.join(src, 'index.php')))

    def test_versions(self):
        touch(self.layout.bin, 'php', '8.4', 'php-cgi.exe')
        touch(self.layout.bin, 'php', '5.6', 'php-cgi.exe')
        touch(self.layout.bin, 'mariadb', '11.8', 'bin', 'mariadbd.exe')
        touch(self.layout.bin, 'mysql', '8.4', 'bin', 'mysqld.exe')
        site = Site('uno', engine='mariadb-11.8', databases=['uno'], user='uno')
        self.list.put(site)
        with self.assertRaises(Missing) as e:
            self.sites.set_versions(site, '8.1')
        self.assertEqual((e.exception.kind, e.exception.version), ('php', '8.1'))
        with self.assertRaises(Missing) as e:
            self.sites.set_versions(site, '', 'mysql-9.7')
        self.assertEqual((e.exception.kind, e.exception.version), ('sql', 'mysql-9.7'))
        with self.assertRaises(ServiceError):
            self.sites.set_versions(site, '5.6', 'mysql-8.4')
        self.assertEqual((site.php, site.engine), ('', 'mariadb-11.8'))
        self.sites.set_versions(site, '5.6')
        self.assertEqual(SiteList(self.layout.sites_ini).get('uno').php, '5.6')

    def test_round_trip(self):
        self.sites.import_site(Request(self.source(), 'uno'))
        folder = self.sites.folder('uno')
        touch(folder, 'config.php', text="<?php\n$CFG->dataroot  = dirname(__DIR__, 2) . '/data/uno';\n")
        touch(folder, 'app', 'a.txt', text='ciao')
        os.makedirs(os.path.join(folder, 'vuota'))
        files.make_link(folder, 'collegamento', 'app')
        site = self.list.get('uno')
        site.data, site.kind = True, 'Moodle'
        touch(self.sites.data_folder(site), 'filedir', 'f.bin', text='dati')
        path = os.path.join(self.dir, 'uno.zip')
        self.assertEqual(self.sites.save_site(site, path), [])
        self.assertEqual(sorted(os.listdir(self.layout.tmp)), [])
        self.assertEqual(archives.saved(path)['Name'], 'uno')

        r = self.sites.import_site(Request(path, 'due'))
        self.assertEqual(r.warnings, [])
        new, copy = self.sites.folder('due'), self.list.get('due')
        self.assertEqual((copy.kind, copy.data), ('Moodle', True))
        self.assertEqual(read(new, 'collegamento', 'a.txt'), 'ciao')
        self.assertTrue(os.path.isjunction(os.path.join(new, 'collegamento')))
        self.assertTrue(os.path.isdir(os.path.join(new, 'vuota')))
        self.assertIn(". '/data/due'", read(new, 'config.php'))
        self.assertEqual(read(self.sites.data_folder(copy), 'filedir', 'f.bin'), 'dati')
        self.assertIn("'/data/uno'", read(folder, 'config.php'))
        for f in (new, folder):                 # rmtree dei test non toglie le giunzioni
            os.rmdir(os.path.join(f, 'collegamento'))

    def test_not_inside_the_site(self):
        self.sites.import_site(Request(self.source(), 'uno'))
        with self.assertRaises(ServiceError):
            self.sites.save_site(self.list.get('uno'), os.path.join(self.sites.folder('uno'), 'x.zip'))
        self.assertEqual(os.listdir(self.sites.folder('uno')), ['index.php'])

    def test_other_zip(self):
        self.assertEqual(archives.saved(os.path.join(self.source(), 'index.php')), {})


class FakeClient:
    """Risponde solo agli elenchi di database e utenti."""

    def __init__(self, dbs, users):
        self.dbs, self.users = dbs, users

    def sql(self, sql, db=''):
        return [[x] for x in (self.dbs if sql == 'SHOW DATABASES' else self.users)]


class Names(Base):
    def free(self, name, dbs=(), users=('root',)):
        return Sites._free_names(FakeClient(['mysql', *dbs], users), name)

    def test_same_as_site(self):
        self.assertEqual(self.free('mio-sito-it'), ('mio-sito-it', 'mio-sito-it'))

    def test_taken(self):
        self.assertEqual(self.free('uno', ['Uno']), ('uno-1', 'uno-1'))
        self.assertEqual(self.free('uno', ['uno'], ['uno-1']), ('uno-2', 'uno-2'))
        self.assertEqual(self.free('root'), ('root-1', 'root-1'))
        self.assertEqual(self.free('mysql'), ('mysql-1', 'mysql-1'))

    def test_long(self):
        name = 'a' * 63
        self.assertEqual(self.free(name), (name, 'a' * 32))
        db, user = self.free(name, [name], ['a' * 32])
        self.assertEqual((db, user), ('a' * 62 + '-1', 'a' * 30 + '-1'))
        self.assertEqual(self.free('b' * 32, ['b' * 32]), ('b' * 30 + '-1',) * 2)


class Vendor(Base):
    def test_lacks_vendor(self):
        sites = Sites(Servers(self.layout, Settings(), SiteList(self.layout.sites_ini)))
        site, folder = Site('uno'), sites.folder('uno')
        lacks = lambda: recipes.lacks_vendor(sites, site)
        self.assertFalse(lacks())
        touch(os.path.join(folder, 'composer.json'), text='{"require": {"php": ">=8.3", "ext-curl": "*"}}')
        self.assertFalse(lacks())
        touch(os.path.join(folder, 'composer.json'), text='{"require": {"php": ">=8.3", "a/b": "*"}}')
        self.assertTrue(lacks())
        self.assertFalse(recipes.lacks_vendor(sites, Site('uno', kind='Moodle')))
        touch(os.path.join(folder, 'vendor', 'autoload.php'))
        self.assertFalse(lacks())
        touch(os.path.join(folder, 'composer.json'), text='{"require": {"a/b": "*"}, "config": {"vendor-dir": "lib/v"}}')
        self.assertTrue(lacks())
        for broken in ('{rotto', '[]', '{"require": 3, "config": []}'):
            touch(os.path.join(folder, 'composer.json'), text=broken)
            self.assertFalse(lacks())


class Password(Base):
    def test_default_and_own(self):
        path = os.path.join(self.dir, 'x.ini')
        s = Settings()
        self.assertEqual(s.site_password(), DB_PASSWORD)
        s.db_password = 'Al;tra#%(1)s$'
        s.save(path)
        self.assertEqual(Settings.load(path).site_password(), 'Al;tra#%(1)s$')
        self.assertNotIn('Al;tra', repr(s))
        s.db_password = ''
        s.save(path)
        self.assertEqual(Settings.load(path).site_password(), DB_PASSWORD)

    def test_valid(self):
        self.assertTrue(valid_password(DB_PASSWORD))
        for bad in ('', 'a b', "a'b", 'a"b', 'a\\b', 'a`b', 'è', 'a' * 65):
            self.assertFalse(valid_password(bad), bad)


class Replace(unittest.TestCase):
    def test_pairs(self):
        self.assertEqual(url_pairs(['http://a.test/', 'http://a.test/blog'], 'http://a.localhost'),
                         [['https://a.test/blog', 'http://a.localhost'], ['http://a.test/blog', 'http://a.localhost'],
                          ['https://a.test', 'http://a.localhost'], ['http://a.test', 'http://a.localhost']])

    @unittest.skipUnless(PHP, 'PYLAMP_PHP non indicato')
    def test_serialized(self):
        def s(x):
            return f's:{len(x.encode())}:"{x}";'

        def values(u):
            inner = 'a:1:{i:0;' + s(u + '/è') + '}'
            return [u + '/x', 'a:2:{' + s('k') + s(u) + 'i:1;' + s(inner) + '}',
                    'O:1:"X":1:{' + s('\0*\0u') + s(u) + '}', json.dumps({'u': u + '/a'}).replace('/', '\\/'),
                    'http://a.test.it/', 's:99:"' + u + '";']
        data = {'pairs': [['http://a.test', 'http://sito-lungo.localhost:8080']], 'test': values('http://a.test')}
        r = subprocess.run([PHP, '-n', REPLACE], input=json.dumps(data).encode(), capture_output=True)
        out = json.loads(r.stdout)
        self.assertEqual(out['out'], values('http://sito-lungo.localhost:8080'))
        self.assertEqual(out['bad'], 1)                         # quello con la lunghezza sbagliata


if __name__ == '__main__':
    unittest.main()
