"""mirror_tunnel_watch.py — 常驻跑 cloudflared quick tunnel，盯日志里的 trycloudflare 地址并做健康巡检与自愈：
1) 地址变了（或首次出现）写 .local/tunnel-url 并经 Bark 推给用户（推送失败不拖垮隧道）；
2) 日志命中致命隧道错误（如 Unauthorized: Tunnel not found）或外网探测连续失败时自动重启 cloudflared；
3) 连续失败达到阈值时经 Bark 告警一次（带当前 tunnel-url 与实际探测结果，冷却内不刷屏）。
Bark key 与 tunnel-token 均由对应模块内部读取，这里不打印不写日志。
入口见 skills/central-hub/scripts/tunnel_watch.py（launchd 调它）。"""
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import tower_app.features.web.core.mirror_hosts as mirror_hosts
import tower_app.features.web.core.mirror_tunnel_auth as tunnel_auth

URL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com(?![A-Za-z0-9.-])")
FATAL_PATTERNS = (
    re.compile(r"Unauthorized:\s*Tunnel not found", re.IGNORECASE),
    re.compile(r"Register tunnel error from server side.*Tunnel not found", re.IGNORECASE),
)
REGISTERED_RE = re.compile(r"Registered tunnel connection", re.IGNORECASE)
TUNNEL_DOWN_DETAILS = frozenset({
    "HTTP 530",
    "HTTP 502",
    "HTTP 503",
    "HTTP 521",
    "HTTP 522",
    "HTTP 524",
    "startup_timeout_no_url",
})
CLOUDFLARED = "/opt/homebrew/bin/cloudflared"

FATAL_LOG_THRESHOLD = 2
PROBE_INTERVAL = 60
PROBE_TIMEOUT = 10
PROBE_FAIL_THRESHOLD = 3
STARTUP_GRACE = 30
URL_WAIT_TIMEOUT = 60
ALERT_COOLDOWN = 1800
RESTART_BACKOFF = 3
WATCH_LOG_MAX = 5 * 1024 * 1024


def repo_local():
    return Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0]) / ".local"


def parse_url(line):
    found = [m.group(0) for m in URL_RE.finditer(line)]
    return found[-1] if found else None


def is_fatal_log(line):
    """日志行是否表明 Cloudflare 侧已销毁/拒绝该 quick tunnel（进程不会自退，必须重启）。"""
    return any(p.search(line or "") for p in FATAL_PATTERNS)


def is_tunnel_down_detail(detail):
    """探测失败原因是否明确来自 Cloudflare 边缘的隧道故障（而非本机出站网络/代理 TLS 抖动）。
    本机出站 URLError/SSLError/TimeoutError 等绝不能触发杀隧道换域名，否则会误杀完好隧道并狂推换地址。"""
    return (detail or "").strip() in TUNNEL_DOWN_DETAILS


def named_tunnel_config(local=None):
    """命名隧道配置路径（优先 TOWER_TUNNEL_CONFIG，否则 <local>/cloudflared-named.yml）；不存在返回 None。"""
    env = os.environ.get("TOWER_TUNNEL_CONFIG")
    if env is not None:
        p = Path(env) if env.strip() else None
    else:
        p = (Path(local) if local else repo_local()) / "cloudflared-named.yml"
    return p if (p and p.is_file()) else None


def named_tunnel_url(local=None):
    """命名隧道对应的固定公网地址（https://<第一个自定义公网域名>）；未配置返回空串。"""
    env_hosts = os.environ.get("TOWER_PUBLIC_HOSTS")
    if env_hosts is not None:
        raw = env_hosts
    else:
        try:
            raw = ((Path(local) if local else repo_local()) / "tunnel-custom-host").read_text(encoding="utf-8")
        except OSError:
            raw = ""
    hosts = mirror_hosts.parse_public_hosts(raw)
    return f"https://{hosts[0]}" if hosts else ""


