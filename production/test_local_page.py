import json
import os
import unittest
import urllib.error
import urllib.request
from unittest import mock

import local_page


class Page:
    def html(self, nonce):
        return '<script nonce="%s">1</script>' % nonce

    def get(self, name):
        return ('text/plain', b'hello') if name == 'data' else None

    def post(self, name, data):
        if name == 'bad':
            raise ValueError('not like this')
        return {'got': data} if name == 'ops' else None


class LocalPageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(local_page.close_all)
        self.url = local_page.open_page(Page(), 'x')

    def ask(self, url, data=None, **headers):
        request = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=10) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as refused:
            return refused.code, refused.read(), refused.headers

    def test_page_and_data(self):
        self.assertTrue(self.url.startswith('http://127.0.0.1:'))
        status, body, headers = self.ask(self.url)
        nonce = body.decode().split('"')[1]
        self.assertEqual(status, 200)
        self.assertIn("script-src 'nonce-%s'" % nonce, headers['Content-Security-Policy'])
        self.assertIn("default-src 'none'", headers['Content-Security-Policy'])
        self.assertEqual(self.ask(self.url + 'data')[1], b'hello')
        self.assertEqual(self.ask(self.url + 'nothing')[0], 404)

    def test_same_name_keeps_its_address(self):
        self.assertEqual(local_page.open_page(Page(), 'x'), self.url)
        self.assertNotEqual(local_page.open_page(Page(), 'y'), self.url)

    def test_wrong_key_or_host_is_refused(self):
        root = '/'.join(self.url.split('/')[:3])
        self.assertEqual(self.ask(root + '/')[0], 404)
        self.assertEqual(self.ask(root + '/' + '0' * 64 + '/')[0], 404)
        self.assertEqual(self.ask(self.url, Host='evil.example')[0], 404)

    def test_post_needs_the_page_as_origin(self):
        origin = '/'.join(self.url.split('/')[:3])
        good = {'Origin': origin, 'Content-Type': 'application/json'}
        self.assertEqual(json.loads(self.ask(self.url + 'ops', {'a': 1}, **good)[1]), {'got': {'a': 1}})
        self.assertEqual(self.ask(self.url + 'ops', {}, **dict(good, Origin='http://evil.example'))[0], 403)
        self.assertEqual(self.ask(self.url + 'ops', {}, **{'Content-Type': 'application/json'})[0], 403)
        self.assertEqual(self.ask(self.url + 'ops', {}, **dict(good, **{'Content-Type': 'text/plain'}))[0], 403)
        status, body, _ = self.ask(self.url + 'bad', {}, **good)
        self.assertEqual((status, json.loads(body)), (409, {'error': 'not like this'}))
        self.assertEqual(self.ask(self.url + 'ops', [1], **good)[0], 409)

    def test_the_user_can_turn_pages_off(self):
        with mock.patch.dict(os.environ, {local_page.SETTING: '0'}):
            with self.assertRaises(local_page.PagesOff):
                local_page.open_page(Page(), 'z')


if __name__ == '__main__':
    unittest.main()
