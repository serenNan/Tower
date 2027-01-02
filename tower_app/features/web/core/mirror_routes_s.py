"""mirror_routes_s.py — mirror_server.Handler 里和「会话」相关的请求处理（mixin）：找 pane、长轮询挂起、subagent 页、置顶、截图、
POST /s/<pane>/{send,choose,stop,background,upload}。拆出来只为让 mirror_server.py 不超长，校验顺序（Host -> Origin -> CSRF）仍在 Handler.do_POST。"""
import json, re
from urllib.parse import parse_qs, quote, unquote, urlsplit

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.awaiting_done as awaiting_done
import tower_app.features.web.chat.mirror_act as mirror_act
import tower_app.features.web.chat.mirror_send_receipts as receipt
import tower_app.features.web.chat.mirror_background as mirror_background
import tower_app.features.web.chat.mirror_key as mirror_key
import tower_app.features.web.chat.mirror_model_switch as mirror_model_switch
import tower_app.features.web.chat.mirror_queue_take as queue_take
import tower_app.features.web.chat.mirror_agent_page as agent
import tower_app.features.web.core.mirror_approve as appr
import tower_app.features.web.chat.mirror_askq_send as askq_send
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.web.home.mirror_pins as mirror_pins
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.sessions.runtimes.mirror_rewind_adapters as rewind_adapters
import tower_app.features.web.chat.mirror_undo as mirror_undo
import tower_app.features.web.chat.mirror_upload as upload
import tower_app.features.web.core.mirror_wait as wait
import tower_app.features.sessions.closeout.mirror_close_target as close_target
from tower_app.features.web.core.mirror_csp import CSP_BOARD, TEXT
from tower_app.features.web.core.mirror_session_id import SESSION_RE, URL_RE
import tower_app.features.web.chat.mirror_tools_api as tools_api
import tower_app.features.web.chat.mirror_input_api as inp_api
import tower_app.features.web.chat.mirror_content_api as content_api
import tower_app.features.web.chat.mirror_screen as mirror_screen
from tower_app.features.web.core.mirror_csp import CSP_EMBED
from tower_app.features.web.core import small_img


