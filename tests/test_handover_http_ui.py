"""一键接管的 HTTP 面与会话页入口：真起 mirror_server，假 herdr、假台账、临时作业目录。

核的事：
- POST /s/<pane>/handover 要过完整防护链（Host → Origin → X-Board-Token），不合就 403/404；
- 只收 {confirm:true}（+可选 hub），别的键/别的值一律 400，且不产生任何作业文件；
- 202 只表示受理，返回 {handover_id, stage, status}；正文里没有内部命令、没有正文哈希、没有 nonce；
- GET /handover/<uuid>/status 只给安全字段；非法 uuid、不存在的作业 404，读坏了 409（不是 500）；
- 页面入口：图标按钮紧邻停放、窄屏走菜单、确认层讲清代价并带预览；脚本过 node --check 且无未定义调用。
"""
import http.client
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
_spec = importlib.util.spec_from_file_location("mirror_server", SD / "mirror_server.py")
srv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(srv)

import tower_app.features.web.chat.mirror_chat_view as view  # noqa: E402
import tower_plugins.handover.handover_initiate as initiate  # noqa: E402
import tower_plugins.handover.handover_store as store  # noqa: E402
import tower_plugins.handover.mirror_handover_button as hobtn  # noqa: E402
import tower_app.features.web.core.mirror_nav as nav  # noqa: E402
from tests import jsguard  # noqa: E402
KEY = "handover-key"
PANE = "w3J:p1"
HID = "11111111-2222-4333-8444-555555555555"
RECORD = {"ok": True, "pane": {"id": PANE, "sid": "s1", "cwd": "/repo/wt", "workspace_id": "w3J"},
          "task": {"id": 7, "title": "货代规则修复", "is_hub": False}, "runtime": "claude",
          "cwd": "/repo/wt", "workspace": "w3J", "session": "s1", "model": "opus", "effort": "high",
          "role": "", "provider": "", "profile": ""}


