"""mirror_routes_get.py — mirror_server.Handler 的 GET 路由处理方法（mixin）：每个 `_g_*` 对应 mirror_route_table 里的一条路由，
签名统一 (path, tok)，tok 是 do_GET 已算好的 CSRF token。要被测试整体替换名字的模块（issues、mirror_perf）
的处理方法留在 mirror_server.py，不在这里。路由表与分发顺序见 mirror_route_table。"""
import json, os, re
from urllib.parse import parse_qs, unquote, urlsplit

from tower_app.features.web.core import fail_log, mirror_plugins, small_img, ui_prefs
from tower_app.plugin_api import Request
import tower_app.features.web.chat.mirror_chat_img as chat_img
import tower_app.features.web.chat.mirror_widget as mirror_widget
import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.core.mirror_mdpage as mdpage
import tower_app.features.web.home.stage_bar as stage_bar
import tower_app.features.sessions.launch.mirror_new_session as new_session
import tower_app.features.sessions.launch.mirror_open_apps as open_apps
import tower_app.features.web.core.mirror_ui_ai_tools as ai_tools
import tower_app.features.web.core.small_model as small_model
import tower_app.features.sessions.launch.mirror_open_with as open_with
import tower_app.features.web.home.mirror_palette as mirror_palette
import tower_app.features.web.core.mirror_pwa as mirror_pwa
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_plugins_list as plugins_list
import tower_app.features.web.core.mirror_timing as timing
import tower_app.features.web.core.mirror_ui_reload as reload_ui
import tower_app.features.web.core.mirror_update_notice as update_notice
import tower_app.features.web.core.mirror_wait as wait
import tower_app.features.web.core.mirror_themes as mirror_themes
import tower_app.features.web.core.page_assets as page_assets
from tower_app.features.web.core.mirror_csp import CSP, CSP_BOARD, CSP_EMBED, TEXT
from tower_app.features.web.core.mirror_session_id import SESSION_RE

JSON = "application/json"


def _size(s):
    """图标尺寸参数 -> int（空/非数字当 64）；Unicode 数字（²、٦٤ 之类）isdigit 为真但 int() 会抛，一律当不存在 -> 0（路由回 404）。"""
    return 64 if not s.isdigit() else int(s) if s.isascii() else 0


