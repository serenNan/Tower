"""讲解页拍板填空：store 的 kind 兼容旧数据与 decide upsert/流转、/annot 新字段校验、CLI list 显示 kind、拍板+批注消息格式（node 跑 JS 源码）、前端脚本拼进页面。"""
import contextlib, io, json, shutil, subprocess, unittest

from tests.test_mirror_annot import AnnotEnv, TestApi as _Api, add
import annot
import tower_plugins.docs.mirror_annot_pure as pure
import tower_plugins.docs.mirror_annot_store as st
import tower_app.features.web.chat.mirror_decide as mirror_decide
import tower_plugins.docs.mirror_docs_ui as mirror_docs_ui

N = "#8 x.html"


def dec(q="改法选哪个？", idx=1, pick="删+补", note="", name=N):
    return st.apply(name, "decide", {"q": q, "idx": idx, "pick": pick, "note": note})


class TestStoreDecide(AnnotEnv):
    def test_old_data_without_kind_reads_as_note(self):
        self.dir.mkdir(parents=True)
        (self.dir / "#8_x.html.json").write_text(json.dumps([{"id": 1, "text": "a", "note": "b", "state": "draft"}]))
        self.assertEqual(st.load(N)[0]["kind"], "note")
        self.assertEqual(add()[-1]["kind"], "note")

    def test_decide_upsert_and_empty_deletes_draft(self):
        dec(note="补一句")
        items = dec(pick="只删", note="改了")
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["kind"], items[0]["pick"], items[0]["note"], items[0]["idx"], items[0]["state"]), ("decide", "只删", "改了", 1, "draft"))
        dec(idx=2, pick="不动")  # 另一个序号是另一条
        self.assertEqual(len(st.load(N)), 2)
        items = dec(pick="", note="")
        self.assertEqual([x["idx"] for x in items], [2])

    def test_idx0_keyed_by_idx_only_so_awaiting_text_can_change(self):
        dec(q="等你：甲", idx=0, pick="", note="好")
        items = dec(q="等你：乙", idx=0, pick="", note="好2")
        self.assertEqual((len(items), items[0]["text"]), (1, "等你：乙"))
        dec(q="问A", idx=1)
        self.assertEqual(len(dec(q="问B", idx=1)), 3)  # 非 0 序号 q 不同就是另一条

    def test_locked_until_redo(self):
        dec(note="x")
        add()
        st.apply(N, "send", {"ids": [1, 2]})
        with self.assertRaises(ValueError):
            dec(note="改")
        with self.assertRaises(ValueError):
            st.apply(N, "redo", {"id": 2})  # 批注不能 redo
        st.apply(N, "redo", {"id": 1})
        self.assertEqual(dec(note="改")[0]["note"], "改")
        st.apply(N, "send", {"ids": [1]})
        st.apply(N, "done", {"ids": [1]})
        st.apply(N, "redo", {"id": 1})
        self.assertEqual(st.load(N)[0]["state"], "draft")

    def test_decide_cannot_edit_but_can_delete_draft(self):
        dec(note="x")
        with self.assertRaises(ValueError):
            st.apply(N, "edit", {"id": 1, "note": "y"})
        st.apply(N, "del", {"id": 1})
        self.assertEqual(st.load(N), [])


class TestCliKind(AnnotEnv):
    def test_list_shows_kind(self):
        add()
        dec(note="补")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            annot.main(["list", N])
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "1\t草稿\t批注\t「原文甲」\t改成乙")
        self.assertEqual(lines[1], "2\t草稿\t拍板\t「改法选哪个？」\t删+补；补充：补")


