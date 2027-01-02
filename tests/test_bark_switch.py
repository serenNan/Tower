"""手机 Bark 的总开关和分类开关：只记关掉的；每个往手机发的出口都要过它；关着不推、不算失败、打开后不补推旧的。
真正发请求的地方一律 mock，不联网。
接口和会话推送这两处的用例在 test_mirror_bark.py。"""
import html
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import PRIVATE, ROOT, test_mirror_server  # noqa: F401  把 scripts 目录放进导入路径
import tower_plugins.notify.bark_switch as switch
import tower_plugins.notify.mirror_push as mirror_push
import tower_plugins.notify.mirror_ui_bark as ui
from tests.feature_file import has, needs, plugin
notice, proxy_bark = plugin('orders', 'notice'), plugin('proxy_switch', 'bark')
from tower_app.features.web.core import mirror_settings
import tg_bark

CODE = [*(ROOT / one for one in ('tower_app', 'tower_plugins', 'skills', 'tools')), *(PRIVATE / one for one in ('plugins', 'scripts', 'workbuddy'))]  # 自己装的也得先看开关


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / 'bark-switch.json'
        env = mock.patch.dict(os.environ, {'TOWER_BARK_SWITCH': str(self.file), 'BARK_KEY': 'k'})
        env.start()
        self.addCleanup(env.stop)


class Store(Base):
    def test_default_on_and_only_off_recorded(self):
        self.assertTrue(all(switch.allowed(kind) for kind in switch.KINDS))
        switch.set_on('tunnel', False)
        self.assertEqual(json.loads(self.file.read_text()), {'off': ['tunnel']})
        self.assertEqual([kind for kind in switch.KINDS if not switch.allowed(kind)], ['tunnel'])
        switch.set_on('tunnel', True)
        self.assertEqual(json.loads(self.file.read_text()), {'off': []})

    def test_master_covers_everything_and_keeps_each_setting(self):
        switch.set_on('tg', False)
        switch.set_on(switch.ALL, False)
        self.assertFalse(any(switch.allowed(kind) for kind in switch.KINDS))
        switch.set_on(switch.ALL, True)
        self.assertEqual([kind for kind in switch.KINDS if not switch.allowed(kind)], ['tg'])

    def test_broken_file_counts_as_on_and_can_be_rewritten(self):
        for broken in ('', '{', '[]', '{"off": "tg"}', '{"off": [1, null]}'):
            self.file.write_text(broken)
            self.assertEqual(switch.off(), [], broken)
            self.assertTrue(switch.allowed('tg'), broken)
        switch.set_on('tg', False)
        self.assertEqual(switch.off(), ['tg'])

    def test_setting_of_an_absent_plugin_survives(self):
        self.file.write_text('{"off": ["gone_plugin", "tg"]}')
        switch.set_on('tg', True)
        self.assertEqual((switch.off(), json.loads(self.file.read_text())), ([], {'off': ['gone_plugin']}))

    @needs('proxy_switch')
    def test_legacy_alias_keeps_user_off_setting(self):
        self.file.write_text('{"off": ["proxy"]}')
        self.assertFalse(switch.allowed('proxy_switch'))
        self.assertIn('proxy_switch', switch.off())
        switch.set_on('proxy_switch', True)
        self.assertTrue(switch.allowed('proxy_switch'))
        self.assertEqual(json.loads(self.file.read_text()), {'off': []})
        self.file.write_text('{"off": ["proxy"]}')
        switch.set_on('proxy_switch', False)
        self.assertEqual(json.loads(self.file.read_text()), {'off': ['proxy_switch']})

    @needs('wb_login')
    def test_workbuddy_kept_off_after_rename(self):
        """WorkBuddy 改由插件自己声明，以前关掉的不能又响起来。"""
        self.file.write_text('{"off": ["workbuddy"]}')
        self.assertFalse(switch.allowed('wb_login'))
        self.assertEqual(switch.off(), ['wb_login'])

    def test_absent_plugin_kept_off_stays_quiet(self):
        """插件拿掉了，它的定时任务还在往外发：关过的照样不响。"""
        self.file.write_text('{"off": ["gone_plugin"]}')
        self.assertFalse(switch.allowed('gone_plugin'))
        self.assertTrue(switch.allowed('other_gone'))

    def test_change_seen_by_other_processes_at_once(self):
        """接单、每晚测试这些是另外的进程：每次都从文件看，不留旧的。"""
        self.assertTrue(switch.allowed('tunnel'))
        self.file.write_text('{"off": ["tunnel"]}')
        self.assertFalse(switch.allowed('tunnel'))


