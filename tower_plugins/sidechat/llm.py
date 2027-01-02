"""llm.py — 旁聊只读模型调用：优先走本机已配 OpenAI 兼容快模型，未配置时降级 claude -p 只读模式。"""
import http.client
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from tower_app.features.web.core import small_model

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_S = 45
LOG_MAX_BYTES = 512 * 1024

SYSTEM_PROMPT = (
    "你是主对话旁边的只读「旁聊」助手。请基于提供的主会话近期摘录与用户选中的引用片段，直接、简洁、准确地用中文回答追问。"
    "注意：你是纯只读问答，不能修改代码、不能运行命令，也不要假装已执行任何改动；如果结论需要主会话落地，简要给出可直接带回主会话的建议。"
)

_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _log_path():
    raw = os.getenv("TOWER_SIDECHAT_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/sidechat.log"


def _log(run_id, step, detail=""):
    """记运行号、步骤、状态与简短错误（绝不记密钥或用户正文）。"""
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            tail = path.read_bytes()[-LOG_MAX_BYTES // 2 :]
            path.write_bytes(tail)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} | run={run_id} | step={step}" + (f" | {detail}" if detail else "") + "\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def _resolve_provider(agent=""):
    env_url = os.getenv("TOWER_SIDECHAT_URL", "").strip()
    env_model = os.getenv("TOWER_SIDECHAT_MODEL", "").strip()
    if env_url and env_model:
        return env_url, env_model, os.getenv("TOWER_SIDECHAT_KEY", "").strip()
    sm = small_model.resolve(agent=agent or None)
    if sm and sm.get("url") and sm.get("model"):
        return sm["url"], sm["model"], sm.get("key") or ""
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


def _build_messages(question, context_text, cites, history):
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    if context_text:
        msgs.append({"role": "system", "content": f"【主会话近期上下文（只读参考）】\n{context_text}"})
    for turn in (history or [])[-10:]:
        if not isinstance(turn, dict):
            continue
        role = "assistant" if turn.get("role") == "assistant" else "user"
        text = str(turn.get("text") or "").strip()[:2000]
        if text:
            msgs.append({"role": role, "content": text})
    user_parts = []
    if cites:
        quoted = "\n".join(f"> {str(c).strip()[:1500]}" for c in cites[:6] if str(c).strip())
        if quoted:
            user_parts.append(f"选中引用：\n{quoted}")
    user_parts.append(str(question).strip()[:4000])
    msgs.append({"role": "user", "content": "\n\n".join(user_parts)})
    return msgs


def _completions_url(url):
    clean = str(url or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        return clean
    return clean + "/chat/completions"


def _ask_openai(run_id, url, model, api_key, messages):
    endpoint = _completions_url(url)
    body = {"model": model, "temperature": 0.2, "max_tokens": 1200, "messages": messages}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, json.dumps(body).encode("utf-8"), headers)
    opener = _direct if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener()
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choice = (data.get("choices") or [{}])[0]
    content = ((choice.get("message") or {}).get("content") or "").strip()
    if not content:
        raise RuntimeError("模型返回为空")
    _log(run_id, "ok", f"backend=openai model={model} ans_len={len(content)}")
    return content, model


def _ask_claude_cli(run_id, messages):
    prompt = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
    cmd = ["claude", "-p", "--tools", "", prompt]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()[:2]
        _log(run_id, "err", f"backend=claude-cli rc={proc.returncode} stderr={' / '.join(err)[:160]}")
        raise RuntimeError("本机 claude 只读调用失败")
    content = (proc.stdout or "").strip()
    if not content:
        raise RuntimeError("本机 claude 返回为空")
    _log(run_id, "ok", f"backend=claude-cli ans_len={len(content)}")
    return content, "claude-cli"


def ask(question, context_text="", cites=None, history=None, pane=""):
    """调用只读快模型回答旁聊问题 -> (answer, model_name)。"""
    run_id = uuid.uuid4().hex[:8]
    _log(run_id, "start", f"pane={pane or '-'} ctx_len={len(context_text)} cites={len(cites or [])} hist={len(history or [])}")
    messages = _build_messages(question, context_text, cites, history)
    provider = _resolve_provider()
    if provider:
        url, model, key = provider
        try:
            return _ask_openai(run_id, url, model, key, messages)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ValueError, RuntimeError, OSError) as exc:
            _log(run_id, "fallback", f"backend=openai err={type(exc).__name__}")
    try:
        return _ask_claude_cli(run_id, messages)
    except (FileNotFoundError, subprocess.SubprocessError, RuntimeError, OSError) as exc:
        _log(run_id, "fail", f"err={type(exc).__name__}")
        raise RuntimeError(f"旁聊模型暂不可用：{exc}") from exc
