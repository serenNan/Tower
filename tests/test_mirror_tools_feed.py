"""工具组进 feed、/todo /diff 路由、渲染（服务端）。复用 test_mirror_ctl 的假服务和 s1.jsonl。"""
import json, unittest

from tests.test_mirror_ctl import Ctl
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.chat.mirror_tools_html as th
import tower_app.features.web.chat.mirror_tools_api as api

EDIT = {"filePath": "/r/x.py", "structuredPatch": [{"oldStart": 5, "newStart": 5, "lines": [" a", "-b", "+c", "+d"]}]}


class TestToolsFeed(Ctl):
    def use(self, tid, name, ts="t1", **inp):
        self.put({"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})

    def res(self, tid, text="ok", err=False, tur=None):
        self.put({"type": "user", "timestamp": "t2", "toolUseResult": tur, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": text, **({"is_error": True} if err else {})}]}})

    def html(self):
        return "".join(m["html"] for m in self.feed()["msgs"])

    def test_each_reply_shows_only_its_own_edits(self):
        for n, (old, new) in enumerate([("保存", "提交"), ("提交", "确认提交")]):
            self.say("user", "第" + str(n) + "轮", f"u{n}")
            self.use(str(n), "Edit", file_path="order.html")
            self.res(str(n), tur={"filePath": "order.html", "structuredPatch": [
                {"oldStart": 1, "newStart": 1, "lines": ["-" + old, "+" + new]}]})
            self.use("extra"+str(n), "Edit", file_path="order.html")
            self.res("extra"+str(n), tur=EDIT | {"filePath": "order.html"})
            self.say("assistant", "完成" + str(n), f"a{n}")
        self.say("user", "谢谢", "u3")
        self.say("assistant", "好的", "a3")
        replies = [m["html"] for m in self.feed()["msgs"] if 'class="b ai' in m["html"]]
        self.assertIn("本轮改动", replies[-3])
        self.assertIn("保存", replies[-3])
        self.assertNotIn("确认提交", replies[-3])
        self.assertIn("确认提交", replies[-2])
        self.assertNotIn("保存", replies[-2])
        self.assertNotIn("本轮改动", replies[-1])

    def test_single_edit_shows_turn_card_and_tool_diff(self):
        self.use("e", "Edit", file_path="/r/x.py")
        self.res("e", tur=EDIT)
        self.say("assistant", "完成", "a0")
        self.assertIn("1 个文件 · 1 次编辑", self.html())
        self.assertIn('class="md"', self.html())

    def test_failed_and_pending_edits_have_no_turn_card(self):
        self.say("user", "改按钮", "u0")
        self.use("failed", "Edit", file_path="/r/x.py")
        self.res("failed", err=True, tur=EDIT)
        self.use("pending", "Edit", file_path="/r/x.py")
        self.say("assistant", "操作尚未成功", "a0")
        self.assertNotIn("本轮改动", self.html())

    def test_turn_card_preserves_file_order_and_escapes_markup(self):
        self.say("user", "两处都改", "u0")
        for i, file in enumerate(("/r/button.html", "/r/.env")):
            self.use(str(i), "Edit", file_path=file)
            self.res(str(i), tur={"filePath": file, "structuredPatch": [
                {"lines": ["-old", "+<script>secret-marker</script>"]}]})
        self.say("assistant", "完成", "a0")
        reply = next(m["html"] for m in self.feed()["msgs"] if "本轮改动" in m["html"])
        self.assertIn("2 个文件", reply)
        self.assertIn('class="r m"', reply)
        self.assertIn('class="r p"', reply)
        self.assertLess(reply.index("button.html"), reply.index(".env"))
        self.assertIn("已隐藏", reply)
        self.assertEqual(reply.count("secret-marker"), 1)
        self.assertNotIn("<script>", reply)

    def test_group_three_collapsed_run_then_ok_replaces(self):
        self.put(dict(type="assistant", timestamp="t1", message=dict(content=[
            dict(type="tool_use", id=n, name="Bash", input=dict(command=f"echo {i}", description="跑 "+n))
            for i, n in enumerate(("a", "b", "c"))])))
        msgs = [m for m in self.feed()["msgs"] if 'class="b tg"' in m["html"]]
        self.assertEqual(len(msgs), 1)  # 同一源消息内的并行工具合组
        h = msgs[0]["html"]
        self.assertIn("跑了 3 条命令", h)
        self.assertIn('class="tc grp"', h)  # 最近一组也默认收起
        self.assertEqual(h.count("进行中"), 4)  # 摘要及三个明细标记在跑
        self.assertNotIn(" err", h)
        self.res("a", "0", tur={"stdout": "0"})
        m2 = [m for m in self.feed()["msgs"] if 'class="b tg"' in m["html"]][0]
        self.assertEqual(m2["id"], msgs[0]["id"])  # id 不变（前端按 id 替换）
        self.assertNotEqual(m2["html"], msgs[0]["html"])
        self.assertIn('data-v="', m2["html"])

    def test_failed_bash_group_open_and_err(self):
        self.use("a", "Read", file_path="/a.py")
        self.use("b", "Bash", command="false")
        self.use("c", "Grep", pattern="x")
        self.res("b", "Exit code 1\nboom", err=True)
        self.say("assistant", "好", "t5")
        self.use("d", "Bash", command="ls", ts="t6")
        h = self.html()
        self.assertEqual(h.count('class="tc grp err"'), 1)  # 含失败的段标红不展开
        self.assertIn('class="tc grp"', h)  # 后面单个 Bash 也有折叠摘要
        self.assertIn('class="t err open"', h)
        self.assertIn("boom", h)

    def test_read_body_not_sent_bash_raw(self):
        self.use("a", "Read", file_path="/a/.env")
        self.res("a", "SECRET_BODY_LINE", tur={"file": {"content": "SECRET_BODY_LINE", "numLines": 9}})
        self.use("b", "Bash", command="echo 'password=hunter2'")
        self.res("b", "password=hunter2\nok", tur={"stdout": "password=hunter2\nok"})
        h = self.html()
        self.assertNotIn("SECRET_BODY_LINE", h)
        self.assertIn("hunter2", h)  # 本机展示原文
        self.assertIn("9 行", h)

    def test_edit_mini_diff_and_routes(self):
        self.use("e", "Edit", file_path="/r/x.py")
        self.res("e", tur=EDIT)
        self.use("w", "Write", file_path="/r/.env")
        self.res("w", tur={"type": "create", "filePath": "/r/.env", "content": "KEY=abc123\n", "structuredPatch": []})
        f = self.feed()
        self.assertIn('<div class="md">', "".join(m["html"] for m in f["msgs"]))
        self.assertEqual(f["chg"], {"n": 2, "add": 3, "del": 1})
        self.assertIn("abc123", json.dumps(f))  # 本机展示原文，.env 也不再整块隐藏
        lst = json.loads(self.req("GET", "/s/w1%3Ap1/diff")[1])
        self.assertEqual([x["path"] for x in lst["files"]], ["/r/x.py", "/r/.env"])
        self.assertNotIn("hunks", lst["files"][0])
        one = json.loads(self.req("GET", "/s/w1%3Ap1/diff/0")[1])
        self.assertEqual(one["hunks"][0]["lines"][1], ["-", "b"])
        env = self.req("GET", "/s/w1%3Ap1/diff/1")[1]
        self.assertNotIn("已隐藏", env)
        self.assertIn("abc123", env)
        self.assertEqual(self.req("GET", "/s/w1%3Ap1/diff/9")[0], 404)
        self.assertEqual(self.req("GET", "/s/w9%3Ap9/diff")[0], 404)
        self.assertEqual(self.req("GET", "/s/w1%3Ap1/diff/x")[0], 404)

    def test_todo_route_and_feed(self):
        self.use("t", "TodoWrite", todos=[{"content": "甲", "status": "completed"}, {"content": "乙", "status": "in_progress", "activeForm": "做乙"}])
        self.assertEqual(self.feed()["todo"]["cur"], "做乙")
        d = json.loads(self.req("GET", "/s/w1%3Ap1/todo")[1])
        self.assertEqual((d["done"], d["total"]), (1, 2))

    def test_no_tools_fields_none(self):
        f = self.feed()
        self.assertEqual((f["todo"], f["chg"]), (None, None))
        self.assertEqual(json.loads(self.req("GET", "/s/w1%3Ap1/todo")[1])["items"], [])

    def test_token_changes_with_tools(self):
        t0 = self.feed()["tok"]
        self.use("a", "Bash", command="ls")
        self.assertNotEqual(self.feed()["tok"], t0)  # 长轮询 token 覆盖工具数据

    def test_older_page_no_last_group_and_wait(self):
        ms = [("tools", [{"id": "a", "name": "Bash", "kind": "bash", "arg": "ls", "status": "run"}] * 3, "a", "t", [])]
        self.assertNotIn("tc grp open", sess._bubbles(ms, {"id": "w1:p1"}, lastg=False)[0][1])
        self.assertIn("待确认", sess._bubbles(ms, {"id": "w1:p1", "status": "等确认"})[0][1])

    def test_match_only_exact(self):
        self.assertEqual(api.match("/s/w1%3Ap1/diff/3"), ("w1:p1", "diff", 3))
        for p in ("/s/w1%3Ap1/diffs", "/s/w1%3Ap1/todo/1", "/s/w1:p1/diff/-1"):
            self.assertIsNone(api.match(p), p)

    def test_mini_diff_dedent_and_more(self):
        d = {"file": "x.py", "add": 8, "del": 0, "isNew": True, "hunks": [{"os": 0, "ns": 1, "lines": [["+", "        l%d" % i] for i in range(8)]}]}
        h = th.tool({"id": "i", "name": "Write", "kind": "write", "arg": "x.py", "status": "ok", "diff": d})
        self.assertIn("还有 2 行 · 看完整 diff", h)
        self.assertIn("<span>l0</span>", h)  # 去公共缩进
        self.assertIn("新建", h)


if __name__ == "__main__":
    unittest.main()
