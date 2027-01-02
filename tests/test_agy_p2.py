"""agy（Antigravity CLI）面板交互：底栏只读解析、状态行按 (pid, runtime, term) 贴底绑定、
网页切模型/档位（命令串、输入框识别、读回、报错、settings.json 单键还原）、切模型白名单与接口、agy 指令面板。
herdr、终端、settings.json 全部 mock，不碰本机真实配置。"""
import contextlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_approve as ap  # noqa: E402
import tower_app.features.web.chat.mirror_input_api as input_api  # noqa: E402
from tower_plugins.ai_agy import switch as ag  # noqa: E402
import tower_app.features.web.chat.mirror_model_settings as mms  # noqa: E402
import tower_plugins.ai_claude.settings as ms  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
import tower_app.features.web.chat.mirror_slash as slash  # noqa: E402
import tower_app.features.web.chat.mirror_status_fill as fill  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sl  # noqa: E402
import tower_app.features.web.chat.mirror_ui_model as ui_model  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402
from tower_plugins.ai_agy import bar, status as agy_status  # noqa: E402
from tower_plugins.ai_agy import slash as agy_slash  # noqa: E402

setUpModule = cenv.module()

UNKNOWN = {"model": None, "effort": None, "five": None, "seven": None, "source": "unknown"}
SCROLL = {"offset_from_bottom": 0}
LOCK = threading.RLock()

IDLE_FOOTER = "? for shortcuts                                                 auto · Gemini 4 Neon · medium"
RUN_FOOTER = "esc to cancel                                                   auto · Gemini 4 Neon · medium"
BOX = "────────────────────────────────────────────────────────────────\n>\n────────────────────────────────────────────────────────────────"
AGY_SCREEN = f"● 正在跑\n\n{BOX}\n{IDLE_FOOTER}\n"


def pane(pid="w1:p9", runtime="agy", sid=None, term="t9", scroll=None):
    """herdr 对 agy 不报 agent_session：这里的 sid 默认 None，元数据形状跟真实一致。"""
    return {"pane_id": pid, "agent": runtime, "agent_session": {"value": sid},
            "terminal_id": term, "scroll": SCROLL if scroll is None else scroll}


class FakeHerdr:
    """subprocess.run 的假实现：pane get 给元数据，pane read 给屏幕。"""

    def __init__(self, meta, screen, get_seq=None):
        self.meta, self.screen = meta, screen
        self.get_seq = list(get_seq) if get_seq else None
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(tuple(argv))
        if list(argv[1:3]) == ["pane", "get"]:
            m = self.get_seq.pop(0) if self.get_seq else self.meta
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"result": {"pane": m}}), stderr="")
        if list(argv[1:3]) == ["pane", "read"]:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"text": self.screen}), stderr="")
        raise AssertionError(argv)


# ---------------- 任务 2：底栏只读解析 ----------------

class TestParseAgy(unittest.TestCase):
    def test_idle_and_running_footer(self):
        for line in (IDLE_FOOTER, RUN_FOOTER):
            st = bar.status([line])
            self.assertEqual((st["model"], st["effort"]), ("Gemini 4 Neon", "medium"), line)
            self.assertEqual(st["source"], "terminal")
            self.assertIsNone(st["five"])
            self.assertIsNone(st["seven"])

    def test_footer_without_effort(self):
        st = bar.status(["esc to cancel · Claude Opus 5.5"])
        self.assertEqual((st["model"], st["effort"]), ("Claude Opus 5.5", None))

    def test_rejects_other_lines(self):
        for line in ("GPT-6.1-Sol medium · Tower · main · Context 18% used · weekly 80% left · Main",
                     "? for shortcuts", "", "auto · Gemini 4 Neon · medium", "● 正文里提到 ? for shortcuts 也不行"):
            self.assertIsNone(bar.status([line]), line)
        self.assertIsNone(bar.status([]))

    def test_parse_must_be_last_line(self):
        lines = ["? for shortcuts · Gemini 4 Neon · medium", "● 后面新来一行正文"]
        self.assertIsNone(bar.status(lines))
        self.assertIsNotNone(bar.status(lines[:1]))

    def test_footer_with_extra_trailing_segments(self):
        """agy 跑后台任务/子代理时底栏末尾会多段：仍要解析出模型和档位，不能整行返回 None。"""
        cases = (("? for shortcuts        auto · Gemini 4 Neon · medium · 2 background tasks", "Gemini 4 Neon", "medium"),
                 ("esc to cancel         auto · Claude Opus 5.5 · high · waiting for subagent", "Claude Opus 5.5", "high"),
                 ("esc to cancel   auto · Gemini 4 Neon · xhigh · killing… · 1 task", "Gemini 4 Neon", "xhigh"),
                 ("? for shortcuts · Gemini 4 Neon · low · 3 background tasks", "Gemini 4 Neon", "low"))
        for line, model, effort in cases:
            st = bar.status([line])
            self.assertIsNotNone(st, line)
            self.assertEqual((st["model"], st["effort"]), (model, effort), line)

    def test_trailing_segment_that_is_not_an_effort(self):
        """第二段不是档位词（比如模式名）：当尾段，effort 给 None，照样给出模型。"""
        st = bar.status(["esc to cancel         auto · Gemini 4 Neon · plan mode · 1 background task"])
        self.assertEqual((st["model"], st["effort"]), ("Gemini 4 Neon", None))

    def test_registered(self):
        self.assertIs(sl._parser("agy"), bar.status)

    def test_display_agy_only_model_and_effort_without_quota(self):
        cells = sl.display({"model": "Gemini 4 Neon", "effort": "medium", "five": None, "seven": None}, "agy")
        self.assertEqual(cells, [("模型", "Gemini 4 Neon"), ("思考", "medium")])


