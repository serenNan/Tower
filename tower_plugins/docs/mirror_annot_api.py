"""mirror_annot_api.py — /annot 的校验和处理（给 mirror_server 用）：GET /annot?doc=<栏目/相对路径> 取批注，POST /annot 增改删标完成。
POST 的 Host/Origin/CSRF 在 Handler.do_POST 统一校验；这里只管 body：严格白名单字段、长度上限、doc 必须能被 docs.locate 找到。"""
import json, os
from urllib.parse import parse_qs, urlsplit

import tower_plugins.docs.mirror_annot_store as store
import tower_app.features.web.core.mirror_docs as docs

BODY_MAX = 16384
FIELDS = {"add": {"text": str, "note": str, "pos": int, "kind": str}, "decide": {"q": str, "idx": int, "pick": str, "note": str, "kind": str}, "redo": {"id": int}, "edit": {"id": int, "note": str}, "del": {"id": int},
          "send": {"ids": list}, "done": {"ids": (list, str)}, "reopen": {"id": int}}


def doc_name(key):
    """「栏目/相对路径」-> 讲解页文件名；找不到（含路径穿越）返回 None。"""
    if not isinstance(key, str) or "/" not in key or len(key) > 400:
        return None
    col, rel = key.split("/", 1)
    real = docs.locate(col, rel)
    return os.path.basename(real) if real else None


OPT = {"pos", "kind"}
KIND = {"add": "note", "decide": "decide"}
LEN = {"text": (1, store.MAX_TEXT), "q": (1, store.MAX_TEXT), "note": (1, store.MAX_NOTE), "pick": (0, store.MAX_PICK)}


def _ok(op, d):
    spec = FIELDS.get(op)
    if not spec:
        return False
    need = set(spec) - OPT
    if not need <= set(d) <= set(spec):
        return False
    for k, v in d.items():
        t = spec[k]
        if isinstance(v, bool) or not isinstance(v, t):
            return False
        lo, hi = LEN.get(k, (0, 0))
        if k in LEN and not (0 if op == "decide" and k == "note" else lo) <= len(v.strip()) <= hi:
            return False
        if k == "kind" and v != KIND.get(op):
            return False
        if k == "pos" and not 0 <= v <= 10**7 or k == "id" and not 1 <= v <= 10**6 or k == "idx" and not 0 <= v <= 999:
            return False
        if k == "ids" and (v != "all" if isinstance(v, str) else not (1 <= len(v) <= store.MAX_ITEMS and all(isinstance(i, int) and not isinstance(i, bool) and 1 <= i <= 10**6 for i in v))):
            return False
        if k == "ids" and op == "send" and not isinstance(v, list):
            return False
    return True


def get(path_qs):
    """GET /annot?doc= -> (code, body)"""
    name = doc_name(parse_qs(urlsplit(path_qs).query).get("doc", [""])[0])
    if name is None:
        return 404, "not found"
    return 200, json.dumps({"items": store.load(name)}, ensure_ascii=False)


def post(d):
    """POST /annot body（已解析的 JSON）-> (code, body)；字段不合 400，doc 找不到 404，状态流转不合 409。"""
    if not isinstance(d, dict) or not isinstance(d.get("doc"), str) or not isinstance(d.get("op"), str):
        return 400, "bad request"
    name = doc_name(d["doc"])
    if name is None:
        return 404, "找不到这份讲解页"
    args = {k: v for k, v in d.items() if k not in ("doc", "op")}
    if not _ok(d["op"], args):
        return 400, "bad request"
    for k in ("text", "q", "note", "pick"):
        if k in args:
            args[k] = args[k].strip()
    try:
        items = store.apply(name, d["op"], args)
    except ValueError as e:
        return 409, str(e)
    return 200, json.dumps({"items": items}, ensure_ascii=False)
