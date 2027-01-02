"""mirror_quota_page 范围切换：四列口径、默认最新数据日、自然日窗口、合计不重复、未计价提示、轮询保留选择。
快照造数走本地 helper，JS 行为用 node 跑一小段真实切换断言，不另建 DOM 模拟框架。"""
import json, re, subprocess, sys, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_quota_page as qp  # noqa: E402

RANGES = ("latest", "3d", "7d", "30d", "all")


def snap(days, totals=None):
    """每天 1 个 agent 子行、cost 1.0；totals 默认给个迥异的值，用来证明「全部」不重算。"""
    daily = [{"period": p, "totalCost": 1.0, "inputTokens": 10, "outputTokens": 1, "cacheCreationTokens": 0,
              "cacheReadTokens": 2, "totalTokens": 13,
              "agents": [{"agent": "claude", "totalCost": 1.0, "modelBreakdowns": [{"modelName": "m"}]}]}
             for p in days]
    t = {"totalCost": 777.0, "unpricedModels": ["big-pickle"]}
    t.update(totals or {})
    return {"data": {"daily": daily, "totals": t}, "at": 940.0, "age": 60.0,
            "stale": False, "failed": False, "fail_at": 0.0}


def render(s):
    with mock.patch("tower_plugins.quota.mirror_daily_usage.daily", return_value=s):
        return qp.table(1060.0)


def body(h, rng):
    """只看选中范围的 tbody：五个范围都在 HTML 里。"""
    m = re.search(r'<tbody data-r="%s"[^>]*>(.*?)</tbody>' % rng, h, re.S)
    return m.group(1) if m else ""


def day_rows(h, rng):
    """选中范围的日期汇总行，每行是 4 个单元格文本。"""
    return [re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
            for tr in re.findall(r'<tr class="cu-day">(.*?)</tr>', body(h, rng), re.S)]


def costs(h, rng):
    return [r[-1] for r in day_rows(h, rng)]


def cells(tr):
    return [re.sub(r"<[^>]+>", "", c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S)]


class TestColumns(unittest.TestCase):
    def test_exactly_four_columns_no_token_numbers(self):
        h = render(snap(["2026-11-13", "2026-11-14"]))
        head = re.search(r"<thead>(.*?)</thead>", h, re.S).group(1)
        self.assertEqual(cells(head), ["日期", "来源", "模型", "Cost (USD)"])
        for cls in ("cu-day", "cu-agent", "cu-total"):
            for row in re.findall(r'<tr class="%s">(.*?)</tr>' % cls, h, re.S):
                self.assertEqual(len(cells(row)), 4, row)
        for gone in ("Input", "Output", "Cache Create", "Cache Read", "Total Tokens", ">10<", ">13<"):
            self.assertNotIn(gone, h)

    def test_day_row_and_agent_row_cost_stay_original(self):
        h = render(snap(["2026-11-13"]))
        b = body(h, "latest")
        self.assertEqual(cells(re.search(r'<tr class="cu-day">(.*?)</tr>', b, re.S).group(1)),
                         ["2026-11-13", "All", "", "$1.00"])
        self.assertEqual(cells(re.search(r'<tr class="cu-agent">(.*?)</tr>', b, re.S).group(1)),
                         ["", "claude", "m", "$1.00"])


