#!/usr/bin/env python3
"""mirror_server.py — 会话对话页、讲解页目录 /docs 和阅读页 /docs/r?pane=|doc=&from= 的局域网镜像：讲解页只读；
POST /open 由本镜像直接处理（mirror_open：body 只许 pane/doc/folder/web 之一，严格校验后在 Mac 上开），/focus 在 Mac 上跳到该会话（mirror_remote.py）。
用法: mirror_server.py [--port 8792] [--bind en0]...   --bind 可多次：接口名 / tailscale / 字面内网 IP。
安全：地址只许内网/CGNAT（绝不 0.0.0.0、回环、公网）；Host 白名单；不要口令，同网段谁都能看（用户要直接打开）；文件白名单扩展名且不逃出栏目根。HTTP 明文，仅限可信局域网。
POST 只开 /focus /open、/annot（讲解页批注）、/pins（会话置顶，body 只含 pane+on）、/pins/order（置顶拖动排序，body 只含 order）和 /s/<pane>/{send 手机回复经 herdr agent prompt, choose 点确认框选项只发数字键, stop 发一个 esc, background 重新核对长命令提示后发 ctrl+b（只对 claude）, key 白名单键转发（esc up down shift+tab tab 1-9，只对 claude）, undo Esc 撤回（只在「在跑」，读屏对得上才 ctrl+u）, rewind 双击 Esc 的回退菜单（每步读屏复核，不开放 Restore code）, upload 手机附件落盘}，
层层设防：Host 白名单 -> Origin -> 页面内嵌的 CSRF token（由 .local/ipad-mirror.key 派生）-> body 限长（看板按钮 ≤1024 字节只含 pane/doc/folder/web 之一）-> 才转发；
看板页、/b/m、各公司进度（/c、/c/m）和对话页（GET /、/b/m、/s/...）的 CSP 放开 connect-src 'self'，其余页面一律 'none'；PUT/DELETE/PATCH/OPTIONS 仍 405。看门狗每 60 秒复查绑定地址，连续 3 次变了或取不到就原地 exec 自己重绑。
POST /sessions/new 新建 Claude/Codex/OpenCode 会话，沿用本服务入口防护，逻辑交 mirror_new_session。
POST /sessions/resume 恢复一条停放的线，同样的入口防护，逻辑交 mirror_parked。
GET/POST 的路径表见 mirror_route_table，处理方法分在 mirror_routes_get / mirror_routes_post / mirror_routes_s。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import argparse, errno, gzip, hashlib, hmac, ipaddress, json, os, re, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tower_app.features.web.core import fail_log
import tower_app.features.web.core.mirror_features as features
import tower_app.features.web.core.log_rotate as log_rotate
import tower_app.features.web.core.mirror_hosts as mirror_hosts
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_heavy_guard as heavy_guard
import tower_app.features.web.core.mirror_idle_sweep as idle_sweep
import tower_app.features.web.core.mirror_urgent_first as urgent_first
import tower_app.features.web.home.line_status as line_status
import tower_app.features.web.core.mirror_preview as mirror_preview
import tower_app.features.web.core.mirror_req as mirror_req
import tower_app.features.web.core.mirror_timing as timing
import tower_app.features.web.chat.mirror_model_catalog as mirror_model_catalog
import tower_app.features.notify.reminders.mirror_stuck_notify as stuck_notify
import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.core.mirror_ui_reload as reload_ui
import tower_app.features.web.core.ui_prefs as ui_prefs
import tower_app.features.web.core.side_embed as side_embed
import tower_app.features.web.core.page_assets as page_assets
import tower_app.features.web.core.mirror_ui_themes as ui_themes
import tower_app.features.web.core.mirror_route_table as routes
from tower_app.features.web.core.mirror_csp import CSP, CSP_BOARD, CSP_EMBED, CSP_TASK, TEXT  # noqa: F401
from tower_app.features.web.core.mirror_routes_get import GetRoutes
from tower_app.features.web.core.mirror_routes_post import PostRoutes
from tower_app.features.web.core.mirror_routes_s import SessRoutes
# 以下名字本文件不直接用，测试经 srv.X 打补丁/引用，别删
import tower_app.features.web.core.mirror_plugins as mirror_plugins
import tower_app.features.sessions.launch.mirror_new_session as new_session  # noqa: F401
import tower_app.features.sessions.launch.mirror_open as mirror_open  # noqa: F401
import tower_app.features.web.core.mirror_remote as remote
import tower_app.features.web.home.mirror_palette as mirror_palette
import tower_app.features.web.home.status_refresh as status_refresh
import tower_app.features.sessions.launch.mirror_open_workspace as open_ws
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.core.mirror_tunnel_auth as tunnel_auth
import tower_app.features.web.core.mirror_wait as wait  # noqa: F401
import tower_app.features.web.core.mirror_warm_state as warm_state
import tower_app.features.sessions.herdr_cli as pb  # noqa: F401


def _run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def check_ip(ip):
    """只放行内网 / CGNAT(100.64.0.0/10) 地址和 127.0.0.1（本机 Chrome 应用窗口用，localhost 算安全来源），其余（0.0.0.0、链路本地、公网）拒绝启动。"""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        raise SystemExit(f"拒绝绑定：{ip!r} 不是合法 IP")
    if ip == "127.0.0.1" or a in ipaddress.ip_network("100.64.0.0/10") or (a.is_private and not (a.is_loopback or a.is_unspecified or a.is_link_local)):
        return ip
    raise SystemExit(f"拒绝绑定：{ip} 不是内网地址")


def tailscale_running():
    """Tailscale 守护进程是否处于 Running 状态；stopped/未安装/查询超时返回 False，避免误绑旧 IP。"""
    raw = _run("tailscale", "status", "--json")
    if not raw:
        return False
    try:
        return json.loads(raw).get("BackendState") == "Running"
    except ValueError:
        return False


def resolve(bind):
    """--bind 值 -> IP 字符串；取不到或 Tailscale 未运行返回 None。"""
    if re.match(r"^\d+\.\d+\.\d+\.\d+$", bind):
        return bind
    if bind == "tailscale":
        if not tailscale_running():
            return None
        out = _run("tailscale", "ip", "-4")
    else:
        out = _run("ipconfig", "getifaddr", bind)
    return out.splitlines()[0].strip() if out else None


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # 默认 5：重启后多个页面同时重连会被系统丢掉、隔几秒才重试


def bind_servers(ips, port, hosts, server_cls=Server):
    """逐个绑定 IP；单个 bind 失败跳过不拖垮服务。返回 ([(ip, server), ...], bound_ips)，
    bound_ips 与 ips 等长：未解析或非 EADDRINUSE 失败（如 EADDRNOTAVAIL）记 None 供 watchdog 重绑，
    EADDRINUSE（端口被占）记原 ip 以免触发每 3 分钟无限 execv 循环。"""
    servers, bound = [], []
    for ip in ips:
        if not ip:
            bound.append(None)
            continue
        try:
            s = server_cls((ip, port), Handler)
        except OSError as e:  # 如 Tailscale 刚停旧 IP 还没撤，或端口冲突：跳过，不拖垮整个服务
            print(f"绑定失败跳过 {ip}:{port}: {e}", flush=True)
            bound.append(ip if e.errno == errno.EADDRINUSE else None)
            continue
        s.hosts = hosts
        servers.append((ip, s))
        bound.append(ip)
    return servers, bound


def ts_name():
    """本机 MagicDNS 名（如 mac.tailxxxx.ts.net），取不到返回空串。"""
    try:
        return json.loads(_run("tailscale", "status", "--json") or "{}").get("Self", {}).get("DNSName", "").rstrip(".").lower()
    except ValueError:
        return ""


def drifted(binds, old):
    """看门狗判据：任一地址与启动时不同（含取不到 <-> 取得到，如 tailscale 断开或重连）。"""
    return [resolve(b) for b in binds] != old


_malloc = None  # 启动时从环境里摘下来的内存设置，原地重启要带回去


def watchdog(binds, old, every=60, need=3):
    """连续 need 次（约 3 分钟）都不一样才算真变了，tailscale 偶尔查询超时不误判；
    变了就原地 exec 自己重绑，不靠 launchd（它省电时会推迟拉起后台服务）。"""
    bad = 0
    while True:
        time.sleep(every)
        bad = bad + 1 if drifted(binds, old) else 0
        if bad >= need:
            print(f"[mirror] 绑定地址变了 {old} -> {[resolve(b) for b in binds]}，原地重启重绑", file=sys.stderr, flush=True)
            os.execve(sys.executable, [sys.executable, *sys.argv], {**os.environ, **({"MallocLargeCache": _malloc} if _malloc else {})})


def read_key():
    p = Path(os.environ.get("TOWER_MIRROR_KEY_FILE") or docs.main_repo() / ".local" / "ipad-mirror.key")
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def csrf(key):
    return hmac.new(key.encode(), b"tower-ipad-mirror-csrf-v1", hashlib.sha256).hexdigest()


GZIP_TYPES = {"text/html", "application/json", "text/css", "application/javascript", "image/svg+xml"}


class Handler(mirror_req.Body, GetRoutes, PostRoutes, SessRoutes, BaseHTTPRequestHandler):
    hosts = set()  # 允许的 Host（小写）；server 对象上同名属性优先

    def send_response(self, code, message=None):
        self._responded = True
        return super().send_response(code, message)

    def reply(self, code, data, ctype="text/html; charset=utf-8", extra=(), csp=CSP, *, inject_ui=True):
        if self.command == "POST" and hasattr(self, "_t0"):
            # 动作已执行；客户端断连使响应头或正文写失败，也必须留下状态码。
            timing.post(urlsplit(self.path).path, code, time.monotonic() - self._t0, self.client_address[0])
        if code >= 400:
            fail_log.http(self.command, urlsplit(self.path).path, code, data)
        if inject_ui and code == 200 and ctype.split(";")[0] == "text/html":
            data = reload_ui.inject(data, urlsplit(self.path).path)
            if side_embed.on():
                data, csp = side_embed.wrap(data), side_embed.csp(csp)
            else:
                csrf = getattr(self, "_remind_csrf", "")
                for _, fn in mirror_plugins.ask_all("page.inject"):
                    if callable(fn):
                        try:
                            data = fn(data, csrf)
                        except Exception:  # noqa: BLE001 单个插件出错不拖累整页
                            fail_log.note("page.inject")
            data = ui_themes.inject_links(data, self.path, self.headers)
            data = page_assets.cut(data, urlsplit(self.path).path, getattr(self, "_remind_csrf", ""), page_assets.have(self.headers),
                                   page_assets.reloading(self.headers))
        data = data.encode() if isinstance(data, str) else data
        zip_ = "Content-Encoding" not in dict(extra) and len(data) > 1024 and ctype.split(";")[0] in GZIP_TYPES and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if zip_:  # 对话页 350KB、/docs 120KB，走 tailscale 到 iPad 光传输就要好几百毫秒；文本压缩后约 1/8
            data = gzip.compress(data, 4)
        self.send_response(code)
        hdr = {"Content-Type": ctype, "Content-Length": str(len(data)), **({"Content-Encoding": "gzip", "Vary": "Accept-Encoding"} if zip_ else {}), "Content-Security-Policy": csp,
               "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}
        if self.command == "GET" and code == 200 and ctype.split(";")[0] == "text/html" and urlsplit(self.path).path in ("/s", *mirror_plugins.WARM):
            hdr["Cache-Control"] = "private, max-age=5"  # HTML 短缓存；CSRF 随密钥固定，动态数据沿用各页刷新
        if code == 200 and self.command in ("GET", "HEAD") and not self.path.startswith(page_assets.PREFIX) and not self.path.startswith("/themes/"):  # 长期缓存的文件不能带进程版本号
            hdr[reload_ui.HEADER] = reload_ui.VERSION
            hdr[reload_ui.CSS_HEADER] = reload_ui.CSS_VERSION
            if reload_ui.notice.REV:
                hdr[reload_ui.REV_HEADER] = reload_ui.notice.REV
        hdr.update(extra)  # extra 同名的覆盖默认值（如图片的 Cache-Control）
        if code == 200 and self.command in ("GET", "HEAD") and not self.path.startswith(page_assets.PREFIX) and not self.path.startswith("/themes/"):
            csrf = getattr(self, "_remind_csrf", "")
            if csrf and "public" not in hdr.get("Cache-Control", "").lower():
                hdr[reload_ui.CSRF_HEADER] = csrf
                hdr[ui_prefs.HEADER] = str(ui_prefs.rev())  # 只给主人页：外观偏好变了，页面看到它就去取
        try:
            for k, v in hdr.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):  # 客户端中途断开属正常，别打堆栈（日志曾因此涨到 30MB）
            pass
        if self.command != "POST" and hasattr(self, "_t0"):
            timing.server(self.path, urlsplit(self.path).path, code, len(data), time.monotonic() - self._t0, self.client_address[0])

    def _enter(self, u):
        """公网点链接自动登录：令牌对就种 cookie 并 302；失败口径同 gate（404，共用 IP 锁）。日志/timing 只见 /_t/enter，不含 query。"""
        self.path = u.path  # 成功失败都脱敏，之后 reply/timing 只看到无 query 路径
        q = parse_qs(u.query)
        ts = q.get("t") or []
        t = ts[0] if len(ts) == 1 else ""
        if not tunnel_auth.enter(self.headers, t):
            return self.reply(404, "not found", TEXT)
        cookie = tunnel_auth.set_cookie_header(t, tunnel_auth.is_public_request(self.headers))
        return self.reply(302, "", extra=[("Set-Cookie", cookie), ("Location", tunnel_auth.safe_next((q.get("next") or ["/"])[0])),
                                          ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer")])

    def _open(self, method):
        """插件自己认凭证的地址（手表这类没有网页登录的设备）：只核主机名，其余交给插件。-> 是不是这类地址。"""
        one = mirror_plugins.OPEN.get((method, self.path))
        if not one or not mirror_plugins.on(one[0]) or not mirror_hosts.host_ok(self.headers.get("Host"), getattr(self.server, "hosts", self.hosts)):
            return False
        if mirror_preview.active():
            self.reply(403, "preview: 预览副本不开放设备入口", TEXT)
        else:
            self._plugin(method, self.path)
        return True

    def _public(self, method):
        """插件声明了 public 前缀的地址：只在路径命中该前缀、插件开着且主机名合法时交给它。
        出错绝不落回核心路由，也不影响隧道失败计数；客户端断开静静结束，其他错误未回包时回 500 并关连接。"""
        hit = mirror_plugins.public_route(method, urlsplit(self.path).path)
        if not hit or not mirror_plugins.on(hit[0]) or not mirror_hosts.host_ok(self.headers.get("Host"), getattr(self.server, "hosts", self.hosts)):
            return False
        if method == "POST" and mirror_preview.active():
            return False
        plugin, call = hit
        self._responded = False
        try:
            args = (self, self._deliver) if method == "POST" else (self,)
            mirror_plugins.run(plugin, call, *args)
        except (BrokenPipeError, ConnectionResetError):
            return True
        except Exception:  # noqa: BLE001 run 已记并脱敏
            self.close_connection = True
            if not getattr(self, "_responded", False):
                self.reply(500, f"「{plugin.name}」出错了", TEXT, inject_ui=False)
        return True

    def do_GET(self):
        self._t0 = time.monotonic()
        away = tunnel_auth.closed(self.headers)  # 外网连接关着：不看令牌的口子也不走，落到下面统一的 404
        if not away and self._open("GET"):
            return None
        if self.command == "GET" and urlsplit(self.path).path == "/_t/enter" and mirror_hosts.host_ok(self.headers.get("Host"), getattr(self.server, "hosts", self.hosts)):
            return self._enter(urlsplit(self.path))
        if not away and self._public("GET"):
            return None
        if not mirror_hosts.host_ok(self.headers.get("Host"), getattr(self.server, "hosts", self.hosts)) or not tunnel_auth.gate(self.headers):
            return self.reply(404, "not found", TEXT)  # 公网隧道请求无/错令牌也是这个 404
        key = read_key()
        if not key:
            return self.reply(503, "缺 .local/ipad-mirror.key（CSRF 密钥）", TEXT)
        u = urlsplit(self.path)
        if "k" in parse_qs(u.query):  # 不再要口令；旧书签带 ?k= 的去掉参数跳回原路径
            loc = u.path if u.path.startswith("/") and not u.path.startswith("//") else "/"  # 防 //外站 开放跳转
            return self.reply(302, "", extra=[("Location", loc)])
        if u.path.startswith("/session-file/"):
            from tower_app.features.web.chat import session_files
            return session_files.send(self, u.path, key)
        off = features.disabled()
        if off and routes.optional_get(u.path) in off:  # 模块被关：与未注册路径一样 404
            return self.reply(404, "not found", TEXT)
        self._remind_csrf = csrf(key)
        side_embed.mark(u.path, u.query)
        self.route(u.path, self._remind_csrf)

    do_HEAD = do_GET

    def route(self, path, tok):
        """GET 分发：路径表 routes.GET_EXACT 命中直接走，否则按 routes.get_name 的前缀/正则；tok 是 do_GET 算好的 CSRF token。"""
        return getattr(self, routes.GET_EXACT.get(path) or routes.get_name(path))(path, tok)

    def _g_models(self, path, tok):  # 切模型菜单的候选，点开菜单时取
        import tower_app.features.web.chat.mirror_ui_model as ui_model
        return self.reply(200, ui_model.data(), "application/json")

    def _deny(self):
        if not tunnel_auth.gate(self.headers):
            return self.reply(404, "not found", TEXT)
        self.reply(405, "read only", TEXT, [("Allow", "GET, HEAD")])
    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _deny

    def __getattr__(self, name):
        """TRACE/CONNECT/PROPFIND 等未知方法：http.server 找不到 do_X 会直接 501，绕过令牌校验；这里先过 gate（公网无令牌 404），再保持 501。"""
        if not name.startswith("do_"):
            raise AttributeError(name)

        def other():
            if not tunnel_auth.gate(self.headers):
                return self.reply(404, "not found", TEXT)
            self.send_error(501, f"Unsupported method ({self.command!r})")
        return other

    def _preview_send_dryrun(self, path):
        """预览演练发送：Host/Origin/令牌/请求体照常校验，通过后只回 202，不碰会话。

        线上会话不受影响；前端照常走完整投递链路（乐观气泡、身份保护、回执状态都能验）。
        """
        h = self.headers
        key = read_key()
        if not key:
            return self.reply(503, "缺 .local/ipad-mirror.key（CSRF 密钥）", TEXT)
        if not mirror_hosts.origin_ok(h.get("Origin"), h.get("Host") or "", getattr(self.server, "hosts", self.hosts)):
            return self.reply(403, "bad origin", TEXT)
        if not hmac.compare_digest((h.get("X-Board-Token") or "").encode(), csrf(key).encode()):
            return self.reply(403, "bad token", TEXT)
        d = self._json(16384)
        if not (isinstance(d, dict) and isinstance(d.get("text"), str)):
            return self.reply(400, "bad request", TEXT)
        return self.reply(202, "预览演练：已模拟投递，线上会话未受影响", TEXT,
                          [("X-Send-State", "delivered"), ("X-Send-Id", h.get("X-Send-Id", ""))])

    def do_POST(self):
        """跳到会话 /focus（交 mirror_remote）与手机回复 /s/<pane>/send（交 herdr）；层层校验，不支持 ?k=。分发见 routes.post_target。"""
        self._t0 = time.monotonic()
        h = self.headers
        hosts = getattr(self.server, "hosts", self.hosts)
        away = tunnel_auth.closed(self.headers)  # 外网连接关着：不看令牌的口子也不走，落到下面统一的 404
        if not away and self._open("POST"):
            return None
        if not away and self._public("POST"):
            return None
        if not tunnel_auth.gate(h):  # 公网隧道请求先过令牌，其余校验（含预览 403）都在它后面
            return self.reply(404, "not found", TEXT)
        path = urlsplit(self.path).path
        target = routes.post_target(path)
        off = features.disabled()
        if off and routes.optional_post(path) in off:  # 模块被关：Host/Origin/token 校验前就 404
            target = None
        if mirror_preview.active() and not mirror_preview.post_allowed(path):
            why = "只放行台账标题编辑和演练发送" if mirror_preview.send_dryrun() else "只放行台账标题编辑"
            return self.reply(403, "preview: 预览副本" + why, TEXT)  # 预览下其他按钮一律不触发真动作
        if not mirror_hosts.host_ok(h.get("Host"), hosts) or target is None:
            return self.reply(404, "not found", TEXT)
        if mirror_preview.send_dryrun() and mirror_preview.SEND_POST.fullmatch(path):
            return self._preview_send_dryrun(path)  # 预览演练「在等你」回车直发：照常校验，但一个字都不写终端
        key = read_key()
        if not key:
            return self.reply(503, "缺 .local/ipad-mirror.key（CSRF 密钥）", TEXT)
        if target[0] == "_p_plugin" and mirror_plugins.route("POST", path)[1].device:
            # 快捷指令没有浏览器 Origin：只收这个精确地址、没有网页来源的请求，凭证由插件核对。
            if self.path != path or h.get("Origin") is not None:
                return self.reply(403, "bad device request", TEXT)
            return self._plugin("POST", path)
        if not mirror_hosts.origin_ok(h.get("Origin"), h.get("Host") or "", hosts):
            return self.reply(403, "bad origin", TEXT)
        name, arg = target
        if name == "_p_plugin" and mirror_plugins.route("POST", path)[1].origin_only:
            return self._plugin("POST", path)
        if not hmac.compare_digest((h.get("X-Board-Token") or "").encode(), csrf(key).encode()):
            return self.reply(403, "bad token", TEXT)
        return getattr(self, name)(path, arg)


def main(argv=None):
    global _malloc
    _malloc = os.environ.pop("MallocLargeCache", None)  # 只给本进程用（读大聊天记录的内存用完就还系统），起的 git 等命令不跟着变慢
    log_rotate.rotate_all()  # launchd 写的日志超 20MB 留一份 .1 再清空
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8792)
    ap.add_argument("--bind", action="append")
    ap.add_argument("--push", action="store_true", help="会话等确认/做完时经 Bark 推手机（默认关）")
    ap.add_argument("--push-url", choices=("app", "web"), default="app", help="推送点开进 App（towermirror://）还是网页")
    a = ap.parse_args(argv)
    binds = a.bind or ["en0"]
    ips = [resolve(b) for b in binds]
    up = [ip for ip in ips if ip]  # 部分取不到（如 tailscale 没连）照样起，看门狗等它回来再重启
    if not up:
        raise SystemExit(f"取不到绑定地址: {dict(zip(binds, ips))}")
    for ip in up:
        check_ip(ip)
    hosts = mirror_hosts.allowed(up, a.port, _run("scutil", "--get", "LocalHostName"), ts_name() if "tailscale" in binds else "")
    servers, bound = bind_servers(ips, a.port, hosts)
    if not servers:
        raise SystemExit(f"全部地址绑定失败: {up}")
    warm_state.load(sess, lambda line: print(line, flush=True))  # 接上重启前读好的缓存，开始接请求前做完
    for ip, s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
        print(f"镜像 http://{ip}:{a.port}/", flush=True)
    if a.push:
        mirror_plugins.ask("notify.push_start", f"http://{servers[0][0]}:{a.port}", a.push_url, safe=True)
    if mirror_preview.starts_background_workers():
        stuck_notify.start()
        status_refresh.start()
        heavy_guard.start(lambda: urgent_first.read(sess.sessions, line_status.info))  # 测试/Office/无头浏览器自动进后台；用户标「急」的线先跑
        idle_sweep.start(status_refresh.open_panes, docs.main_repo() / ".local", lambda: list(mirror_plugins.ask("machine.sim_asked", default=(), safe=True) or ()))  # 半小时没人用的模拟器、关掉的会话留下的预览自动关
        mirror_model_catalog.start()
        mirror_plugins.start()
    else:  # 预览副本：不收口停放作业、不发提醒/推送、不自动挂父、不采额度，全部只读
        mirror_preview.exit_with_code(__file__)
        if os.environ.get("TOWER_PREVIEW_PERF") == "1":
            mirror_plugins.ask("machine.preview_start", safe=True)
        print("预览模式：已跳过停放收口与推送/提醒/挂父/额度后台线程", flush=True)
    watchdog(binds, bound)


if __name__ == "__main__":
    fail_log.watch("看板")
    sys.exit(main())