def cloudflared_cmd(port, config_file=None):
    if config_file:
        return [CLOUDFLARED, "tunnel", "--config", str(config_file), "run"]
    return [CLOUDFLARED, "tunnel", "--url", f"http://127.0.0.1:{port}", "--protocol", "http2"]


def _default_notify(title, text):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills" / "central-hub" / "scripts"))
    import tg_bark
    tg_bark.notify(title, text, 'tunnel')


def _watch_log(log_file, run_id, msg):
    """写一行状态日志到 .local/tunnel-watch.log（超 5MB 轮转一份 .1）；绝不写令牌/密钥。"""
    p = Path(log_file)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists() and p.stat().st_size > WATCH_LOG_MAX:
            p.replace(p.with_suffix(p.suffix + ".1"))
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{ts} [{run_id}] {msg}\n")
    except OSError:
        pass


def update(url, state_file, notify=None):
    """-> 地址是否变了。变了先落记录再推送；推送失败不影响记录，也不抛。"""
    state_file = Path(state_file)
    try:
        old = state_file.read_text(encoding="utf-8").strip()
    except OSError:
        old = ""
    if url == old:
        return False
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(url + "\n", encoding="utf-8")
    try:
        (notify or _default_notify)("看板公网地址已更新", f"新地址 {url}（App 设置页改地址，令牌不变）")
    except Exception as e:  # noqa: BLE001 推送失败不能拖垮隧道
        print(f"[tunnel] Bark 推送失败: {type(e).__name__}", file=sys.stderr, flush=True)
    return True


def alert_down(url, detail, notify=None):
    """隧道连续失败告警：带当前 tunnel-url 与实际探测结果；推送失败不抛。"""
    shown = url or "(无)"
    try:
        (notify or _default_notify)(
            "看板公网隧道不可达",
            f"地址 {shown} 连续探测失败（{detail}），已触发自动重启；如仍连不上请检查网络或改用 Tailscale",
        )
    except Exception as e:  # noqa: BLE001 推送失败不能拖垮隧道
        print(f"[tunnel] Bark 告警失败: {type(e).__name__}", file=sys.stderr, flush=True)


def probe_url(url, token=None, timeout=PROBE_TIMEOUT, opener=None):
    """端到端探测公网隧道 GET /manifest.webmanifest。返回 (ok, detail)。"""
    if not url:
        return False, "no_url"
    tok = tunnel_auth.read_token() if token is None else token
    if not tok:
        return False, "missing_token"
    headers = {"User-Agent": "TowerTunnelWatch/1", "Authorization": f"Bearer {tok}"}
    req = urllib.request.Request(url.rstrip("/") + "/manifest.webmanifest", headers=headers)
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return (200 <= status < 300), f"HTTP {status}"
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        return False, f"HTTP {code}"
    except Exception as e:  # noqa: BLE001 网络超时/DNS/TLS 错误均算不可达
        return False, f"{type(e).__name__}: {e}"


def probe_local(port, timeout=3, opener=None):
    """探测本机源站 127.0.0.1:<port>/manifest.webmanifest；区分源站故障与公网隧道故障。"""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/manifest.webmanifest", headers={"User-Agent": "TowerTunnelWatch/1"})
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=timeout) as resp:
            return (200 <= getattr(resp, "status", 200) < 300), f"HTTP {getattr(resp, 'status', 200)}"
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        return False, f"HTTP {code}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


