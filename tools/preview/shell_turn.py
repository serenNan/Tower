"""Launch the complete local Tower preview with one isolated, executable shell-turn example."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "skills/central-hub/scripts"), str(ROOT)]


def sample(directory):
    from tower_plugins.git_changes.workspace_turn_hooks import handle

    main = directory / "仓库"
    repo = directory / "订单页面"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    (main / "订单.txt").write_text("按钮：保存\n提示：保存成功\n", encoding="utf-8")
    subprocess.run(["git", "-C", main, "add", "订单.txt"], check=True)
    subprocess.run(["git", "-C", main, "-c", "user.name=Preview", "-c",
                    "user.email=preview@localhost", "commit", "-qm", "base"], check=True)
    subprocess.run(["git", "-C", main, "worktree", "add", "-q", "--detach", repo], check=True)
    path = directory / "shell-turn.jsonl"
    payload = dict(session_id="preview-shell-turn", turn_id="trial", cwd=str(repo),
                   transcript_path=str(path))
    records = []

    def record(role, content, **extra):
        stamp = datetime.now(timezone.utc).isoformat()
        records.append(dict(type=role, timestamp=stamp, cwd=str(repo),
                            message=dict(role=role, content=content), **extra))
        return stamp

    record("user", "用脚本把订单按钮改成「提交审核」，成功提示改成「等待审核」。")
    path.write_text(json.dumps(records[0], ensure_ascii=False) + "\n")
    handle("start", payload)
    command = "sed -i.bak -e 's/按钮：保存/按钮：提交审核/' -e 's/提示：保存成功/提示：等待审核/' 订单.txt && rm 订单.txt.bak"
    record("assistant", [dict(type="tool_use", name="Bash", id="shell-edit", input=dict(command=command))])
    subprocess.run(["sh", "-c", command], cwd=repo, check=True)
    record("user", [dict(type="tool_result", tool_use_id="shell-edit", content="")])
    reply = "订单按钮和成功提示已更新。"
    record("assistant", [dict(type="text", text=reply)])
    path = directory / "shell-turn.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records))
    handle("stop", dict(payload, last_assistant_message=reply))
    return repo, path


def main():
    import preview_ledger_serve as preview
    cli = argparse.ArgumentParser()
    cli.add_argument("--port", type=int, default=18847)
    port = cli.parse_args().port
    ledger, _ = preview.snapshot_ledger()
    os.environ.update(preview.environment(ledger, port, ["127.0.0.1", "en0"]))
    with tempfile.TemporaryDirectory(prefix="tower-shell-preview-") as space:
        area = Path(space)
        key = area / "preview.key"
        key.write_text(secrets.token_hex(32))
        os.environ["TOWER_TURN_CACHE"] = str(area / "turn-state")
        os.environ["TOWER_MIRROR_KEY_FILE"] = str(key)
        # Open the example directly at the workspace comparison in this preview process.
        from tower_app.features.web.chat import mirror_turn_changes
        original_render = mirror_turn_changes.render

        def preview_render(diffs, *, workspace=False):
            markup = original_render(diffs, workspace=workspace)
            if workspace:
                return markup.replace('<details class="turn-changes">', '<details class="turn-changes" id="workspace-example" open>', 1)
            return markup

        mirror_turn_changes.render = preview_render
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        import mirror_server
        from tower_app.features.web.core import mirror_locate

        repo, path = sample(area)
        demo = dict(id="w990:p990", sid="preview-shell-turn", name="订单按钮 · 脚本修改示例",
                    status="空闲", color="gray", agent="claude", cwd=str(repo), workspace_id="w990")
        discover, find = mirror_sessions._sessions, mirror_locate.find
        mirror_sessions._sessions = lambda: [("预览示例", [demo.copy()])] + (discover() or [])
        mirror_locate.find = lambda pane: str(path) if pane.get("sid") == demo["sid"] else find(pane)
        mirror_server.main(["--port", str(port), "--bind", "127.0.0.1", "--bind", "en0"])


if __name__ == "__main__":
    main()
