#!/usr/bin/env python3
"""按 JSON 指令发一条消息；供 auto_notify 子进程调用。

stdin: {"session_id","to","text","idempotency_key","repo"}
stdout: 单条消息的 JSON；失败时输出 {"error": "..."} 并返回 1。

不 import tower_app：转调 `python3 -m tower_app.agent_message_cli --session <sid> send`（身份显式给定）。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import json
import subprocess
from pathlib import Path


MAX_INPUT = 200_000
SEND_TIMEOUT = 25   # 小于 auto_notify 调本脚本的 30 秒


def main(argv=None, stdin=None):
    stdin = sys.stdin if stdin is None else stdin
    try:
        raw = stdin.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            return 1
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 1
        session_id = payload.get("session_id")
        target = payload.get("to")
        text = payload.get("text")
        key = payload.get("idempotency_key")
        if not all(isinstance(v, str) and v.strip() for v in (session_id, target, text, key)):
            return 1
        repo = payload.get("repo") or ""
        candidates = [Path(repo), Path(__file__).resolve().parents[2]]
        root = next((p for p in candidates if (p / "tower_plugins" / "messages" / "service.py").is_file() or (p / "tower_app" / "agent_message_cli.py").is_file()), None)
        if root is None:
            return 1
        cmd = [sys.executable, "-m", "tower_app.agent_message_cli", "--session", session_id.strip(),
               "send", f"--key={key}", "--", target, text]
        result = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, timeout=SEND_TIMEOUT)
        if result.returncode:
            lines = [ln.strip() for ln in result.stderr.splitlines() if ln.strip()]  # 取最后一行：未捕获异常时是异常行而非 traceback 开头
            raise RuntimeError(lines[-1].removeprefix("错误：") if lines else f"agent_message_cli 退出码 {result.returncode}")
        json.dump(json.loads(result.stdout), sys.stdout, ensure_ascii=False)
        return 0
    except Exception as error:
        json.dump({"error": str(error)[:300]}, sys.stdout, ensure_ascii=False)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
