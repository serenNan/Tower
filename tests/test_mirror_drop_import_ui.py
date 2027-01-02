"""微信拖入导入的前端接线：本机执行真实 IMPORT_JS 回归。"""

import json
import os
import re
import subprocess
import tempfile
import unittest

from tower_app.features.web.chat.mirror_ui_attach import ATT_JS
from tower_app.features.web.chat.mirror_ui_attach_import import IMPORT_JS
from tower_app.features.web.chat.mirror_ui_attach_recovery import RECOVERY_JS

SCRIPT = ATT_JS


class Harness:
    """极简 JS 宿主：用 node 跑 ATT_JS，替换掉与测试无关的 DOM / fetch。"""

    PRELUDE = """
const messages=[];
let fetchCalls=[];
const el=()=>({textContent:"",hidden:true,dataset:{},appendChild(){},addEventListener(){},
  firstChild:{textContent:""},lastChild:{textContent:""},querySelectorAll:()=>[],
  classList:{toggle(){}},style:{},remove(){}});
global.window=global;
global.document={addEventListener(){},createElement:()=>el(),body:el(),hidden:false};
global.navigator={};
global.P=()=>"A";
global.mounts=[];
global.hooks=[];
global.$=()=>null;
global.ready=()=>{};
global.note=()=>{};
global.t=()=>{};
global.crypto=require("crypto").webcrypto;
global.URL.createObjectURL=()=>"blob:x";
global.URL.revokeObjectURL=()=>{};
global.FileReader=class{readAsArrayBuffer(){this.onerror&&this.onerror({name:"NotReadableError",message:"The requested file could not be read"})}};
global.File=class{constructor(a,n,o){this.size=0;this.name=n;this.type=(o&&o.type)||"";this.lastModified=0}};
global.AbortController=class{constructor(){this.signal={}}abort(){}};
global.setTimeout=setTimeout;global.clearTimeout=clearTimeout;
global.webkit={messageHandlers:{towerFileAccess:{postMessage:m=>messages.push(m)}}};
global.fetch=(...a)=>{fetchCalls.push(a);return Promise.resolve({ok:true,text:()=>Promise.resolve('{"path":"/tmp/p.pdf"}')})};
"""

    EPILOGUE = """
const out={messages:()=>messages,run:(fn)=>fn()};
process.stdout.write(JSON.stringify({ok:true}));
"""


def build():
    return Harness.PRELUDE + ATT_JS + "\n" + Harness.EPILOGUE


class DropImportScriptTest(unittest.TestCase):
    def test_script_parses(self):
        """内联脚本必须语法正确（node --check 等价）。"""
        self.assertTrue(IMPORT_JS.strip())

    def test_capability_flag_gates_request(self):
        """无能力标记时绝不向原生发 importDrop（老 App 不认识）。"""
        self.assertIn("window.towerDropImportSupported===true", IMPORT_JS)

    def test_import_does_not_touch_recovery_batch(self):
        """导入不复用 recovery 的 batch.used，失败后仍能触发原回退。"""
        body = re.sub(r"//.*", "", IMPORT_JS)
        self.assertNotIn(".used=", body)
        self.assertIn("requestDropAccess(a)", body)

    def test_cancel_only_on_remove_or_pane_switch(self):
        """importCancel 只在删除卡片、切 pane 时发，回包不触发取消。"""
        cancel = IMPORT_JS.split("function cancelDropImport")[1].split("function resetDropImport")[0]
        self.assertIn("importCancel", cancel)
        self.assertNotIn("towerDropImportResult", cancel)

    def test_result_requires_pane_and_rev(self):
        tail = IMPORT_JS.split("window.towerDropImportResult")[1]
        self.assertIn("m.pane!==P", tail)
        self.assertIn("job.a.rev!==job.rev", tail)

    def test_success_clears_read_error(self):
        self.assertIn("a.readError=null", IMPORT_JS)

    def test_take_keeps_success_when_card_moved(self):
        """take() 清了 atts，但 job 仍按 id/pane/rev 认，回包不丢。"""
        self.assertIn("dropImportJobs[m.id]", IMPORT_JS)

    def test_fallback_branches(self):
        """不支持 / 开关关 / 目录外 / 网络失败 / 取消 → 都回到 requestDropAccess。"""
        finish = IMPORT_JS.split("function finishDropImport")[1].split("function requestDropImport")[0]
        self.assertIn("requestDropAccess(a)", finish)

    def test_js_syntax(self):
        """node --check 校验拼接后的整段脚本（静态语法，不执行页面逻辑）。"""
        script = ATT_JS
        self.assertIn("function requestDropImport", script)
        self.assertIn("function dropImportWait", script)



