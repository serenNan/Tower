"""Git 输入框副字、feed 和圆环渲染；Git 与会话 IO 全 mock。"""
import importlib
import json
import os
import subprocess
import sys
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ui_ring as ring
import tower_app.features.web.chat.mirror_sessions_ui as ui

GIT = dict(branch='feature/<img>&"long', dirty=True, stats=dict(modified=2, added=3, untracked=1),
           text='feature/<img>&"long* !2 +3 ?1', changed=5, ahead=2, is_main_worktree=False,
           changed_files=['src/<img>&".py'], untracked_files=['新文件.txt'])
PANE = dict(id="w:p1", name="会话名", agent="claude", status="在跑", color="#123", sid="sid")


class Tags(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags = {}
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.tags[attrs["id"]] = attrs


class GitPageTest(unittest.TestCase):
    def setUp(self):
        ms = self.ms = importlib.import_module("tower_app.features.web.chat.mirror_sessions")
        self._git_mod = importlib.import_module("tower_plugins.git_changes.mirror_git")
        self._res_mod = importlib.import_module("tower_plugins.git_changes.mirror_git_resolve")
        self._real_git_info = self._git_mod.info
        self.git = mock.Mock(info=mock.Mock(return_value=GIT))
        self.enterContext(mock.patch.object(self._git_mod, "info", self.git.info))
        for owner, name, value in (
            (ms, "sessions", [("Tower", [PANE])]), (ms, "_msgs", ("/transcript.jsonl", [], None)),
            (ms, "_enrich", None), (ms.mc, "warm", None), (ms.mirror_wait, "statuses", ""),
            (ms.mirror_wait, "token", "tok"), (ms.appr, "card", None), (ms.appr, "read_screen", None), (ms, "_activity", None),
            (ms, "_subs", None), (ms.mirror_ctx, "card", {"git": GIT}),
            (_docs_panel, "render", ("", False, False, "")), (ms, "_line", None),
            (ms.mirror_codex, "render", ""), (ms.mirror_pins, "load", []), (ms.os.path, "getmtime", 0)):
            self.enterContext(mock.patch.object(owner, name, return_value=value))

    def test_feed_uses_transcript_and_returns_git_or_none(self):
        self.assertEqual(self.ms.feed("w:p1")["git"], GIT)
        self.git.info.assert_called_once_with("/transcript.jsonl", "")  # 新增第二参数：解析出的 worktree（空=沿用 transcript 的 cwd）
        self.git.info.return_value = None
        self.assertIsNone(self.ms.feed("w:p1")["git"])

    def test_first_packet_leaves_the_footer_to_the_page(self):
        self.assertNotIn("session_git", self.ms.feed("w:p1", part="tok"))  # 带个空值会把页面先摆上的那行抹掉
        self.assertIn("session_git", self.ms.feed("w:p1"))

    def test_footer_uses_session_cwd_while_panel_keeps_selected_worktree(self):
        main = dict(GIT, project="demo-docs-tools", branch="main", dirty=True)
        worktree = dict(GIT, branch="eval-merge-main-pstar")
        for ring_data in ({"git": main}, None):
            with self.subTest(has_usage=ring_data is not None), \
                    mock.patch.object(self.ms.mirror_ctx, "card", return_value=ring_data), \
                    mock.patch.object(self._res_mod, "resolve", return_value={"cwd": "/repo/worktree"}), \
                    mock.patch.object(self._res_mod, "badge", side_effect=lambda pane, git, rows, **kw: git):
                self.git.info.side_effect = lambda path, wt="": worktree if wt else main
                self.git.info.reset_mock()
                data = self.ms.feed("w:p1")
                self.assertEqual(data["git"], worktree)
                self.assertEqual(data["session_git"], main)
                expected = [mock.call("/transcript.jsonl", "/repo/worktree")]
                if ring_data is None:
                    expected.append(mock.call("/transcript.jsonl"))
                self.assertEqual(self.git.info.call_args_list, expected)

    def test_footer_without_usage_reuses_cwd_cache_including_missing_git(self):
        git = self._git_mod
        for result in (dict(GIT, branch="main"), None):
            with self.subTest(result=result), mock.patch.object(git, "info", self._real_git_info), \
                    mock.patch.object(git, "_cwd", return_value="/repo/main"), \
                    mock.patch.object(git, "_C", {}), mock.patch.object(git, "_LOCKS", {}), \
                    mock.patch.object(git, "_REFRESHING", set()), \
                    mock.patch.object(git, "_read", return_value=result) as read:
                self.assertEqual(self.ms._session_git(PANE, "/transcript.jsonl", None), result)
                self.assertEqual(self.ms._session_git(PANE, "/transcript.jsonl", None), result)
                read.assert_called_once_with("/repo/main")

    def test_pending_session_explicitly_clears_previous_footer(self):
        import tower_app.features.sessions.launch.mirror_pending_session as mirror_pending_session
        pane = dict(PANE, sid="")
        with mock.patch.object(self.ms, "sessions", return_value=[("Tower", [pane])]), \
                mock.patch.object(mirror_pending_session, "feed", return_value={"git": None}):
            self.assertIsNone(self.ms.feed("w:p1")["session_git"])

    def test_codex_herdr_and_desktop_receive_git_on_page_and_feed(self):
        for source in ("herdr", "desktop"):
            pane = dict(PANE, agent="codex", source=source, send_supported=True)
            import tower_plugins.ai_codex.owned as codex_owned
            with mock.patch.object(self.ms, "sessions", return_value=[("Codex", [pane])]), \
                    mock.patch.object(codex_owned, "snapshot", return_value=None):
                self.assertEqual(self.ms.feed(pane["id"])["git"], GIT)
                self.assertEqual(Tags(self.ms._chat(pane, "csrf")).tags["gitmeta"]["title"], GIT["text"])

    def test_pi_goes_through_the_same_git_entry(self):
        """pi 与 claude/codex 同一条统一入口：_git 裁决 + info(path, 解析出的树)，不再各写一份名单。"""
        pane = dict(PANE, agent="pi")
        with mock.patch.object(self.ms, "sessions", return_value=[("Pi", [pane])]):
            self.assertEqual(self.ms.feed(pane["id"])["git"], GIT)
        self.git.info.assert_called_once_with("/transcript.jsonl", "")
        self.assertTrue(self._res_mod.is_git_agent(pane))
        self.assertFalse(self._res_mod.is_git_agent(dict(PANE, agent="opencode")))

    def test_other_agents_still_have_no_git(self):
        pane = dict(PANE, agent="opencode")
        with mock.patch.object(self.ms, "sessions", return_value=[("Other", [pane])]):
            self.assertIsNone(self.ms.feed(pane["id"])["git"])
        self.assertIn("hidden", Tags(self.ms._chat(pane, "csrf")).tags["gitmeta"])

    def test_opencode_omits_claude_stop_and_rewind_controls(self):
        source = self.ms._chat(dict(PANE, agent="opencode"), "csrf")
        self.assertNotIn('id="stop"', source)
        self.assertNotIn('data-action="rewind"', source)
        self.assertIn('id="say"', source)

    def test_input_bar_escapes_text_and_full_tooltip(self):
        source = self.ms._chat(PANE, "csrf")
        self.assertEqual(Tags(source).tags["gitmeta"]["title"], GIT["text"])
        self.assertIn('feature/&lt;img&gt;&amp;&quot;long 分支', source)
        self.assertIn('5 个改了没提交', source)
        self.assertIn('1 个新文件', source)
        self.assertIn('比 main 多 2 个提交，还没合', source)
        head, body = source.split('<div class="cw">', 1)
        self.assertNotIn('gitmeta', head)
        self.assertIn('<div class="gitbar" id="gitbar"><button type="button" id="gitmeta"', body)
        self.assertLess(body.index('id="gitbar"'), body.index('<form class="say"'))
        self.assertNotIn('<img>', source)
        self.assertIn('id="ctxr"', source)

    def test_input_bar_keeps_hidden_refresh_target(self):
        self.git.info.return_value = None
        tag = Tags(self.ms._chat(PANE, "csrf")).tags["gitmeta"]
        self.assertIn("hidden", tag)
        self.assertEqual(tag["title"], "")

    def test_branch_template_tokens_remain_literal(self):
        text = 'feature/__TOK__/__RING__/__BGRUN__'
        self.git.info.return_value = dict(GIT, text=text)
        self.assertEqual(Tags(self.ms._chat(PANE, "csrf")).tags["gitmeta"]["title"], text)

    def test_main_directory_note_clean_state_and_file_limit(self):
        mod = importlib.import_module("tower_plugins.git_changes.mirror_ui_git")
        main = dict(GIT, branch='main', is_main_worktree=True, changed=23,
                    changed_files=[f'file-{i}.py' for i in range(23)], ahead=0)
        source = mod.badge(main)
        self.assertIn('23 个改了没提交', source)
        self.assertNotIn('file-0.py', source)  # 胶囊只给摘要，文件清单在改动视图里
        clean = mod.badge(dict(main, changed=0, dirty=False, stats={}, changed_files=[], untracked_files=[]))
        self.assertIn('没有未提交改动', clean)
        self.assertNotIn('（整个目录）', clean)
        self.assertNotIn('个新文件', clean)
        self.assertNotIn('还没合', clean)


class GitDynamicTest(unittest.TestCase):
    def run_js(self, source):
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_longpoll_ring_escapes_branch_and_removes_row(self):
        source = 'var hooks=[],mounts=[],document={addEventListener:()=>{}},el={classList:{contains:()=>false},setAttribute:()=>{}};function $(id){return el};'
        source += ring.RING_JS + '\nvar d={pct:1,used:10,win:100,git:' + json.dumps(GIT) + '};'
        source += 'hooks.forEach(f=>f({ring:d}));var shown=el.innerHTML;d.git=null;hooks.forEach(f=>f({ring:d}));console.log(JSON.stringify([shown,el.innerHTML]));'
        shown, empty = self.run_js(source)
        self.assertIn("分支", shown)
        self.assertIn('feature/&#60;img&#62;&#38;&#34;long* !2 +3', shown)
        self.assertNotIn('<img>', shown)
        self.assertNotIn("分支", empty)
        self.assertIn(".ctxc p.ctxgit", ring.RING_CSS)
        self.assertIn("overflow-wrap:anywhere", ring.RING_CSS)

    def test_codex_omits_five_and_claude_keeps_missing_quota_rows(self):
        source = 'var hooks=[],mounts=[],document={addEventListener:()=>{}},el={classList:{contains:()=>false},setAttribute:()=>{}};function $(id){return el};'
        source += ring.RING_JS + '''
var d={pct:50,used:142000,win:272000,seven:{pct:37,left:"2h"}};
ring(d);var weekly=el.innerHTML;d.seven=null;ring(d);var empty=el.innerHTML;
d.five=null;ring(d);var missingClaude=el.innerHTML;
d.five={pct:20,left:"1h"};d.seven={pct:37,left:"2h"};ring(d);
console.log(JSON.stringify([weekly,empty,missingClaude,el.innerHTML]));'''
        weekly, empty, missing_claude, claude = self.run_js(source)
        self.assertNotIn("5h", weekly)
        self.assertIn("7d", weekly)
        self.assertNotIn("5h", empty)
        self.assertIn("7d", empty)
        self.assertEqual(empty.count("—"), 1)
        self.assertIn("上下文", empty)
        self.assertIn("5h", missing_claude)
        self.assertIn("7d", missing_claude)
        self.assertEqual(missing_claude.count("—"), 2)
        self.assertIn("5h", claude)
        self.assertIn("7d", claude)

    def test_opencode_unknown_context_and_stale_balance_without_percentage_bar(self):
        source = 'var hooks=[],mounts=[],document={addEventListener:()=>{}},el={classList:{contains:()=>false},setAttribute:(k,v)=>{el[k]=v}};function $(id){return el};'
        source += ring.RING_JS + '''
ring({pct:null,used:null,win:null,balance:{value:"¥12.52",updated_at:1720000000,stale:true}});
var stale=el.innerHTML,label=el["aria-label"];
ring({pct:3,used:29242,win:1048576,balance:null});
console.log(JSON.stringify([stale,label,el.innerHTML]));'''
        stale, label, missing = self.run_js(source)
        self.assertIn("剩余额度", stale)
        self.assertIn("¥12.52", stale)
        self.assertIn("已过期", stale)
        self.assertIn("—", stale)
        self.assertNotIn("null", stale)
        self.assertNotIn("NaN", stale)
        self.assertNotIn("0%", stale)
        self.assertNotIn("7d", stale)
        self.assertNotIn("5h", stale)
        self.assertNotIn("<i>", stale)
        self.assertIn("—", label)
        self.assertIn("3%", missing)
        self.assertIn("剩余额度", missing)
        self.assertIn("—", missing)
        self.assertNotIn("7d", missing)

    def test_opencode_balance_value_is_escaped(self):
        source = 'var hooks=[],mounts=[],document={addEventListener:()=>{}},el={classList:{contains:()=>false},setAttribute:()=>{}};function $(id){return el};'
        source += ring.RING_JS + '\nring({pct:3,used:1,win:10,balance:{value:"<img>&",updated_at:0,stale:false}});console.log(JSON.stringify(el.innerHTML));'
        html = self.run_js(source)
        self.assertIn('&#60;img&#62;&#38;', html)
        self.assertNotIn('<img>', html)


class GitLayoutTest(unittest.TestCase):
    def setUp(self):
        if os.environ.get("TOWER_TEST_SKIP_HEAVY") == "1":  # tests/run_all.py 日常全量默认置 1
            self.skipTest("TOWER_TEST_SKIP_HEAVY=1：跳过真 Chrome")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            self.skipTest(f"no playwright: {exc}")
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch()
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1280, "height": 800})
        self.page.route("**/*", lambda route: route.continue_() if route.request.method == "GET" else route.abort())

    def test_git_wraps_beside_mode_without_overflow_or_empty_space(self):
        page = self.page
        git_ui = importlib.import_module("tower_plugins.git_changes.mirror_ui_git")
        mode_ui = importlib.import_module("tower_app.features.web.chat.mirror_ui_mode")
        long_git = dict(GIT, branch="feature/" + "very-long-branch-name/" * 10)
        for width in (1280, 390):
            with self.subTest(width=width):
                page.set_viewport_size({"width": width, "height": 844})
                page.set_content('<style>body{margin:0}' + ui.CSS + '</style>' +
                                 ui.SAY.replace('__GIT__', git_ui.badge(long_git)))
                page.evaluate('''(js)=>{var mounts=[],P="w:p1",f=document.getElementById("say"),t=document.getElementById("txt");
                    function $(id){return document.getElementById(id)}
                    function inGet(){return Promise.resolve({label:"跳过授权"})}
                    eval(js);mounts.forEach(f=>f())}''', mode_ui.MODE_JS)
                mode = page.locator('#mdl')
                self.assertTrue(mode.is_visible())
                self.assertEqual(mode.evaluate('(e)=>e.parentNode.id'), 'gitbar')
                git = page.locator('#gitmeta')
                g, m, form = git.bounding_box(), mode.bounding_box(), page.locator('#say').bounding_box()
                self.assertLessEqual(g['x'] + g['width'], m['x'])
                self.assertLessEqual(m['x'] + m['width'], width)
                self.assertLessEqual(max(g['y'] + g['height'], m['y'] + m['height']), form['y'])
                self.assertLess(abs(g['y'] + g['height']/2 - m['y'] - m['height']/2), 1)
                self.assertEqual(git.get_attribute('title'), long_git['text'])
                branch = page.locator('.git-branch')
                self.assertTrue(branch.evaluate('(e)=>e.scrollWidth>e.clientWidth && getComputedStyle(e).textOverflow==="ellipsis"'))
                mode.evaluate('(e)=>e.hidden=true')
                self.assertTrue(git.is_visible())
                self.assertAlmostEqual(git.bounding_box()['width'], page.locator('#gitbar').bounding_box()['width'], delta=1)
                mode.evaluate('(e)=>e.hidden=false')
                git.evaluate('(e)=>e.hidden=true')
                self.assertEqual(mode.bounding_box()['x'], m['x'])
                mode.evaluate('(e)=>e.hidden=true')
                self.assertFalse(page.locator('#gitbar').is_visible())

    def test_popup_refresh_dismiss_and_missing_git_on_desktop_and_phone(self):
        mod = importlib.import_module("tower_plugins.git_changes.mirror_ui_git")
        page = self.page
        for width in (1280, 390):
            page.set_viewport_size({'width': width, 'height': 844})
            page.set_content('<style>' + ui.CSS + '</style><div style="height:55vh"></div>' +
                             ui.SAY.replace('__GIT__', mod.badge(GIT)))
            page.evaluate('''(js)=>{window.hooks=[];function $(id){return document.getElementById(id)}
                eval(js);window.gitUpdate=(git)=>hooks.forEach(f=>f({git}))}''', mod.JS)
            page.locator('#gitmeta summary').click()
            self.assertTrue(page.locator('.git-pop').is_visible())
            box = page.locator('.git-pop').bounding_box()
            self.assertGreaterEqual(box['x'], 0)
            self.assertLessEqual(box['x'] + box['width'], width)
            self.assertEqual(page.locator('.git-path').all_text_contents(), GIT['changed_files'] + GIT['untracked_files'])
            update = dict(GIT, branch='main', changed=22, is_main_worktree=True, ahead=0,
                          changed_files=[f'新 <img> {i}.py' for i in range(22)])
            page.evaluate('(g)=>gitUpdate(g)', update)
            self.assertTrue(page.locator('.git-pop').is_visible())
            self.assertEqual(page.locator('.git-path').count(), 21)
            self.assertIn('另 2 个', page.locator('.git-pop').inner_text())
            self.assertIn('（整个目录）', page.locator('#gitmeta summary').inner_text())
            self.assertEqual(page.locator('#gitmeta img').count(), 0)
            page.locator('#txt').click()
            self.assertFalse(page.locator('.git-pop').is_visible())
            page.locator('#gitmeta summary').click()
            page.evaluate('()=>gitUpdate(null)')
            self.assertFalse(page.locator('#gitmeta').is_visible())
            self.assertFalse(page.locator('#gitmeta').evaluate('(e)=>e.open'))
            page.evaluate('(g)=>gitUpdate(g)', GIT)
            self.assertTrue(page.locator('#gitmeta').is_visible())
            self.assertFalse(page.locator('.git-pop').is_visible())
        self.assertIn(mod.JS, ui.JS)


