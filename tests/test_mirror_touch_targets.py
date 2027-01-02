"""手机上的小按钮：看着小，手指点得到的范围要够；主题不能盖掉手机版式和选中态。都在真浏览器里量。"""
import unittest

from tests import test_mirror_nav_perf as perf
from tests.feature_file import needs, plugin
from tower_plugins.notify import mirror_ui_notify_inbox as inbox
from tower_plugins.todo import mirror_backlog_ui
from tower_app.features.web.chat import mirror_ui_todopanel as todopanel, mirror_ui_waitlist as waitlist
from tests import _theme_fixtures as theme_fx
from tower_app.features.web.core import mirror_settings
from tower_plugins.docs import mirror_docs_ui
from tower_app.features.web.home import mirror_autosort, mirror_ui_hub

company, issues = plugin('company', 'mirror_company_ui'), plugin('issues', 'mirror_issues_ui')
BODY = ('<div class="stg"><div class="stg-h"><b>设置</b><button class="stg-c" id="x">×</button></div></div>'
        '<div class="tpa"><p>上一件</p><button class="tpaw-more" id="more">还有 1 件 ›</button><p>下面</p></div>'
        '<p style="padding:12px"><button class="ni-bell" id="bell"><svg></svg></button></p>'
        '<div id="ni-panel" style="position:relative"><div class="ni-head"><strong>通知</strong><span>5 条</span><button data-op="clear" id="clear">清空</button><button class="ni-set" id="set">设置</button></div></div>'
        '<div class="td"><ul><li><button class="ck" id="ck"></button><span class="tx">一条待办</span><button class="td-edit" id="edit">改</button><button class="rm" id="rm">×</button></li></ul></div>'
        '<main class="cp"><div class="chips"><button id="chip">等你 6</button><button>过期 0</button></div></main>'
        '<main class="ip"><div class="ip-filters">' + '<button id="flt">乙方告警 <small>200</small></button>' + '<button>客户问题 2</button>' * 4 + '</div><button class="ip-refresh" id="ref">刷新</button></main>'
        '<div id="waitlist" style="position:relative;margin-top:20px"><div class="wl-h"><span class="wl-tabs"><button id="wt">全部 22</button><button>工作 15</button></span></div><div class="wl-r"><button class="wl-g urgent" id="wg"><svg></svg></button><a href="#">某条</a></div></div>'
        '<div class="sec"><button class="dytog" id="dy">展开全部 44 份</button></div>'
        '<div class="side"><div class="hub-tabs"><button aria-selected="true">全部</button><button aria-selected="false">工作</button></div>'
        '<div class="srt"><button aria-pressed="true">手动</button><button aria-pressed="false">自动</button></div></div>')

MEASURE = r'''return await page.evaluate(()=>{const out={};
for(const [k,q] of Object.entries({叉:'#x',还有几件:'#more',铃铛:'#bell',清空:'#clear',设置:'#set',勾选:'#ck',改:'#edit',删:'#rm',公司筛选:'#chip',问题筛选:'#flt',刷新:'#ref',等你分类:'#wt',紧急程度:'#wg',展开日报:'#dy'})){const e=document.querySelector(q);e.scrollIntoView({block:'center'});
const r=e.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2,hit=(a,b)=>document.elementFromPoint(a,b)===e||e.contains(document.elementFromPoint(a,b));let w=1,h=1;
for(let i=1;i<60&&hit(x-i,y);i++)w++;for(let i=1;i<60&&hit(x+i,y);i++)w++;for(let i=1;i<60&&hit(x,y-i);i++)h++;for(let i=1;i<60&&hit(x,y+i);i++)h++;const top=document.elementFromPoint(x,y);out[k]=[w,h,hit(x,y)?'':'被盖住：'+(top?top.tagName+'.'+top.className:'屏幕外')];
if(k==='叉')document.querySelector('.stg').remove()}  // 设置弹层铺满全屏，量完就拿走
return out})'''


