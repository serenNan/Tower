"""PATH 假 herdr/opencode/codex；临时 HOME、会话日志及 git 仓库隔离。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/oc.py"

FAKE = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, subprocess, sys, time
    open(os.environ["FAKE_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")
    answer = os.environ.get("FAKE_ANSWER", "## TL;DR\\n结论在 a.py:3\\n状态: 完成\\n\\n## 详情\\n长长的过程")
    if os.environ.get("FAKE_LARGE"):
        answer = '## TL;DR\\n大会话\\n\\n## 详情\\n' + 'x' * 500000
    if sys.argv[1:3] == ["session", "list"]:
        now = int(time.time() * 1000)
        print(json.dumps([] if os.environ.get("FAKE_NO_SESSION") else [
            {"id": "ses_old", "directory": os.getcwd(), "created": 0},
            {"id": "ses_earlier", "directory": os.getcwd(), "created": now},
            {"id": "ses_fake1", "directory": os.getcwd(), "created": now + 1},
            {"id": "ses_other", "directory": "/other", "created": now + 1000}]))
        sys.exit(0)
    if sys.argv[1] == "export":
        print("Exporting session", file=sys.stderr)
        if os.environ.get("FAKE_REQUIRE_FILE"):
            import stat
            assert stat.S_ISREG(os.fstat(sys.stdout.fileno()).st_mode)
        if os.environ.get("FAKE_EXPORT_RC"):
            sys.exit(2)
        print(json.dumps({"messages": [
            {"info": {"role": "assistant"}, "parts": [{"type": "text", "text": "旧回答"}]},
            {"info": {"role": "assistant", "error": os.environ.get("FAKE_EXPORT_ERROR")}, "parts": [
                {"type": "text", "text": answer}, {"type": "tool", "text": "工具内容"},
                {"type": "text", "text": "第二个文本片段" if answer else ""}]},
            {"info": {"role": "user"}, "parts": [{"type": "text", "text": "用户的话"}]}]}))
        sys.exit(0)
    if os.environ.get("FAKE_TOUCH"):
        open(os.environ["FAKE_TOUCH"], "w").write("x")
    if os.environ.get("FAKE_COMMIT"):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "hidden"], check=True)
    if os.environ.get("FAKE_RC"):
        sys.exit(int(os.environ["FAKE_RC"]))
    sid = "ses_fake1"
    ev = lambda t, part: print(json.dumps({"type": t, "sessionID": sid, "part": part}))
    ev("text", {"messageID": "m1", "text": "过程中的话"})
    ev("step_finish", {"tokens": {"total": 100}})
    ev("text", {"messageID": "m2", "text": answer})
    ev("step_finish", {"tokens": {"total": 50}})
    if os.environ.get("FAKE_ERROR"):
        print(json.dumps({"type": "error", "error": "出错了"}))
    if os.environ.get("FAKE_SLEEP"):
        sys.stdout.flush()
        time.sleep(5)
""")

