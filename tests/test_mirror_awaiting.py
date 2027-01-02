"""AWAITING 显示拆分：Python / 浏览器共用规则及正文输出。"""
import html, json, re, shutil, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_md as mirror_md
import tower_app.features.web.chat.mirror_awaiting as aw

CASES = [
    ("1、8090 部署 2）9000 配置", ["1、8090 部署", "2）9000 配置"]),
    ("1. 甲\n2. 乙", ["1. 甲", "2. 乙"]),
    ("1. 甲\n2. 乙\n3. 丙\n4. 丁", ["1. 甲", "2. 乙", "3. 丙", "4. 丁"]),
    ("1. 用户批部署 8090 2. 用户定星号续写规则 3. 待合 worktree-demo-line 98a9f391",
     ["1. 用户批部署 8090", "2. 用户定星号续写规则", "3. 待合 worktree-demo-line 98a9f391"]),
    ("1、甲；2、乙", ["1、甲", "2、乙"]),
    ("1）甲 2）乙", ["1）甲", "2）乙"]),
    ("1)甲； 2)乙", ["1)甲", "2)乙"]),
    ("①甲；②乙 ③丙", ["①甲", "②乙", "③丙"]),
    ("1. 甲 2、乙；3）丙 4)丁", ["1. 甲", "2、乙", "3）丙", "4)丁"]),
    ("1. 用户批 <方案> & 8090 2. 用户定 v1.2 的 3.5 寸屏", ["1. 用户批 <方案> & 8090", "2. 用户定 v1.2 的 3.5 寸屏"]),
    ("1. 甲；等待回信 2. 乙", ["1. 甲；等待回信", "2. 乙"]),
    ("1. 单件 8090", []), ("用户批部署 8090；用户定规则", []),
    ("用户看 8090 v1.2 和 3.5 寸", []), ("1. 甲 3. 丙", []),
    ("2. 乙 3. 丙", []), ("1. 甲 2. 乙 4. 丁", []),
    ("1. 甲 2. 乙 2. 重复", []), ("前缀 1. 甲 2. 乙", []),
    ("1. 甲x2. 乙", []), ("1. 甲;2. 乙", []),
    ("1.5 寸 2. 乙", []), ("1. 甲 2.5 寸", []),
    ("1. 甲 2.", []), ("1. 2. 乙", []), ("无", []), ("", []),
]