@unittest.skipUnless(perf.NODE, '需要 node')
class TouchTargetTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def page(self, skin='default'):
        css = mirror_docs_ui.CSS + ''.join(one.CSS for one in (company, issues) if one) + waitlist.LIST_CSS + mirror_backlog_ui.CSS + inbox.CSS + mirror_settings.CSS + todopanel.CSS + mirror_ui_hub.CSS + mirror_autosort.CSS + mirror_autosort.PANEL_CSS + theme_fx.all_skins_css()
        return (f'<!doctype html><html data-theme="dark" data-skin="{skin}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<style>{css}</style><body>{BODY}</body></html>')

    def test_small_buttons_are_easy_to_hit_on_phones(self):
        gone = [name for name, one in (('公司筛选', company), ('问题筛选', issues), ('刷新', issues)) if not one]
        got = self.run_browser(MEASURE, {'width': 390, 'height': 844}, self.page(), phone=True)
        small = {name: got[name] for name in got if name not in gone and (got[name][2] or got[name][1] < 40 or got[name][0] < 30)}
        self.assertEqual(small, {}, '点得到的宽、高（像素）')

    @needs('issues')
    def test_issue_send_row_is_finger_sized_on_phones_only(self):
        targets = [dict(name='工作总管', pane='w9:p1', agent='claude')]
        head = '<article class="ip-row"><div class="ip-meta">%s%s</div><p class="ip-text">正文</p></article>'
        metas = ['<b>ABCD260000001</b><strong>%s</strong><time>12-23 17:51</time><span class="ip-tag">文档监控</span><small>已推送</small>' % name
                 for name in ('停', '来信没建票', '回填结果对不上', '邮件附件解析结果异常', '来信改用规则判断又补了一句')] + ['<time>12-23</time><span class="ip-tag">飞书台账</span><b>280000002</b>']
        rows = ''.join(head % (meta, issues.send.button('ledger', {}, targets).replace('</select>', '<option>工作总管（claude）</option></select>')) for meta in metas)
        off = head % (metas[1], issues.send.button('ledger', {}, []))
        client = '<article class="ip-row client"><div class="ip-meta"><b>客户</b><select data-client-status><option>处理中</option></select></div><p class="ip-text">正文</p></article>'
        look = r"""const out={};for(const [w,ui] of SIZES){await page.setViewportSize({width:w,height:844});out[w+'/'+ui]=await page.evaluate(ui=>{document.documentElement.dataset.ui=ui;document.documentElement.style.setProperty('--ui',ui/100);const r=e=>e.getBoundingClientRect(),all=q=>[...document.querySelectorAll(q)];
return {高:[...new Set(all('.ip-target,.ip-send').map(e=>Math.round(r(e).height)))],下拉宽:Math.round(Math.min(...all('.ip-target').map(e=>r(e).width))),靠右:Math.max(...all('.ip-send').map(e=>Math.abs(r(e.closest('.ip-meta')).right-r(e).right))),
分家:all('.ip-to').filter(e=>{const [a,b]=[...e.children].map(r);return Math.abs(a.top+a.bottom-b.top-b.bottom)>4}).length,客户下拉高:Math.round(r(all('[data-client-status]')[0]).height),溢出:document.documentElement.scrollWidth-innerWidth}},ui)}return out"""
        page = (f'<!doctype html><html data-theme="light"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>{issues.CSS}</style>'
                f'<body><main class="ip"><section>{rows}{off}</section><section class="ip-client">{client}</section></main></body></html>')
        sizes = [[w, ui] for w in (320, 360, 375, 390, 430, 600) for ui in ('100', '145')]
        for size, got in self.run_browser(look.replace('SIZES', str(sizes)), {'width': 390, 'height': 844}, page, phone=True).items():
            self.assertEqual((got['高'], got['分家'], got['溢出']), ([40], 0, 0), size)
            self.assertLess(got['靠右'], 1, size)
            self.assertGreaterEqual(got['下拉宽'], 130, size)  # 接收方看得清
            self.assertLess(got['客户下拉高'], 40, size)  # 客户问题那种行没有发送钮，不受影响
        got = self.run_browser(look.replace('SIZES', "[[1200,'100']]"), {'width': 1200, 'height': 844}, page)['1200/100']
        self.assertEqual((got['下拉宽'], got['分家'], got['溢出']), (150, 0, 0))  # 电脑上不变
        self.assertLess(max(got['高']), 28)

    def test_skins_keep_selected_tabs(self):
        for skin in ('opus', 'starry', 'tivano'):
            got = self.run_browser(r'''return await page.evaluate(()=>{const s=q=>getComputedStyle(document.querySelector(q)),k=q=>[s(q).backgroundColor,s(q).borderTopColor,s(q).color,s(q).fontWeight].join('|');
return {归属:k('.hub-tabs [aria-selected=true]')!==k('.hub-tabs [aria-selected=false]')}})''', {'width': 390, 'height': 844}, self.page(skin), phone=True)
            self.assertEqual(got, {'归属': True}, skin)


if __name__ == '__main__':
    unittest.main()
