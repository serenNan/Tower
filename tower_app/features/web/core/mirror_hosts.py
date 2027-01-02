"""mirror_hosts.py — 镜像服务的 Host 白名单：绑定的内网 IP、Bonjour 名 <LocalHostName>.local、Tailscale MagicDNS 名，绑了 127.0.0.1 再加 localhost，一律带端口、小写。
App/手机用 .local 名连时 IP 换了也不用改地址；取不到的名字直接跳过。
自定义公网域名（如 Cloudflare 命名隧道）从 TOWER_PUBLIC_HOSTS 环境变量或 .local/tunnel-custom-host 读取，不写死进仓库。"""
import os
import re
from pathlib import Path


def _custom_host_file():
    env = os.environ.get("TOWER_PUBLIC_HOSTS_FILE")
    if env:
        return Path(env)
    return Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0]) / ".local" / "tunnel-custom-host"


def parse_public_hosts(raw):
    """解析自定义公网域名列表（保序去重、小写、不含端口；忽略 # 注释、空项与带 scheme/路径的非法项）。"""
    out = []
    for line in (raw or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        for token in re.split(r"[\s,]+", line):
            h = token.strip().lower()
            if not h or "://" in h or "/" in h:
                continue
            if ":" in h:
                h = h.split(":", 1)[0]
            if h and h not in out:
                out.append(h)
    return out


def custom_public_hosts(host_file=None):
    """读取本机配置的自定义公网域名集合（小写、不含端口）。"""
    env = os.environ.get("TOWER_PUBLIC_HOSTS")
    if env is not None:
        raw = env
    else:
        try:
            raw = (Path(host_file) if host_file else _custom_host_file()).read_text(encoding="utf-8")
        except OSError:
            raw = ""
    return set(parse_public_hosts(raw))


def allowed(ips, port, local_name="", ts_name=""):
    """-> {'ip:port', 'name.local:port', 'ts名:port'}；local_name / ts_name 为空就不加。"""
    hosts = {f"{ip}:{port}" for ip in ips} | ({f"localhost:{port}"} if "127.0.0.1" in ips else set())
    if local_name.strip():
        hosts.add(f"{local_name.strip()}.local:{port}".lower())
    if ts_name:
        hosts.add(f"{ts_name}:{port}".lower())
    return hosts


PUBLIC_HOST = re.compile(
    r"^(?:[a-z0-9-]+\.trycloudflare\.com(:\d+)?|[a-z0-9-]+\.[a-z0-9-]+\.ts\.net(:443)?)$"
)


def is_public_host(host):
    h = (host or "").strip().lower()
    if not h:
        return False
    if PUBLIC_HOST.match(h):
        return True
    bare = h[:-4] if h.endswith(":443") else h
    return ":" not in bare and bare in custom_public_hosts()


def host_ok(host, hosts):
    """Host 在白名单内，或是 *.trycloudflare.com / Tailscale Funnel / 本机配置的自定义公网域名。"""
    host = (host or "").lower()
    return host in hosts or is_public_host(host)


def origin_ok(origin, host, hosts):
    """POST Origin：沿用 http://<白名单 Host>；https:// 只认「请求 Host 本身就是公网隧道域名」。"""
    origin = (origin or "").lower()
    return origin in {"http://" + x for x in hosts} or (is_public_host(host) and origin == "https://" + host.strip().lower())
