"""mirror_routes_post.py — mirror_server.Handler 的 POST 路由处理方法（mixin）：每个 `_p_*` 对应 mirror_route_table 里的一条路由，
签名统一 (path, arg)，arg 是路由正则的 match（没有就是 None）。Host 白名单 -> Origin -> CSRF token 的入口防护仍在 Handler.do_POST，
到这里都已过关；`/s/<pane>/动作` 的处理在 mirror_routes_s._post_s。issues 的 POST 留在 mirror_server.py（测试要整体替换它）。"""
import json
from urllib.parse import unquote

import tower_app.features.sessions.launch.mirror_new_session as new_session
import tower_app.features.sessions.launch.mirror_open as mirror_open
import tower_app.features.web.core.small_model as small_model
import tower_app.features.web.chat.mirror_table_export as table_export
import tower_app.features.sessions.launch.mirror_open_with as open_with
import tower_app.features.sessions.launch.mirror_open_workspace as open_ws
import tower_app.features.web.core.mirror_remote as remote
from tower_app.features.web.core import mirror_features as features, mirror_plugins, mirror_themes, session_meta, ui_prefs
from tower_app.features.web.core.mirror_csp import TEXT

JSON = "application/json"


class PostRoutes:
    def _p_new_session(self, path, m): return new_session.post(self, path)
    def _p_session_tag(self, path, m): return self.reply(*session_meta.post_tag(self._json(session_meta.BODY_MAX)), JSON)
    def _p_session_meta(self, path, m): return self.reply(*session_meta.post_meta(self._json(session_meta.BODY_MAX)), JSON)
    def _p_s_plugin(self, path, arg):
        pane_id, hook = arg
        return mirror_plugins.ask(hook, self, pane_id)
    def _p_sessions_plugin(self, path, hook):
        return mirror_plugins.ask(hook, self, path)
    def _p_pin(self, path, m): return self._pin()
    def _p_pin_order(self, path, m): return self._pin_order()
    def _p_say(self, path, m): return self._post_s(m)

    def _p_open(self, path, m): return self.reply(*mirror_open.handle(self._json(1024)), TEXT)  # 在 Mac 上打开：会话 / 讲解页 / 资料文件夹 / 网页版，见 mirror_open

    def _p_plugin(self, path, m):
        route = mirror_plugins.route("POST", path)[1]
        if route.raw:
            data = None
        elif (self.headers.get("Content-Length") or "0").strip() == "0":
            data = {}  # 只是点一下，没带内容
        else:
            data = self._json(route.max)
        return self._plugin("POST", path, data=data)
    def _p_plugins(self, path, m): return self.reply(*mirror_plugins.post(self._json(256)), JSON)
    def _p_ui_prefs(self, path, m):
        code, body = ui_prefs.post(self._json(ui_prefs.BODY_MAX))
        return self.reply(code, json.dumps(body, ensure_ascii=False), JSON)
    def _p_theme_snippets(self, path, m):
        d = self._json(512)
        if not isinstance(d, dict):
            return self.reply(400, json.dumps({"error": "body 必须是 JSON 对象"}, ensure_ascii=False), JSON)
        code, body = mirror_themes.save_snippet_state(d.get("name"), d.get("enabled"))
        return self.reply(code, json.dumps(body, ensure_ascii=False), JSON)

    def _p_open_config(self, path, m):  # 设置页「打开方式」整份保存，校验见 mirror_open_with
        d = self._json(16384)
        code, body = open_with.post(d) if d is not None else (400, "body 必须是 JSON")
        return self.reply(code, body, JSON if code == 200 else TEXT)

    def _p_small_model(self, path, m):  # 设置页「小模型」保存，校验见 small_model
        d = self._json(8192)
        code, body = small_model.post(d) if d is not None else (400, "body 必须是 JSON")
        return self.reply(code, body, JSON if code == 200 else TEXT)

    def _table_is_local(self):
        try:
            server_ip = self.connection.getsockname()[0]
        except OSError:
            server_ip = ""
        return table_export.is_local_client(self.client_address[0], self.headers, server_ip=server_ip)

    def _p_table_export(self, path, m):
        d = self._json(table_export.BODY_MAX)
        is_local = self._table_is_local()
        code, body = table_export.export_csv(d, is_local) if d is not None else (400, json.dumps({"ok": False, "error": "body 必须是 JSON"}, ensure_ascii=False))
        return self.reply(code, body, JSON)

    def _p_table_reveal(self, path, m):
        d = self._json(512)
        is_local = self._table_is_local()
        code, body = table_export.reveal_csv(d, is_local=is_local) if d is not None else (400, "body 必须是 JSON")
        return self.reply(code, body, TEXT)

    def _p_open_worktree(self, path, m):  # 会话的工作目录 -> 本机 Lite；cwd 由服务端按 pane 取，见 mirror_open_workspace
        d = self._json(1024)
        pane = self._pane(d.get("pane")) if isinstance(d, dict) and isinstance(d.get("pane"), str) else None
        return self.reply(*open_ws.handle(d, pane), TEXT)


    def _p_forward(self, path, m):  # /focus 跳到会话；停放状态查询的 POST 落到这里回 404
        body = self._body()
        if body is None:
            return self.reply(400, "bad request", TEXT)
        code, text = remote.forward(path, body)
        self.reply(code, text, TEXT)
