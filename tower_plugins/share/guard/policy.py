"""访客轮工具放行表：decide(工具名, 参数, 状态, cwd, 会话号) -> ('allow'|'deny'|'rewrite', 原因或新参数)。

偏严：没列进来的工具一律拒；路径一律先解析真实路径再比较，防符号链接绕出项目。"""
import os
import re

from . import srt_cfg

SAFE_TOOLS = {"TodoWrite", "ToolSearch", "AskUserQuestion", "EnterPlanMode", "ExitPlanMode", "BashOutput", "TaskOutput"}
PATH_TOOLS = {"Read": "file_path", "Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
              "NotebookEdit": "notebook_path", "LS": "path"}
SEARCH_TOOLS = {"Grep", "Glob"}  # 会递归读子目录里的密钥文件，访客轮一律改用 Bash 里的 rg/find（在系统沙箱里跑，密钥文件读不到）
PROTECT_NAMES = {".claude", ".codex", ".gemini", ".agents", ".local", ".mcp.json", ".envrc", "CLAUDE.md", "AGENTS.md", "GEMINI.md",
                 ".vscode", ".idea", ".husky"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SECRET_NAME = re.compile(r"(^|/)(\.env[^/]*|[^/]*\.env|[^/]*\.(key|pem|p12|pfx|keystore|jks)|id_(rsa|ed25519|ecdsa|dsa)[^/]*|"
                         r"\.netrc|\.npmrc|\.pypirc|credentials[^/]*)$", re.I)
SECRET_DIR = re.compile(r"(^|/)(\.local|\.ssh|\.aws|\.gnupg)(/|$)|(^|/)\.git/config$")
DENY = "沙箱分享：访客发起的这一轮"


def _inside(p, base):
    return p == base or p.startswith(base.rstrip("/") + "/")


def _real(p, cwd):
    return os.path.realpath(os.path.join(cwd or "/", os.path.expanduser(p)))


def _check_path(tool, raw, st, cwd):
    root = st["root"]
    p = _real(raw, cwd)
    rel = p[len(root):] if _inside(p, root) else ""
    if not _inside(p, root):
        if tool == "Read" and p in st.get("uploads", []):
            return None
        return f"{DENY}只能访问项目目录 {root}"
    if SECRET_DIR.search(rel) or SECRET_NAME.search(rel):
        return f"{DENY}不能访问密钥、令牌和私有配置类文件"
    parts = [x for x in rel.split("/") if x]
    if tool in WRITE_TOOLS and (set(parts) & PROTECT_NAMES or ".git" in parts):
        return f"{DENY}不能改 AI 配置、钩子、指令文件和 git 内部文件"
    return None


def decide(tool, tin, st, cwd, sid):
    if st.get("corrupt") or not st.get("root"):
        return "deny", f"{DENY}守卫状态异常，已拒绝"
    tin = tin if isinstance(tin, dict) else {}
    if tool == "Bash":
        cmd = tin.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
            return "deny", f"{DENY}命令为空"
        wrapped = srt_cfg.wrap(sid, st, cmd)
        if not wrapped:
            return "deny", f"{DENY}需要沙箱运行器，本机没装好，已拒绝执行命令"
        return "rewrite", {**tin, "command": wrapped}
    if tool in SEARCH_TOOLS:
        return "deny", f"{DENY}请改用 Bash 里的 rg / grep / find 搜索（在沙箱里执行）"
    if tool in PATH_TOOLS:
        raw = tin.get(PATH_TOOLS[tool])
        if not isinstance(raw, str) or not raw.strip():
            if tool != "LS":  # 路径字段缺失或为空：多半是字段名没翻对，不回退到项目目录放行
                return "deny", f"{DENY}{tool} 没给出文件路径，已拒绝"
            raw = cwd or ""
        why = _check_path(tool, raw, st, cwd)
        return ("deny", why) if why else ("allow", None)
    if tool in SAFE_TOOLS:
        return "allow", None
    return "deny", f"{DENY}不能使用 {tool}（联网、插件、子代理等一律关闭）"
