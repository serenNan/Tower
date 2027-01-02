"""会话页外观：真浏览器拿整份会话样式量位置——菜单在最上面、输入区连成一块、浮钮不压字、两侧对齐、圆点对首行、手指够得着。"""
import json
import unittest

from tests import test_mirror_nav_perf as perf
from tests.test_mirror_float_overlap import PILLS
from tower_app.features.web.chat import mirror_sessions_ui as ui
from tower_app.features.web.core.mirror_ui_morebtn import BACKDROP
from tower_plugins.browser import mirror_ui_browser as browser_ui
from tests import feature_file
from tests import _theme_fixtures as theme_fx
starry = theme_fx.starry_fixture()
tivano = theme_fx.tivano_fixture()

IMG = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='900' height='600'/%3E"
PEER = '<div class="b peer pline"><details class="pmd"><summary><span class="who">来自 别的会话</span><span class="ps">一句话</span></summary><div class="in">展开的正文</div></details></div>'
CHAT = ('<div class="b ai"><div class="in"><div class="chat-sec"><div class="chat-sec-title"><strong>标题</strong></div><p>正文</p></div></div></div>'
        '<div class="b me"><div class="in">问</div><button class="tn-edp" type="button" aria-label="编辑"></button></div>'
        '<div class="b tg"><button class="tool-summary" type="button">执行过程</button></div><div class="b ai"><div class="in">答</div></div>'
        + PEER * 2 +
        '<div class="b ai"><div class="in">答</div></div>'
        f'<div class="b ai"><div class="in"><p>看图</p><a class="sf-photo"><img src="{IMG}"></a></div></div>'
        '<div class="aw"><b>在等你</b><div class="awbtn-row"><div class="awbtn-controls"><button class="rec">上线（建议）</button><button class="no">先不上</button>'
        '<span class="awbtn-acts"><button>完成</button><button>解释</button></span></div></div></div><p style="height:900px">长</p>')
PAGE = ('<!doctype html><html data-skin="SKIN" data-theme="THEME" data-tabs="docs orders quota"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>'
        + perf.TOKENS + ui.CSS + browser_ui.CSS + tivano.CSS + starry.CSS + '</style><body><div id="sw"></div><div class="wrap"><main id="main" class="main">'
        '<div class="head hm"><div class="hl"></div><div class="acts"><button class="pill ico tbh" id="pin">钉</button><details class="menu"><summary class="pill ico">⌄</summary>' + BACKDROP + '<div class="pop"><p style="width:180px;height:300px">菜单</p></div></details></div></div>'
        '<div class="tn-wl" id="tip" style="position:fixed;z-index:41;top:50px;left:50%;right:0;transform:translateX(-50%);width:200px;height:60px">提醒条</div>'
        '<div class="cw qj-in lat-on"><div class="chat" id="chat">' + CHAT + '</div><button type="button" class="latest" id="latest" style="display:block">↓ 最新</button>' + PILLS + '</div>'
        '<div class="bgrun" id="bgrun"><span class="bgrun-text">命令运行中</span><button class="bgrun-btn">转后台</button></div>'
        '<form class="say" id="say"><button type="button" class="plus">+</button><textarea id="txt"></textarea></form>'
        '<div class="modelbar" id="modelbar">模型</div><div class="stbar" id="stbar"><span class="pj">Tower</span> <span class="gt">git:(</span><span class="br">worktree-a-very-very-very-long-branch-name*</span>'
        '<span class="gt">)</span> <span class="a">+175</span> <span class="x">-12</span></div></main></div></body></html>')


def page(skin='default', theme='light'):
    return PAGE.replace('SKIN', skin).replace('THEME', theme)


