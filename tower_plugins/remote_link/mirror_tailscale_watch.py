"""mirror_tailscale_watch.py — 常驻记录 Tailscale 连接方式，只记录不改任何设置，供事后查「为什么没直连」。
1) 每 15 秒看一次各设备是直连、走中继、空闲还是离线，变了才记一行；本机地址变化、状态读不到也记；
2) 设备正在用却走中继时，当场做一次诊断（到设备/路由器/国内/中继的延迟丢包、双方地址、负载），持续走中继则每 5 分钟一次；
3) 转存 Tailscale 自己的打洞与中继日志（系统不保留，过后查不到），连续重复的行折叠计数。
日志 .local/tailscale-watch.log，超 5MB 留一份 .1；同一次诊断用同一运行号。
launchd 调：python3 -m tower_app.features.web.core.mirror_tailscale_watch"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import tower_app.features.web.core.log_rotate as log_rotate
import tower_app.features.web.core.mirror_features as mirror_features

LOG_NAME = "tailscale-watch.log"
LOG_MAX = 5 * 1024 * 1024
POLL = 15
DIAG_EVERY = 300
HEARTBEAT = 600
STREAM_RETRY = 30
DOMESTIC = "223.5.5.5"
KEEP_RE = re.compile(r"magicsock|disco|derp|netcheck|link ?change|rebind|portmap", re.IGNORECASE)
SECRET_RE = re.compile(r"(tskey-|privkey:)[^\s\"',]+", re.IGNORECASE)
_lock = threading.Lock()
_write_failed = False


def log(run_id, event, **fields):
    global _write_failed
    path = log_rotate.log_dir() / LOG_NAME
    body = " ".join(f"{k}={v}" for k, v in fields.items())
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{run_id}] {event} {body}".rstrip() + "\n"
    line = SECRET_RE.sub(r"\1***", line)
    with _lock:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            log_rotate.rotate(path, LOG_MAX)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
            _write_failed = False
        except OSError as e:  # 不能拖垮记录器；错误输出没人轮转，恢复前只报一次
            if not _write_failed:
                print(f"写日志失败 {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            _write_failed = True


def _killpg(p, sig=signal.SIGTERM):
    """按进程组停：tailscale 命令是壳脚本，只停外壳会留下真正干活的进程。"""
    try:
        os.killpg(p.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass  # 刚好自己退了（macOS 对只剩僵尸的组报 PermissionError）


def _exec(args, timeout):
    """-> (stdout, 退出码 / timeout / 异常名, stderr)；超时连同底层进程一起清掉，保留已有输出。"""
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
    except OSError as e:
        return "", type(e).__name__, str(e)
    try:
        out, err = p.communicate(timeout=timeout)
        return out, p.returncode, err
    except subprocess.TimeoutExpired:
        _killpg(p)
    try:
        out, err = p.communicate(timeout=3)
    except subprocess.TimeoutExpired:  # 不理会 SIGTERM 的强制结束
        _killpg(p, signal.SIGKILL)
        out, err = p.communicate()
    return out, "timeout", err


def cmd(run_id, args, timeout):
    """跑外部命令返回 stdout；失败记命令、退出码和 stderr 首行。"""
    out, rc, err = _exec(args, timeout)
    if rc != 0:
        log(run_id, "cmd_fail", cmd=" ".join(args), rc=rc, err=((err or "").strip().splitlines() or ["-"])[0][:200])
    return out


def cmd_json(run_id, args, timeout):
    out = cmd(run_id, args, timeout)
    try:
        return json.loads(out) if out else None
    except ValueError as e:
        log(run_id, "bad_json", cmd=" ".join(args), err=e)
        return None


def read_status(run_id):
    return cmd_json(run_id, ["tailscale", "status", "--json"], 10)


def peers(status):
    """-> {设备名: {path, addr, ip, relay, seen, handshake}}；path 为 direct / relay:<地区> / peer-relay / idle / offline。"""
    found = {}
    for p in (status.get("Peer") or {}).values():
        name = (p.get("DNSName") or p.get("HostName") or "?").split(".")[0]
        if not p.get("Online"):
            path = "offline"
        elif not p.get("Active"):
            path = "idle"
        elif p.get("CurAddr"):
            path = "direct"
        else:
            path = "peer-relay" if p.get("PeerRelay") else f"relay:{p.get('Relay') or '?'}"
        found[name] = {"path": path, "addr": p.get("CurAddr") or "-", "ip": (p.get("TailscaleIPs") or ["-"])[0],
                       "relay": p.get("Relay") or "", "seen": p.get("LastSeen") or "-", "handshake": p.get("LastHandshake") or "-"}
    return found


def ping_summary(out):
    loss = re.search(r"([\d.]+)% packet loss", out)
    rtt = re.search(r"= [\d.]+/([\d.]+)/([\d.]+)", out)
    if not loss:
        return "无结果"
    return f"loss={loss.group(1)}%" + (f" avg={rtt.group(1)}ms max={rtt.group(2)}ms" if rtt else "")


def _ping(run_id, target, host):
    if not host:
        return log(run_id, "diag_ping", target=target, result="没有地址")
    out = cmd(run_id, ["ping", "-c", "20", "-i", "0.25", host], 12)
    log(run_id, "diag_ping", target=target, host=host, result=ping_summary(out))


def _gateway(run_id):
    m = re.search(r"gateway: (\S+)", cmd(run_id, ["route", "-n", "get", "default"], 5))
    _ping(run_id, "router", m and m.group(1))


def _relay(run_id, code):
    regions = ((cmd_json(run_id, ["tailscale", "debug", "derp-map"], 10) or {}).get("Regions") or {}).values()
    hosts = [n.get("IPv4") for r in regions if r.get("RegionCode") == code for n in r.get("Nodes") or []]
    _ping(run_id, f"relay-{code}", hosts[0] if hosts else None)


def _peer(run_id, ip):
    out = cmd(run_id, ["tailscale", "ping", "-c", "5", "--timeout", "3s", ip], 20)
    log(run_id, "diag_tsping", result=" | ".join(out.split("\n")).strip(" |") or "无结果")


def _endpoints(run_id, name):
    """只取该设备上报的地址；整份 netmap 含密钥，绝不落日志。"""
    data = cmd_json(run_id, ["tailscale", "debug", "netmap"], 10) or {}
    hit = [p for p in data.get("Peers") or [] if (p.get("Name") or "").split(".")[0] == name]
    log(run_id, "diag_endpoints", peer=name, endpoints=",".join((hit[0].get("Endpoints") or []) if hit else []) or "-")


def _netcheck(run_id):
    d = cmd_json(run_id, ["tailscale", "netcheck", "--format", "json"], 20) or {}
    keys = ("UDP", "IPv4", "IPv6", "MappingVariesByDestIP", "PreferredDERP", "GlobalV4", "GlobalV6")
    log(run_id, "diag_netcheck", **{k: d.get(k) for k in keys})


def diagnose(run_id, name, peer):
    log(run_id, "diag_start", peer=name, load="/".join(f"{x:.1f}" for x in os.getloadavg()))
    jobs = ((_peer, peer["ip"]), (_gateway,), (_ping, "domestic", DOMESTIC), (_relay, peer["relay"]),
            (_endpoints, name), (_netcheck,))
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = [(j[0].__name__, pool.submit(j[0], run_id, *j[1:])) for j in jobs]
    for job, f in futures:
        if f.exception():
            log(run_id, "diag_error", job=job, err=repr(f.exception()))
    log(run_id, "diag_done", peer=name)


class Watch:
    def __init__(self):
        self.paths, self.diag_at = {}, {}
        self.addrs = self.ok = self.beat_at = None
        self.n = 0

    def step(self, now):
        self.n += 1
        run_id = f"ts-{int(time.time())}-{self.n}"
        st = read_status(run_id) if self.ok is not False else self._quiet_status()
        if (st is not None) != self.ok:
            self.ok = st is not None
            log(run_id, "status_ok" if self.ok else "status_fail", backend=(st or {}).get("BackendState", "-"))
        if st is None:
            return
        self._self_addrs(run_id, st)
        now_peers = peers(st)
        for name, p in now_peers.items():
            old = self.paths.get(name, "-")
            if p["path"] != old:
                log(run_id, "path", peer=name, **{"from": old, "to": p["path"]}, addr=p["addr"], seen=p["seen"], handshake=p["handshake"])
                self.paths[name] = p["path"]
            if p["path"].startswith("relay:") and now - self.diag_at.get(name, now - DIAG_EVERY) >= DIAG_EVERY:
                self.diag_at[name] = now
                diagnose(run_id, name, p)
        if self.beat_at is None or now - self.beat_at >= HEARTBEAT:
            self.beat_at = now
            log(run_id, "alive", peers=",".join(f"{n}:{p['path']}" for n, p in now_peers.items()) or "-")

    @staticmethod
    def _quiet_status():
        """已记过一次读不到状态：恢复前不再每 15 秒刷一行失败。"""
        out, rc, _ = _exec(["tailscale", "status", "--json"], 10)
        try:
            return json.loads(out) if rc == 0 else None
        except ValueError:
            return None

    def _self_addrs(self, run_id, st):
        me = st.get("Self") or {}
        addrs = sorted({a.rsplit(":", 1)[0] for a in me.get("Addrs") or []})
        if addrs != self.addrs:
            self.addrs = addrs
            log(run_id, "self_addrs", relay=me.get("Relay") or "-", addrs=",".join(addrs) or "-")


def pump(lines, run_id):
    """转存 Tailscale 自身的连接日志；连续相同的行只记首行，换行时补一条重复次数。"""
    last, repeat = None, 0
    for raw in lines:
        line = raw.strip()
        if not KEEP_RE.search(line):
            continue
        if line == last:
            repeat += 1
            continue
        if repeat:
            log(run_id, "tslog_repeat", repeat=repeat)
        last, repeat = line, 0
        log(run_id, "tslog", line=line[:400])
    if repeat:
        log(run_id, "tslog_repeat", repeat=repeat)


def kill_stream(holder):
    p = holder.get("proc")
    if p and p.poll() is None:
        _killpg(p)


def stream(stop, holder):
    n = 0
    while not stop.is_set():
        n += 1
        run_id = f"tslog-{int(time.time())}-{n}"
        try:
            p = holder["proc"] = subprocess.Popen(["tailscale", "debug", "daemon-logs"], stdout=subprocess.PIPE,
                                                  stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1,
                                                  start_new_session=True)
            log(run_id, "stream_start", pid=p.pid)
            if stop.is_set():
                kill_stream(holder)
            with p.stdout:
                pump(p.stdout, run_id)
            log(run_id, "stream_exit", rc=p.wait())
        except OSError as e:
            log(run_id, "stream_fail", err=repr(e))
            if holder.get("proc"):
                kill_stream(holder)
                holder["proc"].wait()
        stop.wait(STREAM_RETRY)


def main():
    stop, holder = threading.Event(), {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    log("main", "start", pid=os.getpid())
    t = threading.Thread(target=stream, args=(stop, holder), daemon=True)
    t.start()
    w = Watch()
    try:
        while not stop.is_set() and mirror_features.enabled("remote_link"):
            w.step(time.monotonic())
            stop.wait(POLL)
    finally:
        stop.set()
        kill_stream(holder)
        t.join(5)
        log("main", "stop", pid=os.getpid())
    return 0


if __name__ == "__main__":
    sys.exit(main())