class SessRoutes:
    def _pane(self, pid, force=False, stale_ok=False):
        """取这个 pane 的现况。force=True 绕开 2 秒发现缓存：切换前复核身份/忙闲必须看实时的。

        默认仍不带参数调 `sessions()`：既有桩（含 Bark/remote 路）把 `sessions` 换成无参 lambda/mock，传参就崩。
        """
        if force:
            try:
                groups = sess.sessions(force=True)
            except TypeError:
                groups = sess.sessions()
        elif stale_ok:
            try:
                groups = sess.sessions(stale_ok=True)
            except TypeError:
                groups = sess.sessions()
        else:
            groups = sess.sessions()
        return next((p for _, ps in groups or [] for p in ps if p["id"] == pid), None)

    def _before(self):
        b = parse_qs(urlsplit(self.path).query).get("before", [""])[0]
        return b if re.match(r"^[0-9a-f]{12}$", b) else None

    def _after(self):
        value = parse_qs(urlsplit(self.path).query).get("after", [""])[0]
        return value if re.fullmatch(r"[0-9a-f]{12}", value) else None

    def _hold(self, key, pane, aid=None):
        """长轮询：?wait=&since= 且 token 没变就挂住（见 mirror_wait）。"""
        secs, since = wait.params(self.path)
        if pane and secs:
            wait.hold(key, since, secs, lambda: wait.token(pane, "" if aid else wait.statuses(sess.sessions), aid))

    def _agent(self, pid, aid, feed):
        """subagent 只读页 / 它的 JSON；会话或 subagent 不存在 404。"""
        pane = self._pane(pid)
        self._hold((pid, aid), pane if feed else None, aid)
        out = (agent.feed(pane, aid, self._before()) if feed else agent.page(pane, aid)) if pane else None
        if out is None:
            return self.reply(404, "not found", TEXT)
        self.reply(200, json.dumps(out) if feed else out, "application/json" if feed else "text/html; charset=utf-8", csp=CSP_BOARD)

    def _pin(self):
        """POST /pins {pane, on}：只收这两个字段、pane 必须是眼下在世的会话；成功回新列表 HTML 和全部置顶。"""
        d = self._json(256)
        if not (isinstance(d, dict) and set(d) == {"pane", "on"} and isinstance(d["on"], bool) and isinstance(d["pane"], str)
                and re.fullmatch(SESSION_RE, d["pane"])):
            return self.reply(400, "bad request", TEXT)
        live = {p["id"] for _, ps in sess.sessions() or [] for p in ps}
        if d["pane"] not in live:
            return self.reply(404, "找不到这个会话", TEXT)
        pins = mirror_pins.update(d["pane"], d["on"], live)
        self.reply(200, json.dumps({"side": sess.side_html(), "pins": pins}), "application/json")

    def _pin_order(self):
        """POST /pins/order {order:[pane…]}：拖动后的置顶顺序；必须正好是当前置顶集合的排列，不许增删。不符回 409（页面下一轮长轮询会拿回服务端顺序）。"""
        d = self._json(4096)
        if not (isinstance(d, dict) and list(d) == ["order"] and isinstance(d["order"], list) and len(d["order"]) <= 200
                and all(isinstance(x, str) and re.fullmatch(SESSION_RE, x) for x in d["order"])):
            return self.reply(400, "bad request", TEXT)
        live = {p["id"] for _, ps in sess.sessions() or [] for p in ps}
        pins = mirror_pins.reorder(d["order"], live)
        if pins is None:
            return self.reply(409, "置顶已变化", TEXT)
        self.reply(200, json.dumps({"side": sess.side_html(), "pins": pins}), "application/json")

    def _image(self, pid, msg_id, n, aid=None):
        pane = self._pane(pid)
        key = (pid, (pane or {}).get("sid") or "", aid or "", msg_id, n)  # 窗口号会给新会话再用，得连会话一起认
        little = pane and small_img.wanted(urlsplit(self.path).query)
        forever = [("Cache-Control", "private, max-age=604800, immutable")]  # 编号跟着那条消息走，同一地址的图不会变
        if little and (hit := small_img.kept(*key)):
            return self.reply(200, *hit, extra=forever)
        pick = (lambda: agent.image(pane, aid, msg_id, n)) if aid else (lambda: sess.image(pane, msg_id, n))
        code, media, data = pick() if pane else (404, "", b"")
        if code != 200:
            return self.reply(code, "image too large" if code == 413 else "not found", TEXT)
        if little and (hit := small_img.of_bytes(data, *key)):
            data, media = hit
        self.reply(200, data, media, extra=forever)

    def _post_gitwt(self, pid, pane):
        """手选 worktree：交由插件处理；插件关闭时回 404。"""
        if mirror_plugins.ask("git.post_route", self, pid, "gitwt", pane, default=False):
            return
        return self.reply(404, "not found", TEXT)

    def _post_s(self, say):
        """POST /s/<pane>/{send,choose,stop,background,key,undo,rewind,upload,model}；say 是路由正则的 match（1=pane，2=动作）。"""
        pid, act = unquote(say.group(1)), say.group(2)
        pane = self._pane(pid)
        if pane and act == "gitwt":  # 查看偏好先于终端控制限制（桌面 Codex / readonly 也能选树）
            return self._post_gitwt(pid, pane)
        if act == "aw-done":  # 划掉「在等你」的一件：只记在本机，不碰终端
            return self.reply(*awaiting_done.post(pane, self._json(256)), "application/json")
        if pane and pane.get("source") == "desktop":
            if ai.can(pane, "desktop_post"):
                return ai.call(pane, "desktop_post", self, pane, act)
            return self.reply(403, ai.no_send(pane) or "桌面会话暂不支持此操作", TEXT)
        if pane and pane.get("readonly") and not (pane.get("source") == "desktop" and act == "send"):
            return self.reply(403, "桌面会话只读，请在原应用中操作", TEXT)
        if act == "gitwt":  # 未知 pane：什么都没写，照样拒
            return self._post_gitwt(pid, pane)
        if act == "upload":
            return self.reply(*upload.handle(self.headers, self.rfile, bool(self._pane(pid))), TEXT)
        if act == "stop":
            if not self._empty(64):
                return self.reply(400, "bad request", TEXT)
            return self.reply(*mirror_act.stop(self._pane(pid, force=True)), TEXT)
        if act == "background":
            if not self._empty(64):
                return self.reply(400, "bad request", TEXT)
            return self.reply(*mirror_background.background(self._pane(pid)), TEXT)
        if act == "key":
            keys = mirror_key.parse(self._json(256))
            return self.reply(*(mirror_key.send(self._pane(pid), keys) if keys else (400, "bad request")), TEXT)
        if act == "model":  # 切模型/思考档位：只收 {"model": id} 或 {"effort": 档}，白名单和读回验证见 mirror_model_switch
            code, body = mirror_model_switch.switch(pane, self._json(256), lambda: self._pane(pid, force=True))
            return self.reply(code, body, "application/json" if code == 200 else TEXT)
        if act == "modelcancel":  # 撤掉还排着没切的模型 / 档位；不写终端、不碰 settings
            if not self._empty(64):
                return self.reply(400, "bad request", TEXT)
            return self.reply(*mirror_model_switch.cancel(pane), "application/json" if pane else TEXT)
        if act == "undo":
            d = self._json(16384)
            # {"text": 原文} 老口径；{"text", "claimed": true} 表示前端已先停过，只取回不补 esc
            if not (isinstance(d, dict) and "text" in d and set(d) <= {"text", "claimed"}
                    and isinstance(d.get("claimed", False), bool)):
                return self.reply(400, "bad request", TEXT)
            code, body = mirror_undo.undo(self._pane(pid), d["text"], claimed=d.get("claimed", False))
            return self.reply(code, body, "application/json" if code == 200 else TEXT)
        if act == "rewind":
            d = self._json(1024)
            if isinstance(d, dict) and d.get('op') == 'edit':
                if (set(d) != {'op', 'message', 'identity'} or not isinstance(d['message'], str)
                        or not re.fullmatch('[0-9a-f]{12}', d['message']) or not isinstance(d['identity'], str)):
                    return self.reply(400, 'bad request', TEXT)

                def current():
                    fresh = self._pane(pid, force=True)
                    return fresh if fresh and receipt.identity(fresh) == d['identity'] else None

                cur = current()
                if not cur:
                    return self.reply(409, '会话身份已变化，未执行回退', TEXT)
                if not ai.can(cur, 'rewind_edit'):
                    return self.reply(403, ai.no_stop(cur) if ai.lost(cur) else '此会话不支持该回退操作', TEXT)
                code, body = ai.call(cur, 'rewind_edit', cur, d['message'], current)
                return self.reply(code, body, 'application/json' if code == 200 else TEXT)
            ops = {"open": (None, lambda p, d: rewind_adapters.open_menu(p)),
                   "cancel": (None, lambda p, d: rewind_adapters.cancel(p)),
                   "pick": ({"text", "id"}, lambda p, d: rewind_adapters.pick(p, d.get("id") if "id" in d else d.get("text"))),
                   "act": ({"n", "id"}, lambda p, d: rewind_adapters.act(p, d.get("id") if "id" in d else d.get("n")))}
            op = d.get("op") if isinstance(d, dict) else None
            keys = set(d) - {"op"} if isinstance(d, dict) else set()
            if op not in ops or (len(keys) != 0 if ops[op][0] is None else len(keys) != 1 or not keys <= ops[op][0]):
                return self.reply(400, "bad request", TEXT)
            code, body = ops[op][1](self._pane(pid, force=(op == "open")), d)
            return self.reply(code, body, "application/json" if code == 200 else TEXT)
        if act == "send-dismiss":
            d = self._json(256)
            if not (isinstance(d, dict) and list(d) == ["id"] and isinstance(d["id"], str)):
                return self.reply(400, "bad request", TEXT)
            return self.reply(*receipt.dismiss(pane, d["id"], self.headers.get("X-Send-Identity", "")), TEXT)
        if act == "queue-take":  # 取回一条排队消息：其余的由它原样补排
            d = self._json(256)
            if not (isinstance(d, dict) and list(d) == ["id"] and isinstance(d["id"], str)):
                return self.reply(400, "bad request", TEXT)
            code, body = queue_take.take(receipt, sess, pane, d["id"], self.headers.get("X-Send-Identity", ""),
                                         lambda: self._pane(pid, force=True))
            return self.reply(code, body, "application/json" if code == 200 else TEXT)
        if act == "choose":
            d = self._json(16384)  # 自己写的回答最多 1000 字，超长由 submit 拦
            if not (isinstance(d, dict) and (set(d) == {"n"} or set(d) - {"q"} in ({"multi"}, {"answers"}, {"answers", "texts"}))):
                return self.reply(400, "bad request", TEXT)
            pane = self._pane(pid)
            if pane and ai.foreign(pane) and not ai.can(pane, "question"):
                return self.reply(403, ai.no_stop(pane) if ai.lost(pane) else "这个会话不支持确认操作", TEXT)
            res = (appr.choose(pane, d["n"]) if "n" in d else askq_send.submit(pane, d)) if pane else (404, "找不到这个会话")
            return self.reply(*res, TEXT)
        d = self._json(16384)
        if not (isinstance(d, dict) and list(d) == ["text"] and isinstance(d["text"], str)):
            return self.reply(400, "bad request", TEXT)
        code, msg, extra = receipt.dispatch(sess, pane, d["text"], self.headers.get("X-Send-Id", ""),
                                            self.headers.get("X-Send-Identity", ""))
        return self.reply(code, msg, TEXT, extra + ([("X-Raw", quote(sess.raw_key(d["text"].strip())))] if code == 202 else []))

    def _deliver(self, pane, text, rid, expected):
        """受控投递回调 -> (code, msg, extra)。pane 是刚取到的现况；receipt 的身份哈希在这里现算。"""
        return receipt.dispatch(sess, pane, text, rid, receipt.identity(pane))

    def _g_close(self, path, tok):
        """GET /s/<pane>/close：只返回「这个会话是什么、能不能关」的详情，不落任何动作。"""
        m = re.fullmatch(rf"/s/({URL_RE})/close", path)
        if not m:
            return self.reply(404, "not found", TEXT)
        cur = close_target.target(unquote(m[1]))
        body = {k: v for k, v in cur.items() if k != 'terminal_id'}  # 终端号只在关前复核用，不外传
        return self.reply(200 if cur.get('ok') else 409, json.dumps(body), "application/json")

    def _p_close(self, path, m):
        """POST /s/<pane>/close：按 GET 带回的同一组身份重核后才动作（普通关窗 / 任务线发收尾）。

        execute 回的是 (code, dict)：必须自己 json.dumps 成字符串再交给 reply，否则 reply 按 dict 当 body
        写 socket，Content-Length 对不上，浏览器侧读到 IncompleteRead。
        """
        code, payload = close_target.execute(unquote(m[1]), self._json(close_target.BODY_MAX))
        return self.reply(code, json.dumps(payload), "application/json")

    def _get_session(self, path, tok):
        screen = re.fullmatch(rf"/s/({URL_RE})/screen", path)
        if screen:
            if urlsplit(self.path).query:
                return self.reply(400, json.dumps({"state": "invalid", "error": "原屏参数无效"}), "application/json")
            code, out = mirror_screen.get(self._pane(unquote(screen[1])))
            return self.reply(code, json.dumps(out), "application/json", csp=CSP_BOARD)
        if pid := content_api.match(path):
            return self.reply(*content_api.get(self._pane(pid), self.path), csp=CSP_BOARD)
        m = re.match(rf"^/s/({URL_RE})/img/([0-9a-f]{{12}})/(\d{{1,2}})$", path)
        if m:
            return self._image(unquote(m.group(1)), m.group(2), int(m.group(3)))
        aid_re = r"(?:a[0-9a-f]{6,40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
        m = re.match(rf"^/s/({URL_RE})/a/({aid_re})/img/([0-9a-f]{{12}})/(\d{{1,2}})$", path)
        if m:
            return self._image(unquote(m.group(1)), m.group(3), int(m.group(4)), m.group(2))
        m = re.match(rf"^/s/({URL_RE})/a/({aid_re})(/m)?$", path)
        if m:
            return self._agent(unquote(m.group(1)), m.group(2), m.group(3))
        if m := tools_api.match(path):  # /s/<pane>/todo|diff|diff/<n>，必须在下面的兜底正则前面
            return self.reply(*tools_api.get(self._pane(m[0], stale_ok=True), m[1], m[2]), csp=CSP_BOARD)
        if mirror_plugins.ask("git.get_route", self, path, lambda pid: self._pane(pid, stale_ok=True), default=False):
            return
        if m := inp_api.match(path):  # /s/<pane>/slash|hist：输入框的 / 指令清单和 ↑↓ 历史
            return self.reply(*inp_api.get(self._pane(m[0], stale_ok=True), m[1]), csp=CSP_BOARD)
        m = re.match(r"^/s/(.+?)(/m)?$", path)
        if m:
            pid = unquote(m.group(1))
            if not re.fullmatch(SESSION_RE, pid):
                return self.reply(404, "not found", TEXT)
            if m.group(2):
                return self._get_feed(pid)
            qs = parse_qs(urlsplit(self.path).query)
            if qs.get("part") == ["main"]:
                d = sess.feed(pid, part=tok, embed="embed" in qs, nonav=self.headers.get("X-Part-NoNav") == "1",
                              peek=self.headers.get("X-Part-Warm") == "1")
                if d:
                    out = receipt.augment(sess, self._pane(pid, stale_ok=True), d)
                    if qs.get("nomsgs") == ["1"] or self.headers.get("X-Part-NoMsgs") == "1":
                        out = {k: v for k, v in out.items() if k != "msgs"}
                    return self.reply(200, json.dumps(out), "application/json", csp=CSP_BOARD)
                return self.reply(302, "", extra=[("Location", "/")]) if self.command == "GET" else self.reply(404, "not found", TEXT)
            ok = bool(self._pane(pid, stale_ok=True))
            if not ok and self.command == "GET":
                return self.reply(302, "", extra=[("Location", "/")])
            emb = "embed" in parse_qs(urlsplit(self.path).query)  # 别的页面内嵌会话的 iframe 带 ?embed=1，只有它放开 frame-ancestors 'self'
            return self.reply(200, sess.page(pid, tok, emb), csp=CSP_EMBED if emb else CSP_BOARD) if ok else self.reply(404, "not found", TEXT)
        return self.reply(404, "not found", TEXT)

    def _get_feed(self, pid):
        q = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        for name in ("before", "after", "until"):
            if name in q and (len(q[name]) != 1 or not re.fullmatch(r"[0-9a-f]{12}", q[name][0])):
                return self.reply(400, json.dumps({"error": "历史游标无效"}), "application/json")
        if "before" in q and "after" in q:
            return self.reply(400, json.dumps({"error": "历史游标冲突"}), "application/json")
        if q.get("warm") == ["1"]:
            return self.reply(204, "", TEXT) if sess.warm(pid) else self.reply(404, "not found", TEXT)
        if q.get("qindex") == ["1"]:
            data = sess.feed(pid, qindex=True)
            return self.reply(200, json.dumps(data), "application/json", csp=CSP_BOARD) if data is not None else self.reply(404, "not found", TEXT)
        self._hold(pid, self._pane(pid, stale_ok=True) if "wait=" in self.path and not self._after() else None)
        until = q["until"][0] if "until" in q else None
        data = sess.feed(pid, self._before(), since=wait.params(self.path)[1] or None,
                         **({"after": self._after()} if self._after() else {}),
                         **({"until": until} if until else {}))
        if not self._before() and not self._after():
            data = receipt.augment(sess, self._pane(pid, stale_ok=True), data, diagnose=True)
        if data and data.get("reload"):
            return self.reply(409, json.dumps(data), "application/json", csp=CSP_BOARD)
        return self.reply(200, json.dumps(data), "application/json", csp=CSP_BOARD) if data else self.reply(404, "not found", TEXT)