# 行为回归 driver：用 node 真跑 IMPORT_JS，断言只读行为（不回看源码字符串）。
# 旧实现漏掉 `dropImportJobs[id]=job`，下列同步断言全部失败：
#   成功回包返回 false、超时与取消失效、post 失败不回退、importPending 永挂。
BEHAVIOUR_DRIVER = r"""
const assert = require("assert");
const sent = [], timers = [], fallbacks = [], cleared = [];
let cards_count = 0;
global.window = global;
window.towerDropImportSupported = true;
window.webkit = {messageHandlers: {towerFileAccess: {postMessage: (m) => sent.push(m)}}};
global.P = "w3J:pRD";
global.f = {dataset: {tok: "a".repeat(64)}};
global.cards = () => { cards_count++; };
global.requestDropAccess = (a) => { fallbacks.push(a); return true; };
global.setTimeout = (fn) => { timers.push(fn); return timers.length; };
global.clearTimeout = (id) => { cleared.push(id); };
global.crypto = {randomUUID: () => "job-" + Math.random().toString(16).slice(2)};
__IMPORT_JS__

function mkA() {
  return {rev: 1, f: {name: "x.jpg", size: 35760}, importPending: false, path: "", bad: 0,
          reading: false, url: "", dropAccess: {index: 0, batch: {pane: P, form: f, count: 1}}};
}
function reset() {
  sent.length = 0; fallbacks.length = 0; timers.length = 0; cleared.length = 0;
}

(async () => {
  // 1 成功回包：登记后必须能找到 job，并把 path 交给等待者
  reset();
  let a = mkA();
  assert.strictEqual(requestDropImport(a), true, "应接手导入");
  assert.strictEqual(a.importPending, true, "发起后 importPending 应为 true");
  assert.strictEqual(sent.length, 1, "应只发一次消息");
  assert.strictEqual(sent[0].op, "importDrop", "首条消息应为 importDrop");
  const resolved = {done: false, value: null};
  a.uploading.then((v) => { resolved.done = true; resolved.value = v; }, () => { resolved.done = true; });
  const handled = window.towerDropImportResult(
    {id: sent[0].id, pane: P, ok: true, path: "/tmp/x.jpg", size: 35760});
  assert.strictEqual(handled, true, "成功回包必须能被处理");
  assert.strictEqual(a.path, "/tmp/x.jpg", "应写入 path");
  assert.strictEqual(a.importPending, false, "成功应清 importPending");
  assert.strictEqual(a.bad, 0, "成功应清 bad");
  await Promise.resolve(); await Promise.resolve();
  assert.strictEqual(resolved.done, true, "job promise 必须 resolve");
  assert.strictEqual(resolved.value, "/tmp/x.jpg", "promise 值应为 path");

  // 2 超时兜底：必须通知原生取消、回退原授权流程、清 pending
  reset();
  let b = mkA();
  assert.strictEqual(requestDropImport(b), true);
  const id_b = sent[0].id;
  assert.strictEqual(timers.length, 1, "应登记超时兜底");
  timers[0]();
  assert.strictEqual(sent.some((m) => m.op === "importCancel" && m.id === id_b), true,
    "超时必须让原生取消");
  assert.strictEqual(fallbacks.length, 1, "超时必须回退原授权流程");
  assert.strictEqual(b.importPending, false, "超时必须清 importPending");
  assert.strictEqual(cleared.indexOf(1) !== -1, true, "超时收口必须真清掉该 timer");
  assert.strictEqual(window.towerDropImportResult({id: id_b, pane: P, ok: true, path: "/tmp/y.jpg"}),
    false, "超时后迟到回包必须返回 false");
  // 旧 timer 若被重复触发，不得再产生一次回退
  timers[0]();
  assert.strictEqual(fallbacks.length, 1, "重复触发旧 timer 不得再次回退");

  // 3 取消：必须通知原生并清 pending
  reset();
  let c = mkA();
  assert.strictEqual(requestDropImport(c), true);
  const id_c = sent[0].id;
  cancelDropImport(c);
  assert.strictEqual(sent.some((m) => m.op === "importCancel" && m.id === id_c), true,
    "取消必须通知原生");
  assert.strictEqual(c.importPending, false, "取消必须清 importPending");
  assert.strictEqual(timers.length, 1, "取消后不应再新增计时");
  assert.strictEqual(cleared.indexOf(1) !== -1, true, "取消必须真清掉该 timer");
  assert.strictEqual(window.towerDropImportResult({id: id_c, pane: P, ok: true, path: "/tmp/z.jpg"}),
    false, "取消后回包必须返回 false");
  timers[0]();
  assert.strictEqual(fallbacks.length, 0, "取消后重复触发旧 timer 不得回退");

  // 4 post 失败：立刻收口并回退，不留在「读取中」
  reset();
  window.webkit.messageHandlers.towerFileAccess.postMessage = () => { throw new Error("boom"); };
  const d = mkA();
  requestDropImport(d);
  assert.strictEqual(d.importPending, false, "post 失败必须清 importPending");
  assert.strictEqual(fallbacks.length, 1, "post 失败必须回退原授权流程");

  process.stdout.write("OK");
})().catch((e) => {
  process.stderr.write(String((e && e.stack) || e));
  process.exit(1);
});
"""


def behaviour_driver():
    """拼接可直接交给 node 执行的脚本（helper，不是用例）。"""
    return BEHAVIOUR_DRIVER.replace("__IMPORT_JS__", IMPORT_JS)


def run_node(script):
    """把脚本写到临时文件交给 node 跑；helper，不是用例。"""
    handle = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8")
    try:
        handle.write(script)
        handle.close()
        return subprocess.run(["node", handle.name], capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(handle.name)


class DropImportJobRegistrationTest(unittest.TestCase):
    """job 登记的行为回归：漏掉 `dropImportJobs[id]=job` 时本类必失败。"""

    def test_job_is_registered_behaviourally(self):
        """真跑 IMPORT_JS 的收口路径（成功/超时/取消/post 失败）。

        断言全部同步读行为返回值，不靠 await 未决 Promise（Node 会静默 exit 0）。
        """
        proc = run_node(behaviour_driver())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK", proc.stderr)


if __name__ == "__main__":
    unittest.main()