class Senders(Base):
    """四个往手机发的出口：关了不发请求，也不当成发送失败。"""

    def sends(self, kind, target, run):
        out = []
        for state in ('on', kind, switch.ALL):
            for one in (kind, switch.ALL):
                switch.set_on(one, one != state)
            with mock.patch(target) as opened:
                opened.return_value.__enter__.return_value.read.return_value = b'{"code":200}'
                result = run()
            out.append((opened.call_count, result))
        return out

    def test_every_exit_obeys(self):
        pane = {'id': 'w1:p1', 'name': '测试'}
        if has('nightly'):
            self.assertEqual(self.sends('nightly', 'tg_bark._urlopen', lambda: tg_bark.notify('标题', '正文', 'nightly')),
                             [(1, True), (0, None), (0, None)])
        self.assertEqual(self.sends('tg', 'tg_bark._urlopen', lambda: tg_bark.notify('标题', '正文')), [(1, True), (0, None), (0, None)])
        if has('orders'):
            self.assertEqual(self.sends('orders', 'tg_bark._urlopen', lambda: notice.push('标题', '正文')), [(1, True), (0, False), (0, False)])
        if has('proxy_switch'):
            self.assertEqual(self.sends('proxy_switch', 'urllib.request.urlopen', lambda: proxy_bark.notify('正文')), [(1, None), (0, None), (0, None)])
        self.assertEqual(self.sends('chat', 'tg_bark._urlopen', lambda: mirror_push.send(pane, '完成', 'http://x')), [(1, None), (0, None), (0, None)])

    def test_no_new_exit_bypasses_the_switch(self):
        """仓库里凡是写了 Bark 地址的，都得先看开关；以后新加来源漏了，这里直接报错。"""
        exits = {}
        for folder in CODE:
            for path in folder.rglob('*'):
                if path.suffix not in ('.py', '.sh', '.js', '.mjs') or 'node_modules' in path.parts:
                    continue
                text = path.read_text(encoding='utf-8', errors='ignore')
                if 'api.day.app/' in text:
                    exits[path.as_posix()] = bool(re.search(r'(?<!def )\b(key_for|allowed)\(|ask\(["\']notify\.allowed["\']', text))
        self.assertEqual(len(exits), 2 + 2 * has('orders') + has('proxy_switch'), exits)
        self.assertTrue(all(exits.values()), exits)

    def test_sources_say_what_they_are(self):
        """各来源要带上自己的类别，不然会算到 Telegram 头上，单独关不掉。"""
        said = {}
        for path in [one for folder in CODE for one in folder.rglob('*.py')]:
            text = path.read_text(encoding='utf-8')
            for kind in re.findall(r'''(?:notify|key_for|allowed|ask\(["']notify\.allowed["'],)\s*\(?[^\n]*?['"](%s)['"][,)]''' % '|'.join(switch.KINDS), text):
                said.setdefault(kind, path.name)
        self.assertEqual(set(switch.SHOWN), set(said) & set(switch.SHOWN), said)