class TestAwaitingDisplay(unittest.TestCase):
    def test_split_numbered_cases(self):
        import tower_app.features.web.chat.mirror_awaiting as aw
        for raw, expected in CASES:
            with self.subTest(raw=raw):
                self.assertEqual(aw.split(raw), expected)

    def test_body_lists_keep_markers_and_escape(self):
        for raw, expected in CASES:
            with self.subTest(raw=raw):
                rendered = mirror_md.render("AWAITING:" + ("\n" if "\n" in raw else " ") + raw)
                if expected:
                    self.assertIn('<ol class="awaiting-items">', rendered)
                    for item in expected:
                        self.assertIn("<li>" + html.escape(item) + "</li>", rendered)
                    self.assertEqual(rendered.count("<li>"), len(expected))
                else:
                    self.assertNotIn("<ol", rendered)
                    if raw not in ("", "无"):
                        self.assertIn(html.escape(raw), rendered)
                    else:
                        self.assertNotIn('class="aw"', rendered)

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_browser_split_matches_python(self):
        import tower_app.features.web.chat.mirror_awaiting as aw
        code = aw.JS + "\nconsole.log(JSON.stringify(" + json.dumps([x[0] for x in CASES]) + ".map(awaitingSplit)));"
        r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [x[1] for x in CASES])

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_reader_top_summary_expanded_escape_and_none(self):
        import tower_app.features.web.chat.mirror_decide as mirror_decide
        for raw, expected in CASES:
            code = '''
const host={innerHTML:'',querySelector:()=>null,addEventListener:()=>{}};
global.window={};global.document={getElementById:()=>host};
''' + mirror_decide.MAIN + '''
const E=s=>s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
window.Decide.attach({aw:RAW,A:{items:[],loaded:true},doc:()=>null,E:E});
console.log(JSON.stringify(host.innerHTML));
'''.replace('RAW', json.dumps(raw))
            with self.subTest(raw=raw):
                r = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, 0, r.stderr)
                rendered = json.loads(r.stdout)
                if expected:
                    self.assertIn('<ol class="awaiting-items">', rendered)
                    self.assertIn(html.escape(expected[0]) + f' · 等 {len(expected)} 件', rendered)
                    self.assertIn('<li>' + html.escape(expected[-1]) + '</li>', rendered)
                elif raw in ('', '无'):
                    self.assertEqual(rendered, '')
                else:
                    self.assertNotIn('<ol', rendered)
                    self.assertIn(html.escape(raw), rendered)

    def test_multiline_body_consumes_all_following_numbered_lines(self):
        raw = '前文\nAWAITING:\n1. 用户批 <方案>\n2、用户定 8090\n\n后文'
        rendered = mirror_md.render(raw)
        self.assertEqual(rendered.count('<ol'), 1)
        self.assertIn('<li>1. 用户批 &lt;方案&gt;</li>', rendered)
        self.assertIn('<li>2、用户定 8090</li>', rendered)
        self.assertIn('<p>后文</p>', rendered)
        self.assertIn('<p>前文</p>', rendered)
        many = mirror_md.render('AWAITING:\n1. 甲\n2. 乙\n3. 丙\n4. 丁\n5. 戊\n6. 己\n正文')
        self.assertIn('<li>5. 戊</li><li>6. 己</li></ol></div>', many)  # 卡片有收起按钮，不设条数上限
        self.assertIn('<p>正文</p>', many)
        stopped = mirror_md.render('AWAITING:\n1. 单件\n普通正文\n2. 正文')
        self.assertIn('>1. 单件</span></div>', stopped)
        self.assertIn('<p>普通正文</p>', stopped)
        self.assertIn('<ol start="2"><li>正文</li></ol>', stopped)
        self.assertNotIn('class="aw"', mirror_md.render('AWAITING:\n\n1. 正文'))
        self.assertIn('<pre><code>AWAITING:\n1. 甲\n2. 乙</code></pre>',
                      mirror_md.render('```\nAWAITING:\n1. 甲\n2. 乙\n```'))

    def test_numeric_content_after_non_decimal_marker(self):
        import tower_app.features.web.chat.mirror_awaiting as aw
        for raw in ('1、8090 部署 2）9000 配置', '①8090 部署 ②9000 配置'):
            self.assertEqual(len(aw.split(raw)), 2)


