"""访客页的主题样式和图片：由 sandbox_http 验过分享令牌后调用，回应一律走它传进来的 send。"""
import tower_app.features.web.core.mirror_themes as mirror_themes

TEXT = "text/plain; charset=utf-8"


def serve(h, send, rest, has_version):
    """只提供仓库自带主题（builtin_only=True）的 CSS 与图片/字体资源，绝不读取 .local/themes。"""
    tid, sep, tail = rest.partition("/")
    if not sep or not tid or not tail:
        return send(h, 404, "not found", TEXT)
    cache = mirror_themes.CACHE_IMMUTABLE if has_version else mirror_themes.CACHE_REVALIDATE
    if tail == "theme.css":
        res = mirror_themes.get_theme_css(tid, builtin_only=True)
        if res[0] is None:
            return send(h, res[1], res[2], TEXT)
        etag, raw, gz = res
        quoted = f'"{etag}"'
        if (h.headers.get("If-None-Match") or "").strip() == quoted:
            return send(h, 304, b"", "text/css; charset=utf-8", extra=[("ETag", quoted), ("Cache-Control", cache)])
        extra = [("ETag", quoted), ("Cache-Control", cache), ("Vary", "Accept-Encoding")]
        if "gzip" in (h.headers.get("Accept-Encoding") or ""):
            data = gz
            extra.append(("Content-Encoding", "gzip"))
        else:
            data = raw
        return send(h, 200, data, "text/css; charset=utf-8", extra=extra)
    res = mirror_themes.get_theme_asset(tid, tail, builtin_only=True)
    if res[0] is None:
        return send(h, res[1], res[2], TEXT)
    etag, raw, ctype, is_svg = res
    quoted = f'"{etag}"'
    if (h.headers.get("If-None-Match") or "").strip() == quoted:
        return send(h, 304, b"", ctype, csp="sandbox" if is_svg else "default-src 'none'",
                     extra=[("ETag", quoted), ("Cache-Control", cache)])
    return send(h, 200, raw, ctype, csp="sandbox" if is_svg else "default-src 'none'",
                 extra=[("ETag", quoted), ("Cache-Control", cache)])
