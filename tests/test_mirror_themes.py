"""外观主题与自定义样式片段机制的完整单测：目录优先级、免重启刷新、安全拦截、软链/穿越防护、缓存、?theme=default 急救。"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.web.core.mirror_themes as themes
import tower_app.features.web.core.mirror_ui_themes as ui_themes


def _mk_theme(base, tid, meta, css="html{--bg:#fff}"):
    d = base / tid
    d.mkdir(parents=True, exist_ok=True)
    if meta is not None:
        (d / "theme.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    if css is not None:
        (d / "theme.css").write_text(css, encoding="utf-8")
    return d


class FakeHandler:
    def __init__(self, headers=None):
        self.headers = headers or {}
        self.resp = None

    def reply(self, code, data, ctype="text/plain", extra=(), csp="", inject_ui=True):
        self.resp = (code, data, ctype, dict(extra), csp, inject_ui)
        return self.resp


class MirrorThemesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tower-themes-test-"))
        self.builtin = self.tmp / "builtin"
        self.user = self.tmp / "user"
        self.snips = self.user / "snippets"
        self.builtin.mkdir()
        self.user.mkdir()
        self.snips.mkdir()
        self.env = mock.patch.dict(os.environ, {
            "TOWER_BUILTIN_THEMES_DIR": str(self.builtin),
            "TOWER_THEMES_DIR": str(self.user),
            "TOWER_SNIPPETS_DIR": str(self.snips),
        })
        self.env.start()
        themes.reset_cache()

    def tearDown(self):
        self.env.stop()
        themes.reset_cache()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_priority_and_broken_user_override_does_not_fallback(self):
        _mk_theme(self.builtin, "nord", {"name": "自带 Nord", "author": "Tower"}, "html{--bg:#111}")
        _mk_theme(self.user, "nord", {"name": "我的 Nord", "author": "Me"}, "html{--bg:#222}")
        _mk_theme(self.builtin, "solar", {"name": "Solar"}, "html{--bg:#fdf6e3}")
        good, bad = themes.scan()
        by_id = {t["id"]: t for t in good}
        self.assertEqual(by_id["nord"]["name"], "我的 Nord")
        self.assertTrue(by_id["nord"]["own"])
        self.assertFalse(by_id["solar"]["own"])
        self.assertEqual(bad, [])

        # 用户覆盖版写坏后，不悄悄回退到自带版，直接报在 bad 里
        (self.user / "nord" / "theme.css").write_text('@import url("https://evil.test/x.css");', encoding="utf-8")
        good, bad = themes.scan()
        self.assertNotIn("nord", {t["id"] for t in good})
        self.assertEqual(bad[0]["id"], "nord")
        self.assertIn("@import", bad[0]["reason"])
        self.assertIsNone(themes.get_theme("nord"))

    def test_hot_reload_without_restart_and_deleted_theme_fallback(self):
        d = _mk_theme(self.user, "fresh", {"name": "Fresh"}, "html{--bg:#111}")
        etag1, raw1, _ = themes.get_theme_css("fresh")
        self.assertIn(b"#111", raw1)

        # 修改文件，保证 mtime 或 size 变化
        time.sleep(0.01)
        (d / "theme.css").write_text("html{--bg:#234567}", encoding="utf-8")
        etag2, raw2, _ = themes.get_theme_css("fresh")
        self.assertNotEqual(etag1, etag2)
        self.assertIn(b"#234567", raw2)

        # 删掉主题文件夹：服务不报错，inject_links 自动退回默认外观
        shutil.rmtree(d)
        self.assertIsNone(themes.get_theme("fresh"))
        html = f"<html><head>{ui_themes.HEAD}</head><body></body></html>"
        out = ui_themes.inject_links(html, "/s", {"Cookie": "tn_theme=fresh"})
        self.assertNotIn("/themes/fresh/", out)

    def test_security_blocks_address_taken_from_variable(self):
        for css in ('a{--x:"https://evil.test/p.png";background:image-set(var(--x) 1x)}',
                    'a{--x:"//evil.test/p";background:-webkit-image-set(var(--x) 1x)}',
                    'a{background:image-set(env(x, "https://evil.test/p") 1x)}',
                    'a{background:image-set(attr(data-u) 1x)}',
                    'a{background:src(var(--x))}'):
            self.assertFalse(themes.check_css(css)[0], css)
        for css in ('a{background:image-set(linear-gradient(var(--a),var(--b)) 1x)}',
                    'a{background:image-set("bg.png" type("image/png") 1x)}',
                    'a{color:var(--x)}'):
            ok, why = themes.check_css(css)
            self.assertTrue(ok or 'image/png' in why, (css, why))

    def test_security_blocks_scripts_imports_and_external_urls(self):
        svg_xss = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>").decode()
        cases = [
            ("</style><script>alert(1)</script>", "</style>"),
            ("body{color:red}</ style>", "</style>"),
            ("body{color:red}<script>x</script>", "<script>"),
            (r"body{content:'ok'}\3c /style>", "闭合"),
            ('@import "https://evil.example/a.css";', "@import"),
            ('@import url("other.css");', "@import"),
            (r'@\69 mport "a.css";', "@import"),
            ('body{background:url("https://evil.example/track.png")}', "外站"),
            ('body{background:url(http://evil.example/a.png)}', "外站"),
            ('body{background:url(//evil.example/a.png)}', "外站"),
            ('body{background:url(javascript:alert(1))}', "危险地址"),
            ('body{background:url(data:text/html,<h1>x</h1>)}', "data URI"),
            (f'body{{background:url("data:image/svg+xml;base64,{svg_xss}")}}', "SVG"),
            ('body{background:url("data:image/svg+xml,<svg onload=alert(1)/>")}', "SVG"),
            ('body{width:expression(alert(1))}', "expression"),
            ('body{behavior:url(x.htc)}', "expression"),
            ('body{background:url("../secret.png")}', "越界"),
            ('body{background:url("/etc/passwd.png")}', "越界"),
            ('body{background:url("%2e%2e/secret.png")}', "越界"),
            # 词法绕过与变体（问题 5）
            ('a{content:"/*"} b{background:url("https://evil.example/a.png")}', "外站"),
            ('a{content:"/*"} @import "https://evil.example/a.css";', "@import"),
            ('a{background:image-set("https://evil.example/a.png" 1x)}', "外站"),
            ('a{background:-webkit-image-set("https://evil.example/a.png" 1x)}', "外站"),
            ('a{background:image-\\73 et("https://evil.example/a.png" 1x)}', "外站"),
            ('a{background:url("https://evil.example/unclosed.png', "外站"),
            ('a{background:url(https://evil.example/unclosed.png', "外站"),
            ('a{background:url("\\1 //evil.example/a.png")}', "控制字符"),
            ('a{background:url("ht\\09tp://evil.example/a.png")}', "控制字符"),
            ('a{background:u\\72 l("https://evil.example/a.png")}', "外站"),
            ('a{background:url("http\\3a //evil.example/a.png")}', "外站"),
            ('a{background:src("https://evil.example/a.woff2")}', "外站"),
            ('a{background:url("other.css")}', "资源"),
        ]
        for css, expect in cases:
            with self.subTest(css=css):
                ok, reason = themes.check_css(css)
                self.assertFalse(ok, f"应当拦截: {css}")
                self.assertIn(expect, reason)

        # 合法相对路径、image-set 相对路径、假注释字符串后接合法路径与安全 SVG data URI 应放行
        safe_css = (
            '/* 注释里的 @import http://evil 不影响 */'
            'a{content:"/*"} '
            'html{background:url("bg.svg");font-family:MyFont}'
            'div{background-image:image-set("bg.png" 1x, "bg2.webp" 2x)}'
            '@font-face{font-family:MyFont;src:url("fonts/a.woff2")}'
            'div{background:url("data:image/svg+xml,%3Csvg%20xmlns%3D%27http://www.w3.org/2000/svg%27%3E%3C/svg%3E")}'
        )
        ok, reason = themes.check_css(safe_css)
        self.assertTrue(ok, reason)

    def test_bad_surrogate_in_theme_json_only_disables_that_theme(self):
        """问题 4：主题名等字段含孤立代理项（如 x\\ud800）不得弄崩 /themes、首页或 ?theme=default。"""
        _mk_theme(self.builtin, "good", {"name": "正常主题"}, "html{--bg:#fff}")
        d = self.user / "surrogate"
        d.mkdir(parents=True, exist_ok=True)
        (d / "theme.json").write_text('{"name":"x\\ud800","author":"a"}', encoding="utf-8")
        (d / "theme.css").write_text("html{--bg:#000}", encoding="utf-8")

        d2 = self.user / "surrogate-author"
        d2.mkdir(parents=True, exist_ok=True)
        (d2 / "theme.json").write_text('{"name":"ok","author":"x\\ud800"}', encoding="utf-8")
        (d2 / "theme.css").write_text("html{--bg:#000}", encoding="utf-8")

        good, bad = themes.scan()
        self.assertEqual([t["id"] for t in good], ["good"])
        self.assertEqual({b["id"] for b in bad}, {"surrogate", "surrogate-author"})

        # /themes 清单、初始卡片 HTML、页面 inject_links 和急救地址全部可正常 UTF-8 编码
        payload = json.dumps(themes.listing(csrf="tok"), ensure_ascii=False)
        payload.encode("utf-8")
        cards = ui_themes._initial_cards()
        cards.encode("utf-8")
        html = f"<html><head>{ui_themes.HEAD}</head><body>{cards}</body></html>"
        ui_themes.inject_links(html, "/s", {"Cookie": "tn_theme=surrogate"}).encode("utf-8")
        safe = ui_themes.inject_links(html, "/s?theme=default", {"Cookie": "tn_theme=surrogate"})
        safe.encode("utf-8")
        self.assertNotIn("<link", safe)

    def test_inject_links_places_links_before_head_script_and_long_name_truncates(self):
        """问题 6 & 7：服务端 <link> 插在 <script id="mirror-themes"> 之前，卡片支持截断与 title 全名。"""
        long_name = "SuperLongUnbrokenEnglishThemeNameForTestingTruncation123456"
        _mk_theme(self.builtin, "longname", {"name": long_name, "background": True}, "html{--bg:#fff}")
        html = f"<html><head>{ui_themes.HEAD}</head><body></body></html>"
        out = ui_themes.inject_links(html, "/s", {"Cookie": "tn_theme=longname"})
        self.assertLess(out.index('id="tn-theme-css"'), out.index('id="mirror-themes"'))
        self.assertIn('data-theme-bg="both"', out)
        cards = ui_themes._initial_cards()
        self.assertIn(f'title="{long_name}"', cards)
        self.assertIn("text-overflow:ellipsis", ui_themes.PANEL_CSS)
        self.assertIn("white-space:nowrap", ui_themes.PANEL_CSS)
        # 首屏不自动拉 /themes（只有点设置或 #settings 才拉）
        self.assertNotIn("if(document.getElementById('tnThemeGrid'))load()", ui_themes.PANEL_JS)

    def test_security_blocks_path_traversal_and_symlink_escape(self):
        outside = self.tmp / "secret.png"
        outside.write_bytes(b"SECRET")
        outside_css = self.tmp / "outside.css"
        outside_css.write_text("html{--bg:red}", encoding="utf-8")

        d = _mk_theme(self.user, "t1", {"name": "T1"}, 'html{background:url("ok.svg")}')
        (d / "ok.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        (d / "bad.svg").write_text("<svg><script>alert(1)</script></svg>", encoding="utf-8")
        os.symlink(outside, d / "link.png")

        # 正常文件可读，SVG 返回 sandbox CSP
        res = themes.get_theme_asset("t1", "ok.svg")
        self.assertIsNotNone(res[0])
        h = FakeHandler()
        themes.reply_asset(h, res, has_version=True)
        self.assertEqual(h.resp[0], 200)
        self.assertEqual(h.resp[4], "sandbox")

        # 含脚本的 SVG 被拦
        res_bad_svg = themes.get_theme_asset("t1", "bad.svg")
        self.assertIsNone(res_bad_svg[0])
        self.assertEqual(res_bad_svg[1], 403)

        # ../ 和 %2e%2e 穿越、以及软链逃逸一律拒绝
        for bad_path in ("../secret.png", "%2e%2e/secret.png", "link.png", "theme.json", "theme.css"):
            with self.subTest(path=bad_path):
                r = themes.get_theme_asset("t1", bad_path)
                self.assertIsNone(r[0])

        # 软链 theme.css 指向外部也拦截
        d2 = self.user / "t2"
        d2.mkdir()
        (d2 / "theme.json").write_text('{"name":"T2"}', encoding="utf-8")
        os.symlink(outside_css, d2 / "theme.css")
        self.assertIsNone(themes.get_theme("t2"))
        self.assertEqual(themes.get_theme_css("t2")[1], 404)

    def test_snippets_toggle_and_security(self):
        (self.snips / "compact.css").write_text("body{--r:4px}", encoding="utf-8")
        (self.snips / "evil.css").write_text('@import "https://x.test/a.css";', encoding="utf-8")
        outside = self.tmp / "out.css"
        outside.write_text("body{color:red}", encoding="utf-8")
        os.symlink(outside, self.snips / "escape.css")

        good, bad = themes.scan_snippets()
        self.assertEqual([s["name"] for s in good], ["compact"])
        self.assertFalse(good[0]["enabled"])
        self.assertEqual({b["name"] for b in bad}, {"evil", "escape"})

        # 开启 compact
        code, payload = themes.save_snippet_state("compact", True)
        self.assertEqual(code, 200)
        self.assertTrue(payload["snippets"][0]["enabled"])

        # 试图开启被拦截的 evil 返回 403
        code, _ = themes.save_snippet_state("evil", True)
        self.assertEqual(code, 403)

        # inject_links 注入启用的片段，但在 ?theme=default 时全部跳过
        html = f"<html><head>{ui_themes.HEAD}</head><body></body></html>"
        out = ui_themes.inject_links(html, "/s", {})
        self.assertIn("/themes/snippets/compact.css?v=", out)
        safe_out = ui_themes.inject_links(html, "/s?theme=default", {"Cookie": "tn_theme=nord"})
        self.assertNotIn("<link", safe_out)

    def test_caching_headers_and_304(self):
        _mk_theme(self.user, "cached", {"name": "Cached"}, "html{--bg:#123456}")
        res = themes.get_theme_css("cached")
        etag = res[0]
        h1 = FakeHandler({"Accept-Encoding": "gzip"})
        themes.reply_css(h1, res, has_version=True)
        self.assertEqual(h1.resp[0], 200)
        self.assertIn("immutable", h1.resp[3]["Cache-Control"])
        self.assertEqual(h1.resp[3]["Content-Encoding"], "gzip")

        h2 = FakeHandler({"If-None-Match": f'"{etag}"'})
        themes.reply_css(h2, res, has_version=True)
        self.assertEqual(h2.resp[0], 304)

    def test_example_theme_is_valid(self):
        example_root = Path(__file__).resolve().parents[1] / "docs" / "theme-example"
        with mock.patch.dict(os.environ, {"TOWER_BUILTIN_THEMES_DIR": str(example_root)}):
            themes.reset_cache()
            meta = themes.get_theme("paper")
            self.assertIsNotNone(meta)
            self.assertEqual(meta["name"], "暖纸 Paper")

    def test_builtin_themes_all_load_and_assets_are_safe(self):
        real_builtin = Path(__file__).resolve().parents[1] / "tower_themes"
        with mock.patch.dict(os.environ, {"TOWER_BUILTIN_THEMES_DIR": str(real_builtin)}):
            themes.reset_cache()
            good, bad = themes.scan()
            self.assertEqual(bad, [])
            by_id = {t["id"]: t for t in good}
            self.assertEqual(set(by_id), {"opus", "starry", "tivano", "breeze", "aura", "aura-soft"})
            self.assertEqual(by_id["opus"]["background"], "both")
            self.assertEqual(by_id["starry"]["background"], "dark")
            self.assertEqual(by_id["tivano"]["background"], "both")
            self.assertEqual(by_id["aura"]["background"], "")
            for tid, asset in (("opus", "night.svg"), ("opus", "dawn.svg"), ("starry", "sky.svg"), ("tivano", "light.svg"), ("tivano", "dark.svg")):
                etag, raw, ctype, is_svg = themes.get_theme_asset(tid, asset)
                self.assertIsNotNone(etag)
                self.assertEqual(ctype, "image/svg+xml")
                self.assertTrue(is_svg)
                self.assertIn(b"<svg", raw)
            # 问题 1 & 8：观星台、星空、Tivano 通过 base="aura" 自带 Aura 默认基底配色
            for tid in ("opus", "starry", "tivano"):
                self.assertEqual(by_id[tid]["base"], "aura")
                html_in = f"<html><head>{ui_themes.HEAD}</head><body></body></html>"
                out = ui_themes.inject_links(html_in, "/s", {"Cookie": f"tn_theme={tid}"})
                self.assertIn('/themes/aura/theme.css?v=', out)
                self.assertIn(f'/themes/{tid}/theme.css?v=', out)
                # 若旧用户显式选过 tn_theme_pal=default，则不叠 Aura
                out_def = ui_themes.inject_links(html_in, "/s", {"Cookie": f"tn_theme={tid}; tn_theme_pal=default"})
                self.assertNotIn('/themes/aura/theme.css', out_def)
                self.assertIn(f'/themes/{tid}/theme.css?v=', out_def)

    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_client_safe_mode_migration_and_no_flash_swap(self):
        script = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');

function runEnv(search, initialStore, opts) {
  opts = opts || {};
  const failLoad = opts.failLoad || '';
  const store = { ...initialStore };
  const cookies = [];
  const headChildren = (opts.ssrLinks || []).map((l) => ({
    tagName: 'LINK',
    id: l.id || '',
    href: l.href || '',
    dataset: { ...(l.dataset || {}) },
    getAttribute(k) { return k === 'href' ? this.href : null; },
    addEventListener() {},
    remove() {
      const i = headChildren.indexOf(this);
      if (i >= 0) headChildren.splice(i, 1);
    },
  }));
  const written = [];
  let appendCount = 0;
  const root = { dataset: {}, style: {} };
  const doc = {
    documentElement: root,
    readyState: opts.readyState || 'interactive',
    cookie: '',
    write: opts.allowWrite ? function(html) {
      written.push(html);
      const idM = /id="([^"]+)"/.exec(html);
      const tidM = /data-theme-id="([^"]+)"/.exec(html);
      const hrefM = /href="([^"]+)"/.exec(html);
      headChildren.push({
        tagName: 'LINK',
        id: idM ? idM[1] : '',
        href: hrefM ? hrefM[1] : '',
        dataset: { themeId: tidM ? tidM[1] : '' },
        getAttribute(k) { return k === 'href' ? this.href : null; },
        addEventListener() {},
        remove() {
          const i = headChildren.indexOf(this);
          if (i >= 0) headChildren.splice(i, 1);
        },
      });
    } : undefined,
    head: {
      appendChild(el) {
        appendCount += 1;
        headChildren.push(el);
        setTimeout(() => {
          if (failLoad && el.dataset.themeId === failLoad) el.onerror && el.onerror();
          else el.onload && el.onload();
        }, 5);
      },
    },
    createElement(tag) {
      return {
        tagName: tag.toUpperCase(),
        dataset: {},
        id: '',
        href: '',
        getAttribute(k) { return k === 'href' ? this.href : null; },
        addEventListener() {},
        remove() {
          const i = headChildren.indexOf(this);
          if (i >= 0) headChildren.splice(i, 1);
        },
      };
    },
    getElementById(id) { return headChildren.find((x) => x.id === id) || null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  Object.defineProperty(doc, 'cookie', {
    get() { return cookies.join('; '); },
    set(v) { cookies.push(v); },
  });
  const ctx = {
    document: doc,
    location: { search },
    URLSearchParams,
    Promise,
    setTimeout,
    localStorage: {
      getItem(k) { return k in store ? store[k] : null; },
      setItem(k, v) { store[k] = String(v); },
      removeItem(k) { delete store[k]; },
    },
    addEventListener() {},
  };
  ctx.window = ctx;
  vm.runInNewContext(HEAD_JS, ctx);
  return { ctx, store, cookies, headChildren, written, getAppendCount: () => appendCount, root };
}

(async () => {
  // 1. ?theme=default 急救模式：不覆写已保存的 localStorage，强制显示 default
  const r1 = runEnv('?theme=default', { 'tn-theme': 'broken' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r1.root.dataset.themeId, 'default');
  assert.equal(r1.store['tn-theme'], 'broken');
  assert.equal(r1.headChildren.length, 0);

  // 2. 旧设置迁移全组合（问题 1 & 8）
  // 2a. 只存了 tn-skin=opus（没选过配色）：data-skin=opus + data-palette=aura（自动叠 Aura）
  const r2a = runEnv('', { 'tn-skin': 'opus' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r2a.store['tn-theme'], 'opus');
  assert.equal('tn-theme-pal' in r2a.store, false);
  assert.equal(r2a.root.dataset.skin, 'opus');
  assert.equal(r2a.root.dataset.palette, 'aura');
  assert.ok(r2a.headChildren.some((el) => el.id === 'tn-theme-pal-css' && el.dataset.themeId === 'aura'));
  assert.ok(r2a.headChildren.some((el) => el.id === 'tn-theme-css' && el.dataset.themeId === 'opus'));

  // 2b. tn-skin=opus + tn-palette=aura：同样自动叠 Aura
  const r2b = runEnv('', { 'tn-skin': 'opus', 'tn-palette': 'aura' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r2b.store['tn-theme'], 'opus');
  assert.equal('tn-theme-pal' in r2b.store, false);
  assert.equal(r2b.root.dataset.palette, 'aura');

  // 2c. tn-skin=opus + tn-palette=default：保留 tn-theme-pal=default，不叠 Aura
  const r2c = runEnv('', { 'tn-skin': 'opus', 'tn-palette': 'default' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r2c.store['tn-theme'], 'opus');
  assert.equal(r2c.store['tn-theme-pal'], 'default');
  assert.equal(r2c.root.dataset.palette, 'default');
  assert.equal(r2c.headChildren.some((el) => el.id === 'tn-theme-pal-css'), false);

  // 2d. tn-skin=opus + tn-palette=breeze：保留 tn-theme-pal=breeze，切到 tivano 后清除并自动叠 Aura
  const r2d = runEnv('', { 'tn-skin': 'opus', 'tn-palette': 'breeze' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r2d.store['tn-theme'], 'opus');
  assert.equal(r2d.store['tn-theme-pal'], 'breeze');
  assert.equal(r2d.root.dataset.palette, 'breeze');
  await r2d.ctx.tnThemes.set('tivano');
  assert.equal(r2d.store['tn-theme'], 'tivano');
  assert.equal('tn-theme-pal' in r2d.store, false);
  assert.equal(r2d.root.dataset.palette, 'aura');
  assert.ok(r2d.headChildren.some((el) => el.id === 'tn-theme-pal-css' && el.dataset.themeId === 'aura'));

  // 3. 问题 3：theme.css 请求失败只临时回退默认，绝不改存储；清单说不存在也不改存储；回来后自动恢复
  const r3 = runEnv('', { 'tn-theme': 'gone' }, { failLoad: 'gone' });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r3.root.dataset.themeId, 'default');
  assert.equal(r3.store['tn-theme'], 'gone');
  // 清单里不存在：保持默认且存储仍是 gone
  r3.ctx.tnThemes.reconcile([{ id: 'opus', etag: 'e1', background: 'both' }]);
  assert.equal(r3.root.dataset.themeId, 'default');
  assert.equal(r3.store['tn-theme'], 'gone');
  // 主题文件夹放回来（不再失败）：自动恢复
  const r3b = runEnv('', { 'tn-theme': 'mytheme' });
  await new Promise((r) => setTimeout(r, 20));
  r3b.ctx.tnThemes.reconcile([{ id: 'opus', etag: 'e1', background: 'both' }]);
  assert.equal(r3b.root.dataset.themeId, 'default');
  assert.equal(r3b.store['tn-theme'], 'mytheme');
  r3b.ctx.tnThemes.reconcile([{ id: 'mytheme', etag: 'v2', background: 'both' }]);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r3b.root.dataset.themeId, 'mytheme');
  assert.equal(r3b.root.dataset.themeBg, 'both');

  // 4. 问题 6：服务端已给 <link id="tn-theme-css"> 和基底 <link id="tn-theme-pal-css"> 时，不再多插一份，且 data-theme-bg 立刻生效
  const r4 = runEnv('', { 'tn-theme': 'opus' }, {
    ssrLinks: [
      { id: 'tn-theme-pal-css', href: '/themes/aura/theme.css?v=au', dataset: { themeId: 'aura' } },
      { id: 'tn-theme-css', href: '/themes/opus/theme.css?v=abc', dataset: { themeId: 'opus', themeBg: 'both', themeBase: 'aura' } },
    ],
  });
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(r4.getAppendCount(), 0);
  assert.equal(r4.headChildren.length, 2);
  assert.equal(r4.root.dataset.themeBg, 'both');
  assert.equal(r4.root.dataset.palette, 'aura');

  // 5. 问题 7：升级后首次打开（服务端没给 <link>、readyState=loading）同步 document.write 阻塞渲染，不闪默认外观
  const r5 = runEnv('', { 'tn-skin': 'opus' }, { readyState: 'loading', allowWrite: true });
  assert.equal(r5.written.length, 2);
  assert.ok(r5.written[0].includes('/themes/aura/theme.css'));
  assert.ok(r5.written[1].includes('/themes/opus/theme.css'));
  assert.equal(r5.getAppendCount(), 0);
})();
"""
        proc = subprocess.run(
            ["node", "-e", f"const HEAD_JS = {json.dumps(ui_themes.HEAD_JS)};\n{script}"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