class TestChatAwaitingCards(unittest.TestCase):
    def test_other_keywords_match_exact_requested_rules(self):
        for text in ("Codex 在做 X", "在跑构建", "任务进行中", "正在跑测试", "测试中", "待我审", "我审", "我来审", "已派", "已排"):
            with self.subTest(text=text):
                self.assertTrue(aw.is_other(text))
        for who in ("Codex", "codex", "会话", "部署台", "总管", "客户", "测试", "CI", "构建", "对方", "别人"):
            with self.subTest(who=who):
                self.assertTrue(aw.is_other("3）等  " + who + " 回复"))
        for text in ("待确认方案", "用户确认交付", "等待反馈", "等CODEX回复", "等待客户回复", "测试完成"):
            with self.subTest(text=text):
                self.assertFalse(aw.is_other(text))

    def test_user_requirements_override_other_keywords_after_number(self):
        for marker in ("", "1. ", "2、", "3）", "4)", "⑤"):
            for requirement in ("等你拍板，Codex在做", "Codex在跑，等你确认", "你回复后我来审", "要你确认已排内容", "你确认后跑测试"):
                with self.subTest(marker=marker, requirement=requirement):
                    self.assertFalse(aw.is_other(marker + requirement))

    def test_no_action_items_stay_in_the_user_card_even_when_they_mention_others(self):
        """「无需操作」「无」开头的条目不算等别人：留在「在等你」卡里，由前端置灰、不计数。"""
        for text in ("1. 无需操作，Codex 还在跑测试", "2、无需你操作，等部署台合完", "3）无", "4. 无。"):
            self.assertFalse(aw.is_other(text), text)
        self.assertTrue(aw.is_other("5. 无法确认，等 Codex 回复"))  # 「无法」不是「无」
        cards = aw.chat_cards("1. 要拍的，做不做 2. 无需操作，Codex 在跑 3. Codex 在跑测试")
        self.assertEqual(cards.count('class="aw"'), 1)
        self.assertEqual(cards.count('class="aw-others"'), 1)
        self.assertIn("2. 无需操作，Codex 在跑", cards.split('class="aw-others"')[0])

    def test_mixed_cards_keep_original_numbers_and_order(self):
        text = "1. 确认方案 2）Codex在做 X 3、确认时间 4)待我审"
        self.assertEqual(re.sub(r' data-ak="[0-9a-f]{12}"', '', aw.chat_cards(text)),
                         '<div class="aw"><b>在等你</b><button type="button" class="awfold" data-awfold="1" aria-expanded="true">收起</button><ol class="awaiting-items">'
                         '<li>1. 确认方案</li><li>3、确认时间</li></ol></div>'
                         '<div class="aw-others"><b>在等别人</b><ol class="awaiting-items">'
                         '<li>2）Codex在做 X</li><li>4)待我审</li></ol></div>')

    def test_one_kind_renders_only_one_card(self):
        for text, wanted, unwanted in (("①确认方案 ②要你确认已派内容", "aw", "aw-others"),
                                      ("①Codex在做 ②待我审", "aw-others", "aw")):
            with self.subTest(text=text):
                out = aw.chat_cards(text)
                self.assertIn(f'class="{wanted}"', out)
                self.assertNotIn(f'class="{unwanted}"', out)
                self.assertEqual(out.count("<div"), 1)
                self.assertIn("①", out)
                self.assertIn("②", out)

    def test_single_line_preserves_number_and_classifies(self):
        for text, cls, title in (("1. 待我审", "aw-others", "在等别人"),
                                 ("④你确认后我来审", "aw", "在等你"),
                                 ("等客户回复", "aw-others", "在等别人"),
                                 ("确认方案", "aw", "在等你")):
            with self.subTest(text=text):
                fold = '<button type="button" class="awfold" data-awfold="1" aria-expanded="true">收起</button>' if cls == "aw" else ""
                self.assertEqual(re.sub(r' data-ak="[0-9a-f]{12}"', '', aw.chat_cards(text)), f'<div class="{cls}"><b>{title}</b>{fold}<span>{text}</span></div>' + ("" if cls == "aw" else aw.EMPTY))

    def test_safe_output_and_empty_values(self):
        self.assertEqual(aw.chat_cards(""), "")
        for text in (" 无 ", "NONE", "无。"):
            self.assertEqual(aw.chat_cards(text), aw.EMPTY)  # 看不见的标记：告诉页面上一份清单了结了
        text = '1. <img onerror="x"> & 确认 2. Codex在做 <script>x</script>'
        out = aw.chat_cards(text)
        self.assertIn('&lt;img onerror=&quot;x&quot;&gt; &amp;', out)
        self.assertIn('&lt;script&gt;x&lt;/script&gt;', out)
        self.assertNotIn('<img', out)
        self.assertNotIn('<script', out)

    def test_default_render_remains_unchanged(self):
        text = "1. 确认 2. Codex在做"
        self.assertEqual(aw.render(text), '<ol class="awaiting-items"><li>1. 确认</li><li>2. Codex在做</li></ol>')
        self.assertEqual(aw.render("1. 待我审"), "")

    def test_inline_callback_only_formats_single_item(self):
        inline = lambda x: "<em>" + html.escape(x) + "</em>"
        self.assertEqual(re.sub(r' data-ak="[0-9a-f]{12}"', '', aw.chat_cards("1. 你确认 <方案>", inline=inline)),
                         '<div class="aw"><b>在等你</b><button type="button" class="awfold" data-awfold="1" aria-expanded="true">收起</button><span><em>1. 你确认 &lt;方案&gt;</em></span></div>')
        self.assertNotIn("<em>", aw.chat_cards("1. 确认 2. Codex在做", inline=inline))


