"""mirror_subagents.py — 会话子代理的通用分派与渲染；各工具自己的子代理扫描由对应接入插件的 AGENTS 提供。文字全过 mask。"""
import html
from urllib.parse import quote

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_img as mirror_img
from tower_app.features.web.core.mirror_mask import display

COLOR = {"在跑": "#1f9d55", "完成": "#2f6fdb", "已停": "#8b8d98"}


def agent_dir(main_path):
    """主 transcript 路径 -> subagents 目录 Path；没有或插件不支持返回 None。"""
    own = _own(main_path)
    return own.agent_dir(main_path) if own and hasattr(own, "agent_dir") else None


def _mask_item(a):
    return dict(a, desc=display(a["desc"]), model=display(a["model"])) if a else a


def _own(main_path):
    """这份记录归哪个接入插件，它自己会列子代理就用它的；没有给 None。"""
    return ai.fact(ai.of_file(main_path), "AGENTS")


def agent_file(main_path, aid):
    own = _own(main_path)
    return own.agent_file(main_path, aid) if own else None


def running(main_path, now=None):
    own = _own(main_path)
    return [_mask_item(a) for a in own.running(main_path, now)] if own else []


def list_agents(main_path, now=None):
    own = _own(main_path)
    if not own:
        return None
    out = own.list_agents(main_path, now)
    return [_mask_item(a) for a in out] if out is not None else None


def get(main_path, aid, now=None):
    own = _own(main_path)
    return _mask_item(own.get(main_path, aid, now)) if own else None


def step_text(a):
    s = a["step"]
    return (f'{s["k"]}：{s["v"]}' if s["v"] else s["k"]) if s else {"完成": "已完成", "已停": "已停止"}.get(a["status"], "")


def label(c):
    """子会话显示的短名：优先用 herdr agent 名（同一个目录起两个 DS 也能分开），拿不到再退回会话标题。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    p = (plugins.ask("progress.owner_panes", default={}, safe=True) or {}).get(str(c.get("id") or "")) or {}
    return p.get("name") or c.get("name") or c["id"]


def render(pane_id, agents, codex=None):
    """-> {"pill": 胶囊文字, "list": 列表 HTML}；列在跑的 subagent 和同 tab 的 Codex 后台任务（在跑实心 ●、空闲空心 ○），都没有返回 None（胶囊隐藏）。"""
    agents = [a for a in agents or [] if a["status"] == "在跑"]
    codex = codex or []
    if not agents and not codex:
        return None
    rows = []
    for a in agents:
        sub = " · ".join(html.escape(x) for x in (a["model"], step_text(a)) if x)
        if s := a["step"] and a["step"]["v"]:  # 命令、路径单独包一层：不给看工具详情的访客那边整段去掉
            sub = sub.removesuffix(html.escape("：" + s)) + f'<span class="stepv">{html.escape("：" + s)}</span>'
        rows.append(f'<a href="/s/{quote(pane_id, safe="")}/a/{a["id"]}"><span class="dot run" style="background:{a["color"]}"></span>'
                    f'<span class="tx"><span class="nm">{html.escape(a["desc"])}</span><span class="sm">{sub}</span></span>'
                    f'<small>{html.escape(a["status"])} · {html.escape(a["ago"])}</small></a>')
    for c in codex:
        run = c["status"] == "在跑"
        tag = " ".join(x for x in (c.get("agent") or "codex", c.get("model") or "") if x)
        if not c.get("sid"):
            tag = "会话 ID 未就绪 · " + tag
        pending = ' class="identity-pending"' if not c.get("sid") else ""
        rows.append(f'<a href="/s/{quote(c["id"], safe="")}"{pending}><span class="dot{" run" if run else ""}" data-k="{html.escape(c.get('agent') or 'codex')}"></span><span class="tx"><span class="nm">{html.escape(label(c))}</span>'
                    f'<span class="sm">{html.escape(tag)} · {html.escape(c["status"])}</span></span></a>')
    n = len(agents) + sum(c["status"] == "在跑" for c in codex)
    return {"pill": f"⧉ Subagent · {n} 个在跑", "list": "".join(rows)}


def subs(pane, path):
    """父会话页的子代理列表输入：原生 Agent/Task 子代理 + 已登记的通用子会话（任意 runtime 组合）。
    原生列表只看 Claude 的 transcript；通用子列表来自显式父子登记，不因父的 runtime 隐藏。"""
    from tower_app.features.web.core.mirror_transcript import transcript_path
    native = list_agents(path) if path and not ai.owner(path) else []
    cx = [dict(c, model=c.get("model") or ai.call(c, "model_name", transcript_path(c))) if c.get("id") else c
          for c in pane.get("codex") or []]
    generic = []
    seen = {c.get("sid") or c.get("id") for c in cx}
    for c in pane.get("subs") or []:
        key = c.get("sid") or c.get("id")
        if key in seen:
            continue
        seen.add(key)
        generic.append(c)
    if not native and not cx and not generic:
        return None
    return render(pane["id"], native, cx + generic)


def block(r):
    """render() 的结果 -> 对话页里的胶囊 + 底部 sheet HTML（r 为 None 时胶囊隐藏，等轮询出现第一个 subagent 再显示）。"""
    r = r or {"pill": "", "list": ""}
    return (f'<div class="subs" id="subs"{"" if r["pill"] else " hidden"}><button type="button" class="pill subpill" id="subpill">{r["pill"]}</button></div>'
            f'<div class="ssheet" id="ssheet"><h3>Subagent</h3><div id="sslist">{r["list"]}</div></div>')


def calls(content):
    """assistant 消息 content -> [(description, model, tool_use_id)]：派 subagent 的 Agent/Task 调用。"""
    return [(str((b.get("input") or {}).get("description") or "subagent"), str((b.get("input") or {}).get("model") or ""), str(b.get("id") or ""))
            for b in content if isinstance(content, list) and isinstance(b, dict) and b.get("type") == "tool_use"
            and b.get("name") in ("Agent", "Task") and isinstance(b.get("input"), dict)]


def tool_map(main_path):
    """主 transcript -> {tool_use_id: (agentId, meta 里的 model)}，问对应接入插件的 AGENTS。"""
    own = _own(main_path)
    return own.tool_map(main_path) if own else {}


def card(msg, pane_id, tmap):
    """role 'agent' 条目（text=description，who=model\\0tool_use_id）-> (id, 小卡片 HTML)；对不上 subagent 就只显示、不可点。"""
    desc, (model, _, tid) = display(msg[2]), msg[1].partition("\0")
    aid, meta_model = tmap.get(tid, (None, ""))
    label = html.escape(" · ".join(["⧉ 派出 subagent：" + desc] + [x for x in (display(model or meta_model),) if x]))
    bid = mirror_img.bid(msg[0], msg[2], msg[3])
    body = (f'<a class="agc" href="/s/{quote(pane_id, safe="")}/a/{aid}">{label}</a>' if aid else f'<div class="agc">{label}</div>')
    return bid, f'<div class="b agt" data-id="{bid}">{body}</div>'
