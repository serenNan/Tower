"""mirror_req.py — mirror_server.Handler 的请求体解析（POST 的 JSON / 空 body / 看板按钮 body 限长校验）和静默日志。"""
import json


class Body:
    def _json(self, limit):
        """Content-Length 0<n≤limit 的 JSON -> 对象；否则 None。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n)) if 0 < n <= limit else None
        except (ValueError, OSError):
            return None

    def _empty(self, limit):
        """Content-Length ≤limit，且 body 为空或就是 {} -> True。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            return n <= limit and (n == 0 or json.loads(self.rfile.read(n)) == {})
        except (ValueError, OSError):
            return False

    def _body(self):
        """Content-Length 0<n≤1024 且是只含 pane/task/company 之一的 JSON object -> 原始 bytes；否则 None。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if 0 < n <= 1024 else b""
            d = json.loads(raw) if raw else None
        except (ValueError, OSError):
            return None
        ok = isinstance(d, dict) and len(d) == 1 and next(iter(d)) in ("pane", "task", "company")
        return raw if ok else None

    def log_message(self, *a):
        pass
