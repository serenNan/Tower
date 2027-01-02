"""handoff Markdown 渲染成 HTML；仅在合法 embed 请求中允许同源阅读器嵌入。"""
from urllib.parse import quote

from tests.test_mirror_nav import Pages, srv
import tower_plugins.docs.mirror_seen as seen


class TestMarkdownEmbed(Pages):
    def setUp(self):
        super().setUp()
        self.md = self.h / '作者记录.md'
        self.md.write_text('<!-- 讲解页 -->\n# 作者记录\n\n正文非空，可在阅读器内看到。', encoding='utf-8')
        self.url = '/f/tower/' + quote(self.md.name)

    def test_unmarked_markdown_embed_renders_safely_without_raw_html(self):
        brief = self.h / '交接书.md'
        brief.write_text('# 交接\n\n<script>fetch("/open")</script>', encoding='utf-8')
        code, body, response = self.req('GET', '/f/tower/' + quote(brief.name) + '?embed=1')
        self.assertEqual(code, 200)
        self.assertTrue(response.getheader('Content-Type').startswith('text/html'))
        self.assertEqual(response.getheader('Content-Security-Policy'), srv.CSP_EMBED)
        self.assertIn('<h1 id="交接">交接</h1>', body)
        self.assertIn('&lt;script&gt;fetch(&quot;/open&quot;)&lt;/script&gt;', body)  # 原始脚本被转义，不执行
        self.assertNotIn('<script>fetch', body)
        plain_code, plain_body, plain_resp = self.req('GET', '/f/tower/' + quote(brief.name))
        self.assertEqual(plain_code, 200)
        self.assertTrue(plain_resp.getheader('Content-Type').startswith('text/plain'))
        self.assertIn("frame-ancestors 'none'", plain_resp.getheader('Content-Security-Policy'))
        self.assertIn('<script>fetch', plain_body)

    def test_embed_get_and_head_allow_same_origin_frame_and_render_html(self):
        for method in ('GET', 'HEAD'):
            with self.subTest(method=method):
                code, body, response = self.req(method, self.url + '?embed=1')
                self.assertEqual(code, 200)
                self.assertEqual(response.getheader('Content-Security-Policy'), srv.CSP_EMBED)
                self.assertTrue(response.getheader('Content-Type').startswith('text/html'))
                self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
                if method == 'GET':
                    self.assertIn('<h1 id="作者记录">作者记录</h1>', body)
                    self.assertIn('<p>正文非空', body)
                else:
                    self.assertEqual(body, '')

    def test_standalone_and_non_markdown_resources_keep_frame_denial(self):
        (self.h / '图.png').write_bytes(b'png')
        for url in (self.url, '/f/tower/' + quote('图.png') + '?embed=1'):
            with self.subTest(url=url):
                self.assertIn("frame-ancestors 'none'", self.req('GET', url)[2].getheader('Content-Security-Policy'))

    def test_embed_does_not_bypass_roots_or_path_validation(self):
        outside = self.tmp / 'kehu'
        outside.mkdir(exist_ok=True)
        (outside / '普通笔记.md').write_text('非 handoff', encoding='utf-8')
        for url in ('/f/kehu/' + quote('普通笔记.md') + '?embed=1', '/f/tower/../' + quote('作者记录.md') + '?embed=1'):
            with self.subTest(url=url):
                self.assertEqual(self.req('GET', url)[0], 404)

    def test_markdown_get_marks_seen_but_head_and_images_do_not(self):
        key = 'tower/' + self.md.name
        self.assertNotIn(key, seen.load())
        self.assertEqual(self.req('HEAD', self.url + '?embed=1')[0], 200)
        self.assertNotIn(key, seen.load())
        self.assertEqual(self.req('GET', self.url + '?embed=1')[0], 200)
        self.assertFalse(seen.unread(key, self.md.stat().st_mtime, seen.load()))
        (self.h / '图片.png').write_bytes(b'png')
        self.req('GET', '/f/tower/' + quote('图片.png') + '?embed=1')
        self.assertNotIn('tower/图片.png', seen.load())
