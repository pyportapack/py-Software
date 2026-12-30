# -*- coding: utf-8 -*-
"""Versioni scaricabili e ricette, senza rete."""
import hashlib
import io
import os
import re
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

from py_lamp.core import appconfig, archives, downloads, files, recipes
from py_lamp.core.layout import Layout, is_downloaded
from py_lamp.core.settings import Site


class Downloads(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.layout = Layout(os.path.join(self.dir.name, 'py-PortaPack'))
        os.makedirs(os.path.join(self.layout.bin, 'runtime', 'vc14'))
        with open(os.path.join(self.layout.bin, 'runtime', 'vc14', 'vcruntime140.dll'), 'w') as f:
            f.write('x')

    def tearDown(self):
        self.dir.cleanup()

    def offer(self, digest=''):
        o = next(o for o in downloads.fixed() if o.kind == 'mysql')
        o.sha256, o.runtime = digest, 'vc14'
        return o

    def install(self, offer, names):
        source = os.path.join(self.dir.name, 'origine.zip')
        with zipfile.ZipFile(source, 'w') as z:
            for n in names:
                z.writestr(n, 'x')

        def fetch(urls, path, digest, tick=None):
            with open(source, 'rb') as a, open(path, 'wb') as b:
                b.write(a.read())
        with mock.patch.object(downloads, 'fetch', fetch):
            return downloads.install(self.layout, offer)

    def test_every_fixed_version_has_a_digest(self):
        for o in downloads.fixed():
            self.assertRegex(o.sha256, r'^[0-9a-f]{64}$', o.label)
            self.assertTrue(all(u.startswith('https://') for u in o.urls), o.label)

    def test_install_and_no_leftovers(self):
        o = self.offer()
        folder = self.install(o, ['mysql-x/bin/mysqld.exe', 'mysql-x/bin/mysql.exe', 'mysql-x/share/a.sys'])
        self.assertTrue(os.path.isfile(os.path.join(folder, 'bin', 'mysqld.exe')))
        self.assertTrue(os.path.isfile(os.path.join(folder, 'bin', 'vcruntime140.dll')))
        self.assertEqual(os.listdir(os.path.dirname(folder)), [o.series])
        self.assertEqual(folder, os.path.join(self.layout.bin, o.kind, o.series))
        self.assertTrue(is_downloaded(folder))
        with self.assertRaises(downloads.DownloadError):
            self.install(o, ['mysql-x/bin/mysqld.exe'])

    def test_only_https(self):
        with self.assertRaises(Exception):
            downloads.fetch(['http://example.com/a.zip'], os.path.join(self.dir.name, 'a'), '0' * 64)


class Archives(unittest.TestCase):
    TREE = {'prog/www/index.php': 'a', 'prog/www/lib/b.php': 'b', 'prog/leggimi.txt': 'c'}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.layout = Layout(os.path.join(self.dir.name, 'py-PortaPack'))

    def tearDown(self):
        self.dir.cleanup()

    def make(self, kind):
        path = os.path.join(self.dir.name, 'a.' + kind)
        if kind == 'zip':
            with zipfile.ZipFile(path, 'w') as z:
                for n, c in self.TREE.items():
                    z.writestr(n, c)
        elif kind == '7z':
            source = os.path.join(self.dir.name, 'sorgente')
            for n, c in self.TREE.items():
                os.makedirs(os.path.dirname(os.path.join(source, n)), exist_ok=True)
                with open(os.path.join(source, n), 'w') as f:
                    f.write(c)
            subprocess.run([archives.seven_zip(self.layout), 'a', path, 'prog'], cwd=source, check=True,
                           capture_output=True)
        else:
            with tarfile.open(path, 'w:gz') as t:
                for n, c in self.TREE.items():
                    info = tarfile.TarInfo(n)
                    info.size = len(c)
                    t.addfile(info, io.BytesIO(c.encode()))
                link = tarfile.TarInfo('prog/fuori')
                link.type, link.linkname = tarfile.SYMTYPE, '../../x'
                t.addfile(link)
        return path

    def check(self, kind):
        path = self.make(kind)
        for i, (options, wanted) in enumerate((
                ({}, ['leggimi.txt', 'www/index.php', 'www/lib/b.php']),
                ({'strip': '0'}, sorted(self.TREE)),
                ({'strip': '2'}, ['index.php', 'lib/b.php']),
                ({'folder': '*/www'}, ['index.php', 'lib/b.php']))):
            dest = os.path.join(self.dir.name, f'out{i}')
            archives.extract(self.layout, path, dest, **options)
            found = sorted(r.replace('\\', '/') for r, e in files.walk(dest) if e.is_file())
            self.assertEqual(found, wanted, (kind, options))

    def test_zip(self):
        self.check('zip')

    def test_tgz(self):
        self.check('tgz')

    def test_7z(self):
        if not archives.seven_zip(self.layout):
            self.skipTest('7-Zip')
        self.check('7z')

    def test_cannot_escape(self):
        for bad in ('../x', '/x', 'c:/x', 'a/../../x', '..\\x'):
            with self.assertRaises(archives.ArchiveError, msg=bad):
                archives.plan([bad])

    def test_unknown(self):
        path = os.path.join(self.dir.name, 'x.zip')
        with open(path, 'w') as f:
            f.write('niente')
        with self.assertRaises(archives.ArchiveError):
            archives.extract(self.layout, path, os.path.join(self.dir.name, 'd'))


class Recipes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.layout = Layout(os.path.join(self.dir.name, 'py-PortaPack'))
        self.layout.create()
        self.all = recipes.load(self.layout)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.layout.user_recipes, name), 'w', encoding='utf-8') as f:
            f.write(text)

    def test_known(self):
        errors = []
        self.assertEqual(list(recipes.load(self.layout, errors)), ['WordPress', 'Joomla', 'Moodle', 'Moodle 4.5 LTS', 'Moodle 4.1 LTS',
                         'Moodle 4.0.5', 'e107', 'phpBB', 'MediaWiki', 'Laravel', 'Laravel 12', 'Laravel 10'])
        self.assertEqual(errors, [])
        for r in self.all.values():
            php = {'Moodle 4.5 LTS': '8.3', 'Moodle 4.1 LTS': '8.1', 'Moodle 4.0.5': '8.0', 'Laravel 10': '8.3'}.get(r.name, '8.4')
            self.assertEqual(r.problem(php, 'mariadb-11.8'), '', r.name)
            self.assertEqual(r.fits('8.4'), php == '8.4', r.name)
            self.assertEqual(r.makes_admin(), not r.name.startswith('Laravel'), r.name)

    def test_languages(self):
        self.assertEqual([self.all[n].language(c) for n, c in (
            ('WordPress', 'it'), ('Joomla', 'it'), ('e107', 'it'), ('Moodle', 'it'))], ['it_IT', 'it-IT', 'Italian', 'it'])
        self.assertEqual(self.all['WordPress'].language(''), self.all['WordPress'].language('en'))

    def test_unattended(self):
        self.write('auto.ini', '[Recipe]\nName=Auto\n[Source]\nUrl=https://e.com/a.zip\nHash=none\n'
                               '[Languages]\nen=English\nit=Italian\n[Unattended]\nClean=a.php\n'
                               '1.it=?unpack manca.zip | none\n1.fr=?unpack altro.zip | none\n'
                               '2=copy uno | {lang}\n3=?copy non-esiste | b\n')
        s = self.steps(recipes.load(self.layout, [])['Auto'])
        with open(os.path.join(s.folder, 'uno'), 'w') as f:
            f.write('x')
        s.language, s.values['lang'] = 'it', 'Italian'
        warnings = s.run_unattended()
        self.assertEqual(len(warnings), 2)          # manca il pacchetto italiano, e il passo 3
        self.assertTrue(os.path.isfile(os.path.join(s.folder, 'English')))

    def test_unattended_fails(self):
        """Se non riesce il sito resta, con il database vuoto e senza i file a meta'."""
        self.write('auto.ini', '[Recipe]\nName=Auto\n[Source]\nUrl=https://e.com/a.zip\nHash=none\n'
                               '[Unattended]\nClean=a.php\n1=copy uno | a.php\n2=copy {admin} | b\n')
        s = self.steps(recipes.load(self.layout, [])['Auto'])
        with open(os.path.join(s.folder, 'uno'), 'w') as f:
            f.write('x')
        result = recipes.Result('prova')
        self.assertFalse(recipes._unattended(s.sites, s.site, s, result))
        self.assertFalse(os.path.exists(os.path.join(s.folder, 'a.php')))
        self.assertEqual((s.site.admin, len(result.warnings)), ('', 1))
        client = s.sites.servers.client()
        client.drop.assert_called_once_with('prova')
        client.create.assert_called_once_with('prova')

    def test_user_recipe(self):
        self.write('mia.ini', '[Recipe]\nName=Mia\n[Source]\nUrl=https://e.com/a.7z\nHash=none\nStrip=2\n'
                              '[Steps]\n10=php b\n2=copy a | b\n')
        self.write('wp.ini', '[Recipe]\nName=WordPress\n[Source]\nUrl=https://e.com/a.tgz\nHash=none\n')
        self.write('rotta.ini', '[Recipe]\nName=Rotta\n[Source]\nUrl=https://e.com/a.zip\nHash=none\n'
                                '[Steps]\n1=formatta c:\n')
        errors = []
        r = recipes.load(self.layout, errors)
        self.assertEqual(r['Mia'].steps, [('copy', ['a', 'b']), ('php', ['b'])])
        self.assertEqual(r['Mia'].strip, '2')
        self.assertEqual(r['WordPress'].url, 'https://e.com/a.tgz')
        self.assertNotIn('Rotta', r)
        self.assertEqual(len(errors), 1)

    def steps(self, recipe, engine='mariadb-11.8'):
        site = Site('prova', engine=engine, databases=['prova'], user='prova', data=recipe.data_dir)
        sites = mock.Mock(layout=self.layout)
        sites.settings.http_port = 8080
        sites.settings.admin_user, sites.settings.admin_email = 'admin', 'admin@example.com'
        sites.folder = lambda name: os.path.join(self.layout.sites, name)
        sites.data_folder = lambda s: os.path.join(self.layout.data, s.name)
        sites.port = lambda s: 3307
        os.makedirs(sites.folder('prova'), exist_ok=True)
        return recipes.Steps(sites, site, recipe, 'se|gre{to}', lambda *a: None)

    def test_wordpress(self):
        s = self.steps(self.all['WordPress'])
        with open(os.path.join(s.folder, 'wp-config-sample.php'), 'w', newline='') as f:
            f.write("define('DB_NAME', 'database_name_here');\r\ndefine('DB_USER', 'username_here');\r\n"
                    "define('DB_PASSWORD', 'password_here');\r\ndefine('DB_HOST', 'localhost');\r\n"
                    "define('A', 'put your unique phrase here');\r\ndefine('B', 'put your unique phrase here');\r\n"
                    "/* That's all, stop editing! Happy publishing. */\r\n")
        s.run()
        cfg = appconfig.read(s.folder, 'WordPress')
        self.assertEqual((cfg.name, cfg.user, cfg.password, cfg.host), ('prova', 'prova', 'se|gre{to}', '127.0.0.1:3307'))
        with open(os.path.join(s.folder, 'wp-config.php'), newline='') as f:
            text = f.read()
        a, b = re.findall(r"define\('[AB]', '(.{64})'\)", text)
        self.assertNotEqual(a, b)
        self.assertIn('80000 ) {\r\n\tdefine(', text)

    def test_moodle(self):
        s = self.steps(self.all['Moodle'])
        s.run()
        with open(os.path.join(s.folder, 'config.php')) as f:
            text = f.read()
        self.assertIn("'dbport' => 3307,", text)
        self.assertIn("dirname(__DIR__, 2) . '/data/prova';", text)
        self.assertEqual(os.path.join(os.path.dirname(os.path.dirname(s.folder)), 'data', 'prova'), s.data)
        self.assertFalse(re.search(r'\{\w+\}', text.replace('se|gre{to}', '')))
        self.assertFalse(s.data.startswith(self.layout.sites))

    def test_paths_stay_inside(self):
        s = self.steps(self.all['Moodle'])
        for bad in ('../x', 'c:/x', '{folder}/../y'):
            with self.assertRaises(recipes.RecipeError, msg=bad):
                s.path(bad)
        s.path('{data}/x')
        with self.assertRaises(recipes.RecipeError):
            s.fill('{niente}')

    def test_limits(self):
        self.assertTrue(self.all['Moodle'].problem('8.2', 'mariadb-11.8'))
        self.assertTrue(self.all['Moodle'].problem('8.4', 'mariadb-10.11'))
        self.assertTrue(recipes.Recipe('x', php='5.6', database=True).problem('5.6', 'mysql-8.4'))
        self.assertFalse(recipes.Recipe('x', php='5.6').problem('5.6', 'mysql-8.4'))
        self.assertTrue(recipes.Recipe('x', php='7.4-8.2').problem('8.4', 'mariadb-11.8'))

    def test_find_hash(self):
        digest = hashlib.sha256(b'x').hexdigest()
        self.assertEqual(recipes.find_hash(digest + '  a.zip'), digest)
        self.assertEqual(recipes.find_hash('niente'), '')


if __name__ == '__main__':
    unittest.main()
