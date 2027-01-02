"""mirror_quota_page 单测：独立额度总览页的片段、整页壳、/quota/m 同片段、刷新与无新依赖的静态合同。
新模块未实现时 import 失败会记在 QP_ERR，各测试照常执行并 fail，不 skip。"""
import json
import re, re, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_quota as q  # noqa: E402
import tower_app.features.web.core.mirror_settings as mirror_settings  # noqa: E402
from tower_app.features.web.core.ui_theme import TOKENS  # noqa: E402

try:
    import tower_plugins.quota.mirror_quota_page as qp  # noqa: E402
    QP_ERR = ""
except ImportError as e:
    qp = None
    QP_ERR = str(e)

SRC = Path(__file__).resolve().parents[1] / "tower_plugins/quota/mirror_quota_page.py"


class TestQuotaPage(unittest.TestCase):
    def mod(self):
        if qp is None:
            self.fail(f"mirror_quota_page 尚未实现（红灯）：{QP_ERR}")
        return qp

    def test_fragment_keeps_existing_cards_and_no_zero_fill(self):
        m = self.mod()
        with mock.patch.object(q, "line", return_value="QCARDS"):
            frag = m.fragment()
        self.assertIn("QCARDS", frag)
        self.assertNotIn("暂未读取到额度数据", frag)

    def test_empty_sources_show_message_not_zero(self):
        m = self.mod()
        with mock.patch.object(q, "line", return_value=""), mock.patch.object(m.usage_view.sd, 'load', return_value=([], 0)):
            frag = m.fragment()
        self.assertIn("暂未读取到额度数据", frag)
        self.assertIn('暂无每日用量数据', frag)
        self.assertNotIn("0%", frag)

    def test_feed_html_is_same_fragment_as_page_body(self):
        m = self.mod()
        with mock.patch.object(q, "line", return_value="QCARDS"):
            self.assertEqual(m.feed()["html"], m.fragment())

    def test_page_shell_title_nav_theme_and_settings(self):
        m = self.mod()
        with mock.patch.object(q, "line", return_value="QCARDS"), \
                mock.patch.object(mirror_settings, "inject", side_effect=lambda p: p) as inj:
            page = m.page("csrf-x")
        self.assertEqual(inj.call_count, 1)
        self.assertIn("<title>额度总览</title>", page)
        self.assertIn('href="/quota" aria-current=page', page)
        self.assertIn('class="tn-pad"', page)
        self.assertIn(TOKENS, page)
        self.assertIn("QCARDS", page)
        self.assertNotIn("<script src=", page)

    def test_page_refresh_contract_in_small_inline_script(self):
        m = self.mod()
        with mock.patch.object(q, "line", return_value="QCARDS"):
            page = m.page("")
        for s in ("/quota/m", "15000", "visibilitychange", "刷新失败"):
            with self.subTest(s=s):
                self.assertIn(s, page)

    def test_refresh_button_success_requires_any_source(self):
        """/quota/refresh 的 200 口径：cost / daily / agy 任一成功就不算失败（与后端一致）。"""
        js = self.mod().JS.removeprefix("<script>").removesuffix("</script>")
        r = subprocess.run(["node", "--unhandled-rejections=strict", "-e", REFRESH_JS.replace("JS", json.dumps(js))],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_module_does_not_depend_on_usage(self):
        self.mod()
        self.assertTrue(SRC.exists(), SRC)
        text = SRC.read_text(encoding="utf-8")
        self.assertNotIn("mirror_usage", text)

    def test_refresh_js_timer_pause_resume_no_overlap_and_failure(self):
        m = self.mod()
        js = m.JS.removeprefix("<script>").removesuffix("</script>")
        check = """
const assert=require("assert"),vm=require("vm");
let now=0,seq=1,timers=[],pending=[],docHidden=false,handlers={},fails=false,payload={html:"NEW"},box="CARD",status="",cls="qst";
function setTimeout_(f,ms){const id=seq++;timers.push({id,f,at:now+ms});return id}
function clearTimeout_(id){timers=timers.filter(t=>t.id!==id)}
function runDue(){const due=timers.filter(t=>t.at<=now);timers=timers.filter(t=>t.at>now);due.forEach(t=>t.f())}
// fetch 完成后仍有 json/paint/finally 微任务；等下一事件循环，完整排空该链。
async function settle(){const batch=pending.slice();pending=[];await Promise.all(batch.map(p=>p.catch(()=>{})));await new Promise(setImmediate)}
function tick(){handlers.visibilitychange()}
function el(id){return {get innerHTML(){return box},set innerHTML(v){box=v},
  get textContent(){return status},set textContent(v){status=v},
  get className(){return cls},set className(v){cls=v}}}
const nodes={qb:el("qb"),qs:el("qs")};
function docObj(){return {get hidden(){return docHidden},getElementById:id=>nodes[id],addEventListener:(k,f)=>{handlers[k]=f}}}
const ctx={window:{},document:{get hidden(){return docHidden},getElementById:id=>nodes[id],addEventListener:(k,f)=>{handlers[k]=f}},
 setTimeout:setTimeout_,clearTimeout:clearTimeout_,
 fetch:()=>{const p=fails?Promise.reject(Error("offline")):Promise.resolve({ok:true,json:()=>Promise.resolve(payload)});pending.push(p);return p}};
vm.runInNewContext(JS,ctx);
assert.strictEqual(pending.length,1);  // 进页立即刷新一次
;(async function(){
 await settle();assert.strictEqual(box,"NEW");assert.strictEqual(status,"");
 assert.strictEqual(timers.length,1);  // 只有一次定时器
 // 可见时 15 秒定时刷新
 now=15000;runDue();assert.strictEqual(pending.length,1);
 // 请求未完成时切隐藏：不新增请求，暂停
 docHidden=true;tick();assert.strictEqual(pending.length,1);assert.strictEqual(timers.length,0);
 await settle();
 // 隐藏中到期也不刷新
 now+=15000;runDue();assert.strictEqual(pending.length,0);
 // 恢复可见立即刷新
 docHidden=false;tick();assert.strictEqual(pending.length,1);
 // 刷新中再切一次可见不重叠
 docHidden=true;tick();docHidden=false;tick();assert.strictEqual(pending.length,1);
 await settle();assert.strictEqual(pending.length,0);assert.strictEqual(timers.length,1);
 // 失败：保留旧卡片并提示「刷新失败」，且继续排下一轮
 fails=true;now+=15000;runDue();assert.strictEqual(pending.length,1);
 await settle();assert.strictEqual(box,"NEW");assert.strictEqual(status,"刷新失败");assert.strictEqual(timers.length,1);
 // 后续恢复：下一次成功清掉提示
 fails=false;now+=15000;runDue();await settle();
 assert.strictEqual(status,"");assert.strictEqual(timers.length,1);
 // 错误响应不能替换旧卡或被静默当成功；每次正常响应均可恢复。
 for(const bad of [{html:null},{html:7},{html:{}},{},null]){
   const previous=box;payload=bad;now+=15000;runDue();await settle();
   assert.strictEqual(box,previous);assert.strictEqual(status,"刷新失败");
   assert.strictEqual(cls,"qst bad");assert.strictEqual(timers.length,1);
   payload={html:previous+"!"};now+=15000;runDue();await settle();
   assert.strictEqual(box,payload.html);assert.strictEqual(status,"");
   assert.strictEqual(cls,"qst");assert.strictEqual(timers.length,1);
 }
})().catch(function(e){console.error(e);process.exit(1)});
""".replace("JS", json.dumps(js))
        r = subprocess.run(["node", "--unhandled-rejections=strict", "-e", check], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)


REFRESH_JS = """
const assert=require("assert"),vm=require("vm");
let pending=[],box="",status="",disabled=false,click=null,posts=0,uid=0,reply={cost:false,daily:false,agy:true};
function settle(){const b=pending.slice();pending=[];return Promise.all(b.map(p=>p.catch(()=>{}))).then(()=>new Promise(setImmediate))}
function res(body){const p=Promise.resolve({ok:true,json:()=>Promise.resolve(body)});pending.push(p);return p}
const nodes={qb:{get innerHTML(){return box},set innerHTML(v){box=v}},
             qs:{get textContent(){return status},set textContent(v){status=v}},
             qrf:{get disabled(){return disabled},set disabled(v){disabled=v},
                  addEventListener:(k,f)=>{if(k==="click")click=f}}};
const ctx={window:{},document:{hidden:false,body:{dataset:{csrf:"tk"}},
  getElementById:id=>nodes[id]||null,addEventListener(){}},
 setTimeout:()=>++uid,clearTimeout(){},
 fetch:(url,opt)=>{if(opt&&opt.method==="POST"){posts++;return res(reply)}return res({html:"CARD"})}};
vm.runInNewContext(JS,ctx);
;(async function(){
 assert.ok(click,"刷新按钮没绑 click");
 await settle();assert.strictEqual(box,"CARD");assert.strictEqual(posts,0);
 const btn={dataset:{}};
 // 只有 agy 采集成功也算刷新成功：不报错、状态清空、卡片重画
 click({target:{closest:()=>btn}});
 assert.strictEqual(disabled,true);          // 采集中按钮禁用，防重复点
 assert.strictEqual(posts,1);
 assert.strictEqual(pending.length,1);       // POST 之后还要 GET /quota/m
 await settle();
 assert.strictEqual(box,"CARD");assert.strictEqual(status,"已刷新");assert.strictEqual(disabled,false);
 // 三家全失败才提示失败
 reply={cost:false,daily:false,agy:false};posts=0;
 click({target:{closest:()=>btn}});await settle();
 assert.strictEqual(posts,1);assert.strictEqual(status,"刷新失败，稍后重试");
 // 采集失败后仍能再点（按钮恢复可用）
 reply={cost:true,daily:false,agy:false};disabled=false;
 click({target:{closest:()=>btn}});await settle();
 assert.strictEqual(disabled,false);assert.strictEqual(status,"已刷新");assert.strictEqual(posts,2);
})().catch(e=>{console.error(e);process.exit(1)});
"""


DAILY = {"data": {"daily": [
    {"period": "2026-11-13", "agent": "all", "inputTokens": 1000, "outputTokens": 20, "cacheCreationTokens": 0,
     "cacheReadTokens": 500, "totalTokens": 1520, "totalCost": 1.5, "modelsUsed": ["m1"],
     "agents": [{"agent": "claude", "inputTokens": 1000, "outputTokens": 20, "cacheCreationTokens": 0,
                 "cacheReadTokens": 500, "totalTokens": 1520, "totalCost": 1.5,
                 "modelBreakdowns": [{"modelName": "m1", "inputTokens": 1000, "outputTokens": 20,
                                      "cacheCreationTokens": 0, "cacheReadTokens": 500, "cost": 1.5}]}]},
    {"period": "2026-11-14", "agent": "all", "inputTokens": 10, "outputTokens": 2, "cacheCreationTokens": 0,
     "cacheReadTokens": 0, "totalTokens": 12, "totalCost": 0.25, "modelsUsed": ["m2"],
     "agents": [{"agent": "codex", "inputTokens": 10, "outputTokens": 2, "cacheCreationTokens": 0,
                 "cacheReadTokens": 0, "totalTokens": 12, "totalCost": 0.25,
                 "modelBreakdowns": [{"modelName": "m2", "inputTokens": 10, "outputTokens": 2,
                                      "cacheCreationTokens": 0, "cacheReadTokens": 0, "cost": 0.25}]}]}],
    "totals": {"inputTokens": 1010, "outputTokens": 22, "cacheCreationTokens": 0, "cacheReadTokens": 500,
               "totalTokens": 1532, "totalCost": 1.75, "unpricedModels": ["big-pickle"]}},
    "at": 1000.0, "age": 60.0, "stale": False, "failed": False, "fail_at": 0.0}


class TestDailyTable(unittest.TestCase):
    def table(self, snap=DAILY, now=1060.0):
        if qp is None:
            self.fail(f"mirror_quota_page 尚未实现（红灯）：{QP_ERR}")
        with mock.patch("tower_plugins.quota.mirror_daily_usage.daily", return_value=snap):
            return qp.table(now)

    def test_every_date_and_agent_row_rendered(self):
        h = self.table()
        for s in ("2026-11-13", "2026-11-14", "claude", "codex", "m1", "m2"):
            with self.subTest(s=s):
                self.assertIn(s, h)
        # 五个范围各一份 tbody：「latest」只有最新一天，其余两天都含
        self.assertEqual(h.count('class="cu-day"'), 9)   # 1+2+2+2+2
        self.assertEqual(h.split('<tbody data-r="latest">')[1].split("</tbody>")[0].count('class="cu-day"'), 1)
        two = h.split('<tbody data-r="all" hidden>')[1].split("</tbody>")[0]
        self.assertEqual(two.count('class="cu-day"'), 2)
        day_row = two.split('class="cu-day"')[1].split("</tr>")[0]
        self.assertIn(">All<", day_row)
        self.assertIn('<td class="md"></td>', day_row)
        self.assertNotIn(">m1<", day_row)
        self.assertIn("$1.50", day_row)
        self.assertNotIn(">1010<", h.replace(",", ""))   # token 列已不再展示
        self.assertIn("$1.75", h)

    def test_totals_row_comes_from_ccusage_not_summed(self):
        snap = json.loads(json.dumps(DAILY))
        snap["data"]["totals"]["totalCost"] = 99.99
        self.assertIn("$99.99", self.table(snap))

    def test_estimated_wording_and_unpriced_models(self):
        h = self.table()
        self.assertIn("估算", h)
        self.assertIn("big-pickle", h)
        self.assertIn("未计价", h)
        self.assertNotIn("实扣", h)

    def test_update_hint_and_success_time(self):
        h = self.table()
        self.assertIn("每 2 小时更新", h)
        self.assertIn("最后成功", h)

    def test_failed_and_stale_states(self):
        bad = dict(DAILY, failed=True, fail_at=1050.0)
        self.assertIn("采集失败", self.table(bad))
        old = dict(DAILY, age=1200.0, stale=True)
        h = self.table(old)
        self.assertIn("已过期", h)
        self.assertIn("2026-11-13", h)  # 旧数据照旧显示

    def test_no_data_empty_state(self):
        h = self.table(None)
        self.assertIn("暂未读取到消耗数据", h)
        self.assertNotIn("$0.00", h)

    def test_model_cell_shows_full_name_not_truncated(self):
        long_name = "[pi] workbuddy/deepseek-v4.1-flash-super-long-model-name"
        snap = json.loads(json.dumps(DAILY))
        snap["data"]["daily"][0]["agents"][0]["modelBreakdowns"][0]["modelName"] = long_name
        h = self.table(snap)
        self.assertIn(long_name, h)                        # 完整名称在页面里，未省略
        # CSS 里混着顶栏胶囊/待你指示等共享样式（它们有自己的省略号），只看额度页自己的 .q* 规则
        self.assertEqual([r for r in re.findall(r"(?:^|\})\s*(\.q[\w-]*[^{}]*)\{([^}]*)\}", qp.CSS) if "ellipsis" in r[1]], [])
        self.assertIn("white-space:normal", qp.CSS)

    def test_nonfinite_and_bool_numbers_do_not_crash(self):
        snap = json.loads(json.dumps(DAILY), parse_constant=lambda s: float(s))
        snap["data"]["daily"][0]["inputTokens"] = float("nan")
        snap["data"]["daily"][0]["outputTokens"] = True
        snap["data"]["daily"][0]["totalCost"] = float("inf")
        h = self.table(snap)                               # 不抛异常
        self.assertNotIn("nan", h.lower().replace("nonfinite", ""))
        self.assertNotIn("inf", h.lower())
        self.assertIn("$1.75", h)                          # 合计仍来自 totals

    def test_table_scroll_wrapper_and_mono_numbers(self):
        h = self.table()
        self.assertIn('class="cud"', h)
        self.assertIn('class="num"', h)

    def test_feed_never_runs_subprocess(self):
        m = qp
        if m is None:
            self.fail(f"mirror_quota_page 尚未实现（红灯）：{QP_ERR}")
        with mock.patch("tower_plugins.quota.mirror_daily_usage.daily", return_value=DAILY), \
                mock.patch("subprocess.run", side_effect=AssertionError("subprocess in request")), \
                mock.patch.object(q, "line", return_value="QCARDS"):
            feed = m.feed()
            use = m.feed("use", "all", "line")
        self.assertIn("QCARDS", feed["html"])
        self.assertIn("2026-11-13", use["html"])   # 每天消耗表在「消耗」标签


class TestNarrowLayout(unittest.TestCase):
    """P1：窄屏/桌面卡片不横向溢出——长文本可换行，三卡不被拉等高，表格在自带滚动容器内。"""

    @staticmethod
    def rule(css, sel):
        m = re.search(r"(?:^|[}\n])" + re.escape(sel) + r"\{([^}]*)\}", css)
        return m.group(1) if m else ""

    def test_wb_text_wraps(self):
        for sel in (".wb-v,.wb-t", ".wb-t"):
            body = self.rule(q.CSS, sel)
            if body:
                self.assertNotIn("nowrap", body)
        own = q.CSS.split(".wb-t{")[1].split("}")[0] if ".wb-t{" in q.CSS else ""
        self.assertTrue("overflow-wrap:anywhere" in own or "overflow-wrap:anywhere" in self.rule(q.CSS, ".wb-r>*"))

    def test_cards_not_stretched_equal_height(self):
        self.assertIn("align-items:start", self.rule(q.CSS, ".qsum"))

    def test_qv_wraps_inside_card(self):
        body = self.rule(q.CSS, ".qv")
        self.assertNotIn("nowrap", body)
        self.assertIn("overflow-wrap:anywhere", body)

    def test_table_inside_scroll_container(self):
        self.assertIn("overflow-x:auto", self.rule(qp.CSS, ".cud"))
        with mock.patch("tower_plugins.quota.mirror_daily_usage.daily", return_value=DAILY):
            self.assertIn('<div class="cud"><table class="cut">', qp.table(1060.0))


if __name__ == "__main__":
    unittest.main()
