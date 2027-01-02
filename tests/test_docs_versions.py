"""讲解页改动对比：旧版存档、取数口、对比算法（node 跑纯函数）。"""
import gzip
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock
from urllib.parse import quote

from tests.test_mirror_server import Base
from tower_plugins.docs import mirror_ver_diff as diff, mirror_ver_store as store

MD = "<!-- 讲解页 -->\n# 活动报名页\n\n三步填完。\n"
NODE = shutil.which("node")


class Store(Base):
    def setUp(self):
        super().setUp()
        self.f = self.tmp / "tower" / "#8 y.html"

    def save(self, text, now, seen=True):
        self.f.write_text(text, encoding="utf-8")
        n = store.record(self.f, now)[-1]["n"]
        if seen:
            store.see(self.f, n, now)
        return [x["n"] for x in store.listing(self.f)]

    def test_same_content_is_one_version_and_changes_add_up(self):
        self.assertEqual(self.save("a", 1000), [1])
        self.assertEqual(self.save("a", 2000), [1])
        self.assertEqual(self.save("b", 2001), [1, 2])
        self.assertEqual((store.read(self.f, 1), store.read(self.f, 2), store.read(self.f, 3)), (b"a", b"b", None))

    def test_unseen_saves_never_push_out_what_was_seen(self):
        """看完走开，页面挂着自动刷新、文件改了很多遍：还是和走之前看的那版比。"""
        self.save("看过", 1000)
        for i in range(store.KEEP * 2):
            got = self.save(f"没看{i}", 1000 + 100 * (i + 1), seen=False)
        self.assertEqual((len(got), got[0], store.read(self.f, 1).decode()), (2, 1, "看过"))
        self.assertEqual(len(list(store._dir(self.f).glob("*.gz"))), 2)

    def test_seen_version_is_kept_however_soon_it_changes(self):
        self.save("a", 1000)
        self.save("b", 1050)
        self.assertEqual(self.save("c", 1051), [1, 2, 3])
        self.assertEqual(store.read(self.f, 2), b"b")

    def test_late_seen_of_a_replaced_version_is_ignored(self):
        self.save("a", 1000)
        self.save("b", 1100, seen=False)
        self.save("c", 1200, seen=False)  # b 已被顶掉，编号不重用
        store.see(self.f, 2)
        self.assertEqual([(x["n"], bool(x["seen"])) for x in store.listing(self.f)], [(1, True), (3, False)])

    def test_changed_and_changed_back_is_not_a_new_version(self):
        self.save("a", 1000)
        self.save("b", 1100, seen=False)
        self.assertEqual(self.save("a", 1200, seen=False), [1])
        self.assertEqual(self.save("c", 1300, seen=False), [1, 3])  # 2 用过了不再给别的内容
        store.see(self.f, 2)
        self.assertEqual(store.listing(self.f)[-1]["seen"], 0)

    def test_keeps_only_last_versions_docs_and_bytes(self):
        for i in range(store.KEEP + 3):
            got = self.save(f"v{i}", 1000 * (i + 1))
        self.assertEqual(got, list(range(4, store.KEEP + 4)))
        self.assertEqual(len(list(store._dir(self.f).glob("*.gz"))), store.KEEP)
        other = self.tmp / "tower" / "#8 x.html"
        for limit in ("DOCS", "TOTAL"):
            with self.subTest(limit), mock.patch.object(store, limit, 1):
                self.save(limit, 99000)
                os.utime(store._dir(self.f), (1, 1))
                other.write_text(limit)
                store.record(other)
                self.assertEqual((store.listing(self.f), len(store.listing(other))), ([], 1))

    def test_too_big_or_broken_never_raises(self):
        with mock.patch.object(store, "MAX", 1):
            self.assertEqual(store.record(self.f), [])
        self.save("a", 1000)
        good = (store._dir(self.f) / "1.gz").read_bytes()
        for bad in (b"junk", good[:12] + b"\xff" * 9 + good[21:], good[:-6]):
            (store._dir(self.f) / "1.gz").write_bytes(bad)
            self.assertIsNone(store.read(self.f, 1))
            self.assertTrue(store.record(self.f))
        (store._dir(self.f) / "meta.json").write_text("{")
        self.assertEqual(store.listing(self.f), [])

    def test_log_has_steps_without_content(self):
        self.save("正文机密", 1000)
        text = (self.tmp / "versions.log").read_text()
        self.assertIn("step=save | n=1", text)
        self.assertNotIn("机密", text)