class TestApiDecide(_Api):
    def d(self, **kw):
        b = dict(q="改法选哪个？", idx=1, pick="删+补", note="", kind="decide")
        b.update(kw)
        return self.op("decide", **b)

    def test_decide_flow(self):
        code, body = self.d(note="补")
        it = json.loads(body)["items"][0]
        self.assertEqual((code, it["kind"], it["pick"], it["state"]), (200, "decide", "删+补", "draft"))
        self.assertEqual(json.loads(self.op("send", ids=[1])[1])["items"][0]["state"], "sent")
        self.assertEqual(self.d(note="改")[0], 409)
        self.assertEqual(json.loads(self.op("redo", id=1)[1])["items"][0]["state"], "draft")
        self.assertEqual(json.loads(self.op("add", text="a", note="b", kind="note")[1])["items"][-1]["kind"], "note")

    def test_decide_validation(self):
        bad = [dict(note="x", kind="note"), dict(kind="other"), dict(kind=1), dict(q=""), dict(q="  "), dict(q="问" * (st.MAX_TEXT + 1)),
               dict(pick="选" * (st.MAX_PICK + 1)), dict(note="字" * (st.MAX_NOTE + 1)), dict(idx=-1), dict(idx=1000), dict(idx=True), dict(idx="1"),
               dict(pick=1), dict(note=None), dict(extra=1)]
        for b in bad:
            self.assertEqual(self.d(**b)[0], 400, b)
        self.assertEqual(self.op("decide", q="a", idx=1, pick="b", kind="decide")[0], 400)  # 缺 note
        self.assertEqual(self.op("add", text="a", note="b", kind="decide")[0], 400)
        self.assertEqual(self.op("redo", id="1")[0], 400)
        self.assertEqual(st.load("#8 x.html"), [])

    def test_decide_needs_csrf(self):
        body = {"doc": self.key, "op": "decide", "q": "a", "idx": 1, "pick": "b", "note": "", "kind": "decide"}
        self.assertEqual(self.post(body, token=None)[0], 403)
        self.assertEqual(self.post(body, token="bad")[0], 403)
        self.assertEqual(st.load("#8 x.html"), [])

    def test_note_only_and_clear(self):
        self.assertEqual(self.d(pick="", note="只写补充")[0], 200)
        self.assertEqual(self.d(pick="", note="")[0], 200)  # 清空 = 删草稿
        self.assertEqual(st.load("#8 x.html"), [])


class TestPage(unittest.TestCase):
    def test_scripts_wired(self):
        self.assertIn("window.Decide=", mirror_docs_ui.JS)
        self.assertIn(".dc-card", mirror_docs_ui.CSS)
        self.assertEqual(mirror_decide.JS.count("</script>"), 1)


@unittest.skipUnless(shutil.which("node"), "没装 node")
class TestMsg(unittest.TestCase):
    def js(self, items):
        r = subprocess.run(["node", "-e", pure.JS + f'console.log(JSON.stringify(dcMsg("#7 方案.html",{json.dumps(items, ensure_ascii=False)},"/x/annot.py")))'], capture_output=True, text=True, timeout=20)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def test_format_decide_then_notes(self):
        items = [{"id": 1, "kind": "decide", "idx": 1, "text": "改法选哪个？", "pick": "删+补", "note": "别动表头"},
                 {"id": 2, "kind": "decide", "idx": 0, "text": "要不要先回客户", "pick": "", "note": "先别回"},
                 {"id": 3, "kind": "note", "text": "原文甲", "note": "改成乙"}]
        self.assertEqual(self.js(items), "【讲解页拍板+批注】#7 方案.html\n拍板：\n1. 改法选哪个？ → 删+补；补充：别动表头\n2. 在等你：要不要先回客户 → 先别回\n批注：\n3. 原文：「原文甲」 意见：改成乙\n"
                         "请按以上拍板和批注继续，改完跑 `python3 /x/annot.py done \"#7 方案.html\" <编号>` 标完成（编号就是上面的序号，全改完可写 all）。")

    def test_only_pick_and_only_note_and_no_decide_falls_back(self):
        m = self.js([{"id": 4, "kind": "decide", "idx": 2, "text": "Q", "pick": "甲", "note": ""}, {"id": 5, "kind": "decide", "idx": 3, "text": "R", "pick": "", "note": "只写字"}])
        self.assertIn("4. Q → 甲\n5. R → 只写字\n请按以上拍板继续", m)
        self.assertNotIn("批注：", m)
        self.assertTrue(self.js([{"id": 1, "text": "a", "note": "b"}]).startswith("【讲解页批注】#7 方案.html（共 1 条）"))


if __name__ == "__main__":
    unittest.main()
