# -*- coding: utf-8 -*-
"""Certificati per HTTPS, con un Apache vero: PYLAMP_APACHE e' la sua cartella."""
import os
import ssl
import subprocess
import unittest
from unittest import mock

from py_lamp.core import certs

from .test_core import Base, touch

APACHE = os.environ.get('PYLAMP_APACHE', '')


@unittest.skipUnless(APACHE, 'PYLAMP_APACHE non indicato')
class Certs(Base):
    def setUp(self):
        super().setUp()
        self.layout.create()
        self.layout.apache = APACHE
        touch(self.layout.bin, 'cacert.pem', text='# altre\n')

    def verify(self, host, folder):
        cert = self.layout.cert
        chain = os.path.join(folder, 'sito.crt')
        return subprocess.run([os.path.join(APACHE, 'bin', 'openssl.exe'), 'verify', '-CAfile', os.path.join(cert, 'ca.crt'),
                               '-untrusted', chain, '-verify_hostname', host, chain], capture_output=True).returncode == 0

    def test_only_localhost(self):
        certs.prepare(self.layout, ['uno', 'a' * 63])
        one = certs.site_folder(self.layout, 'uno')
        self.assertTrue(self.verify('uno.localhost', one))
        self.assertTrue(self.verify('www.uno.localhost', one))
        self.assertFalse(self.verify('due.localhost', one))
        self.assertTrue(self.verify('a' * 63 + '.localhost', certs.site_folder(self.layout, 'a' * 63)))
        self.assertTrue(self.verify('localhost', certs.site_folder(self.layout, '')))
        # chi ha le chiavi della suite non puo' imitare un altro sito
        work = certs._work(self.layout)
        certs._request(self.layout, work, 'x.key', 'example.com', '-out', 'x.csr')
        certs._sign(self.layout, work, 'x.csr', 'sito.crt', os.path.join(self.layout.cert, 'intermedia.crt'),
                    os.path.join(self.layout.cert, 'intermedia.key'), 9, 'subjectAltName=DNS:example.com')
        with open(os.path.join(work, 'sito.crt'), 'a') as out, open(os.path.join(self.layout.cert, 'intermedia.crt')) as f:
            out.write(f.read())
        self.assertFalse(self.verify('example.com', work))

    def test_kept_and_root_key_gone(self):
        certs.prepare(self.layout, ['uno'])
        path = os.path.join(certs.site_folder(self.layout, 'uno'), 'sito.crt')
        with open(path) as f:
            first = f.read()
        self.assertEqual(sorted(os.listdir(self.layout.cert)),
                         ['ca-bundle.crt', 'ca.crt', 'intermedia.crt', 'intermedia.key', 'localhost', 'siti'])
        certs.prepare(self.layout, ['uno'])
        with open(path) as f:
            self.assertEqual(f.read(), first)
        with mock.patch.object(certs, 'RENEW', 900 * 86400):        # sta per scadere
            certs.prepare(self.layout, ['uno'])
        with open(path) as f:
            self.assertNotEqual(f.read(), first)
        with open(self.layout.ca_bundle) as f:
            text = f.read()
        self.assertTrue(text.startswith('# altre\n'))
        self.assertEqual(text.count('BEGIN CERTIFICATE'), 1)
        self.assertEqual(len(ssl.PEM_cert_to_DER_cert(text[text.index('-----BEGIN'):])), len(certs._der(self.layout)))
        self.assertFalse(certs.trusted(self.layout))                # mai da solo


if __name__ == '__main__':
    unittest.main()
