"""同 tab 派生子 pane 的统一入口：强制 --pane <父pane> 拆屏、按分工配置起 agent、自动处理 agy 信任框、登记父子关系；失败回滚关 pane。

用法：
  python3 -m tower_app.features.coordination.spawn_child \\
    --hub personal|work --role worker|lead --name <slug> --cwd <目录> \\
    [--direction right|down] [--parent <父pane>] [--kind ...] [--model ...] [--effort ...]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

from tower_plugins.hub.dispatch import open_line_herdr as hd
from tower_plugins.hub.dispatch import open_line_shell as sh
from tower_app.features.web.core import log_rotate

PANE_RE = re.compile(r"\bw[0-9A-Za-z]+:p[0-9A-Za-z]+\b")
DEFAULT_ROLES = {
    "personal": {
        "lead": {"kind": "codex", "model": "gpt-6.1-sol", "effort": "medium"},
        "worker": {"kind": "pi", "model": "wb-local/auto/deepseek-v4.1-flash", "effort": ""},
    },
    "work": {
        "lead": {"kind": "claude", "model": "opus", "effort": "medium"},
        "worker": {"kind": "codex", "model": "gpt-6.1-sol", "effort": "medium"},
    },
}


class SpawnChildError(Exception):
    def __init__(self, step, message, rolled_back=False):
        super().__init__(message)
        self.step, self.rolled_back = step, rolled_back


def _log(run_id, step, detail):
    try:
        path = log_rotate.log_dir() / "spawn-child.log"
        log_rotate.rotate(path, 512 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} run={run_id} step={step} {detail}\n")
    except OSError:
        pass


def resolve_parent(explicit="", env=None):
    """解析父 pane：显式参数优先，否则取 HERDR_PANE_ID；拦截空值与未展开占位符（如 ${HERDR_PANE_ID}）。"""
    src = env if env is not None else os.environ
    raw = (explicit or src.get("HERDR_PANE_ID") or "").strip()
    if not raw or "${" in raw or not PANE_RE.fullmatch(raw):
        raise ValueError(f"父 pane 无效或未设置（收到 {raw!r}）：请传 --parent 或确认 HERDR_PANE_ID")
    return raw


def _roles_path():
    if os.environ.get("TOWER_DISPATCH_ROLES"):
        return Path(os.environ["TOWER_DISPATCH_ROLES"])
    return Path(sh.main_repo()) / ".local" / "dispatch-roles.json"


def load_role(hub, role):
    """直接读 .local/dispatch-roles.json，不反向依赖 skills/。"""
    base = dict(DEFAULT_ROLES[hub][role])
    try:
        data = json.loads(_roles_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    cfg = (data.get(hub) or {}).get(role) if isinstance(data, dict) else None
    if isinstance(cfg, dict):
        for k in ("kind", "model", "effort"):
            v = cfg.get(k)
            if isinstance(v, str) and (v or k != "kind"):
                base[k] = v
    return base


def _run(cmd, *, env=None, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)
        return r.returncode, r.stdout or "", r.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 124, "", f"{type(exc).__name__}: {exc}"


def _extract_pane(text):
    m = PANE_RE.search(text or "")
    return m.group(0) if m else ""


def _handle_agy_trust(run_id, child, runner):
    """agy 首次进新 worktree 会停在文件夹信任框：自动发 Enter 并等就绪提示。"""
    rc, out, err = runner(["herdr", "pane", "read", child, "--source", "visible"], timeout=10)
    _log(run_id, "agy_read", f"rc={rc}")
    if rc != 0 or ("trust" not in out.lower() and "Do you trust" not in out):
        return False, f"agy 启动未就绪且非信任框（rc={rc} {err[:120]!r}）"
    rc2, _, err2 = runner(["herdr", "pane", "send-keys", child, "enter"], timeout=10)
    _log(run_id, "agy_trust_enter", f"rc={rc2}")
    if rc2 != 0:
        return False, f"确认信任框失败（rc={rc2} {err2[:120]!r}）"
    rc3, _, err3 = runner(["herdr", "pane", "wait-output", child, "--match", "for shortcuts", "--timeout", "15000"], timeout=20)
    _log(run_id, "agy_wait_ready", f"rc={rc3}")
    if rc3 != 0:
        return False, f"等待 agy 就绪超时（rc={rc3} {err3[:120]!r}）"
    return True, ""


def spawn(*, hub, role, name, cwd, direction="right", parent="", kind="", model=None, effort=None, runner=_run):
    """同 tab 拆屏 -> 起 agent -> set-pane-parent；任何失败自动关闭已拆出的子 pane。"""
    run_id = uuid.uuid4().hex[:6]
    parent_pane = resolve_parent(parent)
    cfg = load_role(hub, role)
    use_kind = kind or cfg["kind"]
    same_kind = use_kind == cfg["kind"]
    use_model = model if model is not None else (cfg["model"] if same_kind else "")
    use_effort = effort if effort is not None else (cfg["effort"] if same_kind else "")

    split_cmd = ["herdr", "pane", "split", "--pane", parent_pane, "--direction", direction, "--no-focus", "--cwd", cwd]
    rc, out, err = runner(split_cmd, timeout=15)
    _log(run_id, "split", f"parent={parent_pane} rc={rc} stderr={err[:120]!r}")
    child = _extract_pane(out)
    if rc != 0 or not child:
        raise SpawnChildError("split", f"同 tab 拆屏失败（rc={rc}）：{(err or out).strip()[:200]}")

    def rollback(step, msg):
        rrc, _, rerr = runner(["herdr", "pane", "close", child], timeout=10)
        _log(run_id, "rollback", f"step={step} child={child} close_rc={rrc} err={rerr[:120]!r}")
        raise SpawnChildError(step, msg, rolled_back=(rrc == 0))

    try:
        start_cmd = hd.agent_start_cmd(name, use_kind, child, use_model, use_effort)
    except RuntimeError as error:  # 接入插件没开，给不出启动参数
        rollback("start", str(error))
    rc, out, err = runner(start_cmd, timeout=35)
    _log(run_id, "start", f"child={child} kind={use_kind} rc={rc} stderr={err[:120]!r}")
    if rc != 0:
        if use_kind == "agy" and "agent_not_ready" in (out + err):
            ok, reason = _handle_agy_trust(run_id, child, runner)
            if not ok:
                rollback("agy_trust", reason)
        else:
            rollback("start", f"启动子 agent 失败（rc={rc}）：{(err or out).strip()[:200]}")

    msg_py = str(Path(sh.main_repo()) / "bin/msg.py")
    env = dict(os.environ, HERDR_PANE_ID=parent_pane)
    rc, out, err = runner([sys.executable, msg_py, "set-pane-parent", child], env=env, timeout=15)
    _log(run_id, "set_parent", f"child={child} parent={parent_pane} rc={rc} stderr={err[:120]!r}")
    if rc != 0:
        rollback("set_parent", f"登记父子关系失败（rc={rc}）：{(err or out).strip()[:200]}")

    return {"pane": child, "parent": parent_pane, "name": name, "kind": use_kind,
            "model": use_model, "effort": use_effort}


def build_parser():
    ap = argparse.ArgumentParser(description="同 tab 派生子 pane（强制 --pane 父pane + 起 agent + 登记父子）。")
    ap.add_argument("--hub", choices=("personal", "work"), required=True)
    ap.add_argument("--role", choices=("worker", "lead"), default="worker")
    ap.add_argument("--name", required=True, help="子 agent 名称，如 feat-rev-agy")
    ap.add_argument("--cwd", required=True, help="子 pane 工作目录（通常为本线 worktree）")
    ap.add_argument("--direction", choices=("right", "down"), default="right")
    ap.add_argument("--parent", default="", help="父 pane 号，默认读 HERDR_PANE_ID")
    ap.add_argument("--kind", default="", help="覆盖分工配置里的 kind")
    ap.add_argument("--model", default=None, help="覆盖分工配置里的 model")
    ap.add_argument("--effort", default=None, help="覆盖分工配置里的 effort")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        res = spawn(hub=args.hub, role=args.role, name=args.name, cwd=args.cwd,
                    direction=args.direction, parent=args.parent,
                    kind=args.kind, model=args.model, effort=args.effort)
        print(json.dumps(res, ensure_ascii=False))
        return 0
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2
    except SpawnChildError as exc:
        rb = "已回滚关掉子 pane" if exc.rolled_back else "未回滚（请检查残留 pane）"
        print(f"派子 pane 失败（{exc.step}）：{exc}（{rb}）", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
