"""explain.py — 人话版改动解读（GET /git-explain）：只读提取当前工作区或单次提交的精简 diff，
调用核心「设置 → 小模型」翻译成业务负责人一眼能看懂的「规则变化（改前→改后）+ 隐患/边界」，按 diff 指纹缓存。"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import OrderedDict
from pathlib import Path

from tower_app.features.web.core import small_model
from tower_plugins.git_changes import mirror_git_changes_api as gitchg_api
from tower_plugins.git_changes import mirror_git_run as git_run

ROOT = Path(__file__).resolve().parents[2]
DIFF_CHAR_LIMIT = 18000
TIMEOUT_S = 40
CACHE_MAX = 40
LOG_MAX_BYTES = 512 * 1024
_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_CACHE = OrderedDict()
_CACHE_LOCK = threading.Lock()

SYSTEM_PROMPT = """你是一位帮业务负责人把关代码改动的资深技术顾问。
对方不看代码细节，只关心「这次到底改了什么业务规则/产品行为、合不合理、有没有漏掉边界风险」。
请根据提供的 Git 改动，只输出一个合法 JSON 对象（不要任何多余说明或围栏），结构如下：
{
  "summary": "25字以内一句话概括核心改动以及是否越界",
  "changes": [
    {"title": "规则或功能名称（≤14字）", "before": "原来是怎样（大白话，≤45字）", "after": "现在改成怎样（大白话，≤45字）"}
  ],
  "risks": [
    {"level": "warn 或 info", "title": "风险或边界点（≤14字）", "detail": "具体可能影响什么场景或建议核对什么（大白话，≤60字）"}
  ]
}
严格要求：
1. 全程用不写代码的同事能听懂的大白话，禁止堆砌文件名、函数名、变量名或代码术语。
2. changes 列 1~5 条最关键的规则/行为变化；没有明显业务变化就如实写「仅内部整理或测试」。
3. risks 列 1~4 条真正值得留意的边界、旧数据兼容、异常输入或越界风险；确实很稳就给 1 条 level 为 info 的说明。"""


def _log_path():
    raw = os.getenv("TOWER_GIT_EXPLAIN_LOG", "").strip()
    return Path(raw) if raw else ROOT / ".local/git-explain.log"


def _log(run_id, step, detail=""):
    """只记运行号、步骤、耗时和字数，绝不写密钥或代码原文。"""
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            path.write_bytes(path.read_bytes()[-LOG_MAX_BYTES // 2:])
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{ts} | run={run_id} | step={step}" + (f" | {detail}" if detail else "") + "\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def _resolve_provider():
    sm = small_model.resolve()
    if sm and sm.get("url") and sm.get("model"):
        return sm["url"], sm["model"], sm.get("key") or ""
    return None


def _collect_diff(cwd, sha=""):
    """只读收集当前工作区或单次提交的精简 diff -> (diff_text, truncated)。"""
    if sha:
        raw = git_run._out(cwd, "show", "--stat", "--patch", "--no-color", "-U2", sha)
    else:
        parts = []
        has_head = git_run._probe(cwd, "rev-parse", "--verify", "HEAD")
        if has_head:
            patch = git_run._out(cwd, "diff", "HEAD", "--stat", "--patch", "--no-color", "-U2")
            if patch.strip():
                parts.append(patch)
        else:
            for args in (("diff", "--cached", "--stat", "--patch", "--no-color", "-U2"),
                         ("diff", "--stat", "--patch", "--no-color", "-U2")):
                p = git_run._out(cwd, *args)
                if p.strip():
                    parts.append(p)
        untracked = git_run._out(cwd, "ls-files", "--others", "--exclude-standard")
        new_files = [ln.strip() for ln in untracked.splitlines() if ln.strip()][:20]
        if new_files:
            parts.append("【新增未跟踪文件】\n" + "\n".join(new_files))
        raw = "\n\n".join(parts)
    raw = raw.strip()
    if len(raw) > DIFF_CHAR_LIMIT:
        return raw[:DIFF_CHAR_LIMIT] + "\n\n...(其余改动已截断)", True
    return raw, False


def parse_result(text):
    """把模型输出解析为规范的 {summary, changes, risks}；允许带 markdown 围栏或非严格格式优雅降级。"""
    s = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S | re.I)
    if m:
        s = m.group(1)
    elif "{" in s and "}" in s:
        s = s[s.find("{"):s.rfind("}") + 1]
    data = None
    try:
        parsed = json.loads(s)
        if isinstance(parsed, dict):
            data = parsed
    except ValueError:
        data = None
    if not data:
        plain = re.sub(r"\s+", " ", str(text or "").strip())[:160]
        return {"summary": plain or "未能解析解读结果", "changes": [], "risks": []}
    summary = str(data.get("summary") or "").strip()[:120]
    changes = []
    for item in (data.get("changes") or [])[:6]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:40]
        before = str(item.get("before") or "").strip()[:120]
        after = str(item.get("after") or "").strip()[:120]
        if title or before or after:
            changes.append({"title": title or "规则调整", "before": before, "after": after})
    risks = []
    for item in (data.get("risks") or [])[:5]:
        if not isinstance(item, dict):
            continue
        lvl = str(item.get("level") or "warn").strip().lower()
        lvl = "info" if lvl == "info" else "warn"
        title = str(item.get("title") or "").strip()[:40]
        detail = str(item.get("detail") or "").strip()[:160]
        if title or detail:
            risks.append({"level": lvl, "title": title or "需留意", "detail": detail})
    return {"summary": summary or "已完成本次改动解读", "changes": changes, "risks": risks}


def _call_model(run_id, diff_text, sha=""):
    prov = _resolve_provider()
    if not prov:
        raise RuntimeError("还没配置解读用的小模型，请先到「设置 → 小模型」里配置")
    url, model, api_key = prov
    endpoint = url.rstrip("/") + ("" if url.rstrip("/").endswith("/chat/completions") else "/chat/completions")
    scope = f"单次提交 {sha[:7]}" if sha else "当前工作区未提交改动"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"请用人话解读以下【{scope}】：\n\n{diff_text}"},
    ]
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 1100,
        "thinking": {"type": "disabled"},
        "messages": messages,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(endpoint, json.dumps(body).encode("utf-8"), headers)
    opener = _DIRECT if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener()
    t0 = time.monotonic()
    with opener.open(req, timeout=TIMEOUT_S) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    dt_ms = int((time.monotonic() - t0) * 1000)
    choice = (data.get("choices") or [{}])[0]
    raw = ((choice.get("message") or {}).get("content") or "").strip()
    if not raw:
        raise RuntimeError("模型返回为空")
    _log(run_id, "ok", f"model={model} ms={dt_ms} out_len={len(raw)}")
    return parse_result(raw), model


def explain(pane_id, wt="", sha="", force=False):
    """-> (http_code, dict)。"""
    run_id = uuid.uuid4().hex[:8]
    if not isinstance(pane_id, str) or not pane_id.strip():
        return 400, {"ok": False, "error": "缺少会话标识"}
    sha = str(sha or "").strip()
    if sha and not _SHA_RE.fullmatch(sha):
        return 400, {"ok": False, "error": "提交号格式无效"}
    wt = str(wt or "").strip() or None
    wb = gitchg_api.worktree(pane_id, wt)
    cwd = (wb or {}).get("selected") or (wb or {}).get("cwd") or ""
    if not cwd or not os.path.isdir(cwd):
        return 404, {"ok": False, "error": "当前会话没有可读取的 Git 目录"}
    try:
        diff_text, truncated = _collect_diff(cwd, sha)
    except git_run.GitError as exc:
        _log(run_id, "git_err", f"err={type(exc).__name__}")
        return 502, {"ok": False, "error": f"读取改动失败：{exc.error}"}
    if not diff_text:
        return 200, {"ok": True, "empty": True, "summary": "当前没有可解读的改动。", "changes": [], "risks": []}
    fp = hashlib.sha1(diff_text.encode("utf-8", "replace")).hexdigest()[:16]
    cache_key = (os.path.realpath(cwd), sha or "worktree", fp)
    if not force:
        with _CACHE_LOCK:
            hit = _CACHE.get(cache_key)
            if hit:
                _CACHE.move_to_end(cache_key)
                _log(run_id, "cache_hit", f"diff_len={len(diff_text)}")
                return 200, {**hit, "cached": True}
    _log(run_id, "start", f"scope={'commit' if sha else 'worktree'} diff_len={len(diff_text)}")
    try:
        parsed, model = _call_model(run_id, diff_text, sha)
    except (urllib.error.URLError, TimeoutError, ValueError, RuntimeError, OSError) as exc:
        _log(run_id, "err", f"type={type(exc).__name__}")
        return 502, {"ok": False, "error": f"解读失败：{str(exc)[:100]}"}
    out = {
        "ok": True,
        "empty": False,
        "cached": False,
        "truncated": truncated,
        "model": model,
        **parsed,
    }
    with _CACHE_LOCK:
        _CACHE[cache_key] = out
        _CACHE.move_to_end(cache_key)
        while len(_CACHE) > CACHE_MAX:
            _CACHE.popitem(last=False)
    return 200, out


def get_explain(handler, path, _data=None):
    raw_path = getattr(handler, "path", "") or path
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(raw_path).query)
    pane = (qs.get("pane") or [""])[0]
    wt = (qs.get("wt") or [""])[0]
    sha = (qs.get("sha") or [""])[0]
    force = (qs.get("force") or [""])[0] in ("1", "true", "yes")
    code, res = explain(pane, wt=wt, sha=sha, force=force)
    return handler.reply(code, json.dumps(res, ensure_ascii=False), "application/json")
