"""镜像 HTTP 公共出口的版本与注入回归。"""
import json
from tests.test_mirror_server import Base


class ReloadHTTPTest(Base):
    def test_readonly_version_is_stable_and_not_secret(self):
        a = self.req('GET', '/mirror/version')
        b = self.req('GET', '/mirror/version')
        self.assertEqual((a[0], b[0]), (200, 200))
        version = json.loads(a[1])['version']
        self.assertTrue(version)
        self.assertEqual(a[1], b[1])
        self.assertEqual(a[2].getheader('X-Tower-Mirror-Version'), version)
        self.assertEqual(a[2].getheader('Cache-Control'), 'no-store')
        self.assertNotIn('s3cret', a[1])
        self.assertEqual(self.req('GET', '/mirror/version', Host='evil.example')[0], 404)
        self.assertEqual(self.req('POST', '/mirror/version')[0], 404)

    def test_content_iframe_not_injected_and_feed_has_version(self):
        self.assertNotIn('id="mirror-autoreload"', self.req('GET', '/f/tower/%238%20y.html?embed=1')[1])
        code, _, r = self.req('GET', '/docs/m')
        self.assertEqual(code, 200)
        self.assertTrue(r.getheader('X-Tower-Mirror-Version'))
        self.assertTrue(r.getheader('X-Tower-Mirror-Css'))

    def test_css_and_changelog_routes(self):
        code, body, r = self.req('GET', '/mirror/css')
        self.assertEqual(code, 200)
        self.assertIn('text/css', r.getheader('Content-Type') or '')
        self.assertIn('.tn-upd', body)

        vcode, vbody, vr = self.req('GET', '/mirror/version')
        self.assertEqual(vcode, 200)
        info = json.loads(vbody)
        self.assertIn('css_version', info)
        self.assertIn('rev', info)
        self.assertEqual(vr.getheader('X-Tower-Mirror-Css'), info['css_version'])

        ccode, cbody, _ = self.req('GET', '/mirror/changelog?since=not-hex')
        self.assertEqual(ccode, 200)
        self.assertEqual(json.loads(cbody)['items'], [])
        if info['rev']:
            same_code, same_body, _ = self.req('GET', f"/mirror/changelog?since={info['rev']}")
            self.assertEqual(same_code, 200)
            self.assertEqual(json.loads(same_body)['items'], [])

        # public 缓存响应（如 PWA 图标/manifest）绝不附带 X-Tower-Csrf
        pcode, _, pr = self.req('GET', '/manifest.webmanifest')
        self.assertEqual(pcode, 200)
        self.assertIsNone(pr.getheader('X-Tower-Csrf'))