class GetRoutes:
    def _g_new_session(self, path, tok): return new_session.get(self, path)
    def _g_nav(self, path, tok): return self.reply(200, json.dumps(mirror_nav.nav_data()), JSON)

    def _g_directory(self, path, tok):
        rows = [{"pane": row["id"], "sid": row["sid"], "name": row.get("name") or "", "agent": row.get("agent") or ""} for _, group in sess.sessions() or [] for row in group if row.get("sid")]
        return self.reply(200, json.dumps({"view": {"session": None, "candidates": rows}}), JSON)

    def _g_open_apps(self, path, tok): return self.reply(200, json.dumps({"apps": open_apps.public()}, ensure_ascii=False), JSON)

    def _g_open_config(self, path, tok): return self.reply(200, json.dumps(open_with.public(), ensure_ascii=False), JSON)
    def _g_ai_tools(self, path, tok): return self.reply(200, ai_tools.listing(parse_qs(urlsplit(self.path).query).get("fresh") == ["1"]), JSON)
    def _g_small_model(self, path, tok): return self.reply(200, json.dumps(small_model.public(), ensure_ascii=False), JSON)

    def _g_open_file_icon(self, path, tok):  # /open-file-icon/<后缀>.png?s=64：WPS 包里的文档图标，没有就 404（前端显示后缀小标）
        m = re.fullmatch(r"/open-file-icon/([a-z0-9]{1,10})\.png", path)
        s = parse_qs(urlsplit(self.path).query).get("s", ["64"])[0]
        png = open_apps.file_icon(m[1], _size(s)) if m and _size(s) else None
        if png is None:
            return self.reply(404, "not found", TEXT)
        return self.reply(200, png, "image/png", extra=[("Cache-Control", "private, max-age=86400")])

    def _g_open_app_icon(self, path, tok):  # /open-app-icon/<id>.png?s=64：取自 .app 包，id 只认白名单
        m = re.fullmatch(r"/open-app-icon/([a-z0-9]{1,20})\.png", path)
        s = parse_qs(urlsplit(self.path).query).get("s", ["64"])[0]
        png = open_apps.icon(m[1], _size(s)) if m and _size(s) else None
        if png is None:
            return self.reply(404, "not found", TEXT)
        return self.reply(200, png, "image/png", extra=[("Cache-Control", "private, max-age=86400")])

    def _g_version(self, path, tok):
        return self.reply(200, json.dumps({"version": reload_ui.VERSION, "css_version": reload_ui.CSS_VERSION, "rev": update_notice.REV}), JSON)

    def _g_css(self, path, tok):
        return self.reply(200, reload_ui.current_css(), "text/css; charset=utf-8")

    def _g_changelog(self, path, tok):
        since = parse_qs(urlsplit(self.path).query).get("since", [""])[0]
        return self.reply(200, json.dumps(update_notice.changelog_since(since), ensure_ascii=False), JSON)
    def _g_ui_prefs(self, path, tok):
        n = parse_qs(urlsplit(self.path).query).get("since", ["0"])[0]
        return self.reply(200, json.dumps(ui_prefs.since(int(n) if re.fullmatch(r"[0-9]{1,16}", n) else 0), ensure_ascii=False), JSON)

    def _g_sess_home(self, path, tok):
        go = parse_qs(urlsplit(self.path).query).get("go", [""])[0]
        if go and (target := mirror_plugins.ask("home.go_redirect", go, default="", safe=True)):
            return self.reply(302, b"", TEXT, extra=(("Location", target),))
        return self.reply(200, sess.page(None, tok), csp=CSP_BOARD)

    def _g_session(self, path, tok): return self._get_session(path, tok)

    def _g_home(self, path, tok):
        return self.reply(302, "", TEXT, [("Location", "/s")])  # 首页就是会话列表；看板页已下线，旧地址 /b 也到这里

    def _g_plugin(self, path, tok):
        return self._plugin("GET", path, tok)

    def _g_plugins(self, path, tok): return self.reply(302, "", TEXT, [("Location", "/s#plugins")])  # 插件在设置里管
    def _g_plugins_m(self, path, tok): return self.reply(200, mirror_plugins.listing(tok, plugins_list.body()), JSON)

    def _plugin(self, method, path, tok="", data=None):
        plugin, route = mirror_plugins.route(method, path)
        try:
            if route.raw:
                return mirror_plugins.run(plugin, route.call, self, path, data if method == "POST" else tok)
            got = mirror_plugins.run(plugin, route.call, Request(path, parse_qs(urlsplit(self.path).query), tok, data, self.path))
            status, body, kind, extra = got.status, got.body, got.type, got.headers
        except (BrokenPipeError, ConnectionResetError):  # 对方先断开了，没人可回
            raise
        except Exception:  # noqa: BLE001 run 已记；别的页面照常
            return self.reply(500, f"「{plugin.name}」出错了，其他功能不受影响。原因见「设置 → 插件」。", TEXT)
        return self.reply(status, body, kind, extra=extra, csp=CSP_BOARD)


    def _g_page_asset(self, path, tok):
        if path.startswith("/_a/w/"):
            return mirror_widget.reply(self, path)
        return page_assets.reply(self, path)

    def _g_pwa(self, path, tok):
        ctype, data = mirror_pwa.FILES[path]
        return self.reply(200, data, ctype, extra=[("Cache-Control", "public, max-age=86400")])

    def _g_side(self, path, tok):  # 停在列表页时左栏的长轮询；会话页的左栏跟着 /s/<pane>/m 一起下发
        secs, since = wait.params(self.path)
        wait.hold("side", since, secs, sess.side_token)
        data = sess.side_feed()
        return self.reply(200, json.dumps(data), JSON, csp=CSP_BOARD) if data else self.reply(503, "herdr 不可用", TEXT)

    def _g_waitlist(self, path, tok):  # 全页「待你指示」圆钮轮询（只算这一块）；算不出回 503，前端保留上次数据
        try:
            data = sess.waitlist_data()
        except Exception:
            fail_log.note()
            return self.reply(503, "待你指示暂不可用", TEXT)
        return self.reply(200, json.dumps(data), JSON)

    def _g_palette(self, path, tok):
        rows = mirror_palette.feed()
        return self.reply(200, json.dumps(rows), JSON) if rows is not None else self.reply(503, "herdr 不可用", TEXT)

    def _g_timing(self, path, tok):  # 浏览器报回切换耗时，只记日志
        timing.client(parse_qs(urlsplit(self.path).query), self.client_address[0])
        return self.reply(204, b"", TEXT)

    def _g_chat_img(self, path, tok):  # /i/<栏目>/<相对路径>：气泡里白名单目录的本地图片，按同一套白名单校验重定位再读字节
        return self.reply(*chat_img.get(path, small_img.wanted(urlsplit(self.path).query)))

    def _g_themes(self, path, tok):
        return self.reply(200, json.dumps(mirror_themes.listing(tok), ensure_ascii=False), JSON)

    def _g_theme_file(self, path, tok):
        has_v = "v" in parse_qs(urlsplit(self.path).query)
        m = re.fullmatch(r"/themes/snippets/([^/]+)\.css", path)
        if m:
            return mirror_themes.reply_css(self, mirror_themes.get_snippet_css(unquote(m.group(1))), has_v)
        m = re.fullmatch(r"/themes/([^/]+)/(.+)", path)
        if not m:
            return self.reply(404, "not found", TEXT)
        tid, rel = unquote(m.group(1)), unquote(m.group(2))
        if rel == "theme.css":
            return mirror_themes.reply_css(self, mirror_themes.get_theme_css(tid), has_v)
        return mirror_themes.reply_asset(self, mirror_themes.get_theme_asset(tid, rel), has_v)

    def _g_file(self, path, tok):
        """/f/<栏目>/<文件>（只读文件查看；讲解页增强与 /f/pinned/ 由插件提供）；认不出就 404。"""
        m = re.match(r"^/f/([^/]+)/(.+)$", path)
        if not m:
            return self.reply(404, "not found", TEXT)
        col, rel = m.group(1), unquote(m.group(2))
        embed = "embed" in parse_qs(urlsplit(self.path).query)  # 阅读视图 iframe 带 ?embed=1，放开 frame-ancestors 'self'
        if col == "pinned":
            if mirror_plugins.ask("docs.pinned_file", self, rel, embed, safe=True) is None:
                return self.reply(404, "not found", TEXT, extra=[("Cache-Control", "no-store")])
            return None
        real = docs.locate(col, rel)
        if real is None:
            return self.reply(404, "not found", TEXT)
        with open(real, "rb") as f:
            data = f.read()
        ext = os.path.splitext(real)[1].lower()
        ctype = docs.TYPES[ext]
        if ext == ".md":
            if stage_bar.is_page(real) and mirror_plugins.ask("docs.reader_url", "x", safe=True):
                data, ctype = mdpage.render(data), docs.TYPES[".html"]
            elif embed or stage_bar.is_page(real):  # 普通 md 嵌入或讲解页关闭时走禁用原始 HTML 的安全渲染
                data, ctype = mdpage.render(data, allow_html=False), docs.TYPES[".html"]
        enhanced = mirror_plugins.ask(
            "docs.file_enhance", self, col, rel, real, data, ctype, embed,
            lambda p: sess.chat_url(p, sess.sessions()), safe=True,
        )
        if enhanced is not None:
            out_data, out_ctype, out_csp = enhanced
            return self.reply(200, out_data, out_ctype, csp=out_csp or (CSP_EMBED if embed else CSP))
        if ctype.startswith("text/html") or ext == ".md":
            return self.reply(200, data, ctype, csp=CSP_EMBED if embed else CSP)
        self.reply(200, data, ctype)