class Base(unittest.TestCase):
    """真 handler + 真磁盘：作业写进临时目录，提示词注入与 herdr 全部打桩。"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = d = Path(t.name)
        (d / "out").mkdir()
        self.keyf = d / "key"
        self.keyf.write_text(KEY)
        self.tok = srv.csrf(KEY)
        self.tasks = d / "tasks.json"
        self.tasks.write_text(json.dumps({"version": 1, "id_schema_version": 2, "next_id": 9, "tasks": [
            {"id": 7, "title": "货代规则修复", "state": "running", "hub": "work", "space": "w3J",
             "cat": "fix", "pane": PANE, "model": "opus", "effort": "high"}]}), encoding="utf-8")
        env = {"TOWER_BOARD_OUT": str(d / "out"), "TOWER_MIRROR_KEY_FILE": str(self.keyf),
               "TOWER_MIRROR_ROOTS": "{}", "TOWER_TASKS_FILE": str(self.tasks),
               "TOWER_BOARD_STATUS_DIR": str(d / "nostatus"), "TOWER_MIRROR_PINS": str(d / "pins.json"),
               "TOWER_USAGE_CACHE": str(d / "q.json"), "TOWER_MIRROR_TIMING": str(d / "t.log"),
               "TOWER_DOCS_SEEN": str(d / "seen.json"), "TOWER_ISSUES_DIR": str(d / "issues"),
               "TOWER_COMPANIES_FILE": str(d / "c.md"), "TOWER_COMPANIES_DIR": str(d / "c"),
               "TOWER_PARKING_ROOT": str(d / "parking"), "TOWER_PARKING_JOBS": str(d / "park-jobs"),
               "TOWER_HANDOVER_JOBS_DIR": str(d / "ho-jobs"), "TOWER_HANDOVER_DIR": str(d / "handover"),
               "TOWER_HANDOVER_LOG": str(d / "handover.log"),
               "TOWER_AGENT_MESSAGES_DB": str(d / "none.sqlite3")}
        for p in (mock.patch.dict(os.environ, env),
                  mock.patch.object(srv.sess, "_SESSION_CACHE", None),
                  mock.patch.object(srv.sess.pb, "_herdr", lambda *a: None),
                  mock.patch.object(srv.sess.appr, "read_screen", return_value=None),
                  mock.patch.object(initiate, "check", lambda pane, hub="": (202, dict(RECORD))),
                  mock.patch("tower_plugins.handover.handover_prompt.inject",
                             return_value={"ok": True})):
            p.start()
            self.addCleanup(p.stop)
        self.s = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.host = f"127.0.0.1:{self.s.server_address[1]}"
        self.s.hosts = {self.host}
        threading.Thread(target=self.s.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def req(self, method, path, body=None, **hdr):
        c = http.client.HTTPConnection(self.host, timeout=10)
        h = {"Origin": f"http://{self.host}"}
        h.update(hdr)
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode(errors="replace"), r
        c.close()
        return out

    def post(self, path, body=None, tok=True):
        hdr = {"X-Board-Token": self.tok} if tok else {}
        return self.req("POST", path, body if body is not None else {"confirm": True}, **hdr)

    def jobs(self):
        root = store.jobs_root()
        return sorted(p.name for p in root.glob("*.json")) if root.is_dir() else []

    def job_files(self):
        return [store.read_job(Path(n).stem) for n in self.jobs()]


class TestGuards(Base):
    def test_post_needs_token_origin_and_host(self):
        path = f"/s/{PANE}/handover"
        self.assertEqual(self.post(path, tok=False)[0], 403)
        self.assertEqual(self.req("POST", path, {"confirm": True}, Origin="http://evil",
                                  **{"X-Board-Token": self.tok})[0], 403)
        self.assertEqual(self.req("POST", path, {"confirm": True}, Host="evil.example:1",
                                  **{"X-Board-Token": self.tok})[0], 404)
        self.assertEqual(self.jobs(), [])  # 拦在门外，一个作业文件都不许产生

    def test_get_status_is_readable_without_token(self):
        code, body, r = self.req("GET", f"/handover/{HID}/status")
        self.assertEqual(code, 404)  # 作业不存在：404 而不是 403（GET 不需要令牌）
        self.assertNotEqual(code, 403)


class TestPostBody(Base):
    def test_only_confirm_true_is_accepted(self):
        path = f"/s/{PANE}/handover"
        for body in ({"confirm": False}, {}, {"confirm": "true"}, {"confirm": True, "hub": "nope"},
                     {"confirm": True, "extra": 1}, [1]):
            code, text, _r = self.post(path, body)
            self.assertEqual(code, 400, body)
            self.assertIn("reason", json.loads(text))
        self.assertEqual(self.req("POST", path, None, **{"X-Board-Token": self.tok})[0], 400)  # 空 body
        self.assertEqual(self.jobs(), [])

    def test_hub_is_optional_and_checked_against_the_ledger(self):
        seen = []
        with mock.patch.object(initiate, "check", lambda pane, hub="": (seen.append(hub), (202, dict(RECORD)))[1]):
            self.assertEqual(self.post(f"/s/{PANE}/handover", {"confirm": True, "hub": "personal"})[0], 202)
        self.assertEqual(seen, ["personal"])

    def test_202_reports_id_stage_and_status_without_internals(self):
        code, text, r = self.post(f"/s/{PANE}/handover", {"confirm": True})
        self.assertEqual(code, 202, text)
        got = json.loads(text)
        self.assertEqual((got["stage"], got["status"]), ("awaiting_doc", "awaiting_doc"))
        self.assertEqual(store.UUID_RE.match(got["handover_id"]).group(0), got["handover_id"])
        self.assertIn("application/json", r.getheader("Content-Type") or "")
        job = store.read_job(got["handover_id"])
        self.assertEqual((job["old_pane"], job["runtime"], job["model"], job["effort"]),
                         (PANE, "claude", "opus", "high"))
        self.assertEqual(job["generation"][:3], "gen")
        self.assertEqual(len(job["nonce"]), 8)
        # 页面能看到的这一层绝不能带核回执的凭据或内部命令
        for secret in ("nonce", "handover_cli", "sha", "worker", "injection", str(job["nonce"])):
            self.assertNotIn(secret, text, secret)

    def test_refusals_pass_through_with_their_status(self):
        path = f"/s/{PANE}/handover"
        for code0, why in ((409, "这条会话正在跑，停一下再接管"), (503, "会话身份还没就绪（拿不到 session id）")):
            with mock.patch.object(initiate, "check", lambda pane, hub="", c=code0, w=why: (c, {"reason": w})):
                code, text, _r = self.post(path, {"confirm": True})
            self.assertEqual(code, code0)
            self.assertEqual(json.loads(text)["reason"], why)
        self.assertEqual(self.jobs(), [])

    def test_write_failure_is_a_503_not_a_500(self):
        with mock.patch.object(initiate.store, "write_job", side_effect=OSError("磁盘满了")):
            code, text, _r = self.post(f"/s/{PANE}/handover", {"confirm": True})
        self.assertEqual(code, 503)
        self.assertIn("磁盘满了", json.loads(text)["reason"])


class TestDedup(Base):
    """同一会话上不许有两个同时在跑的接管作业（连点会建多个作业互相覆盖迁移）。"""

    def test_second_post_for_same_pane_is_409(self):
        self.assertEqual(self.post(f"/s/{PANE}/handover")[0], 202)
        # 这条会话还活着（窗口里就是登记的会话）：第二次点击是纯粹的重复发起，
        # 不是「旧会话早退了」那种可以作废的现场。
        live = [{"pane_id": PANE, "agent": "claude", "cwd": "/repo/wt",
                 "agent_session": {"value": "s1"}}]
        with mock.patch("tower_app.features.sessions.session_live.panes", return_value=live):
            code, text, _r = self.post(f"/s/{PANE}/handover")
        self.assertEqual(code, 409)
        self.assertIn("已有进行中的接管", json.loads(text)["reason"])
        self.assertEqual(len(self.jobs()), 1, "不许建出第二个作业")

    def test_terminal_job_does_not_block_a_retry(self):
        self.assertEqual(self.post(f"/s/{PANE}/handover")[0], 202)
        hid = self.job_files()[0]["id"]
        store.update_job(hid, state=store.FAILED, reason="拉起后台接管进程失败：boom")
        self.assertEqual(self.post(f"/s/{PANE}/handover")[0], 202)
        self.assertEqual(len(self.jobs()), 2)
        self.assertIn(hid, [j["id"] for j in self.job_files()])
        self.assertEqual(len({j["id"] for j in self.job_files()}), 2)

    def test_injection_failure_lands_failed_and_allows_retry(self):
        boom = mock.patch("tower_plugins.handover.handover_prompt.inject",
                          side_effect=ValueError("herdr 挂了"))
        boom.start()
        self.addCleanup(boom.stop)
        code, text, _r = self.post(f"/s/{PANE}/handover")
        self.assertEqual(code, 503)
        self.assertIn("提示词发不进旧会话", json.loads(text)["reason"])
        job = self.job_files()[0]
        self.assertEqual(job["state"], store.FAILED, "注入失败不能留在 awaiting_doc 变僵尸作业")
        self.assertIn("herdr 挂了", job["reason"])
        boom.stop()
        again = self.post(f"/s/{PANE}/handover")
        self.assertEqual(again[0], 202, again[1])

    def test_other_panes_are_not_blocked(self):
        self.assertEqual(self.post(f"/s/{PANE}/handover")[0], 202)
        self.assertEqual(self.post("/s/w3J:p2/handover")[0], 202)
        self.assertEqual(len(self.jobs()), 2)


class TestStatus(Base):
    def make(self, **fields):
        job = {"schema": store.SCHEMA, "id": HID, "created": store.now(), "generation": "gen1",
               "nonce": "n0nce", "state": store.LAUNCHING, "old_pane": PANE, "old_session": "s1",
               "runtime": "claude", "cwd": "/repo/wt", "workspace": "w3J", "model": "opus",
               "effort": "high", "task": {"id": 7, "title": "货代规则修复", "is_hub": False},
               "old_pane_url": "", "migrated": {}, "worker": {"pid": 4242}}
        job.update(fields)
        store.write_job(HID, job)
        return job

    def test_status_gives_only_safe_fields(self):
        self.make()
        code, text, _r = self.req("GET", f"/handover/{HID}/status")
        self.assertEqual(code, 200, text)
        got = json.loads(text)
        self.assertEqual(got["handover_id"], HID)
        self.assertEqual((got["status"], got["stage"]), ("launching", "launching"))
        self.assertEqual((got["new_pane"], got["new_url"]), ("", ""))
        for secret in ("worker", "nonce", "generation", "body_sha256", "old_session", "4242"):
            self.assertNotIn(secret, text, secret)

    def test_done_carries_the_new_session_url(self):
        self.make(state=store.DONE, new_pane="w3J:p9", new_url="/s/w3J:p9", acked=True)
        got = json.loads(self.req("GET", f"/handover/{HID}/status")[1])
        self.assertEqual((got["status"], got["new_url"]), ("done", "/s/w3J:p9"))
        self.assertTrue(got["acked"])

    def test_bad_or_unknown_id_is_404(self):
        for bad in ("nope", HID[:-1], "1" * 36):
            self.assertEqual(self.req("GET", f"/handover/{bad}/status")[0], 404, bad)

    def test_unreadable_job_is_409(self):
        root = store.jobs_root()
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{HID}.json").write_text("{ not json", encoding="utf-8")
        code, text, _r = self.req("GET", f"/handover/{HID}/status")
        self.assertEqual(code, 409)
        self.assertTrue(json.loads(text)["reason"])


# ---------- 页面入口 ----------

PAGE = {"id": PANE, "name": "#7 货代规则修复", "status": "空闲", "sid": "s1", "agent": "claude"}
DATA = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": "x", "ring": {}, "git": None,
        "bgrun": [], "subs": [], "mat": "", "codex": ""}
READY = {"pane": PANE, "eligible": True, "status": "idle", "reason": "", "preview":
         {"task_id": 7, "title": "货代规则修复", "cwd": "/repo/wt", "runtime": "claude",
          "model": "opus", "effort": "high"}}


ABSENT = object()


def chat(state=None, **extra):
    """state 缺省 = 后端给了 READY；传 ABSENT = 装配里根本没有 handover 这个键。"""
    data = dict(DATA, **({} if state is ABSENT else {"handover": READY if state is None else state}), **extra)
    with mock.patch.object(view, "transcript_path", return_value=None), \
            mock.patch.object(view.mirror_list, "dot", return_value=""), \
            mock.patch.object(view.mirror_pins, "load", return_value=[]), \
            mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
            mock.patch.object(view.mirror_ui_background, "render", return_value=""), \
            mock.patch.object(view.mirror_subagents, "block", return_value=""):
        return view.render(PAGE, "T", data)


def head_tags(h):
    """顶栏右侧那排图标的开标签，按 DOM 顺序。"""
    head = h.split('<div class="head', 1)[1].split('<div class="cw">', 1)[0]
    return re.findall(r"<(?:button|div|span|details)\b[^>]*>", head)


def only(tags, needle):
    hits = [i for i, t in enumerate(tags) if needle in t]
    assert len(hits) == 1, f"{needle} 命中 {len(hits)} 次（{hits}）"
    return hits[0]


def visible_text(fragment):
    body = re.sub(r"<svg\b.*?</svg>", "", fragment, flags=re.S)
    return re.sub(r"<[^>]*>", "", body).strip()


class TestButtonHtml(unittest.TestCase):
    def test_button_sits_next_to_park_inside_acts(self):
        h = chat()
        order = head_tags(h)
        sl, slw = only(order, 'id="sleepbtn"'), only(order, 'class="slw"')
        ho, how = only(order, 'id="handoverbtn"'), only(order, 'class="how"')
        self.assertEqual(how, ho - 1)  # 接管钮包在自己的 .how 里
        self.assertEqual(slw, sl - 1)  # 休眠钮（替代原停放）包在自己的 .slw 里
        between = order[min(how, slw) + 1:max(how, slw)]
        self.assertIn(order[ho], between, "两个图标必须紧挨着")
        # 中间除了对方那枚图标，不许夹任何别的控件（分隔符 span 之类也算）
        self.assertEqual([t for t in between if t != order[ho]], [])
        self.assertIn('data-ho-state="ready"', order[ho])
        self.assertIn('data-ho-pane="w3J:p1"', order[ho])
        self.assertIn('id="ho-confirm"', h)
        self.assertGreater(h.index('id="ho-confirm"'), h.index('id="sleepbtn"'))  # 确认层挂顶栏末尾

    def test_icon_only_with_reason_in_title(self):
        h = chat()
        btn = h.split('id="handoverbtn"', 1)[1].split(">", 1)[0]
        inner = h.split('id="handoverbtn"', 1)[1].split(">", 1)[1].split("</button>", 1)[0]
        self.assertEqual(visible_text(inner), "")  # 只有图标，没有可见文字
        self.assertIn("<svg", inner)
        self.assertIn('aria-label="一键接管：新会话读完交接书后原地继承位置与状态，再自动关掉旧窗口"', btn)
        self.assertNotIn("onclick", btn)

    def test_blocked_says_why_and_stays_disabled(self):
        h = chat({"pane": PANE, "eligible": False, "status": "running", "reason": "这条会话正在跑"})
        btn = h.split('id="handoverbtn"', 1)[1].split(">", 1)[0]
        self.assertIn("disabled", btn)
        self.assertIn('data-ho-state="blocked"', btn)
        self.assertIn("这条会话正在跑", btn)
        self.assertNotIn('id="ho-confirm"', h)  # 不可点就没有确认层

    def test_missing_key_renders_no_button_at_all(self):
        h = chat(ABSENT)  # 装配里根本没有 handover：别的直接调用方不该因此多出一个灰钮
        self.assertNotIn('id="handoverbtn"', h)
        self.assertNotIn("ho-confirm", h)
        self.assertNotIn("暂时不能接管", h)  # 停放自有它的「资格未知」，这里只看接管钮
        # 真给了 handover 但字段不全时，才按不可点并写明原因
        blocked = chat({})
        raw = blocked.split('id="handoverbtn"', 1)[1].split(">", 1)[0]
        self.assertIn('data-ho-state="blocked"', raw)
        self.assertIn("资格未知", raw)

    def test_dialog_spells_out_the_cost_and_the_preview(self):
        box = hobtn.dialog(READY)
        text = visible_text(box)
        self.assertIn("#7 货代规则修复", text)  # 接的是哪条线
        for fact in ("/repo/wt", "claude · opus · high"):  # 目录与运行时/模型/档位
            self.assertIn(fact, text)
        for promise in ("旧会话自己写交接正文", "新会话确认读完交接书", "原地继承", "自动关闭旧窗口"):
            self.assertIn(promise, text)
        self.assertIn("新会话没确认读完就停住", text)  # 讲清「不迁状态、不关旧窗」的兜底
        self.assertIn("不切分支、不清记录", text)
        self.assertIn("确认接管", text)
        self.assertIn("取消", text)

    def test_dialog_offers_hub_choice_only_when_needed(self):
        box = hobtn.dialog(dict(READY, need_hub=True))
        self.assertIn('name="ho-hub"', box)
        self.assertIn('value="work"', box)
        self.assertIn('value="personal"', box)
        self.assertIn("disabled", box.split("ho-ok", 1)[1].split(">", 1)[0])  # 没选归属前确认键是灰的
        self.assertNotIn('name="ho-hub"', hobtn.dialog(READY))

    def test_menu_item_for_narrow_screen(self):
        item = hobtn.menu_item(PANE, READY)
        self.assertIn('class="mi hoproxy"', item)
        self.assertIn(f'data-ho-more="{PANE}"', item)
        self.assertIn("一键接管", item)
        self.assertIn(hobtn.CSS, nav.tabs("/"))  # 窄屏靠这条 @media 收起顶栏图标
        self.assertIn("@media (orientation:portrait),(max-width:820px){.how{display:none}}", hobtn.CSS)
        self.assertTrue(hobtn.JS in nav.tabs("/"))

    def test_desktop_readonly_and_pending_have_no_button(self):
        with mock.patch.object(view, "transcript_path", return_value=None), \
                mock.patch.object(view.mirror_list, "dot", return_value=""), \
                mock.patch.object(view.mirror_pins, "load", return_value=[]), \
                mock.patch("tower_plugins.git_changes.mirror_ui_git.badge", return_value=""), \
                mock.patch.object(view.mirror_ui_background, "render", return_value=""), \
                mock.patch.object(view.mirror_subagents, "block", return_value=""):
            desktop = view.render(dict(PAGE, source="desktop"), "T", dict(DATA, handover=READY))
            pending = view.render(dict(PAGE, sid=""), "T", dict(DATA, handover=READY))
            readonly = view.render(PAGE, "", dict(DATA, handover=READY))
        for page in (desktop, pending, readonly):
            self.assertNotIn('id="handoverbtn"', page)
        self.assertEqual(hobtn.button("", READY), "")

    def test_empty_state_renders_nothing(self):
        self.assertEqual(hobtn.button(PANE, None), hobtn.button(PANE, {}))
        self.assertNotIn("ho-cfm", hobtn.button(PANE, {}))
        self.assertEqual(hobtn.menu_item("", READY), "")


class TestScriptGuard(unittest.TestCase):
    def test_syntax_and_defined_names(self):
        blocks = jsguard.scripts(hobtn.JS)
        self.assertEqual(len(blocks), 1)
        js = blocks[0]
        self.assertEqual(jsguard.check_syntax(js), "")
        self.assertEqual(jsguard.undefined_calls(js), [])

    def test_installs_once(self):
        self.assertIn("if(g.__tnHo)return", hobtn.JS)  # 片段重跑不会挂第二套监听


def run_js(body, src=None):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    page = (src or hobtn.JS).replace("<script>", "").replace("</script>", "")
    full = (HARNESS + page + ";\n(async function(){var out={};" + body
            + ";console.log(JSON.stringify(out));process.exit(0)})().catch(function(e){"
            + "console.error(e.stack);process.exit(1)})")
    r = subprocess.run([node, "-e", full], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise AssertionError(r.stderr[-1600:])
    return json.loads(r.stdout)


HARNESS = r"""
var calls=[],handlers={},boxHidden=true,okDisabled=false,errText="",okText="确认接管",links=[];
function mkNode(){return {textContent:"",hidden:true,disabled:false,attrs:{},children:[],setAttribute:function(k,v){this.attrs[k]=v},
  appendChild:function(c){this.children.push(c)},closest:function(){return null}}}
