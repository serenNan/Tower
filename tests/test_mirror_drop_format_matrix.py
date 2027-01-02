"""原生拖入导入的格式 × 文件名矩阵：jpg/png/pdf/txt/zip/docx、中文与空格名。

为什么需要：此前只真实测过 JPEG，PDF 现场失败。本文件用可证伪的行为断言固定
「导入路径不按扩展名/MIME 分流」这条契约——实现一旦加入业务白名单，矩阵立刻失败。

边界：只跑前端 IMPORT_JS（node），名称原样传递不代表字节复制或真实拖入；
原生受控字节 fixture 另见 test_mirror_drop_native_bytes.py。
"""

import json
import os
import subprocess
import tempfile
import unittest

from tower_app.features.web.chat.mirror_ui_attach_import import IMPORT_JS


DRIVER = r"""
const assert = require("assert");
const sent = [], fallbacks = [];
global.window = global;
window.towerDropImportSupported = true;
window.webkit = {messageHandlers: {towerFileAccess: {postMessage: (m) => sent.push(m)}}};
global.P = "w3J:pRD";
global.f = {dataset: {tok: "a".repeat(64)}};
global.cards = () => {};
global.requestDropAccess = (a) => { fallbacks.push(a); return true; };
global.setTimeout = () => 1;
global.clearTimeout = () => {};
global.crypto = {randomUUID: () => "job-" + Math.random().toString(16).slice(2)};
__IMPORT_JS__

function attempt(name, type, size) {
  const a = {rev: 1, f: {name: name, type: type, size: size}, importPending: false, path: "",
             bad: 0, reading: false, url: "", dropAccess: {index: 0, batch: {pane: P, form: f, count: 1}}};
  sent.length = 0; fallbacks.length = 0;
  const took = requestDropImport(a);
  const msg = sent[0] || {};
  // 成功回包：把导入收口成 path，不许再把附件弹回系统授权。
  const okHandled = took ? window.towerDropImportResult(
    {id: msg.id, pane: P, ok: true, path: "/owned/" + name, size: size}) : null;
  return {took: took, op: msg.op, name: msg.name, count: msg.count,
          pending: a.importPending, path: a.path, handled: okHandled, fellBack: fallbacks.length};
}

const cases = JSON.parse(process.argv[2]);
process.stdout.write(JSON.stringify(cases.map(function (c) {
  const r = attempt(c.name, c.type, c.size);
  return [c.name, r.took, r.op, r.name === c.name, r.pending, r.path === "/owned/" + c.name,
          r.handled, r.fellBack];
})) + "\n");
"""

FORMATS = [
    ("photo.jpg", "image/jpeg"),
    ("shot.png", "image/png"),
    ("report.pdf", "application/pdf"),
    ("note.txt", "text/plain"),
    ("pack.zip", "application/zip"),
    ("contract.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
]

NAMES = [
    "提单.pdf",
    "发票 扫描 件.pdf",
    "  前后空格 .pdf",
    "报告.最终版.PDF",
    "无扩展名文件",
    "a.b.c.d.pdf",
    "非常长的中文文件名用于确认名字不参与任何类型判据二零二五年十一月十六日.pdf",
]


def run_matrix(cases):
    handle = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8")
    try:
        handle.write(DRIVER.replace("__IMPORT_JS__", IMPORT_JS))
        handle.close()
        proc = subprocess.run(["node", handle.name, json.dumps(cases)],
                              capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise AssertionError(proc.stderr)
        return json.loads(proc.stdout)
    finally:
        os.unlink(handle.name)


class DropFormatMatrixTest(unittest.TestCase):
    """六种格式 × 固定名：导入路径必须一视同仁，不按 MIME/扩展名分流。"""

    def test_all_formats_take_same_import_path(self):
        cases = [{"name": n, "type": t, "size": 35760} for n, t in FORMATS]
        rows = run_matrix(cases)
        for (name, took, op, same_name, pending, path_ok, handled, fell_back), (expect, _) in zip(rows, FORMATS):
            with self.subTest(format=expect):
                # 断言整行，不放宽成 assertIn：任一格式被白名单挡掉都会让 took 变 False。
                self.assertEqual([took, op, same_name, pending, path_ok, handled, fell_back],
                                 [True, "importDrop", True, False, True, True, 0], name)

    def test_names_with_cjk_space_and_case_keep_name(self):
        cases = [{"name": n + "." + ext, "type": mime, "size": 1024}
                 for base, mime in FORMATS
                 for ext in (base.rsplit(".", 1)[1], base.rsplit(".", 1)[1].upper())
                 for n in NAMES]
        self.assertEqual(len(cases), 84)
        rows = run_matrix(cases)
        self.assertEqual(len(rows), len(cases))
        for row, case in zip(rows, cases):
            expect = case["name"]
            with self.subTest(name=expect):
                self.assertEqual(row[3], True, "原生消息里的 name 必须原样：%s" % expect)
                self.assertEqual([row[1], row[2]], [True, "importDrop"], expect)
                self.assertEqual([row[4], row[5], row[6], row[7]], [False, True, True, 0], expect)

    def test_reply_without_path_falls_back_for_every_format(self):
        """回包 ok=false（原生拒绝：scope/contain/body 任一）→ 每种格式都回原授权流程。"""
        script = DRIVER.replace("__IMPORT_JS__", IMPORT_JS)
        driver = script.replace(
            'const okHandled = took ? window.towerDropImportResult(\n'
            '    {id: msg.id, pane: P, ok: true, path: "/owned/" + name, size: size}) : null;',
            'const okHandled = took ? window.towerDropImportResult('
            '{id: msg.id, pane: P, ok: false}) : null;')
        self.assertNotEqual(driver, script, "driver 必须已改写为失败回包")
        handle = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8")
        try:
            handle.write(driver)
            handle.close()
            cases = [{"name": n, "type": t, "size": 2048} for n, t in FORMATS]
            proc = subprocess.run(["node", handle.name, json.dumps(cases)],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = json.loads(proc.stdout)
        finally:
            os.unlink(handle.name)
        for row, (expect, _) in zip(rows, FORMATS):
            with self.subTest(format=expect):
                # 失败回包必须走 requestDropAccess 且不留 pending；回退次数恰为 1。
                self.assertEqual([row[1], row[4], row[7]], [True, False, 1], expect)
                self.assertFalse(row[5], "失败回包不得写入 path：%s" % expect)


if __name__ == "__main__":
    unittest.main()
