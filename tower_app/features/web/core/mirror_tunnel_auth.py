"""mirror_tunnel_auth.py — 公网隧道（cloudflared quick tunnel）请求的令牌鉴权。
公网请求 = 带 Cf-Ray / Cf-Connecting-Ip 头，或 Host 为 *.trycloudflare.com（满足其一）；这类请求必须带有效令牌
（cookie tower_t 或 Authorization: Bearer），否则调用方一律回 404。其余请求（Tailscale/局域网/127.0.0.1）不受影响。
令牌存 .local/tunnel-token（600，gitignore），文件缺失/为空时公网请求一律拒绝；失败限流按 Cf-Connecting-Ip。
CLI: python3 -m tower_app.features.web.core.mirror_tunnel_auth init|rotate|path（都不打印令牌）；link [--next /路径] 打印登录入口链接（凭当前令牌，可随时 rotate 作废；仅此子命令含令牌）。"""
import hmac
import os
import secrets
import sys
import threading
import time
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import quote

import tower_app.features.web.core.mirror_hosts as mirror_hosts

COOKIE = "tower_t"
CF_HEADERS = ("cf-ray", "cf-connecting-ip", "tailscale-funnel-request")
FAILS, WINDOW, LOCK, MAX_KEYS = 5, 60, 60, 1000
_fails = {}   # key -> [失败时间戳...]
_locked = {}  # key -> 锁到的时间
_mu = threading.Lock()


def token_file():
    env = os.environ.get("TOWER_TUNNEL_TOKEN_FILE")
    if env:
        return Path(env)
    return Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0]) / ".local" / "tunnel-token"


def read_token():
    try:
        return token_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _write(tok):
    p = token_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    os.chmod(p, 0o600)


def ensure_token():
    return read_token() or rotate()


def rotate():
    tok = secrets.token_urlsafe(32)
    _write(tok)
    return tok


def verify(candidate):
    tok = read_token()
    return bool(tok) and hmac.compare_digest((candidate or "").encode(), tok.encode())


def _h(headers, name):
    """大小写不敏感取头；headers 可以是 http.server 的 Message 或普通 dict。"""
    v = headers.get(name)
    if v is not None:
        return v
    for k, val in headers.items():
        if k.lower() == name.lower():
            return val
    return None


def is_public_request(headers):
    if any(_h(headers, n) is not None for n in CF_HEADERS):
        return True
    return mirror_hosts.is_public_host(_h(headers, "Host"))


def extract_token(headers):
    auth = _h(headers, "Authorization") or ""
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    try:
        c = SimpleCookie(_h(headers, "Cookie") or "")
    except CookieError:
        return ""
    return c[COOKIE].value if COOKIE in c else ""


def reset_limits():
    with _mu:
        _fails.clear()
        _locked.clear()


def tracked():
    return len(_fails) + len(_locked)


def _cap(d):
    while len(d) > MAX_KEYS:
        d.pop(next(iter(d)))


def _key(headers):
    xff_parts = [p.strip() for p in (_h(headers, "X-Forwarded-For") or "").split(",") if p.strip()]
    return _h(headers, "Cf-Connecting-Ip") or (xff_parts[-1] if xff_parts else "") or "unknown"


def _is_locked(key, now):
    with _mu:
        if _locked.get(key, 0) > now:
            return True
        _locked.pop(key, None)
    return False


def _record_fail(key, now):
    with _mu:
        recent = [t for t in _fails.pop(key, []) if now - t < WINDOW] + [now]
        if len(recent) >= FAILS:
            _locked[key] = now + LOCK
        else:
            _fails[key] = recent
        _cap(_fails)
        _cap(_locked)


def closed(headers):
    """外网请求，而「外网连接」插件关着或不在：访客链接、手表接口这些不看令牌的口子也一起不放行。"""
    from tower_app.features.web.core import mirror_plugins
    return is_public_request(headers) and not mirror_plugins.ask("remote.allow_public", default=False, safe=True)


def gate(headers, now=None):
    """True = 放行。非公网请求直接放行；外网连接关着时公网一律拒绝；开着时要有效令牌且未被锁。
    无令牌请求一律拒绝但不计入防爆破失败（避免页面丢 Cookie 时并发静态资源把正常 IP 瞬间锁死）；仅带错令牌才计次锁定。"""
    if not is_public_request(headers):
        return True
    if closed(headers):
        return False
    now = time.time() if now is None else now
    key = _key(headers)
    if _is_locked(key, now):
        return False
    candidate = extract_token(headers)
    if not candidate:
        return False
    if verify(candidate):
        return True
    _record_fail(key, now)
    return False


def enter(headers, candidate, now=None):
    """/_t/enter 入口校验：与 gate 共用 IP 失败计数与锁定；外网连接关掉时公网入口一律拒绝。"""
    public = is_public_request(headers)
    if closed(headers):
        return False
    now = time.time() if now is None else now
    key = _key(headers) if public else "local"
    if _is_locked(key, now):
        return False
    if verify(candidate):
        return True
    _record_fail(key, now)
    return False


def safe_next(raw):
    """只认纯 ASCII 站内相对路径（拦控制字符/反斜杠/非 ASCII，防开放跳转与响应头编码异常）；其余回 '/'。"""
    if isinstance(raw, str) and raw.startswith("/") and not raw.startswith("//") and all(0x20 <= ord(c) < 0x7f and c != "\\" for c in raw):
        return raw
    return "/"


def set_cookie_header(token, is_public):
    return f"{COOKIE}={token}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax" + ("; Secure" if is_public else "")


def link(next_path="/"):
    """拼 <公网地址>/_t/enter?t=<令牌>[&next=..]；缺地址或令牌抛 ValueError（信息不含令牌）。"""
    from tower_app.features.web.core import mirror_plugins
    base = (mirror_plugins.ask("remote.public_base", True, default="", safe=True) or "").rstrip("/")
    if not base:
        raise ValueError("缺公网地址：.local/tunnel-url 为空且未配置固定公网域名")
    tok = read_token()
    if not tok:
        raise ValueError(f"缺令牌：先运行 init 生成（{token_file()}）")
    url = f"{base}/_t/enter?t={quote(tok, safe='')}"
    nxt = safe_next(next_path)
    return url + f"&next={quote(nxt, safe='')}" if nxt != "/" else url


def main(argv=None):
    args = argv if argv is not None else sys.argv[1:]
    cmd = args[:1]
    if cmd == ["link"]:
        nxt = args[args.index("--next") + 1] if "--next" in args[:-1] else "/"
        try:
            print(link(nxt))
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 1
    elif cmd == ["init"]:
        ensure_token()
        print(f"令牌文件 {token_file()}（权限 600）")
    elif cmd == ["rotate"]:
        rotate()
        print(f"已换令牌，旧令牌立即失效；文件 {token_file()}")
    elif cmd == ["path"]:
        print(token_file())
    else:
        print("用法: mirror_tunnel_auth init|rotate|path|link [--next /路径]", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
