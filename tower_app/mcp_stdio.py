"""纯 Python 标准库 MCP v1 stdio JSON-RPC 2.0 引擎（零第三方依赖）。

替代 FastMCP，把每个常驻 MCP 子进程内存从 ~56 MB 降到 ~10 MB：
- 仅使用标准库（inspect/json/sys/types/typing），不加载 pydantic/starlette/uvicorn/httpx；
- 协议严格兼容官方 MCP stdio 客户端（Claude Code / Codex / agy / pi / OpenCode / mcp.ClientSession）；
- 保留 `tool(meta=...)`、`async list_tools()`、`async call_tool()`、`run(transport="stdio")` 与既有单测接口。
"""
import inspect
import json
import sys
import types
import typing


class ToolError(Exception):
    """工具调用失败异常；单测若已显式导入 FastMCP ToolError 则抛其子类以兼容 assertRaises。"""


def _raise_tool_error(message):
    mod = sys.modules.get("mcp.server.fastmcp.exceptions")
    err_cls = getattr(mod, "ToolError", None) if mod is not None else None
    if isinstance(err_cls, type) and issubclass(err_cls, Exception):
        raise err_cls(message)
    raise ToolError(message)


def _schema_for(ann):
    """Python 类型注解 -> JSON Schema 片段（覆盖 Tower MCP 用到的标量、list、dict、Union/Optional）。"""
    if ann is inspect._empty or ann is typing.Any:
        return {}
    if ann is str:
        return {"type": "string"}
    if ann is bool:
        return {"type": "boolean"}
    if ann is int:
        return {"type": "integer"}
    if ann is float:
        return {"type": "number"}
    if ann is dict:
        return {"type": "object"}
    if ann is list:
        return {"type": "array"}
    origin = typing.get_origin(ann)
    args = typing.get_args(ann)
    if origin is list:
        item = _schema_for(args[0]) if args else {}
        return {"type": "array", **({"items": item} if item else {})}
    if origin is dict:
        return {"type": "object"}
    if origin in (typing.Union, types.UnionType):
        parts = [({"type": "null"} if a is type(None) else _schema_for(a)) for a in args]
        return {"anyOf": parts}
    return {}


def _build_input_schema(fn):
    sig = inspect.signature(fn)
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        hints = {}
    props, required = {}, []
    for name, param in sig.parameters.items():
        schema = dict(_schema_for(hints.get(name, param.annotation)))
        schema.setdefault("title", name.replace("_", " ").title())
        if param.default is inspect._empty:
            required.append(name)
        else:
            schema["default"] = param.default
        props[name] = schema
    out = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


class TextContent:
    __slots__ = ("type", "text")

    def __init__(self, text):
        self.type = "text"
        self.text = text

    def to_wire(self):
        return {"type": "text", "text": self.text}


def _coerce(value, ann, name):
    """按类型注解做轻量校验与标量强转（对齐 Pydantic/FastMCP 常用行为，防止 \"false\" 当真或 \"1\" 拒收）。"""
    if ann is inspect._empty or ann is typing.Any:
        return value
    origin = typing.get_origin(ann)
    args = typing.get_args(ann)
    if origin in (typing.Union, types.UnionType):
        if value is None and type(None) in args:
            return None
        for branch in args:
            if branch is type(None):
                continue
            try:
                return _coerce(value, branch, name)
            except ValueError:
                pass
        raise ValueError(f"参数 {name} 类型不匹配")
    if ann is bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in ("true", "1", "yes"):
                return True
            if low in ("false", "0", "no"):
                return False
        raise ValueError(f"参数 {name} 必须是布尔值")
    if ann is int:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str):
            s = value.strip()
            if s and (s.isdigit() or (s[0] in "+-" and s[1:].isdigit())):
                return int(s)
        raise ValueError(f"参数 {name} 必须是整数")
    if ann is float:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                pass
        raise ValueError(f"参数 {name} 必须是数字")
    if ann is str:
        if isinstance(value, str):
            return value
        raise ValueError(f"参数 {name} 必须是字符串")
    if ann is dict or origin is dict:
        if isinstance(value, dict):
            return value
        raise ValueError(f"参数 {name} 必须是对象")
    if ann is list or origin is list:
        if not isinstance(value, list):
            raise ValueError(f"参数 {name} 必须是数组")
        if origin is list and args:
            return [_coerce(item, args[0], f"{name}[{i}]") for i, item in enumerate(value)]
        return value
    return value


