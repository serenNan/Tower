"""外网连接插件口子：核心鉴权查询是否放行外网、公网地址查询。"""
from tower_plugins.remote_link import mirror_tunnel_watch as watch


def allow_public():
    return True


def public_base(current_first=False):
    """公网地址：默认固定域名优先；current_first 时先用隧道刚报上来的那个（带令牌的登录链接用）。"""
    try:
        current = (watch.repo_local() / "tunnel-url").read_text(encoding="utf-8").strip()
    except OSError:
        current = ""
    named = watch.named_tunnel_url() or ""
    return ((current or named) if current_first else (named or current)).rstrip("/")