class Api(Base):
    URL = "/docs/ver?doc=" + quote("tower/#9 页.html", safe="")

    def setUp(self):
        super().setUp()
        self.f = self.tmp / "tower" / "#9 页.html"
        self.f.write_text("<html><head></head><body><p>旧<img src='i.png'></p></body></html>", encoding="utf-8")
        store.record(self.f, 1000)
        store.see(self.f, 1, 1000)
        self.f.write_text("<html><body><p>新</p></body></html>", encoding="utf-8")

    def test_seen_is_marked_only_when_told(self):
        self.req("GET", self.URL)
        self.assertEqual([bool(x["seen"]) for x in store.listing(self.f)], [True, False])
        self.assertEqual(self.req("GET", self.URL + "&seen=2")[0], 200)
        self.assertEqual([bool(x["seen"]) for x in store.listing(self.f)], [True, True])

    def test_old_page_stays_in_standards_mode(self):
        for head in ('<!doctype html><html><head lang="zh"><title>x</title></head>', "<!DOCTYPE html>"):
            self.f.write_text(head + "<p>x</p>", encoding="utf-8")
            n = store.record(self.f)[-1]["n"]
            self.assertRegex(self.req("GET", f"{self.URL}&n={n}&view=1")[1], r"(?i)^<!doctype html>(<html><head lang=\"zh\">)?<base ")

    def test_shared_pages_never_reach_old_versions(self):
        from tower_plugins.share import sandbox_proxy
        for sub in ("/docs/ver", "/docs/ver?doc=tower/a.html&n=1"):
            self.assertIsNone(sandbox_proxy.DOC_SUB.fullmatch(sub))
        self.assertEqual(self.req("GET", "/share/abc/docs/ver?doc=tower/a.html")[0], 404)

    def test_list_records_this_visit(self):
        code, body, r = self.req("GET", self.URL)
        self.assertEqual((code, [x["n"] for x in json.loads(body)["list"]]), (200, [1, 2]))
        self.assertEqual(r.getheader("Cache-Control"), "no-store")

    def test_opening_the_file_alone_does_not_record(self):
        self.req("GET", "/f/tower/" + quote("#9 页.html"))
        self.assertEqual(len(store.listing(self.f)), 1)

    def test_one_version_is_plain_text_and_view_is_a_page(self):
        code, body, r = self.req("GET", self.URL + "&n=1")
        self.assertEqual((code, r.getheader("Content-Type")), (200, "text/plain; charset=utf-8"))
        self.assertNotIn("dv-bar", body)
        code, body, r = self.req("GET", self.URL + "&n=1&view=1&embed=1")
        self.assertEqual(code, 200)
        self.assertIn('<base href="/f/tower/">', body)
        self.assertIn('data-back="/f/tower/%239%20%E9%A1%B5.html?embed=1"', body)
        self.assertIn("frame-ancestors 'self'", r.getheader("Content-Security-Policy"))
        self.assertIn("frame-ancestors 'none'", self.req("GET", self.URL + "&n=1&view=1")[2].getheader("Content-Security-Policy"))

    def test_refuses_what_it_should(self):
        for u in ("/docs/ver", "/docs/ver?doc=tower/..%2Fsecret.html", "/docs/ver?doc=tower/a.png", self.URL + "&n=7", self.URL + "&n=x", self.URL + "&n=-1", self.URL + "&seen=x", self.URL + "&n=%C2%B2"):
            self.assertEqual(self.req("GET", u)[0], 404, u)

    def test_plain_md_keeps_html_escaped(self):
        h = self.tmp / ".local" / "handoff"
        h.mkdir(parents=True)
        (h / "a.md").write_text("<b>x</b>")
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(h)})}):
            self.req("GET", "/docs/ver?doc=tower/a.md")
            self.assertIn("&lt;b&gt;", self.req("GET", "/docs/ver?doc=tower/a.md&n=1")[1])
            store.see(h / "a.md", 1)
            (h / "a.md").write_text(MD + "<b>x</b>")
            self.assertEqual(self.req("GET", "/docs/ver?doc=tower/a.md")[0], 200)
            self.assertIn("<b>x</b>", self.req("GET", "/docs/ver?doc=tower/a.md&n=2")[1])