class Panel(unittest.TestCase):
    def test_every_switch_on_the_settings_page(self):
        self.assertIn('data-cat="notify"', mirror_settings.PANEL)
        self.assertEqual(re.findall(r'data-bark="(\w+)"', mirror_settings.PANEL), [switch.ALL, *switch.SHOWN])
        self.assertIn('/bark-switch', ui.inject('<html><head></head><body></body></html>', 'tok'))

    @needs('nightly', 'orders', 'wb_login')
    def test_switches_in_browser(self):
        """点开关立刻变、按点的先后存；总开关盖住下面的但不改它们；没存上就退回去并说明；会话的两处开关跟着变，点了去设置。"""
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        import tower_app.features.web.home.mirror_ui_linetag as tags
        row = '<div class="pr"><a data-pid="one"><span class="tx">测试<span class="row-bottom"></span></span></a></div>'
        inner = ui.inject('<!doctype html><head><meta charset="utf-8"><script>window.fetch=(...call)=>parent.fetch(...call)</script></head><body><div id="main" data-pid="one">' + ui.button() + '</div></body>', 'tok')
        fixture = ui.inject('<!doctype html><head><meta charset="utf-8"><style>' + mirror_settings.CSS + tags.LT_CSS + '</style></head><body><div class="wlg"></div><div id="main" data-pid="one">'
                            + ui.button() + '</div><div class="side">' + row + f'</div><iframe style="position:fixed;left:0;bottom:0" srcdoc="{html.escape(inner)}"></iframe>' + mirror_settings.BTN + mirror_settings.PANEL
                            + """<script>const sl=document.querySelector('.side'),sent=[];let off=['orders'],broken=false;
        window.fetch=async(url,opts)=>{
          if(url==='/bark-switch'&&opts.body){const {kind,on}=JSON.parse(opts.body);sent.push([kind,on]);await new Promise(done=>setTimeout(done,40));
            if(broken)return new Response('',{status:500});off=off.filter(one=>one!==kind).concat(on?[]:[kind])}
          else if(opts?.body)sent.push([url,JSON.parse(opts.body).on]);
          return new Response(JSON.stringify(url==='/bark-switch'?{off}:url==='/bark-panes'?{panes:['one'],...(off.some(one=>one==='all'||one==='chat')?{off:true}:{})}:
            url==='/desktop-panes'?{muted:[]}:{items:[],unread:0}))};
        """ + tags.LT_JS + '</script>' + mirror_settings.JS + '</body>', 'tok')
        got = PerfDockLayoutTest.run_browser(self, """
        page.setDefaultTimeout(4000);
        const out=[],box=kind=>page.locator(`#ntSet [data-bark="${kind}"]`),note=()=>page.textContent('#ntMsg');
        const state=()=>page.evaluate(()=>[...document.querySelectorAll('#ntSet [data-bark]')].filter(x=>!x.checked).map(x=>x.dataset.bark).concat(document.querySelector('.nts-list [data-bark]').disabled?'下面点不动':[]));
        const saved=text=>page.waitForFunction(text=>document.querySelector('#ntMsg').textContent===text,text);
        const shut=()=>page.click('#stg .stg-c'),on=()=>page.evaluate(()=>[...document.querySelectorAll('.bark-btn,.notify-menu input')].map(x=>x.matches('.on,:checked')));
        const orb=()=>page.evaluate(()=>getComputedStyle(document.querySelector('tower-voice')||document.documentElement.appendChild(document.createElement('tower-voice'))).visibility);
        out.push(await orb());await page.click('.ni-bell');await page.click('.ni-set');
        await page.waitForFunction(()=>!document.querySelector('#ntSet [data-bark]').disabled);
        out.push([await page.locator('#ni-panel').isVisible(),await state(),await orb()]);  // 语音圆钮不压着开关
        await box('tg').click();await box('nightly').click();await box('tg').click();out.push(await state());
        await saved('已保存');await page.waitForFunction(()=>sent.length===3&&off.length===2);out.push([await state(),await page.evaluate(()=>sent)]);
        await page.evaluate(()=>{broken=true});await box('resident').click();out.push(await state());
        await saved('没保存上，请再点一次');out.push(await state());await page.evaluate(()=>{broken=false});
        await box('all').click();out.push(await state());await saved('已保存');await shut();
        await page.click('.bark-btn');const go=page.locator('.notify-menu label button');await go.waitFor();
        out.push([await go.textContent(),await on()]);
        await go.click();out.push([await page.locator('.notify-menu').count(),await page.locator('#ntSet').isVisible()]);await shut();
        const chat=page.frameLocator('iframe');  // 嵌在别的页面里的会话：自己没有设置，由外面的页面打开
        await chat.locator('.bark-btn').click();await chat.locator('.notify-menu button').waitFor();await chat.getByText('手机 Bark').click({position:{x:20,y:20}});
        await page.locator('#ntSet').waitFor();out.push(await chat.locator('.notify-menu').count());await page.keyboard.press('Escape');await page.locator('#ntSet').waitFor({state:'hidden'});
        await page.click('.side a',{button:'right'});const phone=page.locator('.lt-menu [role=menuitemcheckbox]').first();
        await page.waitForSelector('.lt-menu [data-covered=true]');out.push(await phone.getAttribute('aria-checked'));
        await phone.click();out.push([await page.locator('.lt-menu').count(),await page.locator('#ntSet').isVisible()]);
        await page.waitForFunction(()=>!document.querySelector('#ntSet [data-bark]').disabled);
        await box('all').click();await saved('已保存');out.push(await state());await shut();
        await page.waitForFunction(()=>document.querySelector('iframe').contentDocument.querySelector('.notify-menu input').checked);
        await page.click('.bark-btn');await page.waitForFunction(()=>document.querySelector('.notify-menu input').checked);out.push([await go.count(),await on()]);
        for(const text of ['手机 Bark','电脑桌面'])await page.locator('.notify-menu label',{hasText:text}).click({position:{x:20,y:20}});  // 点那行的文字也算点开关
        out.push([await page.evaluate(()=>sent.slice(-2)),await page.locator('#ntSet').isVisible(),await page.locator('.notify-menu').count()]);
        return out;
        """, viewport={'width': 1200, 'height': 800}, fixture=fixture)
        self.assertEqual(got, [
            'visible', [False, ['orders'], 'hidden'], ['nightly', 'orders'],
            [['nightly', 'orders'], [['tg', False], ['nightly', False], ['tg', True]]],
            ['nightly', 'orders', 'resident'], ['nightly', 'orders'],
            ['all', 'nightly', 'orders', '下面点不动'],
            [ui.COVERED, [True, False, True]], [0, True], 1, 'false', [0, True],
            ['nightly', 'orders'], [0, [True, True, True]],
            [[['/bark-panes', False], ['/desktop-panes', False]], False, 1]])