class TestRangeValues(unittest.TestCase):
    def test_default_is_latest_data_day_not_today(self):
        # 数据最新一天 2026-11-14；系统今天远晚于此，绝不能用今天替代
        h = render(snap(["2026-10-31", "2026-11-01", "2026-11-14"]))
        self.assertEqual(costs(h, "latest"), ["$1.00"])
        self.assertIn("2026-11-14", body(h, "latest"))
        self.assertNotIn("2026-10-31", body(h, "latest"))
        self.assertIn('<tbody data-r="latest">', h)              # 无 JS 也只露最新一天
        for rng in ("3d", "7d", "30d", "all"):
            self.assertIn(f'<tbody data-r="{rng}" hidden>', h)

    def test_latest_ignores_system_today_even_for_old_data(self):
        h = render(snap(["2020-02-28", "2020-02-29"]))
        self.assertIn("2020-02-29", body(h, "latest"))
        self.assertNotIn("2020-02-28", body(h, "latest"))

    def test_unordered_dates_and_cross_month(self):
        s = snap(["2026-09-30", "2026-10-02", "2026-10-01", "2026-08-15"])
        h = render(s)
        self.assertEqual(len(day_rows(h, "3d")), 3)
        for p in ("2026-09-30", "2026-10-01", "2026-10-02"):
            self.assertIn(p, body(h, "3d"))
        self.assertNotIn("2026-08-15", body(h, "3d"))
        self.assertIn("2026-09-30 ~ 2026-10-02", body(h, "3d"))

    def test_leap_day_and_year_boundary(self):
        s = snap(["2023-12-31", "2024-02-28", "2024-02-29", "2024-03-01"])
        b = body(render(s), "7d")
        for p in ("2024-02-28", "2024-02-29", "2024-03-01"):
            self.assertIn(p, b)
        self.assertNotIn("2023-12-31", b)
        self.assertEqual(len(day_rows(render(snap(["2024-02-28", "2024-02-29"])), "3d")), 2)

    def test_window_sizes(self):
        h = render(snap(["2026-01-%02d" % d for d in range(1, 31)]))
        for rng, n in (("latest", 1), ("3d", 3), ("7d", 7), ("30d", 30), ("all", 30)):
            self.assertEqual(len(day_rows(h, rng)), n, rng)

    def test_table_has_no_range_argument_and_defaults_to_latest(self):
        # table() 不再收范围参数：服务端恒为最新一天，范围完全交前端
        s = snap(["2026-11-13", "2026-11-14"])
        self.assertIn('data-r="latest" aria-pressed="true"', render(s))
        self.assertEqual(len(day_rows(render(s), "latest")), 1)


class TestTotals(unittest.TestCase):
    def test_total_is_day_rows_only_not_agent_rows(self):
        # 每天 1 个子行：3 天 = 3.00；若连子行一起加会变 6.00
        b = body(render(snap(["2026-11-10", "2026-11-11", "2026-11-12"])), "3d")
        self.assertIn("合计", b)
        self.assertIn("$3.00", b)
        self.assertNotIn("$6.00", b)

    def test_all_range_uses_original_totals(self):
        b = body(render(snap(["2026-11-13", "2026-11-14"])), "all")
        self.assertIn("$777.00", b)
        self.assertNotIn("$2.00", b)

    def test_nonfinite_costs_skipped_not_nan(self):
        s = snap(["2026-11-13", "2026-11-14"])
        s["data"]["daily"][0]["totalCost"] = float("nan")
        s["data"]["daily"][1]["totalCost"] = True
        b = body(render(s), "latest")
        self.assertNotIn("nan", b.lower())
        self.assertNotIn("$0.00", b)

    def test_empty_data_single_empty_state(self):
        h = render(snap([]))
        self.assertEqual(h.count("暂未读取到消耗数据"), 1)
        self.assertNotIn("$0.00", h)


class TestHints(unittest.TestCase):
    def test_unpriced_scoped_to_selected_range(self):
        s = snap(["2026-11-13", "2026-11-14"])
        s["data"]["daily"][0]["agents"][0]["modelBreakdowns"][0].update(modelName="big-pickle", missingPricing=True)
        self.assertNotIn("big-pickle", body(render(s), "latest"))   # 最新一天没有它
        self.assertIn("big-pickle", body(render(s), "3d"))
        self.assertNotIn("未计价", body(render(snap(["2026-11-13"])), "latest"))  # 不照抄 totals

    def test_original_hints_kept(self):
        h = render(snap(["2026-11-13"]))
        for s in ("每 2 小时更新", "最后成功", "估算", "不是订阅账单"):
            self.assertIn(s, h)
        self.assertIn("采集失败", render(dict(snap(["2026-11-13"]), failed=True, fail_at=1000.0)))
        self.assertIn("已过期", render(dict(snap(["2026-11-13"]), age=1200.0, stale=True)))

    def test_options_rendered_single_default(self):
        h = render(snap(["2026-11-13"]))
        for rng, label in zip(RANGES, ("最新一天", "近 3 天", "近 7 天", "近 30 天", "全部")):
            self.assertIn(f'data-r="{rng}"', h)
            self.assertIn(label, h)
        self.assertEqual(h.count('aria-pressed="true"'), 1)
        self.assertIn('class="cr-bar"', h)

    def test_snapshot_not_mutated(self):
        s = snap(["2026-11-13", "2026-11-14"])
        before = json.dumps(s, sort_keys=True)
        render(s)
        self.assertEqual(json.dumps(s, sort_keys=True), before)