class TunnelHealth:
    """隧道探测与退出状态机：连续失败达阈值触发重启与告警（冷却期内不重复刷屏）。"""

    def __init__(self, fail_threshold=PROBE_FAIL_THRESHOLD, alert_cooldown=ALERT_COOLDOWN):
        self.fail_threshold = fail_threshold
        self.alert_cooldown = alert_cooldown
        self.current_url = ""
        self.consecutive_fails = 0
        self.consecutive_exits = 0
        self.last_alert_at = None
        self.last_detail = ""

    def set_url(self, url):
        self.current_url = url
        self.consecutive_fails = 0

    def _may_alert(self, now):
        if self.last_alert_at is None or (now - self.last_alert_at) >= self.alert_cooldown:
            self.last_alert_at = now
            return True
        return False

    def record_probe(self, ok, detail, now=None):
        now = time.monotonic() if now is None else now
        self.last_detail = detail
        if ok:
            self.consecutive_fails = 0
            self.consecutive_exits = 0
            self.last_alert_at = None
            return {"restart": False, "alert": False, "fails": 0, "detail": detail}
        self.consecutive_fails += 1
        fails = self.consecutive_fails
        should_restart = fails >= self.fail_threshold
        should_alert = should_restart and self._may_alert(now)
        if should_restart:
            self.consecutive_fails = 0
        return {"restart": should_restart, "alert": should_alert, "fails": fails, "detail": detail}

    def record_exit(self, reason, rc, now=None):
        """子进程异常退出或命中致命日志时的连续失败计数：达阈值发告警并拉长退避，避免静默空转。"""
        now = time.monotonic() if now is None else now
        self.consecutive_exits += 1
        detail = f"exit({reason}, rc={rc})"
        self.last_detail = detail
        should_alert = self.consecutive_exits >= self.fail_threshold and self._may_alert(now)
        backoff = min(30, RESTART_BACKOFF * (2 ** min(self.consecutive_exits - 1, 4)))
        return {"alert": should_alert, "exits": self.consecutive_exits, "detail": detail, "backoff": backoff}


def pump(lines, state_file, log_file, notify=None, on_url=None, on_fatal=None,
         fatal_threshold=FATAL_LOG_THRESHOLD):
    """逐行落日志、检测新地址与致命错误。返回 'fatal_log' 或 'eof'。"""
    fatal_hits = 0
    with open(log_file, "a", encoding="utf-8") as log:
        for line in lines:
            log.write(line)
            log.flush()
            url = parse_url(line)
            if url:
                fatal_hits = 0
                update(url, state_file, notify)
                if on_url:
                    on_url(url)
                continue
            if REGISTERED_RE.search(line):
                fatal_hits = 0
                continue
            if is_fatal_log(line):
                fatal_hits += 1
                if fatal_hits >= fatal_threshold:
                    if on_fatal:
                        on_fatal(line.strip())
                    return "fatal_log"
    return "eof"


def _terminate(proc, timeout=5):
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=timeout)
    except OSError:
        pass