var err=mkNode(),ok=mkNode(),cancel=mkNode(),btn=mkNode();
btn.getAttribute=function(k){return k==="data-ho-pane"?"w3J:p1":""};
btn.setAttribute=function(k,v){this.attrs[k]=v};
var HUBRADIOS=[];
var box={hidden:true,querySelector:function(s){return s==="[data-ho-error]"?err:s===".ho-ok"?ok:s===".ho-cancel"?cancel:null},
  querySelectorAll:function(s){return s==="button"?[ok,cancel]:[]}};
Object.defineProperty(ok,"textContent",{get:function(){return okText},set:function(v){okText=v}});
var document={body:{dataset:{csrf:"TOKSTUB"}},
  getElementById:function(id){return id==="ho-confirm"?box:id==="handoverbtn"?btn:null},
  querySelectorAll:function(s){return s.indexOf("ho-hub")>=0?HUBRADIOS:[]},
  querySelector:function(s){return (s.indexOf("ho-hub")>=0&&s.indexOf(":checked")>=0)
    ?(HUBRADIOS.filter(function(r){return r.checked})[0]||null):null},
  addEventListener:function(t,f){handlers[t]=f},
  createElement:function(tag){var n=mkNode();n.tag=tag;if(tag==="a"){n.href="";n.textContent=""}return n},
  createTextNode:function(t){return {text:t}}};
