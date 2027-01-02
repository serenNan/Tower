"""small_model.py — 核心共用的「小模型设置」（地址、模型、钥匙）与统一调用入口。
存储于 .local/small-model.json（TOWER_SMALL_MODEL_FILE 可覆盖，每次调用现读）。
兼容现有 TOWER_SMALL_MODEL_* 与 TOWER_TODO_DS_* 配置，不改用户默认。
未配置时，若提供当前会话的 AI 工具名（agent），经 tower_app/features/sessions/ai.py 询问其最便宜模型（cheap_model）；
接入插件没给就不跑、不猜，返回 None。"""
import json
import os
import time
import urllib.request
from pathlib import Path

from tower_app import local_config
from tower_app.features.sessions import ai
from tower_app.features.web.core import safe_save

DEFAULT_TIMEOUT = 15


def _main_repo():
    return Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0])


def path():
    override = os.environ.get("TOWER_SMALL_MODEL_FILE")
    if override:
        return Path(override).expanduser()
    return _main_repo() / ".local" / "small-model.json"


def _read_file():
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _clean(value):
    return value.strip() if isinstance(value, str) else ""


def load():
    """读取用户已配置的小模型设置 -> {"url", "model", "key"}。文件优先，其次环境变量 / tower.env。"""
    saved = _read_file()
    url = _clean(saved.get("url")) or _clean(local_config.get("TOWER_SMALL_MODEL_URL")) or _clean(local_config.get("TOWER_TODO_DS_URL"))
    model = _clean(saved.get("model")) or _clean(local_config.get("TOWER_SMALL_MODEL_MODEL")) or _clean(local_config.get("TOWER_TODO_DS_MODEL"))
    key = _clean(saved.get("key")) or _clean(local_config.get("TOWER_SMALL_MODEL_KEY")) or _clean(local_config.get("TOWER_TODO_DS_KEY"))
    return {"url": url, "model": model, "key": key}


def public():
    """给前端设置页读：不返回明文钥匙，只告之有没有填。"""
    cfg = load()
    return {"url": cfg["url"], "model": cfg["model"], "has_key": bool(cfg["key"])}


def save(url, model, key=None):
    """保存小模型设置到 .local/small-model.json。key=None 时保留原钥匙，key="" 时清空。"""
    url_s = _clean(url)
    model_s = _clean(model)
    if url_s and not (url_s.startswith("http://") or url_s.startswith("https://")):
        raise ValueError("地址须以 http:// 或 https:// 开头")
    if len(url_s) > 500 or len(model_s) > 200:
        raise ValueError("地址或模型名太长")
    cur = _read_file()
    if key is None:
        key_s = _clean(cur.get("key"))
    else:
        key_s = _clean(key)
        if len(key_s) > 500:
            raise ValueError("钥匙太长")
    data = {"url": url_s, "model": model_s, "key": key_s}
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(target, json.dumps(data, ensure_ascii=False, indent=2), sync=True)
    return public()


def post(data):
    """POST /small-model 处理 -> (status_code, body_str)。"""
    if not isinstance(data, dict) or set(data) - {"url", "model", "key"}:
        return 400, "参数格式不对"
    if not isinstance(data.get("url", ""), str) or not isinstance(data.get("model", ""), str):
        return 400, "地址和模型须为字符串"
    key = data.get("key", None)
    if key is not None and not isinstance(key, str):
        return 400, "钥匙须为字符串"
    try:
        saved = save(data.get("url", ""), data.get("model", ""), key)
    except ValueError as error:
        return 400, str(error)
    return 200, json.dumps(saved, ensure_ascii=False)


def _ai_cheap_model(agent):
    """经 sessions/ai.py 问当前会话所用 AI 工具的最便宜模型；接入插件没给返回 None，不猜。"""
    if not agent:
        return None
    got = ai.call(agent, "cheap_model", default=None) if ai.can(agent, "cheap_model") else ai.fact(agent, "CHEAP_MODEL", None)
    if not isinstance(got, dict):
        return None
    url = _clean(got.get("url"))
    model = _clean(got.get("model"))
    if not url or not model:
        return None
    return {"url": url, "model": model, "key": _clean(got.get("key"))}


def resolve(agent=None, default_url="", default_model=""):
    """解析本次调用实际使用的小模型配置 -> {"url","model","key"} 或 None。
    顺序：用户显式配置（small-model.json / env）> 原有兼容默认 > 当前会话 AI 工具接入插件的 cheap_model。
    都没有时返回 None（调用方不跑、不猜）。"""
    cfg = load()
    u = cfg["url"] or _clean(default_url)
    m = cfg["model"] or _clean(default_model)
    if u and m:
        return {"url": u, "model": m, "key": cfg["key"]}
    if agent:
        return _ai_cheap_model(agent)
    return None


def call(messages, *, agent=None, timeout=DEFAULT_TIMEOUT, url="", model="", key="", default_url="", default_model=""):
    """调用小模型 OpenAI 兼容接口 -> (回复文本, usage dict, 耗时秒)。
    无可用配置时抛 RuntimeError（不猜、不瞎发请求）。"""
    u, m, k = _clean(url), _clean(model), _clean(key)
    if not (u and m):
        cfg = resolve(agent=agent, default_url=default_url, default_model=default_model)
        if not cfg:
            raise RuntimeError("未配置小模型，且当前会话 AI 工具未提供最便宜模型")
        u = u or cfg["url"]
        m = m or cfg["model"]
        k = k or cfg["key"]
    body = json.dumps({"model": m, "messages": messages, "temperature": 0.2,
                       "response_format": {"type": "json_object"}}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if k:
        headers["Authorization"] = f"Bearer {k}"
    req = urllib.request.Request(u, body, headers)
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"] or "", data.get("usage") or {}, time.time() - t0