FAKE_HERDR = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path
    args = sys.argv[1:]
    open(os.environ["FAKE_HERDR_LOG"], "a").write(json.dumps(args) + "\\n")
    engine = Path(os.environ["FAKE_ENGINE_FILE"])
    if args[:2] == ["pane", "split"]:
        calls = [json.loads(line) for line in Path(os.environ["FAKE_HERDR_LOG"]).read_text().splitlines()]
        count = sum(c[:2] == ["pane", "split"] for c in calls)
        result = {"pane": {"pane_id": "pane_fake" + (str(count) if count > 1 else "")}}
    elif args[:2] in (["pane", "get"], ["pane", "close"]):
        if os.environ.get("FAKE_DEAD") or args[2] in json.loads(os.environ.get("FAKE_DEAD_PANES", "[]")):
            sys.exit(1)
        if args[1] == "close" and os.environ.get("FAKE_CLOSE_ERROR"):
            sys.exit(1)
        result = {"pane": {"pane_id": args[2]}}
    elif args[:2] == ["agent", "start"]:
        engine.write_text(args[args.index("--kind") + 1])
        marker = engine.with_suffix(".retry")
        if os.environ.get("FAKE_START_FAIL") and (not marker.exists() or os.environ.get("FAKE_START_ALWAYS_FAIL")):
            marker.touch()
            sys.exit(1)
        result = {}
    elif args[:2] == ["agent", "get"]:
        if os.environ.get("FAKE_DEAD") or args[2] in json.loads(os.environ.get("FAKE_DEAD_AGENTS", "[]")):
            sys.exit(1)
        status = json.loads(os.environ.get("FAKE_STATUSES", "{}" )).get(args[2], "idle")
        result = {"agent": {"agent_status": status, "agent_session": {"value": "codex-fake1"}}}
    elif args[:2] == ["agent", "prompt"]:
        if os.environ.get("FAKE_TOUCH"):
            open(os.environ["FAKE_TOUCH"], "w").write("x")
        if os.environ.get("FAKE_PROMPT_ERROR"):
            print(json.dumps({"ok": False, "error": "agent unavailable"}))
            sys.exit(1)
        if engine.read_text() == "codex" and not os.environ.get("FAKE_NO_LOG"):
            exec(os.environ["FAKE_TURN"])
        if os.environ.get("FAKE_STALLED"):
            stream = sys.stderr if os.environ["FAKE_STALLED"] == "stderr" else sys.stdout
            print(json.dumps({"error": {"code": "agent_prompt_stalled", "message": "stalled"}}), file=stream)
            sys.exit(1)
        if os.environ.get("FAKE_WAIT_TIMEOUT"):
            print(json.dumps({"error": {"code": "timeout", "message": "timed out waiting for agent status"}}))
            sys.exit(1)
        result = {"status": "idle"}
    elif args[:2] == ["agent", "wait"]:
        if os.environ.get("FAKE_FINISH_ON_WAIT"):
            env = os.environ.copy()
            os.environ.pop("FAKE_RUNNING", None)
            exec(os.environ["FAKE_TURN"])
            os.environ.update(env)
        if os.environ.get("FAKE_WAIT_ERROR"):
            print(json.dumps({"error": {"code": "timeout", "message": "timed out"}}))
            sys.exit(1)
        result = {"status": "idle"}
    else:
        result = {}
    print(json.dumps({"ok": True, "result": result}))
""")

FAKE_TURN = textwrap.dedent("""\
    from pathlib import Path
    import json, os, time
    log = Path(os.environ['CODEX_HOME']) / 'sessions/2026/10/04/rollout-fake-codex-fake1.jsonl'
    log.parent.mkdir(parents=True, exist_ok=True)
    answer = os.environ.get('FAKE_ANSWER', '## TL;DR\\n结论在 a.py:3\\n状态: 完成\\n\\n## 详情\\n长长的过程')
    turn = str(time.time_ns())
    events = [{'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': turn}},
              {'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant',
                'phase': 'commentary', 'content': [{'type': 'output_text', 'text': '过程中的话'}]}},
              {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': None}},
              {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
                'total_token_usage': {'total_tokens': 100}, 'last_token_usage': {'total_tokens': 30}}}},
              {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
                'total_token_usage': {'total_tokens': 150}, 'last_token_usage': {'total_tokens': 50}}}}]
    if not os.environ.get('FAKE_RUNNING'):
        events += [{'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant',
                    'phase': 'final_answer', 'content': [{'type': 'output_text', 'text': answer}]}},
                   {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': turn,
                    'last_agent_message': answer, 'error': '出错了' if os.environ.get('FAKE_ERROR') else None}}]
    with log.open('a') as f:
        for event in events:
            f.write(json.dumps(event) + '\\n')