function ev(sel){var t={closest:function(s){return s.split(",").indexOf(sel)>=0?t:null}};
 return {preventDefault:function(){},target:t}}
var REPLIES=[];
function fetch(u,o){calls.push({u:u,o:o});var f=REPLIES.shift();return Promise.resolve(f())}
function reply(code,data){return function(){return {ok:code<400,status:code,json:function(){return Promise.resolve(data)}}}}
function tick(){return new Promise(function(r){setTimeout(r,0)})}
// 页面脚本的轮询靠 setTimeout(...,2000) 起下一拍；测试里不真等 2 秒，默认只走第一拍，
// 需要走完整条轮询的用例把 FASTMODE 打开（每拍立刻重投），并自己把终止态排在队列里。
var FASTMODE=false,realST=setTimeout;
setTimeout=function(f,ms){return realST(f,(FASTMODE&&ms>=1000)?0:ms)};
"""


class TestButtonScript(unittest.TestCase):
    def test_confirm_posts_exactly_one_request_with_token(self):
        out = run_js("""
REPLIES.push(reply(202,{handover_id:"HID1",stage:"awaiting_doc",status:"awaiting_doc"}));
REPLIES.push(reply(200,{status:"launching",new_url:""}));
handlers.click(ev("#handoverbtn"));out.opened=!box.hidden;
handlers.click(ev("#ho-confirm .ho-ok"));await tick();await tick();await tick();
out.posts=calls.filter(function(c){return c.o.method==="POST"}).map(function(c){
 return {u:c.u,tok:c.o.headers["X-Board-Token"],body:c.o.body}});
