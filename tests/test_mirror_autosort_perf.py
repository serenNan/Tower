"""自动排序性能：事件驱动单次唤醒、同内容不重复解析、增量更新左栏（复用未变行 DOM、只移必要的行）、切手动清引用。
纯函数在 node 里跑；DOM 行为在本机缓存的 Playwright headless shell 里跑真实 DOM（虚拟时间，不碰服务）。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_autosort as auto  # noqa: E402

NODE = shutil.which("node")
HEAD = r"""
var sl=null,q=null,filt=function(){},mark=function(){},store={},
localStorage={getItem(k){return store[k]==null?null:store[k]},setItem(k,v){store[k]=v}},
document={addEventListener(){},querySelectorAll(){return[]},getElementById(){return null}},window={addEventListener(){}};
"""


@unittest.skipUnless(NODE, "需要 node")
class TestPureScheduling(unittest.TestCase):
    def run_js(self, body):
        r = subprocess.run([NODE, "-e", HEAD + auto.JS + "\n" + body], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_no_fixed_poll_interval(self):
        self.assertNotIn("AUTO_POLL", auto.JS)
        self.assertNotIn("250", auto.JS)

    def test_plan_reports_nearest_stable_deadline(self):
        got = self.run_js('''var eff={},base=[{id:"a",rank:1,mt:0},{id:"b",rank:1,mt:0},{id:"c",rank:1,mt:0}];autoPlan(base,eff,0,false);
var n0=autoPlan(base,eff,10,false).due;
var up=[{id:"a",rank:0,mt:0},{id:"b",rank:1,mt:0},{id:"c",rank:1,mt:0}];var r1=autoPlan(up,eff,1000,false);
var up2=[{id:"a",rank:0,mt:0},{id:"b",rank:0,mt:0},{id:"c",rank:1,mt:0}];var r2=autoPlan(up2,eff,1500,false);
var r3=autoPlan(up2,eff,3000,false);var r4=autoPlan(up2,eff,3500,false);
console.log(JSON.stringify([n0,r1.due,r2.due,r3.due,r3.pend,r4.due,r4.pend]))''')
        # 无待采纳：null；a 在 1000 变 → 3000 到点；b 在 1500 变，最近的仍是 a(3000)；a 采纳后最近的是 b(3500)；全部采纳后 null
        self.assertEqual(got, [None, 3000, 3000, 3500, True, None, False])

    def test_wake_time_is_deadline_or_quiet_end_never_while_pressed(self):
        got = self.run_js('''console.log(JSON.stringify([autoWake(3000,true,1000,0,0),autoWake(3000,true,1000,0,5000),autoWake(null,false,1000,0,0),
autoWake(3000,true,1000,777,0),autoWake(null,true,1000,0,1600),autoWake(500,true,1000,0,0)]))''')
        # 取 到点 与 静默期结束 的较晚者；按住不排定时器（松开事件唤醒）；只因静默期/被推迟才需要唤醒时用静默结束；已过期立即(0 延迟)
        self.assertEqual(got, [3000, 5000, -1, -1, 1600, 1000])

    def test_keep_set_is_longest_increasing_subsequence(self):
        got = self.run_js('''function kept(s){var k=autoKeep(s);return s.filter(function(_,i){return k[i]})}
console.log(JSON.stringify([kept([0,1,2,3]),kept([1,2,3,0]),kept([3,0,1,2]),kept([-1,0,-1,1]),kept([4,3,2,1,0]).length,kept([])]))''')
        self.assertEqual(got, [[0, 1, 2, 3], [1, 2, 3], [0, 1, 2], [0, 1], 1, []])  # 新节点(-1)永远要插入；只有 1 行下移时只动这 1 行

    def test_sync_moves_only_what_is_needed(self):
        got = self.run_js('''function N(n){return{n:n,parent:null}}
function P(ns){var p={childNodes:ns.slice(),ops:0,insertBefore(x,ref){if(x.parent===p)this.childNodes.splice(this.childNodes.indexOf(x),1);this.ops++;x.parent=p;
 if(ref==null)this.childNodes.push(x);else this.childNodes.splice(this.childNodes.indexOf(ref),0,x)},removeChild(x){this.ops++;this.childNodes.splice(this.childNodes.indexOf(x),1);x.parent=null}};ns.forEach(function(x){x.parent=p});return p}
var a=N("a"),b=N("b"),c=N("c"),d=N("d"),e=N("e"),x=N("x"),y=N("y");
var p1=P([a,b,c,d,e]);autoSync(p1,[b,c,d,e,a]);  /* 第一行沉到最后 */
var p2=P([a,b,c,d,e]);autoSync(p2,[a,b,x,c,d,e]);  /* 只新插 1 个 */
var p3=P([a,b,c,d,e]);autoSync(p3,[a,c,e]);  /* 删 2 个 */
var p4=P([a,b,c,d,e]);autoSync(p4,[a,b,c,d,e]);
var names=function(p){return p.childNodes.map(function(z){return z.n}).join("")};
console.log(JSON.stringify([[names(p1),p1.ops],[names(p2),p2.ops],[names(p3),p3.ops],[names(p4),p4.ops]]))''')
        self.assertEqual(got, [["bcdea", 1], ["abxcde", 1], ["ace", 2], ["abcde", 0]])


def _shell():
    if not NODE:
        return None
    r = subprocess.run([NODE, str(ROOT / "tests/tools/playwright_shell.mjs")], capture_output=True, text=True, timeout=20)
    return json.loads(r.stdout) if r.returncode == 0 else None


DOM_SCRIPT = r"""
import fs from 'node:fs';
import { resolveShell, loadPlaywright } from '%(tool)s';
const { chromium } = loadPlaywright(); const { shell } = resolveShell();
const AUTO = fs.readFileSync(process.argv[2], 'utf8');
const browser = await chromium.launch({ executablePath: shell, headless: true });
const page = await browser.newPage();
await page.setContent('<!doctype html><body></body>');
const out = await page.evaluate(async (AUTO) => {
  const R = {};
  function row(id, o) { o = o || {}; const rk = o.rank == null ? 1 : o.rank; const cls = o.sel ? ' class="sel"' : o.unr ? ' class="unread"' : '';
    return '<div class="pr' + (o.pin ? ' pinned' : '') + (o.sub ? ' sub' : '') + '" style="--parent-depth:0" data-rank="' + rk + '" data-mt="' + (o.mt || 0) + '" data-fold="' + (o.fold ? 1 : 0) + '" data-hub="work" data-search=""><a' + cls + ' data-pid="' + id + '" href="/s/' + id + '"><span class="nm">' + (o.name || id) + '</span>' + (o.unr ? '<span class="uw" role="img" aria-label="未读" title="未读"></span>' : '') + '</a></div>'; }
  function clickRow(E, id) { const old = E.sl.querySelector('a.sel'); if (old) old.classList.remove('sel'); const a = E.sl.querySelector('.pr a[data-pid="' + id + '"]'); a.classList.add('sel'); a.classList.remove('unread'); const u = a.querySelector('.uw'); if (u) u.remove(); }
  const STALE = '<details class="stale" data-hub="work"><summary>旧会话</summary><div class="pr" data-hub="work"><a data-pid="old1">旧</a></div></details>';
  function env(mode) {
    document.body.innerHTML = '<div class="side"><div id="sidelist"></div></div>';
    const sl = document.getElementById('sidelist');
    let now = 1000000, jobs = [], seq = 0, setCalls = [];
    const fakeSet = (f, ms) => { const j = { f, at: now + (ms || 0), id: ++seq }; jobs.push(j); setCalls.push(ms || 0); return j.id; };
    const fakeClear = (id) => { jobs = jobs.filter((j) => j.id !== id); };
    const store = { 'tower.sessionSort': mode || 'auto' };
    const ls = { getItem: (k) => (store[k] == null ? null : store[k]), setItem: (k, v) => { store[k] = v; } };
    const calls = { filt: 0, mark: 0 };
    const body = AUTO + `
var __n={parse:0};var __op=autoParse;autoParse=function(){__n.parse++;return __op.apply(this,arguments)};
var __s=autoSync,__a0=autoAnchor,__r0=autoRestore,__cnt={ops:0,anchor:0,restore:0};
autoSync=function(){var n=__s.apply(this,arguments);__cnt.ops+=n;return n};
autoAnchor=function(){__cnt.anchor++;return __a0.apply(this,arguments)};
autoRestore=function(){__cnt.restore++;return __r0.apply(this,arguments)};
return {sideSet:sideSet,autoSet:autoSet,autoUnlock:autoUnlock,pdown:function(){autoDownAt=Date.now()},n:__n,
 cnt:function(){return {ops:__cnt.ops,anchor:__cnt.anchor,restore:__cnt.restore}},resetCnt:function(){__cnt.ops=0;__cnt.anchor=0;__cnt.restore=0},
 detached:function(){var n=0;autoCur.blocks.forEach(function(b){b.rows.forEach(function(i){if(!i.el.isConnected)n++})});autoCur.before.concat(autoCur.after).forEach(function(o){if(!o.el.isConnected)n++});return n},
 st:function(){return{timer:autoTimer,eff:Object.keys(autoEff).length,cur:autoCur,map:autoMap?autoMap.size:0,raw:autoRaw}}}`;
    const api = new Function('sl', 'q', 'filt', 'mark', 'setTimeout', 'clearTimeout', 'Date', 'localStorage', body)(sl, null, () => { calls.filt++; }, () => { calls.mark++; }, fakeSet, fakeClear, { now: () => now }, ls);
    const adv = (ms) => { const end = now + ms; for (;;) { const due = jobs.filter((j) => j.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0]; if (!due) break; jobs = jobs.filter((j) => j !== due); now = Math.max(now, due.at); due.f(); } now = end; };
    const ids = () => [].map.call(sl.querySelectorAll('.pr[data-rank] a[data-pid]'), (a) => a.dataset.pid).join(',');
    const tag = () => { [].forEach.call(sl.querySelectorAll('.pr[data-rank]'), (r) => { r.__t = 1; }); };
    const surv = () => [].filter.call(sl.querySelectorAll('.pr[data-rank]'), (r) => r.__t).length;
    let muts = []; const mo = new MutationObserver((l) => { muts = muts.concat(l); });
    mo.observe(sl, { childList: true, subtree: true, attributes: true });
    const takeMuts = () => { muts = muts.concat(mo.takeRecords()); const m = muts; muts = []; return { child: m.filter((x) => x.type === 'childList').length, attr: m.filter((x) => x.type === 'attributes').length }; };
    return { sl, api, adv, jobs: () => jobs, setCalls, ids, tag, surv, takeMuts, calls, now: () => now };
  }
  const base = (over) => ['a', 'b', 'c', 'd', 'e', 'f'].map((id, i) => row(id, Object.assign({ rank: 1, mt: 100000 - i * 100 }, over && over[id]))).join('') + STALE;

  // A 同内容不重复解析；时间到了也不重新解析
  let E = env(); E.api.sideSet(base()); E.api.sideSet(base()); E.api.sideSet(base()); E.adv(5000);
  R.sameParse = E.api.n.parse; R.sameJobs = E.jobs().length;

  // B 单次改档：一次唤醒、2 秒到点才动、期间不再解析/排程
  E = env(); E.api.sideSet(base()); E.adv(100); E.tag(); E.takeMuts(); E.setCalls.length = 0; const p0 = E.api.n.parse;
  E.api.sideSet(base({ f: { rank: 0 } }));
  R.bBefore = E.ids(); R.bJobs = E.jobs().map((j) => j.at - E.now()); R.bSet = E.setCalls.slice();
  E.adv(1900); R.bMid = E.ids(); R.bMidMuts = E.takeMuts();
  E.adv(200); R.bAfter = E.ids(); R.bAfterMuts = E.takeMuts();
  R.bParse = E.api.n.parse - p0; R.bSetTotal = E.setCalls.length; R.bSurv = E.surv(); R.bJobsEnd = E.jobs().length;

  // C 只有 mt 变（同档、跨桶）：没有行被替换、没有结构改动
  E = env(); E.api.sideSet(base()); E.adv(100); E.tag(); E.takeMuts();
  E.api.sideSet(base({ c: { mt: 999999 } })); E.adv(2500);
  R.cIds = E.ids(); R.cSurv = E.surv(); R.cMuts = E.takeMuts();
  // C2 mt 完全不变也不变 DOM（只换无关紧要的字符串 = 同内容不同引用）
  E.api.sideSet(base({ c: { mt: 999999 } })); E.adv(2500); R.c2Muts = E.takeMuts();
  // C3 未读标记变化（蓝点/未读类/选中态）原地同步，不换行节点、零 childList
  E = env(); E.api.sideSet(base({ c: { unr: true } })); E.adv(100); E.api.resetCnt(); E.tag(); E.takeMuts();
  const cRow = E.sl.querySelector('.pr a[data-pid="c"]').closest('.pr');
  E.api.sideSet(base({ c: { unr: false } })); E.adv(100);
  R.c3Same = E.sl.querySelector('.pr a[data-pid="c"]').closest('.pr') === cRow;
  R.c3State = [E.sl.querySelector('.pr a[data-pid="c"]').classList.contains('unread'), !E.sl.querySelector('.pr a[data-pid="c"] .uw')];
  R.c3Muts = E.takeMuts(); R.c3Surv = E.surv();
  E.api.sideSet(base({ c: { unr: true } })); E.adv(2100);
  R.c3BackSame = E.sl.querySelector('.pr a[data-pid="c"]').closest('.pr') === cRow;
  R.c3BackState = [E.sl.querySelector('.pr a[data-pid="c"]').classList.contains('unread'), !!E.sl.querySelector('.pr a[data-pid="c"] .uw')];
  R.c3BackMuts = E.takeMuts();

  // D 下移一行：只动这一行，其余身份与位置关系不变
  E = env(); E.api.sideSet(base()); E.adv(100); E.tag(); E.takeMuts();
  E.api.sideSet(base({ a: { rank: 2 } })); E.adv(2100);
  R.dIds = E.ids(); R.dSurv = E.surv(); R.dMuts = E.takeMuts();

  // E 行内容变（改名）：只换这一行，其它行身份保留
  E = env(); E.api.sideSet(base()); E.adv(100); E.tag(); E.takeMuts();
  E.api.sideSet(base({ b: { name: '改名了' } })); E.adv(2100);
  R.eSurv = E.surv(); R.eText = E.sl.querySelectorAll('.pr[data-rank]')[1].textContent; R.eMuts = E.takeMuts();
  R.eStale = !!E.sl.querySelector('details.stale');

  // F 按住不排程，松开后补上且不轮询
  E = env(); E.api.sideSet(base()); E.adv(100); E.api.pdown(); E.setCalls.length = 0;
  E.api.sideSet(base({ f: { rank: 0 } })); E.adv(10000);
  R.fHeldIds = E.ids(); R.fHeldJobs = E.jobs().length; R.fHeldSet = E.setCalls.length;
  E.api.autoUnlock(); E.adv(400); R.fAfter = E.ids(); R.fAfterJobs = E.jobs().length;

  // G 无档位标题、无自动折叠：闲置/已停行直接平铺；手动折叠里的行也提取平铺；切回手动原样恢复
  const idle = (extra) => ['a', 'b'].map((id) => row(id, { rank: 1 })).concat(['x', 'y', 'z'].map((id) => row(id, { rank: 2, fold: true, mt: 5 }))).join('') + (extra || '');
  E = env(); E.api.sideSet(idle()); E.adv(100);
  R.gFolds = E.sl.querySelectorAll('details.autofold').length;
  R.gTierHeads = E.sl.querySelectorAll('h3.asg[data-rank]').length;
  R.gRows = E.ids();
  R.gRowOrder = [].map.call(E.sl.querySelectorAll('.pr[data-rank] a[data-pid]'), (a) => a.dataset.pid);
  R.gFoldInDom = E.sl.querySelectorAll('details.idlefold').length;
  E.tag(); const xDone = E.sl.querySelector('.pr a[data-pid="x"]').closest('.pr'); xDone.dataset.done = '1';
  E.api.sideSet(idle(row('w', { rank: 2, fold: true, mt: 5 }))); E.adv(2100);
  R.gRows2 = E.ids();
  R.gSurv = E.surv();
  R.gSameX = E.sl.querySelector('.pr a[data-pid="x"]').closest('.pr') === xDone;
  // 手动 HTML 自带 details.idlefold：自动模式把里面的行提取平铺，页面不再有折叠；切回手动恢复原始
  const manual = '<details class="idlefold" open><summary>更多闲置 <small data-n>2</small></summary>' + ['x', 'y'].map((id) => row(id, { rank: 2, fold: true, mt: 5 })).join('') + '</details>';
  E = env(); E.api.sideSet(base() + manual); E.adv(100);
  R.gManFolds = E.sl.querySelectorAll('details.idlefold, details.autofold').length;
  R.gManIds = E.ids();
  E.api.autoSet(false);
  R.gRestore = E.sl.querySelectorAll('details.idlefold').length;
  R.gRestoreIds = E.ids();

  // K 点开未读：当地先清蓝点选中；收到带 sel 的刷新后保持原位、不排 2 秒定时器、不换节点、零结构改动
  const unreadBase = (over) => ['a', 'b', 'c', 'd', 'e', 'f'].map((id, i) => row(id, Object.assign({ rank: 1, mt: 100000 - i * 100 }, over && over[id]))).join('') + STALE;
  E = env(); E.api.sideSet(unreadBase({ c: { unr: true } })); E.adv(100); E.api.resetCnt();
  R.k0 = E.ids();
  clickRow(E, 'c');
  const cA = E.sl.querySelector('.pr a[data-pid="c"]');
  R.kClick = [cA.classList.contains('sel'), cA.classList.contains('unread'), !cA.querySelector('.uw')];
  E.tag(); E.takeMuts(); E.api.resetCnt(); E.setCalls.length = 0;
  E.api.sideSet(unreadBase({ c: { sel: true } }));
  R.kAfterRefresh = E.ids(); R.kSet = E.setCalls.slice(); R.kCnt = E.api.cnt(); R.kSurv = E.surv(); R.kMuts = E.takeMuts(); R.kState = [cA.classList.contains('sel'), cA.classList.contains('unread'), !cA.querySelector('.uw')];
  E.adv(3000);
  R.kAfter3s = E.ids(); R.kJobs = E.jobs().length; R.kSurv3 = E.surv(); R.kMuts3 = E.takeMuts(); R.kCnt3 = E.api.cnt();
  // 切走（刷新为另一行选中、原行已读）：2 秒稳定期后才自然归位，节点身份仍保留
  clickRow(E, 'd');
  E.api.sideSet(unreadBase({ d: { sel: true } }));
  E.adv(100); R.kAwayNow = E.ids(); E.tag(); E.adv(2100);
  R.kAwayAfter = E.ids(); R.kAwaySurv2 = E.surv();

  // L 没有当地先点、只收到 sel 刷新：同样原地同步 class/uw，不换节点、不整表改动、不急着下移
  E = env(); E.api.sideSet(unreadBase({ c: { unr: true } })); E.adv(100); E.api.resetCnt(); E.tag(); E.takeMuts();
  const cRow0 = E.sl.querySelector('.pr a[data-pid="c"]').closest('.pr');
  E.api.sideSet(unreadBase({ c: { sel: true } }));
  const cA2 = E.sl.querySelector('.pr a[data-pid="c"]');
  R.lIds = E.ids(); R.lState = [cA2.classList.contains('sel'), cA2.classList.contains('unread'), !cA2.querySelector('.uw')];
  R.lSameRow = E.sl.querySelector('.pr a[data-pid="c"]').closest('.pr') === cRow0;
  R.lCnt = E.api.cnt(); R.lSurv = E.surv(); E.adv(3000); R.lIds3 = E.ids(); R.lJobs = E.jobs().length;

  // M 刚点开 d，手上那份刷新还是切换前的（a 选中、d 未读）：不闪回 a，d 不重新变未读；整表重排时也一样
  const sels = () => [].map.call(E.sl.querySelectorAll('a.sel'), (a) => a.dataset.pid).join(',');
  E = env(); E.api.sideSet(base({ a: { sel: true }, d: { unr: true } })); E.adv(100); clickRow(E, 'd'); E.takeMuts(); E.calls.mark = 0;
  E.api.sideSet(base({ a: { sel: true }, d: { unr: true }, c: { mt: 999999 } })); R.mInPlace = sels();
  E.api.sideSet(base({ a: { sel: true }, d: { unr: true, name: '改名' }, f: { rank: 0 } })); E.adv(2500); R.mMoved = sels();
  const dA = E.sl.querySelector('a[data-pid="d"]'); R.mUnread = [dA.classList.contains('unread'), !!dA.querySelector('.uw')]; R.mMark = E.calls.mark;
  // M2 选中的会话已不在列表：退回服务端给的选中，并交给 mark 校正
  E.api.sideSet(['a', 'b'].map((id) => row(id, { sel: id === 'a' })).join('')); E.adv(100); R.mGone = [sels(), E.calls.mark];

  // I 复用旧 DOM 后，解析缓存不再引用未挂载的离屏副本（否则连带整棵解析树）
  E = env(); E.api.sideSet(base()); E.api.sideSet(base({ c: { mt: 999999 } })); E.api.sideSet(base({ c: { mt: 999999 }, b: { name: '改' } }));
  R.iDetached = E.api.detached();

  // H 切手动：放回最新原始 HTML；计时取消；缓存与引用清空；再切自动从头来
  E = env(); E.api.sideSet(base()); E.adv(100); E.api.sideSet(base({ f: { rank: 0 } }));
  R.hJobsBefore = E.jobs().length;
  const latest = base({ f: { rank: 0 }, a: { mt: 5 } }); E.api.sideSet(latest);
  E.api.autoSet(false);
  R.hHtml = E.sl.innerHTML === latest; R.hJobs = E.jobs().length; const s = E.api.st(); R.hState = [s.timer, s.eff, s.cur, s.map];
  E.api.sideSet(base()); R.hManualSet = E.sl.innerHTML === base();
  E.api.autoSet(true); R.hBackIds = E.ids();
  return R;
}, AUTO);
console.log(JSON.stringify(out));
await browser.close();
"""


@unittest.skipUnless(_shell(), "没有可用的 Playwright headless shell")
class TestIncrementalDom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        (tmp / "auto.js").write_text(auto.JS, encoding="utf-8")
        (tmp / "run.mjs").write_text(DOM_SCRIPT % {"tool": (ROOT / "tests/tools/playwright_shell.mjs").as_uri()}, encoding="utf-8")
        r = subprocess.run([NODE, str(tmp / "run.mjs"), str(tmp / "auto.js")], capture_output=True, text=True, timeout=90)
        if r.returncode != 0:
            raise AssertionError(r.stderr[-1500:])
        cls.R = json.loads(r.stdout)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_content_parses_once_and_arms_no_timer(self):
        self.assertEqual(self.R["sameParse"], 1)
        self.assertEqual(self.R["sameJobs"], 0)

    def test_single_change_is_one_wake_at_the_stable_deadline(self):
        R = self.R
        self.assertEqual(R["bBefore"], "a,b,c,d,e,f")
        self.assertEqual(R["bJobs"], [2000])  # 只排一个定时器，到点 = 变化后 2 秒
        self.assertEqual(R["bSet"], [2000])
        self.assertEqual(R["bMid"], "a,b,c,d,e,f")  # 未到 2 秒不动
        self.assertEqual(R["bMidMuts"], {"child": 0, "attr": 1})  # 只有 data-rank 元数据同步
        self.assertEqual(R["bAfter"], "f,a,b,c,d,e")
        self.assertEqual(R["bParse"], 1)  # 整个窗口只解析 1 次
        self.assertEqual(R["bSetTotal"], 1)
        self.assertEqual(R["bJobsEnd"], 0)

    def test_moving_one_row_keeps_all_row_identities_and_moves_only_it(self):
        R = self.R
        self.assertEqual(R["bSurv"], 6)
        self.assertLessEqual(R["bAfterMuts"]["child"] - 2, 2)  # 一次移动：最多 移除+插入 各 1 条记录（外加折叠标题的增减）
        self.assertEqual(R["dIds"], "b,c,d,e,f,a")
        self.assertEqual(R["dSurv"], 6)
        self.assertLessEqual(R["dMuts"]["child"], 4)

    def test_mt_only_change_never_touches_structure(self):
        R = self.R
        self.assertEqual(R["cIds"], "c,a,b,d,e,f")  # 活动桶变了：该行上移（2 秒后）
        self.assertEqual(R["cSurv"], 6)
        self.assertEqual(R["c2Muts"], {"child": 0, "attr": 0})  # 再喂同内容：零 DOM 改动

    def test_unread_mark_toggle_updates_row_in_place(self):
        R = self.R
        self.assertTrue(R["c3Same"])
        self.assertEqual(R["c3State"], [False, True])
        self.assertEqual(R["c3Muts"], {"child": 1, "attr": 1})  # 只去掉 unread 类 + 移除蓝点节点
        self.assertEqual(R["c3Surv"], 6)
        self.assertTrue(R["c3BackSame"])
        self.assertEqual(R["c3BackState"], [True, True])
        self.assertEqual(R["c3BackMuts"], {"child": 1, "attr": 1})  # 只补回蓝点与 unread 类

    def test_changed_row_content_replaces_only_that_row(self):
        R = self.R
        self.assertEqual(R["eSurv"], 5)
        self.assertEqual(R["eText"], "改名了")
        self.assertTrue(R["eStale"])  # 旧影子区原样保留

    def test_press_blocks_without_timer_and_release_catches_up_without_polling(self):
        R = self.R
        self.assertEqual(R["fHeldIds"], "a,b,c,d,e,f")
        self.assertEqual(R["fHeldJobs"], 0)
        self.assertEqual(R["fHeldSet"], 0)  # 按住 10 秒没有任何定时器
        self.assertEqual(R["fAfter"], "f,a,b,c,d,e")
        self.assertEqual(R["fAfterJobs"], 0)

    def test_no_tier_heading_or_autofold_and_manual_fold_restores_on_switch(self):
        R = self.R
        self.assertEqual(R["gFolds"], 0)  # 自动模式不再生成自动折叠
        self.assertEqual(R["gTierHeads"], 0)  # 不再输出档位小标题
        self.assertEqual(R["gFoldInDom"], 0)
        self.assertEqual(R["gRows"], "a,b,x,y,z")  # 运行中在前，闲置直接平铺
        self.assertEqual(R["gRows2"], "a,b,x,y,z,w")  # 新增闲置行直接平铺未折叠
        self.assertEqual(R["gSurv"], 5)
        self.assertTrue(R["gSameX"])  # 原折叠加行节点复用，新增行不重建旧行
        self.assertEqual(R["gManFolds"], 0)  # 手动折叠块里的行被提取出来平铺
        self.assertEqual(R["gManIds"], "a,b,c,d,e,f,x,y")
        self.assertEqual(R["gRestore"], 1)  # 切回手动原样恢复手动折叠
        self.assertEqual(R["gRestoreIds"], "a,b,c,d,e,f,x,y")  # 折叠节点回到 DOM 内

    def test_clicked_unread_keeps_position_until_left_and_reuses_dom(self):
        R = self.R
        self.assertEqual(R["k0"], "c,a,b,d,e,f")
        self.assertEqual(R["kClick"], [True, False, True])  # 点下即选中、去未读类、清掉蓝点
        self.assertEqual(R["kAfterRefresh"], "c,a,b,d,e,f")  # 选中期间收到已读刷新：不往下跳
        self.assertEqual(R["kSet"], [])  # 不排 2 秒归位定时器
        self.assertEqual(R["kCnt"], {"ops": 0, "anchor": 0, "restore": 0})
        self.assertEqual(R["kSurv"], 6)
        self.assertEqual(R["kMuts"], {"child": 0, "attr": 0})  # 当地已同步过，刷新零 DOM 改动
        self.assertEqual(R["kAfter3s"], "c,a,b,d,e,f")
        self.assertEqual(R["kJobs"], 0)
        self.assertEqual(R["kSurv3"], 6)
        self.assertEqual(R["kMuts3"], {"child": 0, "attr": 0})
        self.assertEqual(R["kAwayNow"], "c,a,b,d,e,f")  # 切走后不立刻动
        self.assertEqual(R["kAwayAfter"], "a,b,c,d,e,f")  # 2 秒稳定期后自然归位
        self.assertEqual(R["kAwaySurv2"], 6)

    def test_selected_refresh_syncs_row_in_place_without_replacing_nodes(self):
        R = self.R
        self.assertEqual(R["lIds"], "c,a,b,d,e,f")
        self.assertEqual(R["lState"], [True, False, True])
        self.assertTrue(R["lSameRow"])
        self.assertEqual(R["lCnt"], {"ops": 0, "anchor": 0, "restore": 0})
        self.assertEqual(R["lSurv"], 6)
        self.assertEqual(R["lIds3"], "c,a,b,d,e,f")
        self.assertEqual(R["lJobs"], 0)

    def test_stale_refresh_never_moves_highlight_back(self):
        R = self.R
        self.assertEqual(R["mInPlace"], "d")
        self.assertEqual(R["mMoved"], "d")
        self.assertEqual(R["mUnread"], [False, False])
        self.assertEqual(R["mMark"], 0)  # mark 按已加载的会话标，切换途中调用也会闪回
        self.assertEqual(R["mGone"], ["a", 1])

    def test_parse_cache_does_not_hold_unmounted_copies(self):
        self.assertEqual(self.R["iDetached"], 0)

    def test_switch_to_manual_restores_latest_cancels_timer_and_drops_references(self):
        R = self.R
        self.assertEqual(R["hJobsBefore"], 1)
        self.assertTrue(R["hHtml"])  # 还原的是最新一次的原始 HTML，不是上次排好的
        self.assertEqual(R["hJobs"], 0)
        self.assertEqual(R["hState"], [None, 0, None, 0])
        self.assertTrue(R["hManualSet"])
        self.assertEqual(R["hBackIds"], "a,b,c,d,e,f")  # 再切回自动从头重建


if __name__ == "__main__":
    unittest.main()