@unittest.skipUnless(NODE, "没装 node")
class Diff(unittest.TestCase):
    def js(self, expr):
        r = subprocess.run([NODE, "-e", diff.JS + f";console.log(JSON.stringify({expr}))"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return json.loads(r.stdout)

    def words(self, a, b):
        """改动还原成「旧[-]新{+}」一行，顺便核：去掉标记就是新文。"""
        w = self.js(f"dvWords({json.dumps(a)},{json.dumps(b)})")
        ev = sorted([(s, 1, e, "") for s, e in w["ins"]] + [(d["at"], 0, 0, d["text"]) for d in w["del"]])
        out, p = "", 0
        for at, kind, end, text in ev:
            out += b[p:at]
            p = at
            if kind:
                out, p = out + "{" + b[at:end] + "}", end
            else:
                out += "[" + text + "]"
        return out + b[p:]

    def test_words(self):
        self.assertEqual(self.words("手机上三步填完。", "手机上两步填完。"), "手机上[三步]{两步}填完。")
        self.assertEqual(self.words("格子减到 8 个，其余的后补", "格子减到 6 个，其余的后补"), "格子减到 [8]{6} 个，其余的后补")
        self.assertEqual(self.words("先试两天。", "先试两天。没问题再换。"), "先试两天。{没问题再换。}")
        self.assertEqual(self.words("一 二", "一  二"), "一  二")  # 只差空白不算
        self.assertEqual(self.words("完全是另外一件事", "nothing alike here"), "[完全是另外一件事]{nothing alike here}")
        self.assertEqual(self.words("第一行\n第二行\n第三行", "第一行\n第三行"), "第一行\n[第二行\n]第三行")  # 删整行连换行一起
        self.assertEqual(self.words("one two", "one"), "one[ two]")
        self.assertEqual(self.words("", "新"), "{新}")
        self.assertEqual(self.words("旧", ""), "[旧]")

    def blocks(self, a, b):
        mk = lambda xs: json.dumps([{"k": x[0], "t": x[1:]} for x in xs])
        return ["".join(str(v) for v in (o["op"], o.get("i", ""), ">" if o["op"] in "~=" else "", o.get("j", ""))) for o in self.js(f"dvBlocks({mk(a)},{mk(b)})")]

    def test_blocks_pair_edited_and_keep_reading_order(self):
        self.assertEqual(self.blocks(["p开头", "l场次按日期分组，加一个搜索框。", "l报名成功后发一条短信。", "p结尾"],
                                     ["p开头", "l场次按日期分组，默认显示最近三场。", "l到场出示二维码就行", "p结尾"]), ["=0>0", "~1>1", "~2>2", "=3>3"])
        self.assertEqual(self.blocks(["p甲乙丙丁", "p戊己庚辛"], ["pone thing"]), ["-0", "-1", "+0"])
        self.assertEqual(self.blocks([], ["p新"]), ["+0"])
        self.assertEqual(self.blocks(["p旧"], []), ["-0"])
        self.assertEqual(self.blocks(["p同一句话在这里"], ["h同一句话在这里改"]), ["-0", "+0"])  # 正文变标题不硬配

    def test_cells_follow_content_when_columns_change(self):
        cells = lambda a, b: [(o["op"], o.get("i"), o.get("j")) for o in self.js(f"dvCells({json.dumps(a)},{json.dumps(b)})")]
        self.assertEqual(cells(["页面", "3", "六千"], ["页面", "3"]), [("=", 0, 0), ("=", 1, 1), ("-", 2, None)])
        self.assertEqual(cells(["页面", "六千"], ["页面", "新列", "六千"]), [("=", 0, 0), ("+", None, 1), ("=", 1, 2)])
        self.assertEqual(cells(["页面", "3"], ["页面", "2"]), [("~", 0, 0), ("~", 1, 1)])

    def test_too_big_gives_up_instead_of_freezing(self):
        self.assertIsNone(self.js("dvBlocks(Array.from({length:4000},(_,i)=>({k:'p',t:'a'+i})),Array.from({length:4000},(_,i)=>({k:'p',t:'b'+i})))"))


if __name__ == "__main__":
    unittest.main()