out.polls=calls.filter(function(c){return !c.o.method}).map(function(c){return c.u});
out.msg=err.textContent;""")
        self.assertTrue(out["opened"])
        self.assertEqual(len(out["posts"]), 1, "只有确认那一次，不自动重试")
        got = out["posts"][0]
        self.assertEqual(got["u"], "/s/w3J%3Ap1/handover")
        self.assertEqual(got["tok"], "TOKSTUB")
        self.assertEqual(json.loads(got["body"]), {"confirm": True})
        self.assertEqual(out["polls"], ["/handover/HID1/status"])  # 受理后按作业号轮询
        self.assertIn("正在起新会话", out["msg"])  # 提示跟着轮询到的阶段走，不是停在「已受理」

    def test_polling_reports_stages_and_offers_the_new_session(self):
        out = run_js("""
FASTMODE=true;
REPLIES.push(reply(202,{handover_id:"HID1"}));
REPLIES.push(reply(200,{status:"awaiting_ack",new_url:""}));
REPLIES.push(reply(200,{status:"migrating",new_url:""}));
REPLIES.push(reply(200,{status:"done",new_url:"/s/w3J:p9"}));
handlers.click(ev("#handoverbtn"));handlers.click(ev("#ho-confirm .ho-ok"));
for(var i=0;i<12;i++){await tick()}
out.msg=err.textContent;out.disabled=btn.disabled;out.state=btn.attrs["data-ho-state"];
out.polls=calls.filter(function(c){return !c.o.method}).map(function(c){return c.u});
out.link=err.children.filter(function(c){return c.tag==="a"}).map(function(c){return c.href});""")
        self.assertEqual(out["link"], ["/s/w3J:p9"])  # done 之后给「进入新会话」入口
        self.assertIn("已接管完成", out["msg"])
        self.assertTrue(out["disabled"])  # 完成后按钮收紧，不能重复接管
        self.assertEqual(out["state"], "blocked")
        self.assertEqual(len(out["polls"]), 3)  # 每个阶段各查一次，不并发轰
        self.assertEqual(set(out["polls"]), {"/handover/HID1/status"})

    def test_failure_shows_reason_and_never_closes_the_dialog(self):
        out = run_js("""
