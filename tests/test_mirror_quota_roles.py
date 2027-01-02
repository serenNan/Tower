"""额度页「派活分工」卡：下拉渲染（预设/联动/agy 家族+档位/自定义回显/额度摘要与告警）、POST 两种形状校验、整页接入。存取全 mock 或落临时文件。"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import dispatch_roles
import tower_plugins.quota.mirror_quota as q
import tower_plugins.quota.mirror_quota_page as qp
import tower_plugins.hub.dispatch.mirror_quota_roles as qr
from tests import claude_models_env as cenv

SERVER = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts/mirror_server.py"


def body(**kw):
    return dict({"scope": "work", "role": "lead", "field": "model", "value": "m1"}, **kw)


def row(card, scope, role):
    return re.search(rf'<div class="dr-row" data-scope="{scope}" data-role="{role}">.*?<div class="dr-warn"[^>]*>.*?</div></div>', card, re.S).group(0)


def select(rowhtml, field):
    return re.search(rf'<select data-field="{field}"[^>]*>(.*?)</select>', rowhtml, re.S).group(1)


def values(opts):
    return re.findall(r'<option value="([^"]*)"', opts)


def selected(opts):
    return re.findall(r'<option value="([^"]*)" selected', opts)


class QuotaRolesTest(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "roles.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_DISPATCH_ROLES": str(self.file)}))
        self.codex_home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"CODEX_HOME": str(self.codex_home), "TOWER_PI_MODELS": str(self.codex_home / "pi.json")}))
        self.models_dir = cenv.use(self)  # Claude 价目缓存与 Codex / agy 清单都指到临时目录

    def _cache(self, payload):
        (self.codex_home / "models_cache.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_card_has_selects_with_presets_and_sync_buttons(self):
        card = qr.card()
        self.assertIn('自动保存', card)
        self.assertNotIn('在跑的不动', card)
        self.assertIn('id="drn" role="status"></p>', card)
        self.assertEqual(card.count("<select "), 12)  # 2 组 × 2 角色 × 3 字段
        self.assertEqual(card.count("<input "), 12)  # 每格一个「自定义」文本框，非自定义时 hidden
        self.assertNotIn("datalist", card)
        self.assertEqual(len(re.findall(r'<div class="dr-row" data-scope="(?:personal|work)" data-role="(?:lead|worker)">', card)), 4)
        r = row(card, "work", "lead")  # 默认 claude/opus/medium
        self.assertEqual(values(select(r, "kind")), ["claude", "codex", "codex_pool", "pi", "agy", qr.CUSTOM])
        self.assertIn("Codex 官方", select(r, "kind"))
        self.assertIn("Codex 号池", select(r, "kind"))
        self.assertEqual(values(select(r, "model")), ["opus", "fable", "sonnet", "haiku", qr.CUSTOM])  # 每个家族一项，值是别名：起线总用最新版
        self.assertEqual(values(select(r, "effort")), ["", "low", "medium", "high", "xhigh", "max", qr.CUSTOM])
        self.assertIn(">Sonnet 5.6</option>", card)
        codex_static = ["gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.3-astra", qr.CUSTOM]
        self.assertEqual(values(select(row(card, "work", "worker"), "model")), codex_static)
        self.assertEqual(values(select(row(card, "personal", "lead"), "model")), codex_static)
        self.assertEqual(values(select(row(card, "personal", "worker"), "model")), [dispatch_roles.DS_MODEL, qr.CUSTOM])  # pi
        self.assertIn("DeepSeek V4.1 Flash", card)
        self.assertIn('class="dr-cmd"', card)  # 可折叠起法预览

    def _catalog(self, **runtimes):
        (self.models_dir / "catalog.json").write_text(json.dumps(runtimes), encoding="utf-8")

    def test_new_models_show_up_without_code_change(self):
        """各家上新后刷新页面就有：Claude 看价目缓存，Codex / agy 看自动采集的清单，pi 看它自己的配置。"""
        cenv.write(self.models_dir, ("claude-opus-5-6", "claude-opus-6", "claude-sonnet-5-6", "claude-nova-1"))
        self._catalog(codex=[{"id": "gpt-7-sol", "label": "GPT-7-Sol", "arg": "gpt-7-sol"}],
                      agy=[{"id": "gemini-5-xenon", "label": "Gemini Xenon", "arg": "gemini-5-xenon-low", "levels": ["high", "low"]},
                           {"id": "gemini-pro-orchestrator", "label": "Orchestrator (Carbon)", "arg": "gemini-pro-orchestrator", "levels": []}])
        self._cache({"models": [{"slug": "gpt-old", "display_name": "Old", "visibility": "list"}]})  # Codex 旧缓存：有新清单就不看
        (self.codex_home / "pi.json").write_text(json.dumps({"providers": {"wb": {"models": [{"id": "ds-v5", "name": "DeepSeek V5"}, {"id": "bad id"}]}}}))
        p = qr._presets()
        self.assertEqual(p["models"]["claude"], [["opus", "Opus 6"], ["fable", "Fable"], ["sonnet", "Sonnet 5.6"], ["haiku", "Haiku"],
                                                 ["claude-nova-1", "Nova 1"]])
        self.assertEqual(p["models"]["codex"][0], ["gpt-7-sol", "GPT-7-Sol"])
        self.assertEqual(p["models"]["codex_pool"][0], ["gpt-7-sol", "GPT-7-Sol"])
        self.assertNotIn("gpt-old", [m for m, _ in p["models"]["codex"]])
        self.assertEqual(p["models"]["pi"], [["wb/ds-v5", "DeepSeek V5"], [dispatch_roles.DS_MODEL, "DeepSeek V4.1 Flash"]])
        self.assertEqual(p["models"]["agy"], [["gemini-5-xenon", "Gemini Xenon"], ["gemini-pro-orchestrator", "Orchestrator (Carbon)"]])  # 下架的不留
        self.assertEqual(p["agy_efforts"], {"gemini-5-xenon": ["low", "high"], "gemini-pro-orchestrator": []})
        self.assertEqual(p["defaults"]["agy"], ["gemini-5-xenon-low", ""])  # 原默认已下架：换成清单里第一个
        xenon, neon = (dict(id=i, label=i, arg=i + "-high", levels=["high"]) for i in ("gemini-5-xenon", "gemini-4-neon"))
        self._catalog(agy=[xenon, neon])
        self.assertEqual(qr._presets()["defaults"]["agy"], ["gemini-4-neon-high", ""])  # 家族还在、只是没了 medium：换档不换家族
        self._catalog(agy=[dict(xenon, levels=["low", "high"])])
        dispatch_roles.save("work", lead={"kind": "agy", "model": "gemini-5-xenon-high", "effort": ""},
                            worker={"kind": "agy", "model": "gemini-4-neon-medium", "effort": ""})
        card = qr.card()
        lead, worker = row(card, "work", "lead"), row(card, "work", "worker")
        self.assertEqual((selected(select(lead, "model")), selected(select(lead, "effort"))), (["gemini-5-xenon"], ["high"]))
        self.assertEqual(selected(select(worker, "model")), [qr.CUSTOM])  # 已下架的旧选择照实回显，不偷换
        self.assertIn('value="gemini-4-neon-medium"', worker)

    def test_saved_full_claude_id_is_shown_as_its_family(self):
        """以前存过带版本号的编号：起线本来就开同系列最新版，下拉也落在那一项，不显示成自定义。"""
        dispatch_roles.save("work", lead={"kind": "claude", "model": "claude-fable-5-2", "effort": "high"},
                            worker={"kind": "claude", "model": "opus[1m]", "effort": "high"})
        card = qr.card()
        self.assertEqual(selected(select(row(card, "work", "lead"), "model")), ["fable"])
        self.assertEqual(selected(select(row(card, "work", "worker"), "model")), [qr.CUSTOM])
        self.assertIn("--model fable --effort high", dispatch_roles.describe(dispatch_roles.load("work")))  # 打印的起法也开最新版
        self.assertIn('if(k==="claude")m=shownModel(r);', qr.JS)
        helpers = qr.JS[qr.JS.index("function shownKind"):qr.JS.index("function poolName")]
        script = "var P=" + json.dumps(qr._presets()) + ";" + helpers + """process.stdout.write(JSON.stringify(
          ["claude-fable-5-2","claude-opus-5-20260101","fable","opus[1m]","claude-nova-1",""].map(m=>shownModel({kind:"claude",model:m}))
          .concat(shownModel({kind:"pi",model:"claude-fable-5-2"}))))"""
        got = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(json.loads(got.stdout or "null"), ["fable", "opus", "fable", "opus[1m]", "claude-nova-1", "", "claude-fable-5-2"], got.stderr)

    def test_codex_models_dynamic_from_cache_direct_and_pool_escaped_and_filtered(self):
        before = json.loads(json.dumps(qr.PRESETS["models"]["codex"]))
        self._cache({"models": [
            {"slug": "gpt-7-new", "display_name": 'GPT <7> "New"', "visibility": "list"},
            {"slug": "gpt-7-new", "display_name": "dup", "visibility": "list"},
            {"slug": "hidden-x", "display_name": "Hidden", "visibility": "hide"},
            {"slug": "bad slug", "display_name": "Bad", "visibility": "list"},
            {"slug": "bad\x01", "display_name": "Ctl", "visibility": "list"},
            {"slug": "", "display_name": "Empty", "visibility": "list"},
            {"slug": "x" * 151, "display_name": "Long", "visibility": "list"},
            {"slug": 123, "display_name": "Num", "visibility": "list"},
            "not-a-dict",
            {"slug": "gpt-6.2-sol", "display_name": "dup preset", "visibility": "list"},
        ]})
        card = qr.card()
        rendered = values(select(row(card, "work", "worker"), "model"))
        self.assertEqual(rendered.count("gpt-7-new"), 1)
        self.assertNotIn("pool:", "".join(rendered))
        dispatch_roles.save("work", lead={"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "medium"})
        pooled = values(select(row(qr.card(), "work", "lead"), "model"))
        self.assertIn("gpt-7-new", pooled)
        self.assertEqual(pooled.count("gpt-7-new"), 1)
        self.assertIn("gpt-6.3-astra", pooled)
        for old in ("gpt-6-astra", "gpt-6.2-astra", "gpt-6-luna"):
            self.assertIn(old, pooled)
        self.assertEqual(pooled.count("gpt-6.3-astra"), 1)
        for old in ("gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.3-astra"):
            self.assertIn(old, rendered)
        for old in ("gpt-6-astra", "gpt-6.2-astra", "gpt-6-luna"):
            self.assertNotIn(old, rendered)
        self.assertEqual(rendered.count("gpt-6.2-sol"), 1)
        self.assertNotIn("hidden-x", card)
        self.assertNotIn("pool:hidden-x", card)
        self.assertNotIn("bad slug", card)
        self.assertNotIn("Long", card)
        self.assertIn("GPT &lt;7&gt; &quot;New&quot;", card)
        self.assertNotIn("<7>", card)
        self.assertEqual(qr.PRESETS["models"]["codex"], before)
        self.assertEqual(qr.PRESETS["defaults"]["codex"], ["gpt-6.2-sol", "medium"])
        self._cache({"models": [{"slug": "gpt-8-fresh", "display_name": "GPT-8 Fresh", "visibility": "list"}]})
        card2 = qr.card()
        self.assertIn("gpt-8-fresh", values(select(row(card2, "work", "worker"), "model")))
        self.assertNotIn("gpt-7-new", card2)

    def test_legacy_pool_selected_as_codex_pool_channel(self):
        dispatch_roles.save("work", lead={"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "medium"})
        card = qr.card()
        lead = row(card, "work", "lead")
        self.assertIn('value="codex_pool" selected', select(lead, "kind"))
        self.assertIn("Codex 官方", select(lead, "kind"))
        self.assertIn("Codex 号池", select(lead, "kind"))
        self.assertEqual(selected(select(lead, "model")), ["gpt-6.3-astra"])
        self.assertNotIn("号池 · ", select(lead, "model"))
        self.assertNotIn('value="pool:', select(lead, "model"))

    def test_codex_models_fallback_when_cache_missing_or_broken(self):
        rendered = values(select(row(qr.card(), "work", "worker"), "model"))
        self.assertIn("gpt-6.3-astra", rendered)
        for old in ("gpt-6.2-sol", "gpt-6.1-sol"):
            self.assertIn(old, rendered)
        for old in ("gpt-6-astra", "gpt-6.2-astra", "gpt-6-luna"):
            self.assertNotIn(old, rendered)
        dispatch_roles.save("work", lead={"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "medium"})
        pooled = values(select(row(qr.card(), "work", "lead"), "model"))
        for old in ("gpt-6.3-astra", "gpt-6-astra", "gpt-6.2-astra", "gpt-6-luna"):
            self.assertIn(old, pooled)
        for old in ("gpt-6.2-sol", "gpt-6.1-sol"):
            self.assertNotIn(old, pooled)
        (self.codex_home / "models_cache.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(values(select(row(qr.card(), "work", "lead"), "model")), pooled)
        self.assertEqual(values(select(row(qr.card(), "work", "worker"), "model")), rendered)
        self._cache({"models": "nope"})
        self.assertEqual(values(select(row(qr.card(), "work", "lead"), "model")), pooled)
        self.assertEqual(values(select(row(qr.card(), "work", "worker"), "model")), rendered)

    def _codex_list(self):
        (self.models_dir / "catalog.json").write_text(json.dumps({"codex": [
            {"id": "gpt-7-sol", "label": "GPT-7 Sol", "arg": "gpt-7-sol", "efforts": ["low", "medium", "max", "ultra"]},
            {"id": "gpt-7-luna", "label": "GPT-7 Luna", "arg": "gpt-7-luna", "efforts": ["low", "medium"]}]}))

    def test_codex_efforts_follow_the_model(self):
        self._codex_list()
        for model, want in (("gpt-7-sol", ["", "low", "medium", "max", "ultra"]), ("pool:gpt-7-luna", ["", "low", "medium"]),
                            ("gpt-my-own", ["", "low", "medium", "high", "xhigh", "max", "ultra"])):  # 清单里没有的给全部档位
            with self.subTest(model=model):
                dispatch_roles.save("work", lead={"kind": "codex", "model": model, "effort": "low"})
                self.assertEqual(values(select(row(qr.card(), "work", "lead"), "effort")), want + [qr.CUSTOM])

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_switching_to_a_model_without_that_effort_picks_a_valid_one(self):
        self._codex_list()
        js = qr.JS
        start, end = js.index("function shownKind"), js.index("function shQuote")
        got = json.loads(subprocess.run([shutil.which("node"), "-e", "var P=" + json.dumps(qr._presets()) + ";" + js[start:end] + """
