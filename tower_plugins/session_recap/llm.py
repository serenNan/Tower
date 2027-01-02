"""llm.py — 读取近期对话、按消息指纹缓存并调用本机免费小模型提炼 1–4 条「近期完成了什么」。"""
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core import safe_save, small_model

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_S = 15
LOG_MAX_BYTES = 512 * 1024
CACHE_MAX_PANES = 200
MAX_TURNS = 12
MAX_CONTEXT_CHARS = 5000
MAX_ITEMS = 4
MIN_AI_TURNS = 2

_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\n([\s\S]*?)\n```$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•✓✔]|\d+[.、)])\s*")

SYSTEM_PROMPT = (
    "你是会话进展概括器。只根据下面对话记录里已经真实发生的结果，提炼出 1–4 条「近期完成了什么」。\n"
    "必须遵守：\n"
    "1. 只写已经实际完成、修好、验证或落地的事项，每条 8–32 字，用大白话讲清重点。\n"
    "2. 严禁写「最初目标」「目前状态」「下一步」「待确认」等标题或状态语，严禁编造未完成的事。\n"
    "3. 如果对话里还没有实际完成事项（例如刚开会话、闲聊或只提了问题），直接返回空数组 []。\n"
    "4. 只输出合法 JSON 字符串数组，例如 [\"完成了某功能并通过测试\", \"修复了某显示异常\"]，禁止代码块、解释或多余文字。"
)


def _log_path():
    raw = os.getenv("TOWER_RECAP_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/session-recap.log"


def _cache_path():
    raw = os.getenv("TOWER_RECAP_CACHE", "").strip()
    if raw:
        return Path(raw)
    # 预览模式下隔离缓存路径，不写主仓库 .local/
    log_env = os.getenv("TOWER_RECAP_LOG", "").strip()
    if log_env:
        return Path(log_env).with_suffix(".cache.json")
    return ROOT / ".local/session-recap-cache.json"


def _safe_val(val):
    return re.sub(r"[\r\n\t\s]+", "_", str(val or "").strip())[:64] or "-"


def _log(run_id, step, detail=""):
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            path.write_bytes(path.read_bytes()[-LOG_MAX_BYTES // 2 :])
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} | run={run_id} | step={step}" + (f" | {detail}" if detail else "") + "\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def _find_pane(pane_id):
    if not pane_id:
        return None
    try:
        groups = sess.sessions()
    except Exception:
        return None
    for _, items in groups or []:
        for row in items or []:
            if row.get("id") == pane_id:
                return row
    return None


def collect_turns(pane_id):
    """只读提取近期对话 -> (transcript_text, signature, ai_count, agent)。"""
    row = _find_pane(pane_id)
    if not row:
        return "", "", 0, ""
    agent = str(row.get("agent") or "").strip()
    try:
        path = sess.transcript_path(row)
        raw_msgs = sess.messages(path, limit=80) if path else []
    except Exception:
        return "", "", 0, agent

    turns = []
    ai_count = 0
    for item in raw_msgs or []:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        role = item[0]
        if len(item) >= 4:
            text, ts = str(item[2] or "").strip(), str(item[3] or "")
        else:
            ts, text = str(item[1] or ""), str(item[2] or "").strip()
        if role not in ("me", "ai") or not text:
            continue
        if role == "ai":
            ai_count += 1
        clipped = re.sub(r"\n{3,}", "\n\n", text)[:600]
        turns.append((role, ts, clipped))

    if not turns:
        return "", "", 0, agent

    recent = turns[-MAX_TURNS:]
    last_role, last_ts, last_text = recent[-1]
    sig_src = f"{pane_id}|{len(turns)}|{last_role}|{last_ts}|{last_text[:200]}"
    sig = hashlib.sha1(sig_src.encode("utf-8")).hexdigest()[:12]

    lines = []
    used = 0
    for role, _, text in recent:
        prefix = "用户：" if role == "me" else "助手："
        entry = prefix + text
        if used + len(entry) > MAX_CONTEXT_CHARS and lines:
            break
        lines.append(entry)
        used += len(entry)
    return "\n\n".join(lines), sig, ai_count, agent


def _load_cache():
    path = _cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(data):
    path = _cache_path()
    try:
        if len(data) > CACHE_MAX_PANES:
            ordered = sorted(data.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:CACHE_MAX_PANES]
            data = dict(ordered)
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_save.write(path, json.dumps(data, ensure_ascii=False, indent=2), sync=False)
    except OSError:
        pass


def _resolve_pi_provider():
    cfg_path = Path(os.getenv("TOWER_PI_MODELS") or (Path.home() / ".pi/agent/models.json"))
    if not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    providers = data.get("providers") or {}
    preferred = [providers.get("wb-local")] + [v for k, v in providers.items() if k != "wb-local"]
    for item in preferred:
        if not isinstance(item, dict):
            continue
        url = str(item.get("baseUrl") or "").strip()
        models = item.get("models") or []
        mid = ""
        for m in models:
            if isinstance(m, dict) and m.get("id"):
                mid = str(m["id"]).strip()
                break
            if isinstance(m, str) and m.strip():
                mid = m.strip()
                break
        if url and mid:
            return url, mid, str(item.get("apiKey") or "").strip()
    return None


def _resolve_provider(agent=""):
    env_url = os.getenv("TOWER_RECAP_URL", "").strip()
    env_model = os.getenv("TOWER_RECAP_MODEL", "").strip()
    if env_url and env_model:
        return env_url, env_model, os.getenv("TOWER_RECAP_KEY", "").strip()
    sm = small_model.resolve(agent=agent or None)
    if sm and sm.get("url") and sm.get("model"):
        return sm["url"], sm["model"], sm.get("key") or ""
    return _resolve_pi_provider()


def _completions_url(url):
    clean = str(url or "").strip().rstrip("/")
    return clean if clean.endswith("/chat/completions") else clean + "/chat/completions"


def parse_items(raw):
    """解析模型返回 -> 最多 MAX_ITEMS 条干净短句。"""
    text = str(raw or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    arr = None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            arr = parsed
    except ValueError:
        s_idx, e_idx = text.find("["), text.rfind("]")
        if s_idx >= 0 and e_idx > s_idx:
            try:
                parsed = json.loads(text[s_idx : e_idx + 1])
                if isinstance(parsed, list):
                    arr = parsed
            except ValueError:
                arr = None
    if arr is None:
        arr = [ln for ln in text.splitlines() if ln.strip()]

    out = []
    seen = set()
    for x in arr:
        s = _BULLET_RE.sub("", str(x or "")).strip().strip('"“”')
        s = re.sub(r"\s+", " ", s)
        if len(s) < 4 or s in ("无", "暂无", "暂无完成事项", "none", "None"):
            continue
        if len(s) > 48:
            s = s[:47].rstrip("，,、；;") + "…"
        if s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= MAX_ITEMS:
            break
    return out


def _call_model(url, model, api_key, transcript):
    endpoint = _completions_url(url)
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 360,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"以下是该会话近期对话记录，请仅提炼近期完成了什么：\n\n{transcript}"},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, json.dumps(body).encode("utf-8"), headers)
    opener = _direct if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener()
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choice = (data.get("choices") or [{}])[0]
    return ((choice.get("message") or {}).get("content") or "").strip()


def summarize(pane_id, force=False):
    """生成或命中缓存返回近期完成事项 -> dict(ok, items, sig, cached, skip?)。"""
    run_id = uuid.uuid4().hex[:8]
    transcript, sig, ai_count, agent = collect_turns(pane_id)
    if not transcript or ai_count < MIN_AI_TURNS:
        return {"ok": True, "items": [], "sig": sig, "cached": False, "skip": "too_short"}

    cache = _load_cache()
    hit = cache.get(pane_id)
    if not force and isinstance(hit, dict) and hit.get("sig") == sig and isinstance(hit.get("items"), list):
        _log(run_id, "hit", f"pane={_safe_val(pane_id)} items={len(hit['items'])}")
        return {"ok": True, "items": hit["items"][:MAX_ITEMS], "sig": sig, "cached": True}

    provider = _resolve_provider(agent=agent)
    if not provider:
        _log(run_id, "fail", f"pane={_safe_val(pane_id)} err=no_provider")
        return {"ok": False, "error": "未配置回顾小模型"}

    url, model, key = provider
    t0 = time.monotonic()
    try:
        raw = _call_model(url, model, key, transcript)
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ValueError, OSError) as exc:
        dt = int((time.monotonic() - t0) * 1000)
        _log(run_id, "err", f"pane={_safe_val(pane_id)} ms={dt} err={type(exc).__name__}")
        return {"ok": False, "error": "小模型暂不可用"}

    items = parse_items(raw)
    dt = int((time.monotonic() - t0) * 1000)
    _log(run_id, "ok", f"pane={_safe_val(pane_id)} model={_safe_val(model)} ms={dt} items={len(items)}")
    cache[pane_id] = {"sig": sig, "items": items, "ts": int(time.time())}
    _save_cache(cache)
    return {"ok": True, "items": items, "sig": sig, "cached": False}
