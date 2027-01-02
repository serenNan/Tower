import json, os, tempfile, unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_server as server
from tower_plugins.notify import mirror_ui_bark as ui
from tower_app.features.web.home import mirror_ui_linetag as tags


class Inbox(unittest.TestCase):
    def test_storage(self):
        from tower_plugins.notify import mirror_notify_inbox as inbox
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'items.json'
        self.enterContext(mock.patch.dict(os.environ, TOWER_NOTIFY_INBOX=str(path)))
        legacy = dict(id='a', pane='p', name='n', kind='approval', body='b', ts=1.0, read=False)
        path.write_text(json.dumps([legacy, dict(legacy, id='b', pane='q', read=True)]))
        self.assertEqual([item['id'] for item in json.loads(inbox.get())['items']], ['a'])
        path.write_text('{')
        self.assertEqual(json.loads(inbox.get())['items'], [])
        for index in range(51):
            inbox.add(str(index), 'name', 'approval', 'body')
        data = json.loads(inbox.get())
        self.assertEqual(data['unread'], 50)
        self.assertEqual(data['items'][-1]['pane'], '1')
        old = data['items'][-1]['id']
        inbox.add('1', 'new', '完成', 'done token=private-value')
        self.assertNotIn('private-value', path.read_text())
        def change(op, **args):
            status, raw = inbox.post(dict(op=op, **args))
            self.assertEqual(status, 200)
            return json.loads(raw)
        data = change('dismiss', id=old)
        self.assertEqual(data['unread'], 50)
        self.assertEqual(data['items'][0]['name'], 'new')
        current = data['items'][0]['id']
        self.assertEqual(len(change('dismiss', id=current)['items']), 49)
        for op in (dict(op='read', id=old), dict(op='read_all')):
            self.assertEqual(inbox.post(op)[0], 400)
        self.assertEqual(change('clear')['items'], [])

    def test_inbox_focus_and_navigation(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        fixture = ui.inject('''<!doctype html><head><meta charset="utf-8"></head><body><div id="main" data-pid="w1:p1"><div class="wlw-rec"></div></div>
        <script>
        let items=[],posts=[],target='';window.towerReminderNavigate=url=>target=url;
        window.fetch=async(url,options)=>{
          if(options.body){const body=JSON.parse(options.body);posts.push(body.op);
            if(body.op==='dismiss')items=items.filter(item=>item.id!==body.id);
          }
          return new Response(JSON.stringify({items,unread:items.length}))};
        function add(id){items.unshift({id,pane:'w1:p'+id,name:'<img>',kind:'等用户',body:'等你拍板：回填 3 票',ts:Date.now()/1000});
          window.dispatchEvent(new Event('focus'))}
        </script></body>''', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(3000);
        await page.waitForFunction(()=>document.querySelector('.ni-head span')?.textContent==='0 条');
        await page.evaluate(()=>add('1'));await page.waitForFunction(()=>posts.length===1);
        const hidden=await page.isHidden('#ni-panel');
        await page.evaluate(()=>add('2'));await page.waitForSelector('.ni-row',{state:'attached'});
        const quiet=[await page.isHidden('#ni-panel'),await page.locator('.ni-bell b').innerText()];
        await page.click('.ni-bell');
        const text=await page.locator('.ni-row').evaluate(row=>[...row.querySelectorAll('b,em,span')].map(el=>el.textContent));
        await page.click('.ni-row');await page.waitForFunction(()=>target!=='');
        return [hidden,quiet,text,await page.evaluate(()=>[target,posts]),await page.locator('.ni-row').count()];''', fixture=fixture)
        self.assertEqual(result, [True, [True, '1'], ['<img>', '等你拍板', '回填 3 票'], ['/s/w1%3Ap2', ['dismiss', 'dismiss']], 0])

    def test_inbox_unfocused_and_failed_dismiss(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        fixture = ui.inject('''<!doctype html><head><meta charset="utf-8"></head><body><div id="main" data-pid="w1:p1"><div class="wlw-rec"></div></div>
        <script>
        let items=[],posts=[],target='',active=false;document.hasFocus=()=>active;
        window.towerReminderNavigate=url=>target=url;
        window.fetch=async(url,options)=>{
          if(options.body){const body=JSON.parse(options.body);posts.push(body.op);
            if(body.id==='2')return new Response('',{status:503});
            items=items.filter(item=>item.id!==body.id)}
          return new Response(JSON.stringify({items,unread:items.length}))};
        function add(id){items.unshift({id,pane:'w1:p'+id,name:'n'+id,kind:'approval',body:'test',ts:Date.now()/1000});poke()}
        function poke(){window.dispatchEvent(new Event('focus'))}
        </script></body>''', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(3000);
        await page.waitForFunction(()=>document.querySelector('.ni-head span')?.textContent==='0 条');
        await page.evaluate(()=>add('1'));await page.waitForSelector('.ni-bell b:not(:empty)');
        const kept=[await page.isHidden('#ni-panel'),await page.evaluate(()=>posts.length)];
        await page.evaluate(()=>add('2'));await page.waitForFunction(()=>document.querySelector('.ni-bell b').textContent==='2');
        kept.push(await page.isHidden('#ni-panel'));await page.click('.ni-bell');
        await page.evaluate(()=>{active=true;poke()});await page.waitForFunction(()=>posts.includes('dismiss'));
        await page.waitForFunction(()=>document.querySelectorAll('.ni-row').length===1);
        await page.click('.ni-row');await page.waitForFunction(()=>target!=='');
        return [kept,await page.evaluate(()=>[target,posts])];''', fixture=fixture)
        self.assertEqual(result, [[True, 0, True], ['/s/w1%3Ap2', ['dismiss', 'dismiss']]])

    def test_opening_session_elsewhere_clears_its_item(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        fixture = ui.inject('''<!doctype html><head><meta charset="utf-8"></head><body><div id="main" data-pid="w1:p1"><div class="wlw-rec"></div></div>
        <script>
        let items=['2','3'].map(id=>({id,pane:'w1:p'+id,name:'n'+id,kind:'approval',body:'test',ts:Date.now()/1000}));
        window.fetch=async(url,options)=>{
          if(options.body){const body=JSON.parse(options.body);items=items.filter(item=>item.id!==body.id)}
          return new Response(JSON.stringify({items,unread:items.length}))};
        </script></body>''', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(2000);
        await page.waitForFunction(()=>document.querySelectorAll('.ni-row').length===2);
        await page.evaluate(()=>{document.querySelector('#main').dataset.pid='w1:p2'});
        await page.waitForFunction(()=>items.length===1&&document.querySelectorAll('.ni-row').length===1);
        return [await page.locator('.ni-row b').innerText(),await page.isHidden('#ni-panel'),await page.locator('[data-op=read_all]').count()];''', fixture=fixture)
        self.assertEqual(result, ['n3', True, 0])

    def test_bell_follows_header_on_page_switch(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        fixture = ui.inject('''<!doctype html><head><meta charset="utf-8"></head><body><div class="wlg"></div><div id="main"></div>
        <script>window.fetch=async()=>new Response(JSON.stringify({items:[],unread:0}))</script></body>''', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(1500);
        await page.waitForSelector('.wlg .ni-bell',{state:'attached'});
        await page.evaluate(()=>{document.querySelector('.wlg').remove();document.querySelector('#main').innerHTML='<div class="wlw-rec"></div>'});
        await page.waitForSelector('.wlw-rec .ni-bell',{state:'attached'});
        await page.evaluate(()=>{document.querySelector('#main').innerHTML='<div class="wlw-rec"></div>'});
        await page.waitForSelector('.wlw-rec .ni-bell',{state:'attached'});
        return await page.locator('.ni-bell').count();''', fixture=fixture)
        self.assertEqual(result, 1)

    def test_controls(self):
        page = ui.inject('<body></body>', 'tok')
        for part in ('/notify-inbox', 'document.hasFocus()', 'visibilityState',
                     'dismiss', '5000', 'notifyRoot', '清空'):
            self.assertIn(part, page)
        for part in ('手机 Bark', '电脑桌面', 'role="menuitemcheckbox"', '失败，重试', 'a.dataset.pid'):
            self.assertIn(part, tags.LT_JS)

    def test_channel_checks_sync_without_ledger(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        row = '<div class="pr"><a data-pid="%s"%s><span class="tx">测试<span class="row-bottom"><i class="ct urgent"></i></span></span></a></div>'
        fixture = ui.inject('''<!doctype html><head><meta charset="utf-8"><style>''' + tags.LT_CSS + '''</style></head><body>
        <div id="main" data-pid="one">''' + ui.button() + '''</div><div class="side">''' + row % ('one', '') + row % ('two', ' data-notify-root="one"') + '''</div>
        <script>const sl=document.querySelector('.side'),writes=[],sets={'/bark-panes':new Set(),'/desktop-panes':new Set()};
        window.fetch=async(url,opts)=>{
          const panes=sets[url],desktop=url==='/desktop-panes';
          if(!panes)return new Response('{"items":[],"unread":0}');
          if(opts.body){const {pane,on}=JSON.parse(opts.body);writes.push([url,pane,on]);if(on!==desktop)panes.add(pane);else panes.delete(pane)}
          return new Response(JSON.stringify({[desktop?'muted':'panes']:[...panes]}))};
        ''' + tags.LT_JS + '</script></body>', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(3000);
        const row=pid=>`.side a[data-pid="${pid}"]`,item=page.locator('.lt-menu [role=menuitemcheckbox]');
        const ticks=()=>item.evaluateAll(all=>all.map(b=>[b.getAttribute('aria-checked'),getComputedStyle(b.querySelector(':scope>svg')).visibility,b.getAttribute('aria-disabled')==='true']));
        const marks=()=>page.locator('.notify-mark').evaluateAll(all=>all.map(m=>[m.closest('a').dataset.pid,m.title]));
        const menu=async pid=>{await page.keyboard.press('Escape');await page.click(row(pid),{button:'right'});
          await page.waitForFunction(()=>[...document.querySelectorAll('.lt-menu [role=menuitemcheckbox]')].some(b=>b.getAttribute('aria-disabled')==='false'))};
        const out=[];
        await menu('two');await page.waitForFunction(()=>document.querySelectorAll('.lt-menu [aria-checked=true]').length===1);
        out.push(await ticks(),await marks());
        await item.last().click();await page.waitForSelector(row('two')+' .notify-mark+.urgent',{state:'attached'});
        out.push(await page.evaluate(()=>document.activeElement.closest('.lt-menu')?.contains(document.activeElement)||false),await ticks(),await marks());
        await item.last().click();await page.waitForFunction(()=>!document.querySelector('.notify-mark'));
        await page.keyboard.press('Escape');await page.click('.bark-btn');
        const boxes=page.locator('.notify-menu input');out.push(await boxes.evaluateAll(all=>all.map(b=>b.checked)));
        await boxes.last().click();await page.waitForFunction(()=>document.querySelectorAll('.notify-mark').length===2);
        out.push(await marks());await page.keyboard.press('Escape');
        await menu('two');await page.waitForFunction(()=>document.querySelectorAll('.lt-menu [role=menuitemcheckbox]')[1].title);
        await item.last().click({force:true});out.push(await ticks(),await page.evaluate(()=>writes));
        return out;
        ''', fixture=fixture)
        on, off = ['true', 'visible', False], ['false', 'hidden', False]
        muted, line = '电脑桌面通知已关', '组长已关电脑桌面通知，整条线不提醒'
        self.assertEqual(result, [
            [off, on], [], True, [off, off], [['two', muted]], [False, True],
            [['one', muted], ['two', line]], [off, ['false', 'hidden', True]],
            [['/desktop-panes', 'two', False], ['/desktop-panes', 'two', True], ['/desktop-panes', 'one', False]]])

    def test_unmute_keeps_second_row_only_for_numbered_sessions(self):
        """带编号的一直留副行，静音开关来回切行高不跳；不带编号的用完就收回。"""
        from tests.test_mirror_nav_perf import PerfDockLayoutTest
        row = '<div class="pr"><a data-pid="%s"><span class="tx"><span class="nm">%s测试</span>%s</span></a></div>'
        fixture = ui.inject('<!doctype html><head><meta charset="utf-8"></head><body><div class="side">'
                            + row % ('numbered', '<b class="row-no">#4</b> ', '<span class="sm row-bottom"></span>') + row % ('plain', '', '')
                            + '''</div><div id="box"><button role="menuitemcheckbox"></button><button role="menuitemcheckbox"></button></div>
        <script>const muted=new Set();window.fetch=async(url,opts)=>{
          if(opts.body){const {pane,on}=JSON.parse(opts.body);if(on)muted.delete(pane);else muted.add(pane)}
          return new Response(JSON.stringify(url==='/desktop-panes'?{muted:[...muted]}:{panes:[],items:[],unread:0}))};
        </script></body>''', 'tok')
        result = PerfDockLayoutTest.run_browser(self, '''
        page.setDefaultTimeout(3000);
        const out=[],state=()=>page.evaluate(()=>[...document.querySelectorAll('.side a')].map(a=>[!!a.querySelector('.row-bottom'),!!a.querySelector('.notify-mark')]));
        const toggle=page.locator('#box button').last();
        for(const pane of ['numbered','plain']){
          await page.evaluate(pane=>towerNotifySwitches(document.querySelector('#box'),pane),pane);
          for(const count of [1,0]){
            await page.waitForFunction(()=>document.querySelector('#box').lastElementChild.getAttribute('aria-disabled')==='false');
            await toggle.click();await page.waitForFunction(n=>document.querySelectorAll('.notify-mark').length===n,count);out.push(await state());
          }
        }
        return out;
        ''', fixture=fixture)
        self.assertEqual(result, [[[True, True], [False, False]], [[True, False], [False, False]],
                                  [[True, False], [True, True]], [[True, False], [False, False]]])

    def test_mac_foreground(self):
        source = Path('ios/TowerMirror/Sources/Mac/MacReminderDelegate.swift').read_text()
        method = source.split('willPresent notification:')[1].split('///')[0]
        self.assertNotIn('url.path', method)
        for key in ('towerSessionPane', 'towerReminderID', 'NSApp.isActive', 'isKeyWindow', '.ni-bell'):
            self.assertIn(key, method)
