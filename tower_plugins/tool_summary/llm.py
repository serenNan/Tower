"""llm.py — 折叠工具步骤人话摘要服务：SHA-256 指纹永久缓存 + 有界后台并发队列 + 熔断冷却 + 仅调本机免费小模型。"""
import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save, small_model

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT_S = 18
LOG_MAX_BYTES = 512 * 1024
CACHE_MAX_ENTRIES = 1500
MAX_WORKERS = 2
MAX_QUEUE = 48
MAX_ENQUEUE_PER_BATCH = 8
MAX_STEPS_IN_PROMPT = 24
MAX_SUMMARY_CHARS = 28
FAIL_COOLDOWN_S = 600
BREAKER_THRESHOLD = 3
BREAKER_PAUSE_S = 300

_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_LOG_LOCK = threading.Lock()
_THINK_RE = re.compile(r"<think>[\s\S]*?</think>", re.I)
_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\n([\s\S]*?)\n```$")
_PREFIX_RE = re.compile(r"^(?:摘要|总结|步骤摘要|执行摘要|简述)\s*[:：]\s*")
_GENERIC_RE = re.compile(
    r"^(?:工具调用|执行命令|执行过程|执行操作|其他步骤|读取文件|查看文件|查看代码|运行命令|运行操作|处理任务|完成操作|执行了?\d*个?(?:步骤|操作|工具)|ran tools|tool calls?|other steps|executed commands?)$",
    re.I,
)

SYSTEM_PROMPT = (
    "你负责把 AI 助手的一组工具调用步骤概括成一句极简、说人话的中文状态标题。\n"
    "必须遵守：\n"
    "1. 像给同事汇报进度一样自然具体，尽量点出具体模块、功能、文件或目标。\n"
    "2. 长度严格控制在 8–22 个字，单行纯文本，不要引号、不要 Markdown、不要句号结尾、不要前缀「摘要：」。\n"
    "3. 严禁空泛套话：绝不写「工具调用」「执行命令」「执行过程」「其他步骤」「读取文件」「处理任务」等。\n"
    "4. 严格忠实于下面提供的步骤和用户上下文，禁止编造未出现的内容。\n"
    "只输出这一句中文标题，不要任何解释。"
)


def _log_path():
    raw = os.getenv("TOWER_TOOL_SUMMARY_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/tool-summary.log"


def _cache_path():
    raw = os.getenv("TOWER_TOOL_SUMMARY_CACHE", "").strip()
    if raw:
        return Path(raw)
    log_env = os.getenv("TOWER_TOOL_SUMMARY_LOG", "").strip()
    if log_env:
        return Path(log_env).with_suffix(".cache.json")
    return ROOT / ".local/tool-summary-cache.json"


def _safe_val(val):
    return re.sub(r"[\r\n\t\s]+", "_", str(val or "").strip())[:64] or "-"


def _log(run_id, step, detail=""):
    path = _log_path()
    with _LOG_LOCK:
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


def segment_key(ids):
    """按有序步骤 ID 列表计算跨端确定性 SHA-256 指纹 -> ts:<16hex>。"""
    clean = [str(x).strip() for x in (ids or []) if str(x or "").strip()]
    if not clean:
        return ""
    digest = hashlib.sha256(("ts:" + "|".join(clean)).encode("utf-8")).hexdigest()[:16]
    return "ts:" + digest


def clean_summary(raw):
    """清洗并校验小模型输出：去思考标签/引号/Markdown/句号，拦截空泛套话。"""
    text = _THINK_RE.sub("", str(raw or "")).replace("\r\n", "\n").strip()
    if not text:
        return ""
    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    # 若模型误输出 JSON，尝试取常见字段
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for k in ("zh", "summary", "title", "text"):
                    if isinstance(obj.get(k), str) and obj[k].strip():
                        text = obj[k].strip()
                        break
        except ValueError:
            pass
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    s = _PREFIX_RE.sub("", first_line).strip()
    s = s.strip("\"'`“”‘’「」『』[]【】")
    s = re.sub(r"[*_`#]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s.rstrip("。.!！?？;；,，")
    s = s.strip("\"'`“”‘’「」『』[]【】").rstrip("。.!！?？;；,，")
    if len(s) < 4 or _GENERIC_RE.match(s):
        return ""
    if len(s) > MAX_SUMMARY_CHARS:
        s = s[: MAX_SUMMARY_CHARS - 1].rstrip("，,、；;· ") + "…"
    return s


def build_user_prompt(steps, context=""):
    lines = []
    ctx = re.sub(r"\s+", " ", str(context or "")).strip()[:160]
    if ctx:
        lines.append(f"<context>{ctx}</context>")
    lines.append("<steps>")
    for item in (steps or [])[:MAX_STEPS_IN_PROMPT]:
        if isinstance(item, dict):
            v = str(item.get("v") or "").strip()[:16]
            o = re.sub(r"\s+", " ", str(item.get("o") or "")).strip()[:120]
            m = str(item.get("m") or "").strip()[:24]
            err = " [失败]" if item.get("err") else ""
            row = " ".join(x for x in (v, o) if x)
            if m and m != "失败":
                row += f" ({m})"
            row += err
        else:
            row = re.sub(r"\s+", " ", str(item or "")).strip()[:140]
        if row:
            lines.append("- " + row)
    lines.append("</steps>")
    lines.append("请根据以上步骤，输出一句 8–22 字的大白话结果摘要：")
    return "\n".join(lines)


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


def resolve_provider(agent=""):
    env_url = os.getenv("TOWER_TOOL_SUMMARY_URL", "").strip()
    env_model = os.getenv("TOWER_TOOL_SUMMARY_MODEL", "").strip()
    if env_url and env_model:
        return env_url, env_model, os.getenv("TOWER_TOOL_SUMMARY_KEY", "").strip()
    sm = small_model.resolve(agent=agent or None)
    if sm and sm.get("url") and sm.get("model"):
        return sm["url"], sm["model"], sm.get("key") or ""
    return _resolve_pi_provider()


def _completions_url(url):
    clean = str(url or "").strip().rstrip("/")
    return clean if clean.endswith("/chat/completions") else clean + "/chat/completions"


def call_model(url, model, api_key, user_prompt):
    endpoint = _completions_url(url)
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 96,
        "thinking": {"type": "disabled"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, json.dumps(body).encode("utf-8"), headers)
    opener = _direct if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener()
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("unexpected response type")
    choices = data.get("choices")
    first = choices[0] if isinstance(choices, list) and choices else None
    msg = first.get("message") if isinstance(first, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    return content.strip() if isinstance(content, str) else ""


class Service:
    """持久化指纹缓存 + 有界后台并发生成服务（永不阻塞 HTTP 响应）。"""

    def __init__(self, generate_fn=None, now_fn=None, max_workers=MAX_WORKERS):
        self._generate_fn = generate_fn
        self._now = now_fn or time.time
        self._max_workers = max(1, int(max_workers or MAX_WORKERS))
        self._lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._queue = []
        self._queued = set()
        self._in_flight = set()
        self._running = 0
        self._failed_until = {}
        self._consec_errors = 0
        self._paused_until = 0.0

    def _read_cache(self):
        path = _cache_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_cache_entry(self, seg_key, text, model=""):
        with self._cache_lock:
            data = self._read_cache()
            data[seg_key] = {"t": text, "m": model[:48], "ts": int(self._now())}
            if len(data) > CACHE_MAX_ENTRIES:
                ordered = sorted(
                    data.items(),
                    key=lambda kv: kv[1].get("ts", 0) if isinstance(kv[1], dict) else 0,
                    reverse=True,
                )[:CACHE_MAX_ENTRIES]
                data = dict(ordered)
            path = _cache_path()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                safe_save.write(path, json.dumps(data, ensure_ascii=False), sync=False)
            except OSError:
                pass

    def batch(self, pane, groups, generate=True, agent=""):
        """查缓存并按需异步入队未命中项 -> dict(ok, summaries, pending)。"""
        run_id = uuid.uuid4().hex[:8]
        with self._cache_lock:
            cache = self._read_cache()

        summaries = {}
        pending = []
        to_enqueue = []
        now = self._now()

        # 最新（靠近底部）的优先入队，让用户当前视口最快看到摘要
        for item in groups or []:
            ckey = str(item.get("key") or "").strip()[:96]
            skey = segment_key(item.get("ids"))
            if not ckey or not skey:
                continue
            hit = cache.get(skey)
            cached_text = hit.get("t", "") if isinstance(hit, dict) else (hit if isinstance(hit, str) else "")
            if cached_text:
                summaries[ckey] = cached_text
                continue
            with self._lock:
                if skey in self._in_flight or skey in self._queued:
                    pending.append(ckey)
                    continue
                if not generate:
                    continue
                if now < self._paused_until or now < self._failed_until.get(skey, 0.0):
                    continue
            steps = item.get("steps") or []
            if not steps:
                continue
            to_enqueue.append(
                {
                    "ckey": ckey,
                    "skey": skey,
                    "pane": pane,
                    "agent": agent,
                    "steps": steps[:MAX_STEPS_IN_PROMPT],
                    "context": str(item.get("context") or "")[:200],
                }
            )

        enqueued = 0
        if generate and to_enqueue:
            # 倒序（最新优先）截取每批上限
            batch_jobs = list(reversed(to_enqueue))[:MAX_ENQUEUE_PER_BATCH]
            to_spawn = 0
            with self._lock:
                for job in batch_jobs:
                    skey = job["skey"]
                    if skey in self._in_flight or skey in self._queued:
                        pending.append(job["ckey"])
                        continue
                    if len(self._queue) >= MAX_QUEUE:
                        break
                    self._queue.append(job)
                    self._queued.add(skey)
                    pending.append(job["ckey"])
                    enqueued += 1
                while self._running < self._max_workers and self._queue:
                    self._running += 1
                    to_spawn += 1
            for _ in range(to_spawn):
                threading.Thread(target=self._worker, name="tool-summary-worker", daemon=True).start()

        if summaries or enqueued:
            _log(run_id, "batch", f"pane={_safe_val(pane)} hit={len(summaries)} enq={enqueued} pend={len(pending)}")
        return {"ok": True, "summaries": summaries, "pending": pending}

    def _run_one(self, job):
        run_id = uuid.uuid4().hex[:8]
        skey = job["skey"]
        prompt = build_user_prompt(job["steps"], job.get("context", ""))
        t0 = time.monotonic()
        try:
            if self._generate_fn is not None:
                raw, model = self._generate_fn(prompt, job)
            else:
                provider = resolve_provider(agent=job.get("agent") or "")
                if not provider:
                    _log(run_id, "skip", f"key={skey} err=no_provider")
                    return None, "no_provider", ""
                url, model, key = provider
                raw = call_model(url, model, key, prompt)
            cleaned = clean_summary(raw)
            dt = int((time.monotonic() - t0) * 1000)
            if not cleaned:
                _log(run_id, "empty", f"key={skey} model={_safe_val(model)} ms={dt}")
                return None, "empty", model
            _log(run_id, "ok", f"key={skey} model={_safe_val(model)} ms={dt} len={len(cleaned)}")
            return cleaned, "", model
        except Exception as exc:
            dt = int((time.monotonic() - t0) * 1000)
            _log(run_id, "err", f"key={skey} ms={dt} err={type(exc).__name__}")
            return None, type(exc).__name__, ""

    def _worker(self):
        try:
            while True:
                with self._lock:
                    if not self._queue:
                        return
                    job = self._queue.pop(0)
                    skey = job["skey"]
                    self._queued.discard(skey)
                    if self._now() < self._paused_until:
                        continue
                    self._in_flight.add(skey)

                text, err, model = None, "unknown", ""
                try:
                    text, err, model = self._run_one(job)
                    if text:
                        self._write_cache_entry(skey, text, model=model)
                finally:
                    now = self._now()
                    with self._lock:
                        self._in_flight.discard(skey)
                        if text:
                            self._consec_errors = 0
                            self._failed_until.pop(skey, None)
                        else:
                            self._failed_until[skey] = now + FAIL_COOLDOWN_S
                            if err not in ("empty", "no_provider"):
                                self._consec_errors += 1
                                if self._consec_errors >= BREAKER_THRESHOLD:
                                    self._paused_until = now + BREAKER_PAUSE_S
                                    self._consec_errors = 0
                                    _log(uuid.uuid4().hex[:8], "breaker", f"pause={BREAKER_PAUSE_S}s")
        finally:
            with self._lock:
                self._running = max(0, self._running - 1)


_DEFAULT = Service()


def batch(pane, groups, generate=True, agent=""):
    return _DEFAULT.batch(pane, groups, generate=generate, agent=agent)