@unittest.skipUnless(perf.NODE, '需要 node')
class SessionLook(unittest.TestCase):
    def ask(self, js, wide=False, **kw):
        size = {'width': 1440, 'height': 900} if wide else {'width': 390, 'height': 844}
        return perf.PerfDockLayoutTest.run_browser(self, 'return await page.evaluate(()=>{const q=s=>document.querySelector(s),r=s=>q(s).getBoundingClientRect();' + js + '});',
                                                   size, page(**kw), phone=not wide)

    def test_open_menu_is_on_top_of_floating_tips(self):
        got = self.ask("const at=()=>{const t=r('#tip');return !!document.elementFromPoint(t.left+150,t.top+30).closest('.menu')};"
                       "const shut=at();q('.menu').open=true;return [shut,at()]")
        self.assertEqual(got, [False, True])

    def test_phone_text_has_equal_margins_and_awaiting_buttons_stay_on_one_row(self):
        got = self.ask("q('#chat').style.setProperty('--orb-gap','48px');const s=getComputedStyle(q('.chat')),t=s=>Math.round(r(s).top+r(s).height/2);return [s.paddingLeft===s.paddingRight,Math.abs(t('.aw .rec')-t('.awbtn-acts button'))<=1]")
        self.assertEqual(got, [True, True])

    def test_floating_buttons_stand_below_the_text_except_when_typing(self):
        js = ("const c=r('#chat'),out=['#latest','.qj'].map(s=>r(s).top>=c.bottom-1);document.body.classList.add('kb');"
              "return [...out,Math.round(r('.cw').bottom-r('#chat').bottom)]")
        self.assertEqual(self.ask(js), [True, True, 0])
        self.assertEqual(self.ask(js, wide=True)[:2], [True, True])

    def test_wide_rail_layout_makes_room_only_while_latest_is_shown(self):
        got = self.ask("q('.cw').classList.add('lw');const gap=()=>Math.round(r('.cw').bottom-r('#chat').bottom);"
                       "const on=[gap(),r('#latest').top>=r('#chat').bottom-1];q('#latest').style.display='none';q('.cw').classList.remove('lat-on');return [...on,gap()]", wide=True)
        self.assertEqual(got, [48, True, 0])

    @unittest.skipUnless(feature_file.has('steward'), '没装管家')
    def test_steward_menu_glyph_stays_centred_in_the_round_button(self):
        from tower_plugins.steward.mirror_steward_chat import MAIN_CSS
        got = self.ask("const s=document.createElement('style');s.textContent=" + json.dumps(MAIN_CSS) + ";document.head.append(s);return getComputedStyle(q('.qnav-dot'),'::after').position")
        self.assertEqual(got, 'static')

    def test_first_heading_does_not_push_the_answer_below_its_dot(self):
        self.assertEqual(self.ask("return Math.round(r('.b.ai .chat-sec-title').top-r('.b.ai').top)"), 0)

    def test_photo_frame_hugs_the_picture(self):
        got = self.ask("return [r('.sf-photo').width-r('.sf-photo img').width]", wide=True)
        self.assertLess(got[0], 3)  # 只差外框那两条细边

    def test_git_line_stays_on_one_row_and_keeps_the_numbers(self):
        got = self.ask("const t=s=>Math.round(r(s).bottom);return [Math.abs(t('#stbar .x')-t('#stbar .pj'))<=2,r('#stbar .x').right<=r('#stbar').right,q('#stbar .br').scrollWidth>q('#stbar .br').clientWidth,q('#stbar .pj').scrollWidth<=q('#stbar .pj').clientWidth+1]")
        self.assertEqual(got, [True] * 4)  # 先缩分支名，短项目名不动
        got = self.ask("const b=q('#stbar .br');b.textContent='main*';const t=document.createRange();t.selectNodeContents(b);return b.getBoundingClientRect().width-t.getBoundingClientRect().width")
        self.assertLess(got, 1)  # 短分支名后面不留空档
        for skin in ('default', 'tivano'):  # 项目名也长：两个名字一起收，改动数还在，右边不再留 40px
            got = self.ask("q('#stbar .pj').textContent='a-very-long-project-name';return [r('#stbar .x').right<=r('#stbar').right,q('#stbar .x').scrollWidth<=q('#stbar .x').clientWidth+1,r('#stbar .a').width>20]", skin=skin)
            self.assertEqual(got, [True, True, True], skin)

    def test_small_buttons_answer_a_finger_40px_tall(self):
        got = self.ask("const out={};for(const s of ['.tn-edp','.tool-summary','.pline summary','.bgrun-btn','.qnav-dot','.say .plus']){const e=q(s);e.scrollIntoView({block:'center'});"
                       "const b=r(s),x=b.left+b.width/2,y=b.top+b.height/2;let n=0;for(let d=-19.5;d<=19.5;d++){const h=document.elementFromPoint(x,y+d);if(h&&(h===e||e.contains(h)))n++}out[s]=n}return out")
        self.assertEqual({k: v for k, v in got.items() if v < 40}, {})

    def test_consecutive_peer_messages_do_not_steal_each_others_taps(self):
        got = self.ask("const [a,b]=document.querySelectorAll('.pline summary'),x=a.getBoundingClientRect().bottom<=b.getBoundingClientRect().top+.5;a.parentNode.open=true;"
                       "const t=a.parentNode.querySelector('.in').getBoundingClientRect();return [x,a.getBoundingClientRect().bottom<=t.top+.5]")
        self.assertEqual(got, [True, True])

    @unittest.skipUnless(feature_file.has('creator'), '没装运营')
    def test_writer_page_keeps_its_own_words_on_the_tool_line(self):
        from tower_plugins.creator.chat import SKIN
        got = self.ask("const s=document.createElement('style');s.textContent=" + json.dumps(SKIN) + ";document.head.append(s);return getComputedStyle(q('.tool-summary'),'::after').content")
        self.assertEqual(got, '"执行过程"')

    def test_subagent_page_without_wrapper_still_keeps_text_clear_of_the_dot(self):
        got = self.ask("const m=q('#main'),c=q('.cw');for(const e of [...c.children])m.insertBefore(e,c);c.remove();document.documentElement.append(document.createElement('tower-voice'));"
                       "const p=getComputedStyle(q('#chat'));return r('#chat').right-parseFloat(p.paddingRight)<=r('.qnav-dot').left")
        self.assertTrue(got)

    def test_latest_stays_clear_of_jump_buttons_when_a_side_panel_covers_the_rail(self):
        for cls in ("document.body.classList.add('spo')", "document.body.classList.add('nofr')", "document.documentElement.classList.add('mac-browser-open')"):
            got = self.ask(cls + ";const m=q('#main');m.classList.add('railon');m.style.width='640px';m.style.flex='none';return [r('.cw').width,r('#latest').left-r('.cw').left<60,r('#latest').right<r('.qj').left]", wide=True)
            self.assertEqual(got[1:], [True, True], (cls, got))

    def test_tivano_phone_without_git_keeps_the_gap_under_the_composer(self):
        got = self.ask("q('#stbar').hidden=true;const c=getComputedStyle(q('#say')),mb=parseFloat(c.marginBottom);return [mb>=8&&mb<28,c.borderBottomLeftRadius!=='0px']", skin='tivano')
        self.assertEqual(got, [True, True])

    def test_own_bubble_keeps_the_theme_colour_and_its_time_lines_up(self):
        """气泡样式：自己的话带主题色、换主题跟着变，访客是另一种色；电脑上时间右边和气泡右边齐，编辑钮不占那边；手机上铅笔排在时间右边，同一行不压着。"""
        setup = ("const h=document.documentElement;h.dataset.chatStyle='bubble';const m=q('.b.me'),w=document.createElement('div');w.className='wm';w.textContent='你 · 00:11';"
                 "w.append(q('.tn-edp'));m.append(w);const bg=()=>getComputedStyle(q('.b.me>.in')).backgroundColor;")
        for wide in (False, True):
            got = self.ask(setup + "const t=document.createRange();t.selectNodeContents(w.firstChild);const gap=Math.abs(r('.b.me>.in').right-t.getBoundingClientRect().right),T=t.getBoundingClientRect(),E=r('.tn-edp'),ok=" + str(wide).lower() + "?[gap<=1,E.right<=T.left+4]:[E.left>=T.right,E.right<=innerWidth&&Math.abs((E.top+E.bottom-T.top-T.bottom)/2)<=4];"
                           "h.style.setProperty('--acc','rgb(255,0,0)');const a=bg();h.style.setProperty('--acc','rgb(0,0,255)');const b=bg();m.classList.add('guest');const g=bg();m.className='b me pend queued';const dash=getComputedStyle(q('.b.me>.in')).borderTopStyle;return [...ok,a!==b,b!==g,dash]", wide=wide)
            self.assertEqual(got, [True, True, True, True, 'dashed'], wide)

    def test_line_icons_replace_emoji(self):
        got = self.ask("return ['.bgrun','.tn-edp'].map(s=>{const c=getComputedStyle(q(s),'::before');return [c.content,(c.maskImage||c.webkitMaskImage).startsWith('url(')]})")
        self.assertEqual(got, [['""', True]] * 2)
        self.assertNotIn('✎', ui.CSS)
        self.assertNotIn('⏳', ui.CSS + ui.JS)

    def test_tivano_composer_is_one_block_and_hidden_icon_stays_hidden(self):
        got = self.ask("document.documentElement.classList.add('desktop-toolbar');const g=(a,b)=>Math.round(r(b).top-r(a).bottom),c=s=>getComputedStyle(q(s));"
                       "return [g('#say','#modelbar'),g('#modelbar','#stbar'),c('#say').borderBottomLeftRadius,c('#stbar').borderTopLeftRadius,c('#stbar').borderBottomLeftRadius!=='0px',c('#pin').opacity]", wide=True, skin='tivano')
        self.assertEqual(got, [0, 0, '0px', '0px', True, '0'])

    def test_starry_secondary_buttons_have_a_visible_edge(self):
        edge = self.ask("return [getComputedStyle(q('.aw .no')).borderTopColor, getComputedStyle(q('.awbtn-acts button')).borderTopWidth]", wide=True, skin='starry', theme='dark')
        self.assertEqual(edge, ['rgba(228, 232, 246, 0.34)', '0px'])


if __name__ == '__main__':
    unittest.main()
