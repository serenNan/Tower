"""手动真实客户端 smoke；会调用模型，unittest 不自动发现。仅使用隔离 fixture。"""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import uuid


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ["list_agents", "register_agent", "send_message", "reply_message", "get_inbox",
         "acknowledge_message", "get_message_status"]
RULES = ("This is an isolated Tower MCP integration test. Only call tools from MCP server tower. "
         "Never run shell commands, read/write project files, use other tools or delegate. "
         "Do not merely describe tool calls: perform them. Stop after the requested operations.")


def stop(process):
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def mcp(session, db):
    return {"command": sys.executable, "args": ["-m", "tests.agent_message_fakes", "--session", session],
            "cwd": str(ROOT), "env": {"PYTHONPATH": str(ROOT), "TOWER_AGENT_MESSAGES_DB": str(db)}}


def tool_event(event):
    item = event.get("item", event.get("params", {}).get("item", {}))
    part = event.get("part", {})
    if item.get("type") == "mcpToolCall":
        result = {"client": "codex", "server": item.get("server"), "tool": item.get("tool"),
                  "status": item.get("status"), "error": bool(item.get("error"))}
        if item.get("error") and item.get("server") == "tower":
            message = str(item["error"])
            message = re.sub(r"(?:https?://|/)[^\s'\"]+", "<path>", message)
            message = re.sub(r"[A-Za-z0-9_=-]{24,}", "<redacted>", message)
            result["fixture_error"] = message[:300]
        return result
    if event.get("type") == "tool_use":
        return {"client": "opencode", "tool": part.get("tool"),
                "status": part.get("state", {}).get("status")}
    return None