REPLIES.push(reply(409,{reason:"这条会话正在跑，停一下再接管"}));
handlers.click(ev("#handoverbtn"));handlers.click(ev("#ho-confirm .ho-ok"));
await tick();await tick();await tick();
out.why=err.textContent;out.hidden=box.hidden;out.n=calls.length;""")
        self.assertEqual(out["why"], "这条会话正在跑，停一下再接管")
        self.assertFalse(out["hidden"])  # 失败留在原地写原因，别让人以为成功了
        self.assertEqual(out["n"], 1)

    def test_status_failure_is_reported_not_silently_swallowed(self):
        out = run_js("""
REPLIES.push(reply(202,{handover_id:"HID1"}));
REPLIES.push(reply(409,{reason:"接管作业读不了"}));
handlers.click(ev("#handoverbtn"));handlers.click(ev("#ho-confirm .ho-ok"));
await tick();await tick();await tick();
out.why=err.textContent;""")
        self.assertIn("读不了", out["why"])

    def test_cancel_and_escape_send_nothing(self):
        out = run_js("""
handlers.click(ev("#handoverbtn"));handlers.click(ev("#ho-confirm .ho-cancel"));
out.afterCancel=box.hidden;
handlers.click(ev("#handoverbtn"));
handlers.keydown({key:"Escape",isComposing:false,preventDefault:function(){}});
out.afterEsc=box.hidden;out.n=calls.length;""")
        self.assertTrue(out["afterCancel"])
        self.assertTrue(out["afterEsc"])
        self.assertEqual(out["n"], 0)

    def test_hub_choice_is_required_before_confirm(self):
        out = run_js("""
HUBRADIOS=[{value:"work",checked:false},{value:"personal",checked:false}];
handlers.click(ev("#handoverbtn"));
handlers.click(ev("#ho-confirm .ho-ok"));
await tick();out.why=err.textContent;out.n=calls.length;
HUBRADIOS[1].checked=true;handlers.change({target:{name:"ho-hub"}});
REPLIES.push(reply(202,{handover_id:"HID1"}));
handlers.click(ev("#ho-confirm .ho-ok"));await tick();await tick();
out.hub=JSON.parse(calls[0].o.body).hub;""")
        self.assertEqual(out["why"], "请选择工作或个人")
        self.assertEqual(out["n"], 0)  # 没选归属一个请求都不发
        self.assertEqual(out["hub"], "personal")


if __name__ == "__main__":
    unittest.main()