class ToolDef:
    __slots__ = ("name", "description", "inputSchema", "meta", "fn", "_sig", "_hints")

    def __init__(self, fn, name=None, description=None, meta=None):
        self.fn = fn
        self.name = name or fn.__name__
        self.description = inspect.cleandoc(description if description is not None else (fn.__doc__ or ""))
        self.inputSchema = _build_input_schema(fn)
        self.meta = dict(meta) if meta else None
        self._sig = inspect.signature(fn)
        try:
            self._hints = typing.get_type_hints(fn)
        except Exception:
            self._hints = {}

    def to_wire(self):
        out = {"name": self.name, "description": self.description, "inputSchema": self.inputSchema}
        if self.meta:
            out["_meta"] = dict(self.meta)
        return out

    def model_dump(self, *, by_alias=False, exclude_none=False):
        out = {"name": self.name, "description": self.description, "inputSchema": self.inputSchema}
        key = "_meta" if by_alias else "meta"
        if self.meta is not None or not exclude_none:
            out[key] = dict(self.meta) if self.meta is not None else None
        return out


def _serialize(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _send(out, message):
    """写一条；对面关了返回 False。"""
    try:
        out.write(json.dumps(message, ensure_ascii=False) + "\n")
        out.flush()
    except BrokenPipeError:
        return False
    return True


class StdioMCP:
    def __init__(self, name, instructions=None, version="1.0.0"):
        self.name = name
        self.instructions = instructions
        self.version = version
        self._tools = {}
        self._list_changed = False  # 只有开了自动换新才声明

    def tool(self, name=None, description=None, meta=None):
        def decorator(fn):
            td = ToolDef(fn, name=name, description=description, meta=meta)
            self._tools[td.name] = td
            return fn
        return decorator

    async def list_tools(self):
        return list(self._tools.values())

    def _invoke(self, name, arguments):
        td = self._tools.get(name)
        if td is None:
            raise ValueError(f"Unknown tool: {name}")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be an object")
        try:
            bound = td._sig.bind(**arguments)
        except TypeError as error:
            raise ValueError(str(error)) from error
        bound.apply_defaults()
        for pname, param in td._sig.parameters.items():
            ann = td._hints.get(pname, param.annotation)
            bound.arguments[pname] = _coerce(bound.arguments[pname], ann, pname)
        return td.fn(*bound.args, **bound.kwargs)

    async def call_tool(self, name, arguments=None):
        try:
            res = self._invoke(name, arguments)
            if inspect.isawaitable(res):
                res = await res
        except Exception as error:
            _raise_tool_error(str(error))
        return [TextContent(_serialize(res))]

    def handle_message(self, msg):
        """处理单条 JSON-RPC 2.0 消息；通知（无 id）返回 None，请求返回响应 dict。"""
        if not isinstance(msg, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        has_id = "id" in msg
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}
        if not has_id:
            return None  # notification（如 notifications/initialized）不回包
        if method == "initialize":
            proto = params.get("protocolVersion") if isinstance(params, dict) else None
            result = {
                "protocolVersion": proto or "2024-11-05",
                "capabilities": {"tools": {"listChanged": True} if self._list_changed else {}},
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id,
                    "result": {"tools": [t.to_wire() for t in self._tools.values()]}}
        if method == "tools/call":
            tname = params.get("name") if isinstance(params, dict) else None
            targs = params.get("arguments") if isinstance(params, dict) else None
            try:
                res = self._invoke(tname, targs)
                if inspect.isawaitable(res):
                    import asyncio
                    res = asyncio.run(res)
                return {"jsonrpc": "2.0", "id": req_id,
                        "result": {"content": [TextContent(_serialize(res)).to_wire()], "isError": False}}
            except Exception as error:
                return {"jsonrpc": "2.0", "id": req_id,
                        "result": {"content": [TextContent(str(error)).to_wire()], "isError": True}}
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def run(self, transport="stdio", stdin=None, stdout=None, refresh=None):
        """refresh（mcp_refresh.SelfRefresh）给了且用真实标准输入输出时，代码更新后原地换新。"""
        if transport != "stdio":
            raise ValueError(f"仅支持 stdio transport，收到: {transport}")
        inp = sys.stdin if stdin is None else stdin
        out = sys.stdout if stdout is None else stdout
        if stdin is None and hasattr(inp, "reconfigure"):
            try:
                inp.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
        if stdout is None and hasattr(out, "reconfigure"):
            try:
                out.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass
        self._list_changed = refresh is not None and stdin is None and stdout is None
        if self._list_changed:
            inp = refresh.lines()
            notice = refresh.notice()
            if notice and not _send(out, notice):
                return
        for raw in inp:
            line = raw.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            else:
                resp = self.handle_message(msg)
            if resp is not None and not _send(out, resp):
                return
