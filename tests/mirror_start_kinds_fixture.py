"""herdr agent start 证据的最小伪造样本：claude transcript、codex rollout、opencode.db；全在 tmp，不读真实用户数据。"""
import json
import sqlite3
import time

BASH = "herdr agent start {name} --kind {kind} --pane {pane}"


def response(name, kind, pane_id, sid=None, kind_type="agent_started"):
    agent = dict(agent=kind, name=name, pane_id=pane_id)
    if sid:
        agent["agent_session"] = dict(value=sid)
    return dict(id="cli:agent:start", result=dict(type=kind_type, agent=agent))


def claude_rows(command, out, tid="t1"):
    """Claude transcript：Bash tool_use + tool_result。"""
    use = dict(type="assistant", message=dict(role="assistant", content=[dict(type="tool_use", id=tid, name="Bash", input=dict(command=command))]))
    res = dict(type="user", message=dict(role="user", content=[dict(type="tool_result", tool_use_id=tid, is_error=False, content=json.dumps(out))]))
    return [use, res]


def codex_rows(command, out, exit_code=0, doubled=False):
    """Codex rollout：一条 item_completed/CommandExecution 同时带命令和输出；doubled=输出再包一层 JSON。"""
    text = json.dumps(out) + "\n"
    if doubled:
        text = json.dumps(dict(chunk_id="c1", exit_code=exit_code, output=text))
    item = dict(type="CommandExecution", command=["/bin/zsh", "-lc", command], exit_code=exit_code, aggregated_output=text)
    return [dict(type="event_msg", payload=dict(type="item_completed", item=item))]


def write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def opencode_db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE part (id text PRIMARY KEY, message_id text, session_id text, time_created integer, time_updated integer, data text)")
    c.commit()
    return c


def add_part(conn, pid, sid, command, out, status="completed", updated=None, tool="bash"):
    data = dict(type="tool", tool=tool, state=dict(status=status, input=dict(command=command), output=json.dumps(out)))
    updated = updated or int(time.time() * 1000)
    conn.execute("INSERT OR REPLACE INTO part VALUES (?,?,?,?,?,?)", (pid, "m1", sid, updated, updated, json.dumps(data)))
    conn.commit()