class TestSwitchJs(unittest.TestCase):
    """node 跑真实切换：消耗标签里点范围立即切每天消耗表、随即按新范围取排行，轮询重绘后保留选择。"""

    def test_switch_survives_poll(self):
        js = qp.JS.removeprefix("<script>").removesuffix("</script>")
        check = """
const assert=require("assert"),vm=require("vm");
const JS=__JS__;
let now=0,seq=1,timers=[],pending=[],urls=[],handlers={},click=null;
function setTimeout_(f,ms){const id=seq++;timers.push({id,f,at:now+ms});return id}
function clearTimeout_(id){timers=timers.filter(t=>t.id!==id)}
function runDue(){const d=timers.filter(t=>t.at<=now);timers=timers.filter(t=>t.at>now);d.forEach(t=>t.f())}
async function settle(){const b=pending.slice();pending=[];await Promise.all(b.map(p=>p.catch(()=>{})));await new Promise(setImmediate)}
const R=["latest","3d","7d","30d","all"];
function frag(r){return R.map(k=>'<button data-r="'+k+'" aria-pressed="'+(k===r)+'">'+k+'</button>').join("")
  +R.map(k=>'<tbody data-r="'+k+'"'+(k==="latest"?"":" hidden")+'>'+k+'</tbody>').join("")}
function parse(h){const b=[],t=[];let m,re;
 re=/<button[^>]*data-r="([a-z0-9]+)"[^>]*>/g;while((m=re.exec(h)))b.push({dataset:{r:m[1]},pressed:/aria-pressed="true"/.test(m[0]),
   setAttribute(k,v){if(k==="aria-pressed")this.pressed=v==="true"},closest(){return this}});
 re=/<tbody[^>]*data-r="([a-z0-9]+)"[^>]*>/g;while((m=re.exec(h)))t.push({dataset:{r:m[1]},hidden:/ hidden/.test(m[0])});
 return {b,t}}
let nodes=parse("");
const qu={_h:"",hidden:true,get innerHTML(){return this._h},set innerHTML(v){this._h=v;nodes=parse(v)},
  querySelectorAll:s=>s.indexOf("tbody")>=0?nodes.t:s.indexOf("data-r")>=0?nodes.b:[],
  addEventListener:(k,f)=>{if(k==="click")click=f}};
const qb={innerHTML:"",hidden:false},st={textContent:"",className:""};
const ctx={window:{},location:{hash:"#use"},history:{replaceState(){}},
  document:{hidden:false,getElementById:id=>({qb,qu,qs:st})[id]||null,addEventListener:(k,f)=>{handlers[k]=f}},
  setTimeout:setTimeout_,clearTimeout:clearTimeout_,
  fetch:u=>{urls.push(u);const r=(/[?&]r=([a-z0-9]+)/.exec(u)||[])[1]||"?";
    const p=Promise.resolve({ok:true,json:()=>Promise.resolve({html:frag(r)})});pending.push(p);return p}};
qu.innerHTML=frag("latest");
vm.runInNewContext(JS,ctx);
const vis=()=>nodes.t.filter(t=>!t.hidden).map(t=>t.dataset.r);
const press=()=>nodes.b.filter(b=>b.pressed).map(b=>b.dataset.r);
(async()=>{
 assert.strictEqual(qu.hidden,false,"网址 #use 直达消耗标签");assert.strictEqual(qb.hidden,true);
 assert.strictEqual(urls[0],"/quota/m?t=use&r=latest&g=session","消耗标签默认最新一天");
 await settle();assert.deepStrictEqual(vis(),["latest"],"每天消耗表跟随范围");
 urls.length=0;click({target:nodes.b.find(b=>b.dataset.r==="30d")});
 assert.deepStrictEqual(vis(),["30d"],"点选立即切表");assert.deepStrictEqual(press(),["30d"]);
 assert.ok(/r=30d/.test(urls[0]),"随即按新范围取排行");
 await settle();const n0=urls.length;now+=15000;runDue();assert.strictEqual(urls.length,n0,"消耗标签不按 15 秒轮询");
 now+=45000;runDue();await settle();assert.strictEqual(urls.length,n0+1,"60 秒轮询一次");
 assert.ok(/r=30d/.test(urls[urls.length-1]),"轮询带当前范围");
 assert.deepStrictEqual(vis(),["30d"],"轮询后仍保留");assert.deepStrictEqual(press(),["30d"]);
})().catch(e=>{console.error(e);process.exit(1)});
"""
        r = subprocess.run(["node", "-e", check.replace("__JS__", json.dumps(js))],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
