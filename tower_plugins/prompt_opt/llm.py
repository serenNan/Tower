"""llm.py — 指令润色模型调用：优先走核心「设置 → 小模型」，其次本机 OpenAI 兼容快模型，最后降级 claude -p。"""
import http.client
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from tower_app.features.web.core import small_model
from tower_plugins.prompt_opt import prompt_fmt

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_S = 45
LOG_MAX_BYTES = 512 * 1024
VALID_EFFORTS = ("off", "low", "medium", "high")
_VISION_FALLBACK_CODES = (400, 404, 415, 422)

_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 兼容已有调用方与单测引用
clean_output = prompt_fmt.clean_output
sanitize_attachments = prompt_fmt.sanitize_attachments
attachment_source_label = prompt_fmt.attachment_source_label
_build_messages = prompt_fmt.build_messages
_looks_like_answer = prompt_fmt.looks_like_answer


def _log_path():
    raw = os.getenv("TOWER_PROMPT_OPT_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/prompt-opt.log"


def _log(run_id, step, detail=""):
    """记运行号、步骤、耗时与错误类型（绝不记密钥或用户输入正文）。"""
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


def resolve_effort(override=""):
    raw = str(override or os.getenv("TOWER_PROMPT_OPT_EFFORT") or "off").strip().lower()
    return raw if raw in VALID_EFFORTS else "off"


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
    """顺序：插件显式环境变量 > 核心「设置 → 小模型」 > 本机 models.json。"""
    env_url = os.getenv("TOWER_PROMPT_OPT_URL", "").strip()
    env_model = os.getenv("TOWER_PROMPT_OPT_MODEL", "").strip()
    if env_url and env_model:
        return env_url, env_model, os.getenv("TOWER_PROMPT_OPT_KEY", "").strip()
    sm = small_model.resolve(agent=agent or None)
    if sm and sm.get("url") and sm.get("model"):
        return sm["url"], sm["model"], sm.get("key") or ""
    return _resolve_pi_provider()


def _completions_url(url):
    clean = str(url or "").strip().rstrip("/")
    if clean.endswith("/chat/completions"):
        return clean
    return clean + "/chat/completions"


def _safe_log_val(val):
    s = re.sub(r"[\r\n\t\s]+", "_", str(val or "").strip())
    return s[:64] or "-"


def _call_openai(run_id, url, model, api_key, messages, effort, timeout_s=None):
    endpoint = _completions_url(url)
    body = {"model": model, "temperature": 0.2, "max_tokens": 1200, "messages": messages}
    if effort == "off":
        body["thinking"] = {"type": "disabled"}
    else:
        body["reasoning_effort"] = effort
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, json.dumps(body).encode("utf-8"), headers)
    opener = _direct if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener()
    wait_s = timeout_s if (isinstance(timeout_s, (int, float)) and timeout_s > 0) else TIMEOUT_S
    t0 = time.monotonic()
    with opener.open(req, timeout=wait_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    dt_ms = int((time.monotonic() - t0) * 1000)
    choice = (data.get("choices") or [{}])[0]
    raw = ((choice.get("message") or {}).get("content") or "").strip()
    content = clean_output(raw)
    if not content:
        raise RuntimeError("模型返回为空")
    _log(run_id, "ok", f"backend=openai model={model} effort={effort} ms={dt_ms} out_len={len(content)}")
    return content, model


def _call_claude_cli(run_id, messages, timeout_s=None):
    prompt = "\n\n".join(f"[{m['role']}]\n{prompt_fmt.message_text(m)}" for m in messages)
    cmd = ["claude", "-p", "--tools", "", prompt]
    wait_s = timeout_s if (isinstance(timeout_s, (int, float)) and timeout_s > 0) else TIMEOUT_S
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=wait_s)
    dt_ms = int((time.monotonic() - t0) * 1000)
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()[:2]
        _log(run_id, "err", f"backend=claude-cli rc={proc.returncode} ms={dt_ms} stderr={' / '.join(err)[:160]}")
        raise RuntimeError("本机 claude 只读调用失败")
    content = clean_output(proc.stdout)
    if not content:
        raise RuntimeError("本机 claude 返回为空")
    _log(run_id, "ok", f"backend=claude-cli ms={dt_ms} out_len={len(content)}")
    return content, "claude-cli"


def _apply_guard(run_id, draft, polished):
    if _looks_like_answer(draft, polished):
        _log(run_id, "guard_reject", "reason=answered_draft")
        return str(draft).strip()
    return polished


def optimize(
    draft,
    rules_text="",
    context_text="",
    pane="",
    agent="",
    effort="",
    sources_count=0,
    timeout_s=None,
    allow_cli_fallback=True,
    attachments=None,
):
    """调用小模型润色用户输入草稿 -> (polished_text, model_name, used_effort)。"""
    run_id = uuid.uuid4().hex[:8]
    used_effort = resolve_effort(effort)
    atts = sanitize_attachments(attachments)
    img_cnt = sum(1 for a in atts if a.get("data_url"))
    att_note = f" att={len(atts)} img={img_cnt}" if atts else ""
    _log(
        run_id,
        "start",
        f"pane={_safe_log_val(pane)} draft_len={len(draft)} rules_len={len(rules_text)} ctx_len={len(context_text)} sources={sources_count} effort={used_effort}{att_note}",
    )
    messages = _build_messages(draft, rules_text, context_text, attachments=atts, include_images=True)
    provider = _resolve_provider(agent=agent)
    if provider:
        url, model, key = provider
        try:
            text, used_model = _call_openai(run_id, url, model, key, messages, used_effort, timeout_s=timeout_s)
            return _apply_guard(run_id, draft, text), used_model, used_effort
        except urllib.error.HTTPError as exc:
            if img_cnt > 0 and exc.code in _VISION_FALLBACK_CODES:
                _log(run_id, "vision_fallback", f"status={exc.code}")
                text_only = _build_messages(draft, rules_text, context_text, attachments=atts, include_images=False)
                try:
                    text, used_model = _call_openai(run_id, url, model, key, text_only, used_effort, timeout_s=timeout_s)
                    return _apply_guard(run_id, draft, text), used_model, used_effort
                except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ValueError, RuntimeError, OSError) as exc2:
                    _log(run_id, "fallback", f"backend=openai err={type(exc2).__name__}")
                    if not allow_cli_fallback:
                        raise RuntimeError(f"润色模型暂不可用：{type(exc2).__name__}") from exc2
            else:
                _log(run_id, "fallback", f"backend=openai err=HTTPError({exc.code})")
                if not allow_cli_fallback:
                    raise RuntimeError(f"润色模型暂不可用：HTTPError({exc.code})") from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ValueError, RuntimeError, OSError) as exc:
            _log(run_id, "fallback", f"backend=openai err={type(exc).__name__}")
            if not allow_cli_fallback:
                raise RuntimeError(f"润色模型暂不可用：{type(exc).__name__}") from exc
    if not allow_cli_fallback:
        _log(run_id, "fail", "err=no_provider")
        raise RuntimeError("未配置润色小模型")
    try:
        cli_msgs = _build_messages(draft, rules_text, context_text, attachments=atts, include_images=False) if img_cnt > 0 else messages
        text, used_model = _call_claude_cli(run_id, cli_msgs, timeout_s=timeout_s)
        return _apply_guard(run_id, draft, text), used_model, used_effort
    except (FileNotFoundError, subprocess.SubprocessError, RuntimeError, OSError) as exc:
        _log(run_id, "fail", f"err={type(exc).__name__}")
        raise RuntimeError(f"润色模型暂不可用：{exc}") from exc
