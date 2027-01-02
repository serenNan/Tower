"""Antigravity 自己的 / 指令：跟 Claude 那套不通用，也不读 ~/.claude 下的指令和技能。"""
import os
from pathlib import Path

from tower_app.features.web.chat import mirror_slash

DANGER = ("model", "clear", "exit", "quit", "new")  # 发送前网页确认一次：/model 会写全局 settings.json，/clear 清上下文，/exit 退出会话
BUILTIN = (
    ("usage", "看用量和限额"), ("credits", "看剩余额度"), ("context", "看上下文用量"), ("model", "切换模型（会写全局默认）"),
    ("effort", "设推理档位"), ("compact", "压缩上下文"), ("clear", "清空上下文开新对话"), ("new", "开新会话"),
    ("diff", "看工作区改动"), ("mcp", "管理 MCP 连接"), ("hooks", "看 hook 配置"), ("agents", "管理 subagent"),
    ("config", "打开设置"), ("copy", "复制上一条回复"), ("fork", "从这里分叉对话"), ("goal", "设目标，跨轮次直到达成"),
    ("grill-me", "就当前方案反复追问"), ("boost", "加强当前这一轮"), ("browser", "开浏览器工具"), ("btw", "问一个不进上下文的旁问"),
    ("artifact", "看产出的文件"), ("codesearch", "在代码库里检索"), ("learn", "记住一条经验"), ("help", "显示帮助"),
    ("exit", "退出会话"), ("quit", "同 /exit"),
)


def items(cwd=None):
    """agy 会话的 / 指令清单：只有它自己的内置指令（再叠加项目里 agy 的自定义指令，若有）。

    -> [{name, desc, kind builtin|command, danger}]；危险指令按 DANGER 标。"""
    out = [{"name": n, "desc": d, "kind": "builtin", "danger": n in DANGER} for n, d in BUILTIN]
    seen = {i["name"] for i in out}
    if cwd and os.path.isdir(cwd):
        for i in mirror_slash._dir_items(Path(cwd) / ".antigravity" / "commands", "command"):
            if i["name"] not in seen:
                seen.add(i["name"])
                out.append(dict(i, danger=False))
    return out


def slash(pane):
    its = items(pane.get("cwd"))
    return {"items": its, "danger": mirror_slash.danger(its)}