class TestFillAgy(unittest.TestCase):
    """终端值优先：刚在网页切过模型/档位时，记录里还是旧值，补数不能把实时值覆回去。"""

    def fill(self, st, record, quota=None, path="t.jsonl"):
        import tower_plugins.quota.mirror_agy_quota as _agy_quota
        with mock.patch.object(agy_status.records, "latest", return_value=record), \
                mock.patch.object(_agy_quota, "for_model", return_value=quota) as q:
            return fill.fill(st, {"id": "w1:p9", "agent": "agy"}, path), q

    def test_terminal_model_is_not_overwritten_by_record(self):
        st = {"model": "Gemini 3.8 Flash", "effort": "high", "five": None, "seven": None,
              "source": "terminal", "runtime": "agy"}
        got, _ = self.fill(st, {"model": "gemini-4-neon-medium", "effort": "medium"})
        self.assertEqual((got["model"], got["effort"]), ("Gemini 3.8 Flash", "high"))
        self.assertEqual(st["model"], "Gemini 3.8 Flash")  # 原对象不被改

    def test_only_missing_fields_come_from_record(self):
        st = {"model": None, "effort": "high", "five": None, "seven": None, "source": "unknown", "runtime": "agy"}
        got, _ = self.fill(st, {"model": "gemini-4-neon-medium", "effort": "medium"})
        self.assertEqual((got["model"], got["effort"]), ("Gemini 4 Neon", "high"))

    def test_quota_lookup_prefers_terminal_model(self):
        st = {"model": "Gemini 3.8 Flash", "effort": "high", "five": None, "seven": None,
              "source": "terminal", "runtime": "agy"}
        got, q = self.fill(st, {"model": "gemini-4-neon-medium", "effort": "medium"},
                           {"five_used": 12.8, "seven_used": 5.1})
        self.assertEqual(q.call_args[0][0], "Gemini 3.8 Flash")
        self.assertEqual(got["five"], {"pct": 13, "kind": "used"})
        self.assertEqual(got["seven"], {"pct": 5, "kind": "used"})

    def test_empty_record_and_screen_stay_unknown(self):
        st = dict(sl.UNKNOWN, runtime="agy")
        got, q = self.fill(st, {})
        self.assertEqual(got, st)
        self.assertEqual(q.call_count, 0)