class TestAwaitingDetailsAndKeypoints(unittest.TestCase):
    def test_indented_notes_render_as_collapsible_details_only_when_present(self):
        raw = (
            "AWAITING:\n"
            "1. 你拍 同步旧机：同步（建议）/先不\n"
            "2. 你拍 选方案：A/B（建议 A）\n"
            "  - A 灰度：先切 1 台，最稳\n"
            "  - B 全量：一次全切，风险高\n"
        )
        rendered = mirror_md.render(raw, chat=True)
        import tower_app.features.web.chat.mirror_chat_hl as hl
        rendered = hl.highlight(rendered)
        self.assertEqual(rendered.count('class="aw-det-btn"'), 1)
        self.assertIn('<button type="button" class="aw-det-btn" aria-expanded="false">详情</button>', rendered)
        self.assertIn('<div class="aw-note" hidden="hidden">', rendered)
        self.assertIn('A 灰度：先切 1 台，最稳', rendered)
        self.assertIn('B 全量：一次全切，风险高', rendered)
        self.assertRegex(rendered, '<li data-ak="[0-9a-f]{12}">1. 你拍 同步旧机：同步（建议）/先不</li>')

    def test_single_item_with_notes_also_renders_details(self):
        raw = "AWAITING:\n1. 你拍 选方案：A/B（建议 A）\n  - A：快\n  - B：稳\n"
        rendered = mirror_md.render(raw, chat=True)
        self.assertIn('<button type="button" class="aw-det-btn" aria-expanded="false">详情</button>', rendered)
        self.assertIn('A：快', rendered)

    def test_keypoints_block_renders_separate_kp_card_not_inside_aw(self):
        import tower_app.features.web.chat.mirror_chat_hl as hl
        raw = (
            "排查完根因。\n\n"
            "重点:\n"
            "- 已修完登录超时，测试全过\n"
            "- 风险：旧机未同步\n\n"
            "AWAITING:\n"
            "1. 你拍 同步旧机：同步（建议）/先不\n"
        )
        rendered = hl.highlight(mirror_md.render(raw, chat=True))
        self.assertIn('<div class="kp"><b>重点</b><ul><li>已修完登录超时，测试全过</li><li>风险：旧机未同步</li></ul></div>', rendered)
        self.assertIn('<div class="aw">', rendered)
        # 重点卡必须在 .aw 外部（防止被 tpAw 搬进常驻栏）
        kp_pos = rendered.index('<div class="kp">')
        aw_pos = rendered.index('<div class="aw">')
        self.assertLess(kp_pos, aw_pos)
        self.assertIn('</div><div class="aw">', rendered)
        self.assertNotIn('chat-sec', rendered)

    def test_keypoints_single_line_and_non_chat_untouched(self):
        raw = "重点：今天只改了配置，未动代码。"
        chat_html = mirror_md.render(raw, chat=True)
        self.assertIn('<div class="kp"><b>重点</b><span>今天只改了配置，未动代码。</span></div>', chat_html)
        doc_html = mirror_md.render(raw, chat=False)
        self.assertNotIn('class="kp"', doc_html)
        plain_multi = mirror_md.render("重点:\n1、已改完配置\n旧机待同步\nAWAITING:\n1. 你拍 同步：同步/先不", chat=True)
        self.assertIn('<div class="kp"><b>重点</b><ul><li>已改完配置</li><li>旧机待同步</li></ul></div><div class="aw">', plain_multi)