var up={kind:"codex",model:"gpt-7-sol",effort:"ultra"};
console.log(JSON.stringify([effortsFor(up).map(function(x){return x[0]}),keepEffort(up,"gpt-7-luna"),keepEffort({kind:"codex",model:"gpt-7-sol",effort:"low"},"gpt-7-luna"),
keepEffort(up,"gpt-my-own"),keepEffort({kind:"claude",model:"opus",effort:"max"},"haiku"),keepEffort({kind:"codex",model:"pool:gpt-7-sol",effort:"max"},"pool:gpt-7-luna")]))"""],
            capture_output=True, text=True, check=True).stdout)
        self.assertEqual(got, [["", "low", "medium", "max", "ultra"], "medium", "low", "ultra", "max", "medium"])

    def test_codex_slug_boundaries_pool_prefix_and_fullmatch(self):
        max_slug = "gpt-" + "a" * (dispatch_roles.MAX_LEN - 4)
        pool_fit_slug = "gpt-" + "b" * (dispatch_roles.MAX_LEN - 9)
        self.assertEqual(len(max_slug.encode("utf-8")), dispatch_roles.MAX_LEN)
        self.assertEqual(len(f"pool:{pool_fit_slug}".encode("utf-8")), dispatch_roles.MAX_LEN)
        self._cache({"models": [
            {"slug": max_slug, "display_name": "Max", "visibility": "list"},
            {"slug": pool_fit_slug, "display_name": "Pool Fit", "visibility": "list"},
            {"slug": "gpt-trailing\n", "display_name": "Newline", "visibility": "list"},
            {"slug": "pool:gpt-already", "display_name": "Prefixed", "visibility": "list"},
        ]})
        rendered = values(select(row(qr.card(), "work", "worker"), "model"))
        self.assertIn(max_slug, rendered)
        self.assertNotIn(f"{qr.POOL_PREFIX}{max_slug}", rendered)
        self.assertIn(pool_fit_slug, rendered)
        dispatch_roles.save("work", lead={"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "medium"})
        pooled = values(select(row(qr.card(), "work", "lead"), "model"))
        self.assertIn(pool_fit_slug, pooled)
        self.assertNotIn(max_slug, pooled)
        self.assertNotIn(max_slug, [m for m, _ in qr._presets()["models"]["codex_pool"]])
        self.assertNotIn("gpt-trailing\n", rendered)
        self.assertNotIn("gpt-trailing\n", pooled)
        self.assertNotIn("pool:gpt-already", rendered)
        self.assertNotIn("pool:pool:gpt-already", rendered)
        self.assertNotIn("pool:gpt-already", pooled)
        self.assertNotIn("pool:pool:gpt-already", pooled)

    def test_first_screen_js_share_presets_and_work_left_personal_right(self):
        self._cache({"models": [{"slug": "gpt-7-new", "display_name": "GPT-7 New", "visibility": "list"}]})
        card = qr.card()
        match = re.search(r'data-presets="([^"]*)"', card)
        presets = json.loads(html.unescape(match.group(1)))
        js_values = [value for value, _ in presets["models"]["codex"]]
        html_vals = values(select(row(card, "work", "worker"), "model"))
        self.assertEqual(html_vals, js_values + [qr.CUSTOM])
        self.assertLess(card.index('data-scope="work"'), card.index('data-scope="personal"'))
        pre = html.unescape(re.search(r'<pre id="dr-pre">(.*?)</pre>', card, re.S).group(1))
        self.assertLess(pre.index("【工作分类】"), pre.index("【个人分类】"))
        preview = re.search(r'function paintPreview\(\)\{(.*?)function paintScope', qr.JS, re.S).group(1)
        self.assertIn('["work","personal"]', preview)
        self.assertIn('["work","personal"].forEach(paintScope)', qr.JS)

    def test_js_cmdline_codex_pool_matches_server(self):
        import subprocess
        script_source = qr.JS
        snippet = script_source[script_source.index("function shQuote"):script_source.index("function paintPreview")]
        script = snippet + "\nprocess.stdout.write(cmdLine({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'})+'\\n'+cmdLine({kind:'codex',model:'gpt-6.2-sol',effort:'high'}));"
        completed = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        pool_line, direct_line = completed.stdout.split("\n")
        self.assertEqual(pool_line, "herdr agent start --kind codex" + dispatch_roles._args("codex", "pool:gpt-6.3-astra", "medium") + "  --runtime codex")
        self.assertEqual(direct_line, "herdr agent start --kind codex" + dispatch_roles._args("codex", "gpt-6.2-sol", "high") + "  --runtime codex")

    def test_js_channel_projection_round_trips_without_wrong_kind_or_prefix(self):
        import subprocess
        source = qr.JS
        helpers = source[source.index("function shownKind"):source.index("function shQuote")]
        cases = {
            "claudeToPool": "nextRow({kind:'claude',model:'opus',effort:'medium'},'codex_pool')",
            "poolToOfficial": "nextRow({kind:'codex',model:'pool:gpt-6.3-astra',effort:'high'},'codex')",
            "officialToPool": "nextRow({kind:'codex',model:'gpt-6.3-astra',effort:'high'},'codex_pool')",
            "claudeToOfficial": "nextRow({kind:'claude',model:'opus',effort:'medium'},'codex')",
            "poolModel": "nextModel({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'},'gpt-6-luna')",
            "poolEffort": "nextValue({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'},'effort','high')",
            "officialEffort": "nextValue({kind:'codex',model:'gpt-6.3-astra',effort:'medium'},'effort','xhigh')",
            "poolKindValue": "nextRow({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'},'codex')",
            "poolCustomBare": "nextModel({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'},'my-custom')",
            "poolCustomPrefixed": "nextModel({kind:'codex',model:'pool:gpt-6.3-astra',effort:'medium'},'pool:my-custom')",
            "officialCustom": "nextModel({kind:'codex',model:'gpt-6.3-astra',effort:'medium'},'my-custom')",
        }
        calls = ",".join(f'"{name}":{expr}' for name, expr in cases.items())
        preset_js = "var P=" + json.dumps(qr._presets(), ensure_ascii=False) + ";"
        completed = subprocess.run(["node", "-e", preset_js + helpers + f"\nprocess.stdout.write(JSON.stringify({{{calls}}}));"],
                                   capture_output=True, text=True, timeout=10)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        got = json.loads(completed.stdout)
        self.assertEqual(got["claudeToPool"], {"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "medium"})
        self.assertEqual(got["poolToOfficial"], {"kind": "codex", "model": "gpt-6.3-astra", "effort": "high"})
        self.assertEqual(got["officialToPool"], {"kind": "codex", "model": "pool:gpt-6.3-astra", "effort": "high"})
        self.assertEqual(got["claudeToOfficial"], {"kind": "codex", "model": "gpt-6.2-sol", "effort": "medium"})
        self.assertEqual(got["poolModel"], "pool:gpt-6-luna")
        self.assertEqual(got["poolEffort"], "high")
        self.assertEqual(got["officialEffort"], "xhigh")
        self.assertEqual(got["poolKindValue"], {"kind": "codex", "model": "gpt-6.3-astra", "effort": "medium"})
        self.assertEqual(got["poolCustomBare"], "pool:my-custom")
        self.assertEqual(got["poolCustomPrefixed"], "pool:my-custom")
        self.assertEqual(got["officialCustom"], "my-custom")

    def test_card_agy_splits_family_and_effort_and_handles_orchestrator(self):
        dispatch_roles.save("personal", lead={"kind": "agy", "model": "gemini-4-neon-medium", "effort": ""},
                            worker={"kind": "agy", "model": "gemini-pro-orchestrator-neon", "effort": ""})
        card = qr.card()
        lead, worker = row(card, "personal", "lead"), row(card, "personal", "worker")
        self.assertEqual(selected(select(lead, "kind")), ["agy"])
        self.assertEqual(selected(select(lead, "model")), ["gemini-4-neon"])
        self.assertEqual(selected(select(lead, "effort")), ["medium"])
        self.assertEqual(values(select(lead, "effort")), ["low", "medium", "high", "xhigh"])
        self.assertNotIn('data-f="effort" hidden', lead)
        self.assertEqual(selected(select(worker, "model")), ["gemini-pro-orchestrator-neon"])
        self.assertIn('data-f="effort" hidden', worker)  # orchestrator 无独立档位

    def test_card_shows_quota_without_switch_suggestions_and_keeps_stale_wb_balance(self):
        dispatch_roles.save("personal", lead="ds", worker="ds")
        dispatch_roles.save("work", lead={"kind": "codex", "model": "gpt-6.2-sol", "effort": "medium"})
        fake_snap = {
            "codex": {"rows": [{"label": "本周", "used": 84}], "stale": False},
            "claude": {"five": 6, "seven": 3, "stale": False},
            "workbuddy": {"available": False, "stale": True, "remaining": 7986.01, "value": "7986.01 credits"},
            "agy": None,
        }
        with mock.patch.object(q, "snapshot", return_value=fake_snap):
            summary = qp.quota_summary()
        self.assertEqual(summary["pi"], {"pct": 0, "cls": "", "text": "余 7986.01 credits", "stale": True})
        self.assertNotIn("tight", summary["codex"])
        self.assertNotIn("暂不可用", summary["pi"]["text"])
        card = qr.card(summary)
        self.assertIn("单人自干", card)
        wlead = row(card, "work", "lead")
        self.assertIn("本周 84%", wlead)
        self.assertIn('<div class="dr-warn" hidden></div>', wlead)
        self.assertNotIn("额度偏紧", card)
        self.assertNotIn("可改选", card)
        self.assertNotIn("额度偏紧", qr.JS)
        self.assertNotIn("可改选", qr.JS)
        plead = row(card, "personal", "lead")
        self.assertIn("余 7986.01 credits · 旧", plead)
        self.assertNotIn("暂不可用", plead)
        self.assertIn('<div class="dr-warn" hidden></div>', plead)

    def test_card_selects_current_preset_and_hides_custom_input(self):
        self.file.write_text('{"lead": "claude", "worker": "ds"}')  # 旧格式
        card = qr.card()
        lead, worker = row(card, "personal", "lead"), row(card, "personal", "worker")
        self.assertEqual((selected(select(lead, "kind")), selected(select(lead, "model")), selected(select(lead, "effort"))),
                         (["claude"], ["opus"], ["medium"]))
        self.assertEqual((selected(select(worker, "kind")), selected(select(worker, "model")), selected(select(worker, "effort"))),
                         (["pi"], [dispatch_roles.DS_MODEL], [""]))  # pi 默认档位「默认」
        self.assertEqual(len(re.findall(r"<input [^>]* hidden>", lead)), 3)  # 全是预设：三个文本框都隐藏

    def test_card_shows_custom_and_echoes_value_escaped_and_warns_bad_kind(self):
        dispatch_roles.save("work", worker={"kind": "my-kind", "model": 'a"<b>', "effort": "ultra"})
        w = row(qr.card(), "work", "worker")
        for field, val in (("kind", "my-kind"), ("model", 'a"<b>'), ("effort", "ultra")):
            with self.subTest(field=field):
                self.assertEqual(selected(select(w, field)), [qr.CUSTOM])  # 不在预设 → 下拉显示「自定义…」
                inp = re.search(rf'<input data-field="{field}" value="([^"]*)"([^>]*)>', w)
                self.assertEqual(html.unescape(inp.group(1)), val)  # 预填当前值
                self.assertNotIn("hidden", inp.group(2))  # 文本框可见
        self.assertEqual(values(select(w, "model")), [qr.CUSTOM])  # 自定义类型没有预设模型
        self.assertNotIn('a"<b>', w)  # 转义
        self.assertIn("herdr 不支持", w)

    def test_presets_defaults_match_options(self):
        for kind, (model, effort) in qr._presets()["defaults"].items():
            with self.subTest(kind=kind):
                self.assertIn(kind, [k for k, _ in qr._presets()["kinds"]])
                if kind == "agy":
                    fam, eff, hit = qr._agy_split(model)
                    self.assertTrue(hit)
                    self.assertIn(fam, [m for m, _ in qr.PRESETS["models"]["agy"]])
                    self.assertEqual(effort, "")
                else:
                    models = [m for m, _ in qr._presets()["models"][kind]]
                    bare = model.removeprefix("pool:")
                    self.assertIn(bare, models)  # 默认模型属于该类型，不会错配
                    effs = qr.PRESETS["kind_efforts"].get(kind, qr.PRESETS["efforts"])
                    self.assertIn(effort, [e for e, _ in effs])
        self.assertEqual(qr.PRESETS["defaults"]["pi"], [dispatch_roles.DS_MODEL, ""])
        self.assertEqual(qr.PRESETS["defaults"]["claude"], ["opus", "medium"])
        self.assertEqual(qr.PRESETS["defaults"]["codex"], ["gpt-6.2-sol", "medium"])
        self.assertEqual(qr.PRESETS["defaults"]["agy"], ["gemini-4-neon-medium", ""])
        self.assertEqual(qr._presets()["defaults"]["codex_pool"], ["pool:gpt-6.3-astra", "medium"])

    def test_stale_solo_page_cannot_overwrite_worker(self):
        dispatch_roles.save('personal', lead='ds', worker='ds')
        dispatch_roles.save('personal', worker='claude')
        before = self.file.read_bytes()
        for edit in [dict(fields=dict(kind='codex', model='new', effort='high')),
                     dict(field='effort', value='medium')]:
            status, payload = qr.post(dict(scope='personal', role='both', **edit))
            self.assertEqual(status, 400)
            self.assertIn('刷新', json.loads(payload)['error'])
            self.assertEqual(self.file.read_bytes(), before)

    def test_solo_edit_keeps_both_roles_equal(self):
        dispatch_roles.save('personal', lead='ds', worker='ds')
        status, payload = qr.post(dict(scope='personal', role='both', field='effort', value='medium'))
        self.assertEqual(status, 200)
        saved = json.loads(payload)['roles']
        self.assertEqual(saved['lead'], saved['worker'])
        self.assertEqual(saved['worker']['effort'], 'medium')

    def test_post_single_field_saves_and_returns_scope_roles(self):
        code, resp = qr.post(body())
        self.assertEqual(code, 200)
        roles = json.loads(resp)["roles"]
        self.assertEqual(roles["lead"], {"kind": "claude", "model": "m1", "effort": "medium"})
        self.assertEqual(roles["worker"], dispatch_roles.DEFAULT["work"]["worker"])
        self.assertEqual(dispatch_roles.load("personal"), dispatch_roles.DEFAULT["personal"])
        self.assertEqual(qr.post(body(field="effort", value=""))[0], 200)  # 选「默认」= 空值
        self.assertEqual(dispatch_roles.load("work")["lead"]["effort"], "")

    def test_post_row_shape_writes_three_fields_atomically(self):
        data = {"scope": "personal", "role": "worker", "fields": {"kind": "claude", "model": "opus", "effort": "medium"}}
        code, resp = qr.post(data)
        self.assertEqual((code, json.loads(resp)["roles"]["worker"]), (200, {"kind": "claude", "model": "opus", "effort": "medium"}))
        self.assertEqual(dispatch_roles.load("personal")["lead"], dispatch_roles.DEFAULT["personal"]["lead"])
        before = self.file.read_text()
        for fields in ({"kind": "codex", "model": "x" * 151}, {"kind": "codex", "bogus": "x"}, {"kind": ""}, {}, {"kind": 1}, [], "x"):
            with self.subTest(fields=fields):
                code, msg = qr.post(dict(data, fields=fields))
                self.assertEqual(code, 400)
                self.assertIn("error", json.loads(msg))
        self.assertEqual(self.file.read_text(), before)  # 任何一格非法 → 整行不落盘，不会写出半截错配

    def test_post_rejects_bad_input_without_writing_and_returns_error_reason(self):
        bad = [None, {}, [], "x", {"lead": "ds"}, {"hub": "work", "role": "lead", "field": "kind", "value": "a"},
               {k: v for k, v in body().items() if k != "value"}, dict(body(), extra="x"),
               dict(body(), fields={"kind": "a"}), {"scope": "work", "role": "lead"},
               body(scope="nope"), body(role="x"), body(field="x"), body(value=1), body(value=None), body(value=["a"]),
               body(value="x" * 151), body(value="中" * 51), body(value="a\nb"), body(value="a\x07"), body(field="kind", value=""),
               {"scope": "work", "role": "x", "fields": {"kind": "a"}}, {"scope": "nope", "role": "lead", "fields": {"kind": "a"}}]
        for data in bad:
            with self.subTest(data=data):
                code, msg = qr.post(data)
                self.assertEqual(code, 400)
                self.assertTrue(json.loads(msg)["error"])
        self.assertIn("kind 不能为空", json.loads(qr.post(body(field="kind", value=""))[1])["error"])
        self.assertFalse(self.file.exists())
        self.assertEqual(qr.post(body(value="x" * 150))[0], 200)  # 恰好 150 字节通过
        self.assertEqual(qr.post(body(value="中" * 50))[0], 200)  # 多字节恰好 150 字节也通过

    def test_longest_valid_request_fits_json_limit_256(self):
        """护栏：页面 POST 体积必须压在 mirror_req._json(256) 之内，防回退成整表提交。"""
        for value in ("x" * dispatch_roles.MAX_LEN, "中" * (dispatch_roles.MAX_LEN // 3)):
            longest = json.dumps({"scope": "personal", "role": "worker", "field": "effort", "value": value},
                                 ensure_ascii=False).encode("utf-8")
            with self.subTest(value=value[:1]):
                self.assertLess(len(longest), 256)
                self.assertEqual(qr.post(json.loads(longest))[0], 200)
        for kind, (model, effort) in qr.PRESETS["defaults"].items():  # 换类型的整行请求（预设值）同样必须在上限内
            req = {"scope": "personal", "role": "worker", "fields": {"kind": kind, "model": model, "effort": effort}}
            with self.subTest(kind=kind):
                self.assertLess(len(json.dumps(req, ensure_ascii=False).encode("utf-8")), 256)
                self.assertEqual(qr.post(req)[0], 200)
        multibyte = json.dumps(body(value="中" * 51), ensure_ascii=False).encode("utf-8")
        self.assertEqual(qr.post(json.loads(multibyte))[0], 400)  # 超 150 字节的多字节值被拒

    def test_post_reports_save_failure(self):
        with mock.patch.object(dispatch_roles, "save_field", side_effect=OSError):
            self.assertEqual(qr.post(body())[0], 500)
        with mock.patch.object(dispatch_roles, "save", side_effect=OSError):
            self.assertEqual(qr.post({"scope": "work", "role": "lead", "fields": {"kind": "codex"}})[0], 500)

    def test_page_includes_card_above_polled_fragment_and_route_is_wired(self):
        with mock.patch.object(q, "line", return_value="QCARDS"):
            page = qp.page("tok")
        self.assertIn('id="dr"', page)
        panel = page.split('id="qr"')[1].split("</section>")[0]
        self.assertIn('id="dr"', panel)  # 派活分工卡单独一个标签，点标签直达
        self.assertIn('data-t="roles"', page)
        feed = qp.feed()
        self.assertNotIn('id="dr"', feed["html"])  # 轮询只换额度卡，不冲掉正在点的分工
        self.assertIn("summary", feed)
        self.assertIn("/quota/roles", page)
        self.assertIn("X-Board-Token", page)
        self.assertIn('addEventListener("change"', page)  # 下拉 change 立即保存
        self.assertIn("保存失败：", page)
        self.assertIn("__tnQSum", page)
        import tower_app.features.web.core.mirror_route_table as routes
        self.assertEqual(routes.post_target("/quota/roles"), ("_p_plugin", None))
        src = (SERVER.parents[3] / "tower_plugins/quota/web.py").read_text(encoding="utf-8")
        self.assertIn("quota.roles_post", src)


    def test_js_syntax_is_valid(self):
        import subprocess
        js = qr.JS.removeprefix("<script>").removesuffix("</script>")
        p = subprocess.run(["node", "-e", "new Function(process.argv[1])", js], capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