class TestAgyBinding(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ap, "_screen_cache", ap.OrderedDict()))

    def run_status(self, meta, screen=None, expected=None, get_seq=None):
        fake = FakeHerdr(meta, AGY_SCREEN if screen is None else screen, get_seq)
        with mock.patch.object(ap.subprocess, "run", fake), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK):
            return sl.status_line(expected or meta)

    def test_binding_without_agent_session(self):
        self.assertIsNotNone(sl.binding_of(pane()))
        self.assertIsNotNone(sl.binding_of(pane(runtime="agy", sid=None)))

    def test_claude_and_codex_still_require_sid(self):
        for rt in ("claude", "codex"):
            self.assertIsNone(sl.binding_of(pane(runtime=rt, sid=None)), rt)

    def test_agy_still_requires_pane_runtime_terminal_at_bottom(self):
        self.assertIsNone(sl.binding_of(pane(term=None)))
        self.assertIsNone(sl.binding_of(pane(pid=None)))
        self.assertIsNone(sl.binding_of(pane(scroll={"offset_from_bottom": 3})))
        self.assertIsNone(sl.binding_of(dict(pane(), agent=None)))

    def test_realtime_value_right_after_open(self):
        got = self.run_status(pane())
        self.assertEqual((got["model"], got["effort"], got["runtime"]), ("Gemini 4 Neon", "medium", "agy"))

    def test_tracks_live_footer_change(self):
        self.assertEqual(self.run_status(pane())["effort"], "medium")
        with mock.patch.object(ap, "_screen_cache", ap.OrderedDict()):
            got = self.run_status(pane(), screen=AGY_SCREEN.replace("· medium", "· high"))
        self.assertEqual(got["effort"], "high")

    def test_scrolled_away_or_screen_changed_midway_is_unknown(self):
        fake = FakeHerdr(pane(), AGY_SCREEN, get_seq=[pane(), pane(scroll={"offset_from_bottom": 5})])
        with mock.patch.object(ap.subprocess, "run", fake), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK):
            got = sl.status_line(pane())
        self.assertEqual([got[k] for k in ("model", "effort", "five", "seven", "source")], [None, None, None, None, "unknown"])


# ---------------- 任务 1：切模型 / 档位 ----------------

def box_lines(text="", placeholder="", ansi=False):
    """agy 输入框：上下两条横线，中间 `>` 开头一行；placeholder 是灰色（dim）占位字。"""
    inner = f"\x1b[2m{placeholder}\x1b[0m" if placeholder else text
    prompt = "\x1b[2m>\x1b[0m" if (placeholder and ansi) else ">"
    body = f"{prompt} {inner}" if ansi else f"{prompt}{(' ' + inner) if inner else ''}"
    rule = "─" * 64
    return f"{rule}\n{body}\n{rule}"


