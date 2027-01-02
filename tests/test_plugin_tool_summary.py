"""测试折叠步骤人话摘要插件（tower_plugins/tool_summary）。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "skills/central-hub/scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_plugins.tool_summary import hooks, llm, web


class _FakeHandler:
    def __init__(self, body):
        self._body = body

    def _json(self, _limit):
        return self._body

    def reply(self, code, body, ctype):
        return code, json.loads(body), ctype


class TestToolSummaryLLM(unittest.TestCase):
    def test_segment_key_is_deterministic_and_ignores_blanks(self):
        k1 = llm.segment_key(["m1", "m2", "m3"])
        k2 = llm.segment_key([" m1 ", "", "m2", "m3"])
        k3 = llm.segment_key(["m1", "m3", "m2"])
        self.assertTrue(k1.startswith("ts:"))
        self.assertEqual(len(k1), 19)
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)
        self.assertEqual(llm.segment_key([]), "")

    def test_clean_summary_strips_noise_and_rejects_generic_filler(self):
        self.assertEqual(llm.clean_summary("「排查输入框附件竞态并跑通单测。」"), "排查输入框附件竞态并跑通单测")
        self.assertEqual(llm.clean_summary("<think>先分析步骤</think>\n修复展开双箭头问题。"), "修复展开双箭头问题")
        self.assertEqual(llm.clean_summary("摘要：修复切会话自动发送中断问题。"), "修复切会话自动发送中断问题")
        self.assertEqual(llm.clean_summary('```json\n{"zh": "补齐登录校验并更新回归测试"}\n```'), "补齐登录校验并更新回归测试")
        self.assertEqual(llm.clean_summary("工具调用"), "")
        self.assertEqual(llm.clean_summary("执行过程"), "")
        self.assertEqual(llm.clean_summary("Ran tools"), "")
        self.assertEqual(llm.clean_summary("完成"), "")
        long_out = llm.clean_summary("这是一个非常长非常长非常长非常长非常长非常长超过上限的标题内容描述文案")
        self.assertLessEqual(len(long_out), llm.MAX_SUMMARY_CHARS)
        self.assertTrue(long_out.endswith("…"))

    def test_call_model_disables_thinking(self):
        seen = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "定位并修复跨会话投递竞态"}}]}).encode("utf-8")

        def _fake_open(req, timeout=None):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode("utf-8"))
            seen["timeout"] = timeout
            return _Resp()

        with mock.patch.object(llm._direct, "open", side_effect=_fake_open):
            out = llm.call_model("http://127.0.0.1:3425/v1", "auto/deepseek-v4.1-flash", "", "steps")
        self.assertEqual(out, "定位并修复跨会话投递竞态")
        self.assertEqual(seen["url"], "http://127.0.0.1:3425/v1/chat/completions")
        self.assertEqual(seen["body"]["thinking"], {"type": "disabled"})

    def test_malformed_model_response_does_not_deadlock_worker(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "ts.log"
            cache_path = Path(td) / "ts.cache.json"
            ok_done = threading.Event()
            seq = [0]

            class _Resp:
                def __init__(self, payload):
                    self._p = payload

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    return json.dumps(self._p).encode("utf-8")

            def _fake_open(req, timeout=None):
                seq[0] += 1
                if seq[0] == 1:
                    return _Resp({"choices": [None]})
                if seq[0] == 2:
                    return _Resp(["not-a-dict"])
                ok_done.set()
                return _Resp({"choices": [{"message": {"content": "畸形响应后仍能正常恢复生成"}}]})

            svc = llm.Service(max_workers=1)
            with (
                mock.patch.dict(os.environ, {"TOWER_TOOL_SUMMARY_LOG": str(log_path), "TOWER_TOOL_SUMMARY_CACHE": str(cache_path)}),
                mock.patch.object(llm, "resolve_provider", return_value=("http://127.0.0.1:3425/v1", "demo-flash", "")),
                mock.patch.object(llm._direct, "open", side_effect=_fake_open),
            ):
                groups = [
                    {"key": "g1", "ids": ["m1"], "steps": [{"v": "读取", "o": "a.py"}]},
                    {"key": "g2", "ids": ["m2"], "steps": [{"v": "读取", "o": "b.py"}]},
                    {"key": "g3", "ids": ["m3"], "steps": [{"v": "读取", "o": "c.py"}]},
                ]
                svc.batch("w1:p1", groups, generate=True)
                self.assertTrue(ok_done.wait(timeout=3.0))
                deadline = time.time() + 2.0
                got = {}
                while time.time() < deadline:
                    got = svc.batch("w1:p1", groups, generate=False)["summaries"]
                    if got:
                        break
                    time.sleep(0.02)
                self.assertEqual(list(got.values()), ["畸形响应后仍能正常恢复生成"])
                self.assertEqual(svc._in_flight, set())

    def test_service_async_enqueue_cache_hit_cooldown_and_breaker(self):
        with tempfile.TemporaryDirectory() as td:
            log_path = Path(td) / "ts.log"
            cache_path = Path(td) / "ts.cache.json"
            done = threading.Event()
            calls = []

            def _gen(prompt, job):
                calls.append(job["skey"])
                done.set()
                return "排查并修复移动端提示残留问题", "demo-flash"

            svc = llm.Service(generate_fn=_gen, max_workers=1)
            with mock.patch.dict(os.environ, {"TOWER_TOOL_SUMMARY_LOG": str(log_path), "TOWER_TOOL_SUMMARY_CACHE": str(cache_path)}):
                groups = [{"key": "g1", "ids": ["a1", "a2"], "steps": [{"v": "编辑", "o": "ui.py", "m": "+8 −2"}], "context": "修复提示残留"}]
                r1 = svc.batch("w1:p1", groups, generate=True)
                self.assertEqual(r1["summaries"], {})
                self.assertEqual(r1["pending"], ["g1"])
                self.assertTrue(done.wait(timeout=3.0))
                # 等待 worker 落盘缓存
                deadline = time.time() + 2.0
                r2 = {}
                while time.time() < deadline:
                    r2 = svc.batch("w1:p1", groups, generate=False)
                    if r2["summaries"]:
                        break
                    time.sleep(0.02)
                self.assertEqual(r2["summaries"], {"g1": "排查并修复移动端提示残留问题"})
                self.assertEqual(r2["pending"], [])
                self.assertEqual(len(calls), 1)
                # 跨设备/新实例用相同 ids 命中持久化缓存，不重复调小模型
                svc2 = llm.Service(generate_fn=lambda p, j: (_ for _ in ()).throw(AssertionError("should hit cache")))
                r3 = svc2.batch("w1:p1", [{"key": "mobile_g1", "ids": ["a1", "a2"], "steps": []}], generate=True)
                self.assertEqual(r3["summaries"], {"mobile_g1": "排查并修复移动端提示残留问题"})
                self.assertTrue(log_path.is_file())

    def test_service_breaker_pauses_after_consecutive_errors(self):
        with tempfile.TemporaryDirectory() as td:
            cache_path = Path(td) / "ts.cache.json"
            log_path = Path(td) / "ts.log"
            err_count = 0
            all_done = threading.Event()

            def _fail(prompt, job):
                nonlocal err_count
                err_count += 1
                if err_count >= 3:
                    all_done.set()
                raise TimeoutError("upstream timeout")

            now = [1000.0]
            svc = llm.Service(generate_fn=_fail, now_fn=lambda: now[0], max_workers=1)
            with mock.patch.dict(os.environ, {"TOWER_TOOL_SUMMARY_LOG": str(log_path), "TOWER_TOOL_SUMMARY_CACHE": str(cache_path)}):
                groups = [
                    {"key": f"g{i}", "ids": [f"id{i}"], "steps": [{"v": "读取", "o": f"f{i}.py"}]}
                    for i in range(4)
                ]
                svc.batch("w1:p1", groups, generate=True)
                self.assertTrue(all_done.wait(timeout=3.0))
                time.sleep(0.08)
                # 熔断后第 4 个和后续新批次都不再调用模型
                r_paused = svc.batch("w1:p1", [{"key": "g9", "ids": ["id9"], "steps": [{"v": "读取", "o": "x.py"}]}], generate=True)
                self.assertEqual(r_paused["pending"], [])
                self.assertEqual(err_count, 3)


class TestToolSummaryWebAndUI(unittest.TestCase):
    def test_web_validation_and_batch_dispatch(self):
        code, payload, _ = web.post_batch(_FakeHandler("bad"), "/tool-summary/batch", None)
        self.assertEqual(code, 400)
        self.assertFalse(payload["ok"])

        code, payload, _ = web.post_batch(_FakeHandler({"pane": "", "groups": []}), "/tool-summary/batch", None)
        self.assertEqual(code, 400)

        with mock.patch.object(web, "_find_agent", return_value="claude"), mock.patch.object(
            web.llm, "batch", return_value={"ok": True, "summaries": {"g1": "跑通全部回归测试"}, "pending": []}
        ) as m_batch:
            code, payload, _ = web.post_batch(
                _FakeHandler({"pane": "w1:p2", "groups": [{"key": "g1", "ids": ["x1"], "steps": [{"v": "运行", "o": "unittest"}]}]}),
                "/tool-summary/batch",
                None,
            )
        self.assertEqual(code, 200)
        self.assertEqual(payload["summaries"], {"g1": "跑通全部回归测试"})
        self.assertEqual(m_batch.call_args.kwargs["agent"], "claude")

    def test_manifest_css_js_contracts(self):
        manifest = json.loads((ROOT / "tower_plugins/tool_summary/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], "tool_summary")
        self.assertIn("POST /tool-summary/batch", manifest["routes"])
        css = hooks.chat_css()
        js = hooks.chat_js()
        self.assertIn(".chat .tool-summary.ts-a", css)
        self.assertIn('.chat .tool-summary.ts-a[aria-expanded="true"]::before{content:none}', css)
        self.assertIn("min-height:40px", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("/tool-summary/batch", js)
        self.assertIn("tsWrapPaint", js)
        self.assertIn("ts-err-reason", js)

    def test_ui_wraps_paintToolTurn_and_preserves_terminal_error_in_node(self):
        if not shutil.which("node"):
            self.skipTest("需要 node")
        js = hooks.chat_js()
        script = (
            "const assert=require('node:assert/strict');\n"
            "function makeEl(tag){\n"
            "  const cls=new Set();\n"
            "  const el={\n"
            "    tagName:tag,dataset:{},children:[],childNodes:[],textContent:'',title:'',innerHTML:'',\n"
            "    classList:{add(...a){a.forEach(x=>cls.add(x))},remove(...a){a.forEach(x=>cls.delete(x))},"
            "      toggle(k,v){const on=v===undefined?!cls.has(k):!!v;on?cls.add(k):cls.delete(k);return on},contains(k){return cls.has(k)}},\n"
            "    setAttribute(){},getAttribute(){return ''},\n"
            "    appendChild(n){this.children.push(n);this.childNodes.push(n);return n},\n"
            "    insertBefore(n,ref){const i=this.children.indexOf(ref);if(i<0)this.children.push(n);else this.children.splice(i,0,n);this.childNodes=this.children.slice();return n},\n"
            "    replaceChildren(frag){this.children=frag.children?frag.children.slice():[frag];this.childNodes=this.children.slice();"
            "      this.textContent=this.children.map(x=>x.textContent||'').join(' ');},\n"
            "    querySelector(sel){\n"
            "      const queue=this.children.slice();\n"
            "      while(queue.length){\n"
            "        const cur=queue.shift();\n"
            "        if(sel==='strong'&&cur.tagName==='strong')return cur;\n"
            "        if(sel==='small'&&cur.tagName==='small')return cur;\n"
            "        if(sel.startsWith('.')&&cur.classList&&cur.classList.contains(sel.slice(1)))return cur;\n"
            "        if(cur.children)queue.push(...cur.children);\n"
            "      }\n"
            "      return null;\n"
            "    },\n"
            "    querySelectorAll(){return []}\n"
            "  };\n"
            "  Object.defineProperty(el,'firstChild',{get(){return this.children[0]||null}});\n"
            "  Object.defineProperty(el,'className',{get(){return Array.from(cls).join(' ')},set(v){cls.clear();String(v||'').split(/\\s+/).filter(Boolean).forEach(x=>cls.add(x))}});\n"
            "  return el;\n"
            "}\n"
            "global.window=global;\n"
            "global.document={hidden:false,body:{dataset:{csrf:'tok-1'}},"
            "  createElement:(tag)=>{const e=makeEl(tag);Object.defineProperty(e,'innerHTML',{set(v){e._html=v;e.children=[makeEl('svg')];e.childNodes=e.children.slice()},get(){return e._html||''}});return e},"
            "  createDocumentFragment:()=>({children:[],appendChild(n){this.children.push(n);return n}})};\n"
            "global.P='w1:p1';global.mounts=[];global.hooks=[];\n"
            "const row1=makeEl('div');row1.dataset.id='r1';row1.classList.add('tg');\n"
            "row1.querySelector=(s)=>s==='.tool-summary'?btn1:(s==='.tsum .sumi'?{textContent:'读了 3 个文件 · 改了 ui.py'}:null);\n"
            "const aiRow=makeEl('div');aiRow.classList.add('ai');row1.nextElementSibling=aiRow;\n"
            "const meRow=makeEl('div');meRow.classList.add('me');meRow.textContent='请修好切会话漏发';row1.previousElementSibling=meRow;\n"
            "const btn1=makeEl('button');btn1.classList.add('tool-summary');btn1.textContent='执行过程 · 1 组操作 · 1 组失败';\n"
            "row1.children=[btn1];row1.childNodes=[btn1];\n"
            "const rowErr=makeEl('div');rowErr.dataset.id='r2';rowErr.classList.add('tg','err');rowErr.nextElementSibling=aiRow;\n"
            "const btnErr=makeEl('button');btnErr.classList.add('tool-summary','has-error');\n"
            "rowErr.querySelector=(s)=>s==='.tool-summary'?btnErr:(s==='.tsum .sumi'?{textContent:'跑了 1 条命令 · 1 条失败'}:null);\n"
            "const stEl=makeEl('strong');stEl.textContent='端口已被占用';const smEl=makeEl('small');smEl.textContent='1 组操作';\n"
            "btnErr.children=[stEl,smEl];btnErr.childNodes=[stEl,smEl];btnErr.textContent='端口已被占用 1 组操作';\n"
            "global.c={toolIdle:true,children:[meRow,row1,rowErr,aiRow]};\n"
            "global.toolTurns=()=>[[row1],[rowErr]];\n"
            "global.paintToolTurn=function(rows){return rows[0]===row1?btn1:btnErr};\n"
            "const fetches=[];let fetchMode='pending_then_fail';\n"
            "global.fetch=(url,opts)=>{\n"
            "  const body=JSON.parse(opts.body);fetches.push({url,body});\n"
            "  if(fetchMode==='pending_then_fail'){\n"
            "    fetchMode='net_err';\n"
            "    return Promise.resolve({ok:true,json:()=>Promise.resolve({ok:true,summaries:{},pending:['g:r1:1:r1']})});\n"
            "  }\n"
            "  if(fetchMode==='net_err'){\n"
            "    fetchMode='ok';\n"
            "    return Promise.reject(new Error('offline'));\n"
            "  }\n"
            "  return Promise.resolve({ok:true,json:()=>Promise.resolve({ok:true,summaries:{'g:r1:1:r1':'排查并修好切会话自动发送问题','g:r2:1:r2':'启动预览时遇到端口冲突'},pending:[]})});\n"
            "};\n"
            + js
            + "\nasync function run(){\n"
            "  global.mounts.forEach(fn=>fn());\n"
            "  // 首次无摘要：不重复显示 N 组，且保留「1 组失败」\n"
            "  global.paintToolTurn([row1],false,'turn:r1');\n"
            "  assert.equal(btn1.querySelector('.ts-txt').textContent,'执行过程');\n"
            "  assert.equal(btn1.querySelector('.ts-meta').textContent,'1 组 · 1 组失败');\n"
            "  global.paintToolTurn([rowErr],false,'turn:r2');\n"
            "  await new Promise(r=>setTimeout(r,120));\n"
            "  assert.equal(btn1.classList.contains('ts-loading'),true);\n"
            "  // 轮询遇断网：必须退出 ts-loading 并清空 pending，不锁死重试\n"
            "  await new Promise(r=>setTimeout(r,1120));\n"
            "  assert.equal(btn1.classList.contains('ts-loading'),false);\n"
            "  assert.equal(window.tnToolSummary.pendingCount(),0);\n"
            "  // 重新扫描即可恢复拉取并命中摘要\n"
            "  window.tnToolSummary.scan();\n"
            "  await new Promise(r=>setTimeout(r,120));\n"
            "  // 再次被核心 paintToolTurn 重绘（模拟长轮询），仍立即保留摘要与组失败元信息\n"
            "  btn1.children=[];btn1.textContent='执行过程 · 1 组操作 · 1 组失败';\n"
            "  global.paintToolTurn([row1],false,'turn:r1');\n"
            "  assert.equal(btn1.classList.contains('ts-a'),true);\n"
            "  assert.equal(btn1.querySelector('.ts-txt').textContent,'排查并修好切会话自动发送问题');\n"
            "  assert.equal(btn1.querySelector('.ts-meta').textContent,'1 组 · 1 组失败');\n"
            "  // 终态失败必须保留红字原因\n"
            "  btnErr.children=[stEl,smEl];btnErr.textContent='端口已被占用 1 组操作';\n"
            "  global.paintToolTurn([rowErr],false,'turn:r2');\n"
            "  assert.equal(btnErr.querySelector('.ts-err-reason').textContent,'端口已被占用');\n"
            "  assert.equal(btnErr.querySelector('.ts-txt').textContent,'启动预览时遇到端口冲突');\n"
            "  console.log('OK');process.exit(0);\n"
            "}\n"
            "run().catch(e=>{console.error(e);process.exit(1)});\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK")


if __name__ == "__main__":
    unittest.main()
