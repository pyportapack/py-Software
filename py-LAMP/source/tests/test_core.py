# -*- coding: utf-8 -*-
"""Impostazioni, elenco dei siti, versioni e configurazioni generate."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from py_lamp.core import config, files
from py_lamp.core.layout import Layout, is_downloaded
from py_lamp.core.services import Servers
from py_lamp.core.settings import Settings, Site, SiteList, clean_name, free_name, valid_name
from py_lamp.core.versions import clash, engines, php_versions


def touch(*parts, text=''):
    config.write_text(os.path.join(*parts), text)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix='py lamp ')
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.layout = Layout(os.path.join(d.name, 'py-PortaPack'))


class Names(unittest.TestCase):
    def test_valid(self):
        for name in ('a', 'mio-sito', '2024', 'a' * 63):
            self.assertTrue(valid_name(name), name)
        for name in ('', '-a', 'a-', 'Mio', 'a.b', 'a b', '..', 'localhost', 'a' * 64, 'a\n'):
            self.assertFalse(valid_name(name), name)

    def test_clean(self):
        self.assertEqual(clean_name('Il Mio_Sito.it'), 'il-mio-sito-it')
        self.assertEqual(clean_name('***'), 'sito')

    def test_free(self):
        self.assertEqual(free_name('blog', {'Blog', 'blog-1'}), 'blog-2')
        self.assertEqual(len(free_name('a' * 63, {'a' * 63})), 63)


class Files(Base):
    def test_settings(self):
        path = self.layout.settings
        s = Settings(http_port=8080, mail=True)
        self.assertEqual(s.port_of('mysql-8.4'), 3307)
        self.assertEqual(s.port_of('mariadb-11.4'), 3308)
        self.assertEqual(s.port_of('mysql-8.4'), 3307)
        s.save(path)
        t = Settings.load(path)
        self.assertEqual((t.http_port, t.mail, t.engine_ports), (8080, True, s.engine_ports))

    def test_bad_settings(self):
        touch(self.layout.settings, text='[Options]\nHttpPort=99999\nDbPort=x\nPhp=\n')
        s = Settings.load(self.layout.settings)
        self.assertEqual((s.http_port, s.db_port, s.php), (80, 3306, '8.4'))

    def test_sites(self):
        sites = SiteList(self.layout.sites_ini)
        sites.put(Site('blog', php='7.4', engine='mysql-8.4', databases=['a', 'b%c'], user='u'))
        got = SiteList(self.layout.sites_ini).get('blog')
        self.assertEqual((got.php, got.engine, got.databases, got.user), ('7.4', 'mysql-8.4', ['a', 'b%c'], 'u'))
        with self.assertRaises(ValueError):
            sites.put(Site('../x'))

    def test_url(self):
        self.assertEqual(Site('a').url(80), 'http://a.localhost')
        self.assertEqual(Site('a').url(8080), 'http://a.localhost:8080')


class Versions(Base):
    def test_scan(self):
        touch(self.layout.bin, 'php', '8.4', 'php-cgi.exe')
        touch(self.layout.bin, 'php', '7.4', 'php-cgi.exe')
        os.makedirs(os.path.join(self.layout.bin, 'php', '8.1'))        # scaricata a meta'
        touch(self.layout.bin, 'mariadb', '11.8', 'bin', 'mariadbd.exe')
        touch(self.layout.bin, 'mysql', '8.4', 'bin', 'mysqld.exe')
        self.assertEqual(set(php_versions(self.layout)), {'8.4', '7.4'})
        self.assertEqual(set(engines(self.layout)), {'mariadb-11.8', 'mysql-8.4'})

    def test_moved_from_lib(self):
        old = os.path.join(self.layout.root, 'Lib', 'LAMP')
        touch(self.layout.bin, 'php', '8.4', 'php-cgi.exe')
        for parts in (('php', '7.4', 'php-cgi.exe'), ('mysql', '8.4', 'bin', 'mysqld.exe'), ('composer', 'composer.phar')):
            touch(old, *parts)
        self.layout.create()
        self.assertFalse(os.path.exists(old))
        php, sql = php_versions(self.layout), engines(self.layout)
        self.assertEqual([is_downloaded(php['8.4']), is_downloaded(php['7.4']), is_downloaded(sql['mysql-8.4'])],
                         [False, True, True])
        self.assertTrue(os.path.isfile(os.path.join(self.layout.bin, 'composer', 'composer.phar')))

    def test_lib_never_overwrites_bin(self):
        old = os.path.join(self.layout.root, 'Lib', 'LAMP')
        touch(self.layout.bin, 'php', '8.4', 'php-cgi.exe')
        touch(old, 'php', '8.4', 'php-cgi.exe')
        self.layout.create()
        self.assertTrue(os.path.isfile(os.path.join(old, 'php', '8.4', 'php-cgi.exe')))
        self.assertFalse(is_downloaded(php_versions(self.layout)['8.4']))

    def test_clash(self):
        self.assertTrue(clash('5.6', 'mysql-8.4'))
        self.assertTrue(clash('7.3', 'mysql-9.7'))
        self.assertFalse(clash('7.4', 'mysql-8.4'))
        self.assertFalse(clash('5.6', 'mariadb-11.8'))
        self.assertFalse(clash('5.6', 'mysql-5.7'))


class Httpd(Base):
    def conf(self, sites, ports):
        return config.httpd_conf(self.layout, Settings(), sites, ports)

    def test_each_site_its_php(self):
        text = self.conf([Site('a'), Site('b', php='5.6')], {'8.4': 9001, '5.6': 9002})
        a, b = text.split('ServerName a.localhost')[1].split('ServerName b.localhost')
        self.assertIn('fcgi://127.0.0.1:9001/"', a)
        self.assertIn('fcgi://127.0.0.1:9002/"', b)

    def test_missing_php_never_shows_sources(self):
        text = self.conf([Site('a', php='7.4')], {'8.4': 9001}).split('ServerName a.localhost')[1]
        self.assertIn('R=503', text)
        self.assertNotIn('Require all granted', text)

    def test_only_this_pc(self):
        text = self.conf([], {})
        self.assertEqual([x for x in text.splitlines() if x.startswith('Listen')], 
                         ['Listen 127.0.0.1:80', 'Listen [::1]:80'])

    def test_mail_goes_to_mailpit(self):
        s = Settings(mail_port=1125)
        text = config.httpd_conf(self.layout, s, [Site('a')], {'8.4': 9001})
        self.assertIn('SetEnv MAIL_HOST "127.0.0.1"', text)
        self.assertIn('SetEnv MAIL_PORT "1125"', text)
        self.assertIn('SetEnv MAIL_URL "null"', text)       # vuoto fermerebbe Laravel
        self.assertIn('smtp_port=1125', config.php_ini(self.layout, self.dir, '8.4', s))
        s.mail = s.redis = False
        self.assertNotIn('SetEnv', config.httpd_conf(self.layout, s, [], {}))
        self.assertNotIn('auto_prepend_file', config.php_ini(self.layout, self.dir, '8.4', s))

    def test_redis_only_this_pc(self):
        text = config.redis_conf(Settings(redis_port=6479))
        self.assertIn('bind 127.0.0.1 ::1\n', text)
        self.assertIn('port 6479\n', text)

    def test_two_suites_do_not_share_compiled_php(self):
        other = Layout(self.dir + '-altra')
        ids = {next(x for x in config.php_ini(la, self.dir, '8.4', Settings()).splitlines() if 'cache_id' in x)
               for la in (self.layout, other)}
        shutil.rmtree(other.root, ignore_errors=True)
        self.assertEqual(len(ids), 2)

    def test_ports_never_clash(self):
        s = Settings(db_port=6378)
        self.assertEqual(s.port_of('mysql-8.4'), 6380)      # la 6379 e' di Redis

    def test_database_only_this_pc(self):
        text = config.database_ini(self.layout, Settings(), 'mysql-8.4', 'C:\\x')
        self.assertIn('bind-address=127.0.0.1', text)
        self.assertIn('port=3307', text)

    def test_php_ini(self):
        for name in ('php_mysqli.dll', 'php_opcache.dll'):
            touch(self.dir, 'php', 'ext', name)
        touch(self.layout.user, 'php-user.ini', text='memory_limit=1G')
        new = config.php_ini(self.layout, os.path.join(self.dir, 'php'), '8.4', Settings())
        old = config.php_ini(self.layout, os.path.join(self.dir, 'php'), '5.6', Settings())
        self.assertIn('\nextension=mysqli\n', new)
        self.assertIn('\nextension=php_mysqli.dll\n', old)
        self.assertLess(new.index('memory_limit=512M'), new.index('memory_limit=1G'))


class KeepPhp(Base):
    def setUp(self):
        super().setUp()
        self.layout.create()
        for series in ('8.4', '7.4'):
            touch(self.layout.bin, 'php', series, 'php-cgi.exe')
        self.sites = SiteList(self.layout.sites_ini)
        self.servers = Servers(self.layout, Settings(), self.sites)
        self.killed = []
        self.servers._start = lambda *a: mock.Mock(poll=lambda: None)
        self.servers._kill = lambda p: p and self.killed.append(p)

    def test_kept_when_sites_change(self):
        s = self.servers
        s.start_php()
        first, port = s.php['8.4'], s.php_ports['8.4']
        self.sites.put(Site('uno', php='7.4'))
        s.start_php()
        self.assertEqual((s.php['8.4'], s.php_ports['8.4'], self.killed), (first, port, []))
        self.assertIn('7.4', s.php)
        old = s.php['7.4']
        self.sites.remove('uno')
        s.start_php()
        self.assertEqual((list(s.php), self.killed), (['8.4'], [old]))

    def test_restarted_when_settings_change(self):
        s = self.servers
        s.start_php()
        first = s.php['8.4']
        s.settings.mail_port += 1
        s.start_php()
        self.assertEqual(self.killed, [first])
        self.assertIsNot(s.php['8.4'], first)

    def test_busy_folder(self):
        folder = os.path.join(self.dir, 'sito')
        self.assertFalse(files.busy(folder))
        touch(folder, 'a.txt', text='x')
        self.assertFalse(files.busy(folder))
        with open(os.path.join(folder, 'a.txt')):
            self.assertTrue(files.busy(folder))
        self.assertEqual(os.listdir(folder), ['a.txt'])


class Detect(Base):
    def check(self, files, expected):
        with tempfile.TemporaryDirectory() as d:
            for f in files:
                touch(d, *f.split('/'))
            self.assertEqual(config.detect(d), expected, files)

    def test_kinds(self):
        self.check(['wp-config.php', 'index.php'], ('WordPress', ''))
        self.check(['artisan', 'public/index.php'], ('Laravel', 'public'))
        self.check(['configuration.php', 'administrator/index.php'], ('Joomla', ''))
        self.check(['lib/moodlelib.php', 'index.php'], ('Moodle', ''))
        self.check(['public/lib/moodlelib.php', 'public/index.php'], ('Moodle', 'public'))
        self.check(['e107_config.php', 'index.php'], ('e107', ''))
        self.check(['_config.yml', '_site/index.html'], ('Jekyll', '_site'))
        self.check(['index.html'], ('HTML', ''))
        self.check(['prova.php'], ('PHP', ''))
        self.check(['package.json'], ('', ''))


if __name__ == '__main__':
    unittest.main()