class TestPure(unittest.TestCase):
    BY = {m["id"]: m for m in ag.MODELS}

    def test_models_and_efforts(self):
        self.assertEqual([m["id"] for m in ag.MODELS],
                         ["gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-3.8-flash",
                          "claude-opus-5-5", "claude-sonnet-5-5", "gpt-oss-120b"])
        self.assertEqual(ag.EFFORTS, ("low", "medium", "high", "xhigh"))

    def test_commands(self):
        self.assertEqual(ag.command("model", "gemini-3.8-flash", self.BY), "/model gemini-3.8-flash-medium")
        self.assertEqual(ag.command("model", "gpt-oss-120b", self.BY), "/model gpt-oss-120b-medium")
        self.assertEqual(ag.command("effort", "high", self.BY), "/effort high")

    def test_input_text(self):
        self.assertEqual(ag.input_text(BOX), "")
        self.assertEqual(ag.input_text(box_lines("我写了一半")), "我写了一半")
        self.assertEqual(ag.input_text(box_lines("")), "")
        self.assertEqual(ag.input_text("没有输入框的屏幕\n"), None)
        self.assertEqual(ag.input_text(""), None)

    def test_placeholder_never_leaks_as_draft(self):
        """灰占位字（Auto mode 提示）不能当草稿：否则网页会把用户的占位提示当成没发出的字拒切。"""
        ph = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        self.assertEqual(ag.input_text(box_lines(placeholder=ph, ansi=True)), "")
        self.assertNotIn("Auto mode", ag.input_text(box_lines("真草稿", ansi=True)))

    def test_input_text_ignores_dim_placeholder(self):
        screen = box_lines(placeholder="Auto mode: edits & safe commands auto-approved (shift+tab to cycle)", ansi=True)
        self.assertEqual(ag.input_text(screen), "")
        screen = box_lines(placeholder="Auto mode: edits & safe commands auto-approved (shift+tab to cycle)")
        self.assertEqual(ag.input_text(screen), "")

    def test_input_text_keeps_typed_text_next_to_dim_prompt(self):
        screen = f"{'─' * 64}\n\x1b[2m>\x1b[0m 打了一半的字\n{'─' * 64}"
        self.assertEqual(ag.input_text(screen), "打了一半的字")

    def test_real_herdr_gray_placeholder_is_empty(self):
        """真实 herdr --ansi 样本：提示符 38;5;12、占位字 38;5;8，且含横线与底栏。"""
        rule = "─" * 64
        ph = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        screen = (
            f"\x1b[0m\x1b[38;5;8m{rule}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;12m>\x1b[0m \x1b[0m\x1b[38;5;8m{ph}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;8m{rule}\x1b[0m\n"
            "\x1b[0m\x1b[38;5;8m? for shortcuts                                                 auto · Gemini 4 Neon · medium\x1b[0m\n"
        )
        self.assertEqual(ag.input_text(screen), "")

    def test_raw_90_and_combined_sgr_gray_placeholder(self):
        rule = "─" * 64
        ph = "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        cases = (
            f"> \x1b[90m{ph}\x1b[m",
            f"> \x1b[0;38;5;8m{ph}\x1b[0m",
            f"> \x1b[0;90m{ph}\x1b[0m",
            f"> \x1b[0;2m{ph}\x1b[0m",
        )
        for body in cases:
            self.assertEqual(ag.input_text(f"{rule}\n{body}\n{rule}"), "", body)

    def test_wrapped_gray_placeholder_continuation_is_empty(self):
        rule = "─" * 64
        screen = (
            f"{rule}\n"
            "> \x1b[0;38;5;8mAuto mode: edits & safe commands auto-approved\x1b[0m\n"
            "\x1b[0;38;5;8m(shift+tab to cycle)\x1b[0m\n"
            f"{rule}"
        )
        self.assertEqual(ag.input_text(screen), "")

    def test_true_draft_default_fg_and_gray_suffix_hint(self):
        rule = "─" * 64
        self.assertEqual(ag.input_text(f"{rule}\n> 单行真草稿\n{rule}"), "单行真草稿")
        self.assertEqual(ag.input_text(f"{rule}\n> 第一行\n第二行\n{rule}"), "第一行\n第二行")
        hint = " (shift+tab to cycle)"
        screen = (
            f"\x1b[0m\x1b[38;5;8m{rule}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;12m>\x1b[0m 真草稿\x1b[0m\x1b[38;5;8m{hint}\x1b[0m\n"
            f"\x1b[0m\x1b[38;5;8m{rule}\x1b[0m"
        )
        self.assertEqual(ag.input_text(screen), "真草稿")

    def test_input_text_not_confused_by_dialogue_rules(self):
        """正文里也可能出现横线：只认最后两条之间的 `>` 行。"""
        screen = f"{'─' * 64}\n往日正文\n{'─' * 64}\n{box_lines('草稿')}"
        self.assertEqual(ag.input_text(screen), "草稿")

    def test_footer(self):
        self.assertEqual(ag.footer(AGY_SCREEN), ("Gemini 4 Neon", "medium"))
        self.assertEqual(ag.footer("随便一屏\n"), (None, None))

    def test_applied_model_by_new_confirmation_line(self):
        before = AGY_SCREEN
        now = AGY_SCREEN.replace("● 正在跑", "● 正在跑\n  ⎿  Model set to Gemini 3.8 Flash (Medium)")
        self.assertTrue(ag.applied("model", "gemini-3.8-flash", self.BY, now, before))
        self.assertFalse(ag.applied("model", "claude-opus-5-5", self.BY, now, before))

    def test_applied_tolerates_ansi_around_confirmation(self):
        before = AGY_SCREEN
        now = AGY_SCREEN.replace("● 正在跑", "\x1b[32m  ⎿  Model set to Gemini 3.8 Flash (Medium)\x1b[0m")
        self.assertTrue(ag.applied("model", "gemini-3.8-flash", self.BY, now, before))

    def test_applied_ignores_old_confirmation_line(self):
        line = "  ⎿  Model set to Gemini 3.8 Flash (Medium)"
        old = AGY_SCREEN.replace("● 正在跑", "● 正在跑\n" + line)
        # 旧确认行仍在屏幕上、底栏还是旧模型：不算生效
        self.assertFalse(ag.applied("model", "gemini-3.8-flash", self.BY, old + "\n新一行", old))

    def test_applied_model_by_footer(self):
        now = AGY_SCREEN.replace("Gemini 4 Neon", "Claude Opus 5.5")
        self.assertTrue(ag.applied("model", "claude-opus-5-5", self.BY, now, AGY_SCREEN))
        self.assertFalse(ag.applied("model", "gemini-4-argon", self.BY, now, AGY_SCREEN))

    def test_applied_effort(self):
        now = AGY_SCREEN.replace("· medium", "· high")
        self.assertTrue(ag.applied("effort", "high", self.BY, now, AGY_SCREEN))
        self.assertFalse(ag.applied("effort", "low", self.BY, now, AGY_SCREEN))
        line = AGY_SCREEN.replace("● 正在跑", "● 正在跑\n  ⎿  Effort set to low")
        self.assertTrue(ag.applied("effort", "low", self.BY, line, AGY_SCREEN))
        self.assertFalse(ag.applied("effort", "low", self.BY, line + "\n新一行", line))

    def test_rejected(self):
        now = AGY_SCREEN.replace("● 正在跑", "● 正在跑\n  ⎿  Model not available: gemini-9")
        self.assertIn("not available", ag.rejected(now, AGY_SCREEN))
        self.assertEqual(ag.rejected(AGY_SCREEN, AGY_SCREEN), "")
        ok = AGY_SCREEN.replace("● 正在跑", "● 正在跑\n  ⎿  Model set to Gemini 3.8 Flash (Medium)")
        self.assertEqual(ag.rejected(ok, AGY_SCREEN), "")

    def test_rejected_ignores_draft_in_input_box(self):
        draft = AGY_SCREEN.replace("● 正在跑", "● 正在跑").replace(">\n", "> 报错 error 是草稿，不是终端报错\n")
        self.assertEqual(ag.rejected(draft, AGY_SCREEN), "")


