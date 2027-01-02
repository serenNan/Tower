"""mirror_slash.py — 网页输入框 / 指令面板的数据：内置指令常量清单 + ~/.claude/commands + 项目 .claude/commands + skills 名。
只读 frontmatter 的 description，不读正文；坏文件跳过。~/.claude 目录调用时读环境变量 TOWER_CLAUDE_DIR（默认 ~/.claude）。"""
import os, re
from pathlib import Path

DANGER = ("model", "clear", "exit", "quit", "reset", "new")  # 发送前网页确认一次：/model 会写全局 settings.json，/clear 清上下文，/exit 退出会话

BUILTIN = (
    ("add-dir", "加一个工作目录"), ("agents", "管理 subagent"), ("autocompact", "设置自动压缩窗口"), ("background", "把会话放到后台"),
    ("branch", "从这里分叉对话"), ("btw", "问一个不进上下文的旁问"), ("bug", "反馈问题"), ("cd", "换工作目录"), ("chrome", "Chrome 设置"),
    ("clear", "清空上下文开新对话"), ("color", "设提示栏颜色"), ("compact", "压缩上下文"), ("config", "打开设置"), ("context", "看上下文用量"),
    ("copy", "复制上一条回复"), ("cost", "看用量（同 /usage）"), ("diff", "看工作区改动"), ("doctor", "体检安装和设置"), ("effort", "设推理档位"),
    ("exit", "退出会话"), ("export", "导出对话"), ("fast", "开关快速模式"), ("feedback", "发产品反馈"), ("focus", "切专注视图"),
    ("fork", "复制对话到新后台会话"), ("goal", "设目标，跨轮次直到达成"), ("help", "显示帮助"), ("hooks", "看 hook 配置"), ("ide", "管理 IDE 集成"),
    ("init", "生成 CLAUDE.md"), ("insights", "生成会话分析报告"), ("keybindings", "打开快捷键文件"), ("list-agents", "列出可通信的会话"),
    ("login", "登录"), ("logout", "登出"), ("loop", "按间隔重复跑一个提示"), ("mcp", "管理 MCP 连接"), ("memory", "编辑记忆文件"),
    ("model", "切换模型（会写全局默认）"), ("new", "同 /clear"), ("output-style", "切输出风格"), ("permissions", "管理权限规则"), ("plan", "进入计划模式"),
    ("plugin", "管理插件"), ("quit", "同 /exit"), ("recap", "一句话总结会话"), ("reload-skills", "重新扫描 skills"), ("rename", "重命名会话"),
    ("reset", "同 /clear"), ("resume", "恢复历史会话"), ("review", "代码审查"), ("rewind", "回退对话或代码到之前某点"), ("sandbox", "开关沙盒"),
    ("schedule", "云端定时任务"), ("security-review", "分支安全审查"), ("simplify", "审查并简化改动"), ("skills", "列出 skills"), ("stats", "用量统计"),
    ("status", "看版本模型账号状态"), ("statusline", "配置状态栏"), ("subtask", "派一个 fork 子任务"), ("tasks", "看后台任务"),
    ("terminal-setup", "装 Shift+Enter 换行"), ("theme", "换主题"), ("tui", "切终端渲染器"), ("usage", "看用量和限额"), ("vim", "（已移除）"),
    ("voice", "语音输入开关"), ("workflows", "看工作流进度"),
)


def _base():
    return Path(os.environ.get("TOWER_CLAUDE_DIR") or os.path.expanduser("~/.claude"))


def _metadata(path):
    """frontmatter 里 description 的第一行；没有返回空串。只读文件前 2KB。"""
    try:
        with path.open(encoding="utf-8") as stream:
            head = stream.read(2048)
    except (OSError, UnicodeDecodeError):
        return None
    m = re.match(r"^---\n(.*?)\n---", head, re.S)
    d = re.search(r"^description:\s*(.+)$", m.group(1), re.M) if m else None
    name = re.search(r"^name:[ \t]*([^\r\n]+)$", m.group(1), re.M) if m else None
    return (name.group(1).strip().strip("\"'") if name else "",
            d.group(1).strip().strip("\"'")[:120] if d else "")


def _dir_items(d, kind, skills=False, *, declared=False, excluded=()):
    out = []
    try:
        entries = sorted(d.iterdir())
    except OSError:
        return out
    for p in entries:
        f = p / "SKILL.md" if skills else p
        if (skills and not p.is_dir()) or (not skills and p.suffix != ".md") or f.is_symlink():
            continue
        if excluded and f.resolve() in excluded:
            continue
        metadata = _metadata(f)
        if metadata is None:
            continue
        name, desc = metadata
        if declared and skills and not desc:
            continue
        label = p.name if skills else p.stem
        if declared and skills and name:
            label = name
        out.append({"name": label, "desc": desc, "kind": kind, "danger": False})
    return out


def items(cwd=None):
    """-> [{name, desc, kind builtin|command|skill, danger}]；自定义的不能顶替内置危险指令。"""
    out = [{"name": n, "desc": d, "kind": "builtin", "danger": n in DANGER} for n, d in BUILTIN]
    seen = {i["name"] for i in out}
    dirs = [(_base() / "commands", "command", False), (_base() / "skills", "skill", True)]
    if cwd and os.path.isdir(cwd):
        dirs.insert(1, (Path(cwd) / ".claude" / "commands", "command", False))
    for d, kind, skills in dirs:
        for i in _dir_items(d, kind, skills):
            if i["name"] not in seen:
                seen.add(i["name"])
                out.append(i)
    return out


def danger(its):
    return [i["name"] for i in its if i.get("danger")]


def filt(its, q):
    """前缀匹配排在子串匹配前，各自按名字排序；q 空返回全部。"""
    q = (q or "").strip().lower().lstrip("/")
    if not q:
        return list(its)
    pre = sorted((i for i in its if i["name"].lower().startswith(q)), key=lambda i: i["name"])
    sub = sorted((i for i in its if q in i["name"].lower() and not i["name"].lower().startswith(q)), key=lambda i: i["name"])
    return pre + sub