class Codex:
    def __init__(self, temp, db, timeout, events):
        self.timeout, self.events, self.seq = timeout, events, 0
        self.incoming = queue.Queue()
        cfg = {"mcp_servers.tower": mcp("s-codex", db), "log_dir": str(temp / "codex-logs"),
               "sqlite_home": str(temp / "codex-state"), "history.persistence": "none",
               "check_for_update_on_startup": False, "mcp_servers.tower.enabled_tools": TOOLS}
        for tool in TOOLS:
            cfg[f"mcp_servers.tower.tools.{tool}.approval_mode"] = "approve"
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        source = home / "config.toml"
        if source.exists():
            for name in tomllib.loads(source.read_text()).get("mcp_servers", {}):
                if name != "tower":
                    cfg[f"mcp_servers.{name}.enabled"] = False
        args = ["codex", "app-server", "--stdio"]
        for key, value in cfg.items():
            # JSON inline objects are not TOML: use dotted config keys for the MCP entry.
            if isinstance(value, dict):
                for field, val in value.items():
                    if isinstance(val, dict):
                        for nested, subval in val.items():
                            args += ["-c", f"{key}.{field}.{nested}={json.dumps(subval)}"]
                    else:
                        args += ["-c", f"{key}.{field}={json.dumps(val)}"]
            else:
                args += ["-c", f"{key}={json.dumps(value)}"]
        self.process = subprocess.Popen(args, cwd=temp, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.request("initialize", {"clientInfo": {"name": "tower_isolated_smoke", "version": "1"},
                                        "capabilities": {"experimentalApi": True}})
            self.send({"method": "initialized", "params": {}})
            result = self.request("thread/start", {"cwd": str(temp), "approvalPolicy": "never",
                                                   "sandbox": "read-only", "ephemeral": True,
                                                   "baseInstructions": RULES})
            thread = result["thread"]
            if not thread.get("ephemeral"):
                raise RuntimeError("Codex did not create an ephemeral test thread")
            self.thread = thread["id"]
        except BaseException:
            stop(self.process)
            raise

    def _read(self):
        for line in self.process.stdout:
            try:
                self.incoming.put(json.loads(line))
            except ValueError:
                pass
        self.incoming.put(None)

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def next(self, deadline):
        event = self.incoming.get(timeout=max(.01, deadline - time.monotonic()))
        if event is None:
            raise RuntimeError("Codex app-server exited")
        entry = tool_event(event)
        if entry:
            self.events.append(entry)
            if entry.get("error"):
                print(json.dumps(entry), flush=True)
                raise RuntimeError("Codex Tower MCP call failed; sanitized error printed above")
        method = event.get("method", "")
        if method in {"thread/started", "turn/started", "turn/completed", "error"}:
            self.events.append({"client": "codex", "event": method})
        if method == "error":
            raise RuntimeError("Codex reported an error; raw provider message suppressed")
        if "id" in event and "method" in event:
            self.send({"id": event["id"], "error": {"code": -32601, "message": "Denied in smoke"}})
            raise RuntimeError("Unexpected Codex server request")
        if event.get("params", {}).get("item", {}).get("type") == "commandExecution":
            raise RuntimeError("Codex attempted a forbidden shell command")
        return event

    def request(self, method, params):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while True:
            event = self.next(deadline)
            if event.get("id") == self.seq:
                if "error" in event:
                    raise RuntimeError(f"Codex RPC {method} rejected code={event['error'].get('code')}")
                return event["result"]

    def turn(self, prompt):
        deadline = time.monotonic() + self.timeout
        result = self.request("turn/start", {"threadId": self.thread,
                                             "input": [{"type": "text", "text": RULES + " " + prompt}]})
        turn = result["turn"]["id"]
        while True:
            event = self.next(deadline)
            if event.get("method") == "turn/completed" and event["params"]["turn"]["id"] == turn:
                if event["params"]["turn"].get("status") != "completed":
                    raise RuntimeError("Codex test turn did not complete")
                return


def opencode(temp, db, timeout, events, prompt):
    entry = mcp("s-opencode", db)
    config = {"mcp": {"tower": {"type": "local", "command": [entry["command"], *entry["args"]],
                                "environment": entry["env"], "cwd": str(ROOT), "enabled": True}},
              "permission": {"*": "deny", "tower_*": "allow"}, "autoupdate": False}
    env = dict(os.environ, OPENCODE_CONFIG_CONTENT=json.dumps(config),
               XDG_DATA_HOME=str(temp / "data"), XDG_STATE_HOME=str(temp / "state"),
               XDG_CACHE_HOME=str(temp / "cache"))
    env.pop("FORCE_COLOR", None)
    process = subprocess.Popen(["opencode", "run", "--pure", "--format", "json", "--dir", str(temp),
                                RULES + " " + prompt], env=env, cwd=temp, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    try:
        stdout, _ = process.communicate(timeout=timeout)
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            entry = tool_event(event)
            if entry:
                events.append(entry)
                if not str(entry["tool"]).startswith("tower_"):
                    raise RuntimeError("OpenCode attempted a non-Tower tool")
        if process.returncode:
            raise RuntimeError(f"OpenCode exit code {process.returncode}; stderr intentionally suppressed")
    finally:
        stop(process)


def rows(db):
    with sqlite3.connect(db) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM messages ORDER BY created_at")]


def prepare(args):
    temp = args.resume_temp.resolve() if args.resume_temp else Path(tempfile.mkdtemp(prefix="tower-message-clients-"))
    if args.resume_temp and (not temp.is_relative_to(Path(tempfile.gettempdir()).resolve())
                             or not temp.name.startswith("tower-message-clients-")):
        raise ValueError("只允许续测本脚本在系统TEMP创建的数据目录")
    db, events, first = temp / "messages.sqlite3", [], None
    if args.resume_temp:
        existing = rows(db)
        first, = [row for row in existing if row["text"].startswith("PING:")]
        nonce = first["text"][5:]
        assert re.fullmatch("[a-f0-9]{32}", nonce)
        events = json.loads((temp / "tool-events.json").read_text())
    else:
        nonce = uuid.uuid4().hex
    return temp, db, events, first, nonce


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--resume-temp", type=Path, help="只续测已有隔离TEMP数据，不重复OC初始化")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 120:
        parser.error("timeout 须为 1 到 120 秒")
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    temp, db, events, first, nonce = prepare(args)
    codex = None
    print(json.dumps({"temp": str(temp), "nonce": nonce}), flush=True)
    try:
        if not args.resume_temp:
            opencode(temp, db, args.timeout, events,
                     f"Call register_agent(name='smoke-oc'). Send to 'Codex' text='PING:{nonce}' "
                     f"idempotency_key='{nonce}-ping' using send_message. Then stop.")
            first, = rows(db)
        assert (first["sender"], first["recipient"], first["text"]) == ("s-opencode", "s-codex", f"PING:{nonce}")
        print("stage1 OpenCode real MCP send verified", flush=True)
        codex = Codex(temp, db, args.timeout, events)
        codex.turn(f"Register name='smoke-codex'. Get inbox. Acknowledge message {first['id']}; "
                   f"reply_message to it with text='PONG:{nonce}', idempotency_key='{nonce}-pong'. "
                   f"Then send_message to 'smoke-oc' text='REVERSE:{nonce}', idempotency_key='{nonce}-reverse'.")
        current = rows(db)
        by_text = {row["text"]: row for row in current}
        original, reply, reverse = (by_text[f"{prefix}:{nonce}"] for prefix in ("PING", "PONG", "REVERSE"))
        assert len(current) == 3 and original["read_at"] and original["ack_at"]
        assert reply["reply_to"] == first["id"] and reply["thread_id"] == first["thread_id"]
        assert all((row["sender"], row["recipient"]) == ("s-codex", "s-opencode")
                   for row in (reply, reverse))
        print("stage2 Codex real MCP read/ACK/reply/reverse verified", flush=True)
        opencode(temp, db, args.timeout, events,
                 f"Get inbox. Acknowledge both messages. Reply to message {reverse['id']} with "
                 f"text='REVERSE-ACK:{nonce}', idempotency_key='{nonce}-reverse-ack'. Then stop.")
        codex.turn("Get inbox and acknowledge every message in it. Then stop.")
        current = rows(db)
        final, = [row for row in current if row["text"] == f"REVERSE-ACK:{nonce}"]
        assert len(current) == 4 and all(row["read_at"] and row["ack_at"] for row in current)
        assert final["reply_to"] == reverse["id"] and final["thread_id"] == reverse["thread_id"]
        assert (final["sender"], final["recipient"]) == ("s-opencode", "s-codex")
        for client in ("opencode", "codex"):
            for tool in ("send_message", "reply_message", "get_inbox", "acknowledge_message"):
                assert any(event.get("client") == client and tool in str(event.get("tool"))
                           and event.get("status") == "completed" for event in events)
        print("PASS real OpenCode <-> Codex MCP calls; FakeTransport only, no Herdr wake test", flush=True)
    finally:
        if codex:
            stop(codex.process)
        (temp / "tool-events.json").write_text(json.dumps(events, indent=2))
        print(f"sanitized evidence: {temp}", flush=True)


if __name__ == "__main__":
    main()
