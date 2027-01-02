"""mirror_csp.py — 镜像各页的 Content-Security-Policy 常量（给 mirror_server / mirror_routes_s 用）。
默认页 connect-src 'none'；看板、对话页等要 fetch 回本站的放开 'self'；frame-ancestors 一律 'none'，只有 /docs 阅读视图
用 iframe 嵌的讲解页（/f/...?embed=1）放开成 'self'（同源才能嵌，外站照旧不行）。"""

CSP = "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'none'; form-action 'self'; frame-ancestors 'none'"
CSP_BOARD = CSP.replace("connect-src 'none'", "connect-src 'self'")  # 只有看板页要 fetch 回本站 POST
CSP_EMBED = CSP_BOARD.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
# /task：壳页只嵌自己的 /task/site 同源代理，代理页允许被本站嵌；外站照样进不来，connect-src 放宽给 SPA 自己 fetch。
CSP_TASK = CSP_BOARD.replace("frame-ancestors 'none'", "frame-ancestors 'self'") + "; frame-src 'self'"
TEXT = "text/plain; charset=utf-8"


def csp_remote(origin):
    """远程桌面页专用：在 CSP_BOARD 基础上只放行这一条 frame-src（配置里的 CrossDesk 源站）。

    别的页照旧用 CSP / CSP_BOARD / CSP_EMBED / CSP_TASK，一处都不放宽。
    """
    return f"{CSP_BOARD}; frame-src {origin}"


CSP_REMOTE = csp_remote("https://web.crossdesk.cn")  # 默认配置下的远程桌面页；实际源站见 mirror_crossdesk.config()
