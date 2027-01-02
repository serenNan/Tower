"""rewind 前端测试共用：把 tests/fixtures/rewind_modal_harness.js 拼上真实 ESC_JS/REW_JS 后用 node 跑。

harness（假 DOM + 可控 fetch/Promise + 定时器）单独放 fixture，避免每个断言都撑大测试文件；
这里只负责按真实脚本顺序拼接、执行、解 JSON，并在异常时把 node 的输出抛成断言失败。
"""
import json
import shutil
import subprocess
from pathlib import Path

from tests.test_mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_CSS, REW_JS

HARNESS = (Path(__file__).parent / "fixtures/rewind_modal_harness.js").read_text(encoding="utf-8")
HAS_NODE = shutil.which("node")


def run_chain(expr, parts, harness=None):
    """按给定顺序拼真实脚本片段后在 node 里跑 expr，返回它的 JSON 结果。

    parts 里放各层真实 JS（POST_JS / ESC_JS / REW_JS…），顺序与页面装配一致。
    """
    script = (harness or HARNESS) + JS_HELPERS + "".join(parts)
    script += "\nmounts.forEach(function(m){m()});\n"
    script += ("(async function(){var v=await (" + expr + ");console.log(JSON.stringify(v))})()"
               ".catch(function(e){console.log(JSON.stringify({err:String(e&&e.stack||e)}))});")
    p = subprocess.run(["node", "-e", script], text=True, capture_output=True, timeout=30)
    if p.returncode != 0:
        raise AssertionError(p.stderr[-3000:])
    out = json.loads(p.stdout or "null")
    if isinstance(out, dict) and "err" in out:
        raise AssertionError(out["err"])
    return out


# 用例的 JS 片段里也要筛 calls（跟下面 Python 的 stops/opens/picks 同口径）
JS_HELPERS = """
function stops(c){return c.filter(function(x){return /\\/stop$/.test(x.u)})}
function opens(c){return c.filter(function(x){return (x.body||{}).op==="open"})}
function picks(c){return c.filter(function(x){return (x.body||{}).op==="pick"})}
"""


def run_js(expr, chain=True):
    """chain=True：ESC_JS 先装（它自己包 tnEsc），REW_JS 再包在它外面——跟真实脚本顺序一致。"""
    script = HARNESS + JS_HELPERS
    script += ESC_JS if chain else ""
    script += REW_JS
    script += "\nmounts.forEach(function(m){m()});\n"
    script += "(async function(){var v=await (" + expr + ");console.log(JSON.stringify(v))})().catch(function(e){console.log(JSON.stringify({err:String(e&&e.stack||e)}))});"
    p = subprocess.run(["node", "-e", script], text=True, capture_output=True, timeout=30)
    if p.returncode != 0:
        raise AssertionError(p.stderr[-3000:])
    out = json.loads(p.stdout or "null")
    if isinstance(out, dict) and "err" in out:
        raise AssertionError(out["err"])
    return out


def stops(calls):
    return [c for c in calls if c["u"].endswith("/stop")]


def opens(calls):
    return [c for c in calls if (c["body"] or {}).get("op") == "open"]


def picks(calls):
    return [c for c in calls if (c["body"] or {}).get("op") == "pick"]