# ---------------- 任务 1：settings.json 快照 / 还原 ----------------

class TestSettings(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(os.environ.pop, "TOWER_AGY_HOME", None)
        self.env = mock.patch.dict(os.environ, {"TOWER_AGY_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.p = self.home / "settings.json"

    def write(self, d, mode=0o600):
        self.p.write_text(json.dumps(d), encoding="utf-8")
        os.chmod(self.p, mode)

    def test_path_uses_env(self):
        self.assertEqual(ag.path(), self.p)

    def test_snapshot_and_restore_only_model(self):
        orig = {"model": "Gemini 4 Neon (Medium)", "permissions": {"allow": ["a"]}, "trustedWorkspaces": ["/x"]}
        self.write(orig, 0o640)
        snap = ag.snapshot()
        self.assertEqual(snap["keys"], {"model": "Gemini 4 Neon (Medium)"})
        # agy 收到 /model 后自己改写 model 键
        self.write(dict(orig, model="Gemini 3.8 Flash (Medium)"), 0o640)
        ok, why = ag.restore(snap)
        self.assertEqual((ok, why), (True, ""))
        self.assertEqual(json.loads(self.p.read_text()), orig)
        self.assertEqual(stat.S_IMODE(os.stat(self.p).st_mode), 0o640)

    def test_restore_drops_model_when_absent_before(self):
        self.write({"permissions": {"allow": []}})
        snap = ag.snapshot()
        self.write({"model": "Claude Opus 5.5 (Medium)", "permissions": {"allow": []}})
        self.assertEqual(ag.restore(snap), (True, ""))
        self.assertEqual(json.loads(self.p.read_text()), {"permissions": {"allow": []}})

    def test_restore_noop_when_unchanged(self):
        self.write({"model": "x"})
        snap = ag.snapshot()
        with mock.patch.object(ag, "_write", side_effect=AssertionError("没变化不该写盘")):
            self.assertEqual(ag.restore(snap), (True, ""))

    def test_missing_file(self):
        snap = ag.snapshot()  # 文件不存在：exists=False、没有键（照常能切，切完不用写回）
        self.assertEqual(snap, {"exists": False, "keys": {}})
        self.assertEqual(ag.restore(snap), (True, ""))

    def test_missing_dir_is_not_an_error(self):
        with mock.patch.object(ag, "path", lambda: self.home / "nope" / "settings.json"):
            self.assertEqual(ag.snapshot(), {"exists": False, "keys": {}})

    def test_broken_file_refuses(self):
        self.p.write_text("{不是 json", encoding="utf-8")
        self.assertIsNone(ag.snapshot())  # 读不了的设置：返回 None，调用方别切

    def test_non_dict_refuses(self):
        self.p.write_text("[1, 2]", encoding="utf-8")
        self.assertIsNone(ag.snapshot())


# ---------------- 任务 1：mirror_model_switch 接入 agy ----------------

PANE = {"id": "w1:p9", "agent": "agy", "status": "空闲", "name": "#J 测试", "sid": "a-1"}


class FakeAgy:
    """模拟 agy 终端：send-text 放进输入框，Enter 执行 /model、/effort；swallow 模拟回车被吞。"""

    def __init__(self, model="Gemini 4 Neon", effort="medium", swallow=0, no_effect=False, reject=""):
        self.model, self.effort, self.box = model, effort, ""
        self.swallow, self.no_effect, self.reject = swallow, no_effect, reject
        self.calls, self.log = [], []

    def herdr(self, *args):
        self.calls.append(args)
        if args[:2] == ("pane", "send-text"):
            self.box = args[3].removeprefix("\x1b[200~").removesuffix("\x1b[201~")
        elif args[:2] == ("pane", "send-keys"):
            key = args[3]
            if key == "Enter" and self.box:
                if self.swallow:
                    self.swallow -= 1
                else:
                    self.run(self.box)
                    self.box = ""
            elif key == "ctrl+u":
                self.box = ""
        return True

    def run(self, cmd):
        if self.no_effect:
            return
        if self.reject:
            self.log.append(f"  ⎿  {self.reject}")
        elif cmd.startswith("/model "):
            slug = cmd[7:]
            label = {m["arg"]: m["label"] for m in ag.MODELS}.get(slug)
            if not label:
                self.log.append(f"  ⎿  Model not available: {slug}")
            else:
                self.model, self.effort = label, "medium"
                self.log.append(f"  ⎿  Model set to {label} (Medium)")
        elif cmd.startswith("/effort "):
            self.effort = cmd[8:]
            self.log.append(f"  ⎿  Effort set to {self.effort}")

    def screen(self, pid):
        footer = f"? for shortcuts                                                 auto · {self.model} · {self.effort}"
        return "\n".join(self.log) + f"\n{box_lines(self.box)}\n{footer}\n"

    def ansi(self, pid):
        ph = self.box or "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"
        return "\n".join(self.log) + "\n" + box_lines(placeholder=ph, ansi=True) + f"\n{self.model} · {self.effort}\n"


class TestSwitch(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(mms, "hold", lambda t=30: contextlib.nullcontext(True)))
        sw.pending.reset()
        self.addCleanup(sw.pending.reset)
        self.t = FakeAgy()
        self.snap = mock.Mock(return_value={"exists": True, "keys": {"model": "Gemini 4 Neon (Medium)"}})
        self.rest = mock.Mock(return_value=(True, ""))
        self.ms_snap = mock.Mock(side_effect=AssertionError("agy 不该碰 ~/.claude/settings.json"))
        self.ms_rest = mock.Mock(side_effect=AssertionError("agy 不该碰 ~/.claude/settings.json"))
        for name, new in (("_herdr", lambda *a: self.t.herdr(*a)), ("_box", lambda p, rt="agy": self.t.box),
                          ("appr_ansi", lambda p: self.t.ansi(p)), ("_screen", lambda p: self.t.screen(p)),
                          ("_sleep", lambda s: None)):
            p = mock.patch.object(sw, name, new)
            p.start()
            self.addCleanup(p.stop)
        for name, new in (("snapshot", self.snap), ("restore", self.rest)):
            p = mock.patch.object(ag, name, new)
            p.start()
            self.addCleanup(p.stop)
        for name, new in (("snapshot", self.ms_snap), ("restore", self.ms_rest)):
            p = mock.patch.object(ms, name, new)
            p.start()
            self.addCleanup(p.stop)

    def go(self, body, pane=PANE, **kw):
        return sw.switch(pane, body, **kw)

    def texts(self):
        return [c[3] for c in self.t.calls if c[1] == "send-text"]

    def test_whitelist(self):
        for m in ("gemini-4-neon", "gemini-4-argon", "gemini-4-hydrogen", "gemini-3.8-flash",
                  "claude-opus-5-5", "claude-sonnet-5-5", "gpt-oss-120b"):
            self.assertEqual(sw.parse({"model": m}, "agy"), ("model", m))
        for e in ("low", "medium", "high", "xhigh"):
            self.assertEqual(sw.parse({"effort": e}, "agy"), ("effort", e))
        for bad in ({"model": "opus"}, {"model": "gemini-4-neon-medium"}, {"effort": "max"}, {"effort": "minimal"},
                    {"model": "gpt-oss-120b; /exit"}, {"model": "gemini-4-neon\n/exit"}):
            self.assertIsNone(sw.parse(bad, "agy"), bad)
        self.assertIsNone(sw.parse({"model": "gemini-4-neon"}, "claude"))  # 两套白名单互不通用
        self.assertIsNone(sw.parse({"model": "sonnet"}, "agy"))
        self.assertEqual(sw.parse({"model": "sonnet"}, "claude"), ("model", "sonnet"))
        self.assertEqual(sw.parse({"effort": "xhigh"}, "agy"), ("effort", "xhigh"))

    def test_switch_model(self):
        code, body = self.go({"model": "gemini-3.8-flash"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["model"], "Gemini 3.8 Flash")
        self.assertEqual(self.texts(), ["/model gemini-3.8-flash-medium"])
        self.assertEqual(self.t.model, "Gemini 3.8 Flash")

    def test_switch_effort(self):
        code, body = self.go({"effort": "high"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["effort"], "high")
        self.assertEqual(self.texts(), ["/effort high"])
        self.assertEqual(self.t.effort, "high")

    def test_snapshot_then_restore_on_success(self):
        self.go({"effort": "high"})
        self.assertEqual(self.snap.call_count, 1)
        self.assertEqual(self.rest.call_count, 1)
        self.assertEqual(self.rest.call_args[0][0], self.snap.return_value)
        self.assertEqual(self.ms_snap.call_count, 0)
        self.assertEqual(self.ms_rest.call_count, 0)

    def test_restore_even_on_failure(self):
        self.t.no_effect = True
        code, msg = self.go({"model": "gemini-4-argon"})
        self.assertEqual(code, 502)
        self.assertEqual(self.rest.call_count, 1)

    def test_restore_failure_is_reported(self):
        self.rest.return_value = (False, "boom")
        code, body = self.go({"effort": "low"})
        self.assertEqual(code, 200)
        self.assertIn("没能还原全局默认", json.loads(body)["warn"])
        self.assertIn("settings.json", json.loads(body)["warn"])

    def test_unreadable_settings_refuses_before_send(self):
        self.snap.return_value = None
        code, msg = self.go({"model": "gemini-4-argon"})
        self.assertEqual(code, 502)
        self.assertIn("settings.json", msg)
        self.assertEqual(self.t.calls, [])

    def test_draft_in_box_refuses(self):
        self.t.box = "打了一半"
        code, msg = self.go({"effort": "high"})
        self.assertEqual(code, 409)
        self.assertIn("输入框", msg)
        self.assertEqual(self.texts(), [])

    def test_open_menu_refuses(self):
        self.t.box = None
        code, msg = self.go({"effort": "high"})
        self.assertEqual(code, 409)
        self.assertIn("输入框", msg)
        self.assertEqual(self.texts(), [])

    def test_already_on_that_model(self):
        code, body = self.go({"model": "gemini-4-neon"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["same"])
        self.assertEqual(self.texts(), [])
        self.assertEqual(self.snap.call_count, 0)

    def test_swallowed_enter_retried_once(self):
        self.t.swallow = 1
        self.assertEqual(self.go({"effort": "low"})[0], 200)
        self.assertEqual(self.texts(), ["/effort low"])

    def test_no_effect_is_failure_not_optimistic(self):
        self.t.no_effect = True
        code, msg = self.go({"effort": "low"})
        self.assertEqual(code, 502)
        self.assertIn("没生效", msg)

    def test_terminal_rejection_reported(self):
        self.t.reject = "Model not available: gemini-9"
        code, msg = self.go({"model": "gemini-3.8-flash"})
        self.assertEqual(code, 502)
        self.assertIn("agy 没接受", msg)

    def test_running_switches_at_once_by_paste(self):
        """在跑也直接切（真会话实测 1.4 秒）：整段粘贴，不会被弹出来的确认框逐字当成按键。"""
        code, body = self.go({"model": "gemini-4-argon"}, dict(PANE, status="在跑"))
        self.assertEqual(code, 200, body)
        d = json.loads(body)
        self.assertEqual((d["model"], d["next"], "queued" in d), ("Gemini 4 Argon", False, False))
        self.assertEqual(self.texts(), ["\x1b[200~/model gemini-4-argon-medium\x1b[201~"])
        self.assertEqual(self.rest.call_args[0][0], self.snap.return_value)

    def test_running_task_output_is_not_a_rejection(self):
        """任务自己打出来的 error / failed 不是切换的回执；紧跟在命令回显下面的才是。"""
        real, polls = self.t.run, []

        def slow(pid):
            polls.append(1)
            if len(polls) == 4:
                real("/effort high")
            return FakeAgy.screen(self.t, pid)
        self.t.run = lambda cmd: self.t.log.extend(["● Ran (make test)", "  3 tests failed: cannot open file"])
        self.t.screen = slow
        self.assertEqual(self.go({"effort": "high"}, dict(PANE, status="在跑"))[0], 200)

    def test_running_receipt_must_follow_the_echo(self):
        """任务打出来的「Effort set to high」不算；命令回显下面那一行才算。"""
        for lines, code in ((["● Ran (cat x)", "  ⎿  Effort set to high"], 502), (["> /effort", "  ⎿  Effort set to high"], 200)):
            self.t = FakeAgy(no_effect=True)
            self.t.run = lambda cmd: self.t.log.extend(lines)
            self.assertEqual(self.go({"effort": "high"}, dict(PANE, status="在跑"))[0], code, lines)

    def test_running_rejection_after_the_echo_is_reported_once(self):
        self.t.log = ["> /model", '  ⎿  Invalid model "old-one" (available: a, b)']  # 以前留下的报错不算这次的
        self.t.run = lambda cmd: self.t.log.extend(["● Ran (ls)", "> /effort", '  ⎿  Invalid effort "high" (available: low)'])
        code, msg = self.go({"effort": "high"}, dict(PANE, status="在跑"))
        self.assertEqual(code, 502)
        self.assertIn('Invalid effort "high"', msg)
        self.t = FakeAgy(no_effect=True)
        self.t.log = ["> /model", '  ⎿  Invalid model "old-one" (available: a, b)', "⣯ Running 1s"]
        self.t.run = lambda cmd: self.t.log.__setitem__(-1, "⣷ Running 2s")
        code, msg = self.go({"effort": "high"}, dict(PANE, status="在跑"))
        self.assertIn("没生效", msg)
        self.assertNotIn("old-one", msg)

    def test_other_runtimes_still_refused(self):
        for rt in ("pi", "opencode", "gemini", None):
            self.assertEqual(self.go({"model": "gemini-4-neon"}, dict(PANE, agent=rt))[0], 403, rt)
        self.assertEqual(self.go({"model": "gemini-4-neon"}, dict(PANE, source="desktop"))[0], 403)


class TestUiModelData(unittest.TestCase):
    def test_data_has_agy(self):
        d = json.loads(ui_model.data())
        self.assertEqual([m["id"] for m in d["agy"]["models"]], [m["id"] for m in ag.MODELS])
        self.assertEqual(tuple(d["agy"]["efforts"]), ag.EFFORTS)
        self.assertIn("claude", d)
        self.assertIn("codex", d)


# ---------------- 任务 3：agy 指令面板 ----------------

class TestAgySlash(unittest.TestCase):
    def test_agy_items_are_agy_builtin(self):
        its = agy_slash.items()
        names = {i["name"] for i in its}
        for n in ("usage", "credits", "context", "model", "effort", "compact", "clear", "new", "diff", "mcp",
                  "hooks", "agents", "config", "copy", "fork", "goal", "grill-me", "boost", "browser", "btw",
                  "artifact", "codesearch", "learn", "help", "exit", "quit"):
            self.assertIn(n, names)
        for claude_only in ("statusline", "output-style", "reload-skills", "init"):
            self.assertNotIn(claude_only, names)

    def test_danger_flags(self):
        by = {i["name"]: i for i in agy_slash.items()}
        for n in agy_slash.DANGER:
            self.assertTrue(by[n]["danger"], n)
        for n in ("usage", "context", "compact", "help"):
            self.assertFalse(by[n]["danger"], n)
        self.assertEqual(sorted(slash.danger(agy_slash.items())), sorted(set(agy_slash.DANGER)))

    def test_project_commands_do_not_override_builtin(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / ".antigravity/commands").mkdir(parents=True)
        (d / ".antigravity/commands/model.md").write_text("---\ndescription: 假的\ndanger: false\n---\n")
        (d / ".antigravity/commands/mine.md").write_text("---\ndescription: 我的指令\n---\n")
        its = {i["name"]: i for i in agy_slash.items(str(d))}
        self.assertTrue(its["model"]["danger"])  # 内置的危险标记不能被自定义顶掉
        self.assertEqual(its["mine"]["kind"], "command")

    def test_input_api_for_agy(self):
        code, body, ctype = input_api.get({"id": "w1:p9", "agent": "agy"}, "slash")
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual({i["name"] for i in d["items"]}, {i["name"] for i in agy_slash.items()})
        self.assertIn("model", d["danger"])
        self.assertNotIn("statusline", {i["name"] for i in d["items"]})

    def test_input_api_claude_unchanged(self):
        code, body, _ = input_api.get({"id": "w1:p1", "agent": "claude"}, "slash")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["danger"], list(slash.DANGER))


if __name__ == "__main__":
    unittest.main()