if __name__ == "__main__":
    unittest.main()


class StatusBarCountsTest(unittest.TestCase):
    """状态栏 +N -M 取仓库数据，不再取 transcript 累加的 d.chg。"""
    def _seg(self):
        import tower_app.features.web.chat.mirror_ui_a as a
        return "function stSpan" + a.JS.split("function stSpan", 1)[1].split("hooks.push(stSet)", 1)[0]

    def test_source_uses_repo_lines_not_chg(self):
        seg = self._seg()
        self.assertNotIn("d.chg", seg)
        self.assertIn("g.add", seg)
        self.assertIn("g.del", seg)

    def test_status_bar_is_display_only(self):
        """就在输入框下面，点到就跳改动面板太容易误触：不绑点击、不显示手形、不提示可点。"""
        import tower_app.features.web.chat.mirror_ui_a as a
        self.assertNotIn("showFiles", a.JS)
        self.assertNotIn("点一下看改动", a.JS)
        self.assertNotRegex(a.CSS, r"\.stbar\{[^}]*cursor:pointer")

    def test_same_repo_same_numbers_and_hidden_when_clean(self):
        import shutil
        node = shutil.which("node")
        if not node:
            self.skipTest("no node")
        js = ("var hooks=[],E={stbar:{hidden:0,textContent:'',c:[],title:'',appendChild:function(x){this.c.push(x.textContent)}}};"
              "var $=function(i){return E[i]};"
              "var document={createElement:function(){return{}},createTextNode:function(t){return{textContent:t}}};"
              + self._seg() + "function run(d){E.stbar.c=[];stSet(d);return E.stbar.c.join('')}"
              "var g={project:'Tower',branch:'main',dirty:true,add:7,del:2},cl={project:'Tower',branch:'main',dirty:false,add:0,del:0};"
              "console.log(JSON.stringify([run({session_git:g,chg:{add:99,del:99}}),run({session_git:g}),run({session_git:cl,chg:{add:5,del:5}})]));")
        out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], out[1])
        self.assertIn("+7", out[0])
        self.assertIn("-2", out[0])
        self.assertNotIn("+", out[2])

    def test_footer_renders_session_main_and_ignores_panel_only_updates(self):
        js = ("var hooks=[],E={stbar:{hidden:0,textContent:'',c:[],title:'',appendChild:function(x){this.c.push(x.textContent)}}};"
              "var $=function(i){return E[i]};"
              "var document={createElement:function(){return{}},createTextNode:function(t){return{textContent:t}}};"
              + self._seg() + "var session={project:'demo-docs-tools',branch:'main',dirty:true};"
              "stSet({session_git:session,git:{project:'worktree',branch:'eval-merge-main-pstar'}});"
              "var shown=E.stbar.c.join('');stSet({git:{branch:'other'}});"
              "var preserved=E.stbar.c.join('');stSet({session_git:null,git:{branch:'other'}});"
              "console.log(JSON.stringify([shown,preserved,E.stbar.hidden]));")
        out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out[0], "demo-docs-tools git:(main*)")
        self.assertEqual(out[0], out[1])
        self.assertTrue(out[2])