def run(port=8792, probe_interval=PROBE_INTERVAL, notify=None, probe_fn=None, local_probe_fn=None, enabled=lambda: True, check_every=5):
    """常驻监督 cloudflared：子进程退出、日志致命错误、或外网探测连续失败均自动重启并必要时告警。"""
    local = repo_local()
    local.mkdir(parents=True, exist_ok=True)
    state_file = local / "tunnel-url"
    cf_log = local / "cloudflared.log"
    watch_log = local / "tunnel-watch.log"
    probe = probe_fn or probe_url
    local_probe = local_probe_fn or (lambda: probe_local(port))

    stop = threading.Event()
    health = TunnelHealth()
    lock = threading.Lock()
    ctx = {"proc": None, "started_at": 0.0, "url": "", "run_id": "init", "url_at": 0.0}

    def _handle_signal(signum, _frame):
        # 信号处理器在主线程触发：绝不获取 lock 或阻塞 wait，避免主线程持锁时自锁死锁
        stop.set()
        p = ctx.get("proc")
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, _handle_signal)

    def _probe_loop():
        while not stop.wait(probe_interval):
            with lock:
                p = ctx["proc"]
                started = ctx["started_at"]
                url = ctx["url"]
                url_at = ctx["url_at"]
                run_id = ctx["run_id"]
            if p is None or p.poll() is not None:
                continue
            now = time.monotonic()
            if not url:
                if now - started < URL_WAIT_TIMEOUT:
                    continue
                ok, detail = False, "startup_timeout_no_url"
            else:
                if now - url_at < STARTUP_GRACE:
                    continue
                ok, detail = probe(url)
            if not ok and not is_tunnel_down_detail(detail):
                _watch_log(watch_log, run_id, f"probe skipped (non-tunnel error) url={url or '-'} detail={detail}")
                continue
            with lock:
                res = health.record_probe(ok, detail, now=now)
            _watch_log(watch_log, run_id, f"probe ok={ok} fails={res['fails']} url={url or '-'} detail={detail}")
            should_restart = res["restart"]
            alert_detail = detail
            if should_restart:
                if detail == "missing_token":
                    should_restart = False
                elif url:
                    loc_ok, loc_detail = local_probe()
                    if not loc_ok:
                        should_restart = False
                        alert_detail = f"origin_down({loc_detail}); tunnel={detail}"
                        _watch_log(watch_log, run_id, f"skip restart: local origin down {loc_detail}")
            if res["alert"]:
                alert_down(url, alert_detail, notify)
                _watch_log(watch_log, run_id, f"alert sent url={url or '-'} detail={alert_detail}")
            if should_restart:
                _watch_log(watch_log, run_id, f"probe triggered restart pid={p.pid} detail={detail}")
                _terminate(p)

    threading.Thread(target=_probe_loop, daemon=True).start()

    def _switch_loop():
        while not stop.wait(check_every):
            if not enabled():  # 插件被关掉：停隧道收工，外面的转接接着等它再打开
                _watch_log(watch_log, ctx["run_id"], "switched off, stopping tunnel")
                stop.set()
                p = ctx["proc"]
                if p is not None:
                    _terminate(p)

    threading.Thread(target=_switch_loop, daemon=True).start()

    attempt = 0
    cfg = named_tunnel_config(local)
    fixed_url = named_tunnel_url(local) if cfg else ""
    cmd = cloudflared_cmd(port, config_file=cfg)
    while not stop.is_set():
        attempt += 1
        run_id = f"tw-{int(time.time())}-{attempt}"
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        now = time.monotonic()
        with lock:
            ctx.update({"proc": p, "started_at": now, "url": fixed_url, "url_at": now if fixed_url else 0.0, "run_id": run_id})
            if fixed_url:
                health.set_url(fixed_url)
        _watch_log(watch_log, run_id, f"start pid={p.pid} mode={'named' if cfg else 'quick'} cmd={' '.join(cmd)}")
        if fixed_url:
            update(fixed_url, state_file, notify)

        def _on_url(u):
            with lock:
                ctx["url"] = u
                ctx["url_at"] = time.monotonic()
                health.set_url(u)
            _watch_log(watch_log, run_id, f"url updated {u}")

        def _on_fatal(line):
            _watch_log(watch_log, run_id, f"fatal log detected pid={p.pid} line={line[:160]}")

        reason = "eof"
        try:
            reason = pump(p.stdout, state_file, cf_log, notify=notify, on_url=_on_url, on_fatal=_on_fatal)
        finally:
            _terminate(p)
            if hasattr(p.stdout, "close"):
                try:
                    p.stdout.close()
                except OSError:
                    pass
            rc = p.wait()
        _watch_log(watch_log, run_id, f"exit pid={p.pid} rc={rc} reason={reason}")
        if stop.is_set():
            return 0
        with lock:
            ex = health.record_exit(reason, rc)
            cur_url = ctx["url"]
        if ex["alert"]:
            cur_url = cur_url or (state_file.read_text(encoding="utf-8").strip() if state_file.exists() else "")
            alert_down(cur_url, ex["detail"], notify)
            _watch_log(watch_log, run_id, f"alert sent on exit url={cur_url or '-'} detail={ex['detail']}")
        stop.wait(ex["backoff"])
    return 0