""")

FAKE_CODEX = textwrap.dedent("""\
    #!/usr/bin/env python3
    import json, os, sys, time
    args = sys.argv[1:]
    open(os.environ['FAKE_LOG'], 'a').write(json.dumps(args) + '\\n')
    assert args[0] == 'exec' and '--json' in args
    if 'resume' in args:
        assert args.index('--sandbox') < args.index('resume')
        assert args[args.index('resume') + 1] == 'codex-fake1'
    print(json.dumps({'type': 'thread.started', 'thread_id': 'codex-fake1'}), flush=True)
    if os.environ.get('FAKE_RC'):
        sys.exit(int(os.environ['FAKE_RC']))
    exec(os.environ['FAKE_TURN'])
    if os.environ.get('FAKE_SLEEP'):
        time.sleep(5)
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'reasoning', 'text': '过程中的话'}}))
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': answer}}))
    print(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 100, 'cached_input_tokens': 80, 'output_tokens': 50}}))
    if os.environ.get('FAKE_ERROR'):
        print(json.dumps({'type': 'turn.failed', 'error': {'message': '出错了'}}))
""")


class OcCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], check=True, capture_output=True)
        g("init", "-q")
        (self.repo / "a.py").write_text("x = 1\n")
        (self.repo / ".gitignore").write_text(".local/\n")
        g("add", ".")
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, script in (("opencode", FAKE), ("herdr", FAKE_HERDR), ("codex", FAKE_CODEX)):
            (bin_dir / name).write_text(script)
            (bin_dir / name).chmod(0o755)
        self.log = self.tmp / "calls.jsonl"
        self.herdr_log = self.tmp / "herdr.jsonl"
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", FAKE_LOG=str(self.log),
                        FAKE_HERDR_LOG=str(self.herdr_log), HERDR_ENV="0", HERDR_PANE_ID="caller", OC_TIMEOUT="10")
        for key in ("OC_ATTACH", "OC_MODEL", "OC_EFFORT", "OC_VARIANT"):
            self.env.pop(key, None)
        self.env.update(HOME=str(self.tmp), CODEX_HOME=str(self.tmp / '.codex'), OC_ENGINE='opencode',
                        FAKE_ENGINE_FILE=str(self.tmp / 'engine'), FAKE_TURN=FAKE_TURN,
                        OC_POLL_INTERVAL='0.05')  # 默认 2s 轮询；夹具里的 fake 立刻有结果，不必真等
        self.brief = self.tmp / "brief.md"
        self.brief.write_text("找 x 在哪定义")


    def oc(self, *args, cwd=None, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, capture_output=True,
                              text=True, env={**self.env, **env}, check=False)


    def calls(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()]



class CodexCase(OcCase):
    def setUp(self):
        super().setUp()
        self.env.pop('OC_ENGINE')  # 测默认 codex，不依赖外部环境。
        self.rollout = self.tmp / '.codex/sessions/2026/10/04/rollout-fake-codex-fake1.jsonl'


    def record(self):
        return json.loads((self.repo / '.local/oc-sessions.json').read_text())['s1']


    def pane_calls(self):
        return [json.loads(line) for line in self.herdr_log.read_text().splitlines()]


    def finish(self, **payload):
        events = [json.loads(line) for line in self.rollout.read_text().splitlines()]
        turn = next(e['payload']['turn_id'] for e in reversed(events) if e['payload'].get('type') == 'task_started')
        with self.rollout.open('a') as f:
            f.write(json.dumps({'type': 'event_msg', 'payload': {
                'type': 'task_complete', 'turn_id': turn, 'last_agent_message': '最后的回答', **payload}}) + '\n')


    def seed_panes(self, rows):
        store = self.repo / '.local/oc-sessions.json'
        store.parent.mkdir(exist_ok=True)
        store.write_text(json.dumps({slug: {'pane': pane, 'herdr_agent': f'oc-{slug}',
            'engine': 'codex', 'agent': 'plan', 'session': 'codex-fake1',
            'started': started, 'pending': False} for slug, pane, started in rows}))

