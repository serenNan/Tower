#!/usr/bin/env python3
"""hub_done.py — 任务收尾播报：读任务报告 TL;DR 生成 MarkdownV2 播报稿，默认落库 state=done。
用法: python3 hub_done.py <id> [--dry]；台账路径: $TOWER_TASKS 覆盖，默认 <仓库根>/.local/tasks.json"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import tower_app.features.coordination.ledger.task_id as ids
import json, os, re, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]; EMOJI_RX = re.compile(r"[\U0001F300-\U0001FAFF☀-➿]")
_SPECIAL = set(r"_*[]()~`>#+-=|{}.!")
_TECHID_RX = re.compile(r"`[^`]*`|/[\w./-]+|[\w./-]+:\d+|:\d{4,5}\b"); _SHA_RX = re.compile(r"\b[0-9a-f]{7,40}\b")
_CMD_RX = re.compile(r"\b(python3?|git|docker|npm|bash|sh|curl|ssh|make|pytest)\s|\s-{1,2}\S")  # 命令行片段,整句丢
TRIGGERS = ("需要用户", "要你定", "BLOCKED", "待拍板", "需人工", "真缺口", "待确认", "需确认", "请示", "等你")
JUDGE_WORDS = ("定性", "结论", "根因", "真缺口", "原因"); RESULT_WORDS = ("结果", "实跑", "测试", "全绿", "失败", "覆盖")
FALLBACK = "详情见报告。"

_DIGIT_RX = re.compile(  # 独立数字团(带可选单位如 0.03s/72.7%)整体包 code;标识符里的数字不切
    r"(?<![A-Za-z_=\-\d])\d+(?:\.\d+)?(?:%|ms|min|kb|mb|gb|KB|MB|GB|s|h)?(?![A-Za-z_\d])")

def escape(s):
    return "".join(("\\" + c if c in _SPECIAL else c) for c in s)
def escape_wrap(s):  # 独立数字团(含 72.7% 这类)包进行内 code(内容不转义)，躲开数字团预算；标识符内数字原样不切
    out, pos = [], 0
    for m in _DIGIT_RX.finditer(s):
        out.append(escape(s[pos:m.start()])); out.append(f"`{m.group(0)}`"); pos = m.end()
    out.append(escape(s[pos:]))
    return "".join(out)
def digit_groups(s):
    return len(re.findall(r"\d+", s))
def exposed_digit_groups(s):  # 包了 code 的数字团躲开预算,标识符里没包的仍暴露——按 escape_wrap 后去掉 code 实测
    return len(re.findall(r"\d+", re.sub(r"`[^`]*`", "", escape_wrap(s))))
def has_techid(s):  # 裸路径/`code`/path:line/端口/命令行片段，或含 a-f 字母的十六进制 token(sha)
    return bool(_TECHID_RX.search(s) or _CMD_RX.search(s)) or any(re.search("[a-f]", m) for m in _SHA_RX.findall(s))
def split_sentences(line):  # 反引号只脱壳留文字(不算破句)、剥加粗标记留文字;真路径/sha/端口仍会被 has_techid 拦下
    s = re.sub(r"`([^`]*)`", r"\1", line).replace("*", "")
    s = re.sub(r"\s+", " ", s).strip()
    parts = [x for x in re.findall(r"[^。；]+[。；]?", s) if x.strip()]
    return [p[:-1] + "。" if p.endswith("；") else p for p in parts]  # ；只是子句分隔,单独摘出来也要读成完整句

def pick(sentences, budget, limit):  # 整句取舍,不做句内挖空:techid 整句丢弃;标识符内暴露的数字团超预算也整句丢弃
    chosen, used = [], 0
    for s in sentences:
        if has_techid(s): continue
        dg = exposed_digit_groups(s)
        if used + dg > budget: continue
        chosen.append(s); used += dg
        if len(chosen) == limit: break
    return chosen, used

def load_task(task_id):
    path = Path(os.environ.get("TOWER_TASKS") or REPO / ".local" / "tasks.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        sys.exit(f"读取台账失败: {e}")
    matches = [t for t in data.get("tasks", []) if ids.matches(t, task_id)]
    task = next((t for t in matches if t.get("state") != "closed"), matches[-1] if matches else None)
    if task is None: sys.exit(f"任务 id {task_id} 不存在")
    return task

def extract_tldr(text):  # ## TL;DR 段,去空行最多12行;没有该段回退取正文前5个非空非标题行
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == "## TL;DR"), None)
    if start is None: return [l.strip() for l in lines if l.strip() and not re.match(r"#{1,6}\s", l.strip())][:5]
    body = []
    for l in lines[start + 1:]:
        if l.startswith("## "): break
        if l.strip(): body.append(l.strip())
    return body[:12]

def find_status(text):  # 状态行在 TL;DR 全文里逐行正则找,不受 extract_tldr 的12行截断影响
    m = re.search(r"## TL;DR\n(.*?)(?:\n## |\Z)", text, re.S)
    sm = re.search(r"^\s*状态\s*[:：]\s*(.+?)\s*$", m.group(1) if m else text, re.M)
    return sm.group(1) if sm else None

def judge_state(status):
    if status is None:
        print("警告: 未找到状态行,按完成处理", file=sys.stderr); return "✅", "完成"
    if "部分完成" in status: return "🟡", "部分完成"
    return ("❌", "失败") if "失败" in status else ("✅", "完成")

def build_headline(emoji, task_id, title, verb):
    """标题原样保留,一字不改不截断:过 lint 就整句放首行,过不了就整体挪进引用块(返回 quote_title)。"""
    a = f"*{emoji} \\#{task_id} {escape(title)} {verb}*"
    vis = len(re.sub(r"[\*\s]", "", EMOJI_RX.sub("", a)))
    if vis <= 15 and digit_groups(a) <= 3:
        return a, None
    return f"*{emoji} \\#{task_id} {verb}*", title

def build_message(task_id, title, tldr, status, report_path):
    emoji, verb = judge_state(status)
    headline, quote_title = build_headline(emoji, task_id, title, verb)
    budget = max(0, 3 - digit_groups(headline))  # 数字团大多已靠 escape_wrap 躲开,这里只兜标识符内暴露的残量
    hits = [l for l in tldr if any(w in l for w in TRIGGERS)]  # 遍历所有命中行,取第一句能过的完整句
    ask, cta_used = pick([s for l in hits for s in split_sentences(l)], budget, 1)
    cta = (f"👉 *要你定：* {escape_wrap(ask[0])}" if ask else
           "👉 不用你动" if not hits else "👉 *要你定：* 有一处需要你确认，见报告")
    # 正文取句优先级:①首行主结论 ②首条含结果词的行 ③既有的定性/根因词行 ④其它
    rest = [l for l in tldr[1:] if l not in hits and not l.startswith(("状态:", "状态："))]
    result_line = next((l for l in rest if any(w in l for w in RESULT_WORDS)), None)
    rest2 = [l for l in rest if l != result_line]
    judged = [l for l in rest2 if any(w in l for w in JUDGE_WORDS)]
    ordered = judged + [l for l in rest2 if l not in judged]
    first = [tldr[0]] if tldr and tldr[0] not in hits and not tldr[0].startswith(("状态:", "状态：")) else []
    priority = first + ([result_line] if result_line else []) + ordered
    chosen, _ = pick([s for l in priority for s in split_sentences(l)], budget - cta_used, 2)
    body = "".join(escape_wrap(s) for s in chosen) if chosen else FALLBACK
    rel = str(Path(report_path).resolve()).removeprefix(str(REPO) + os.sep)
    quote = f"**>任务 {escape(quote_title)}；报告 `{rel}`||" if quote_title else f"**>报告 `{rel}`||"
    return "\n\n".join([headline, body, cta, quote])

def update_state(task_id):
    tasks_py = REPO / "tower_app" / "tasks.py"
    if not tasks_py.exists():
        print("tasks.py 未就绪，状态未更新", file=sys.stderr); return
    r = subprocess.run([sys.executable, str(tasks_py), "set", str(task_id), "--state", "done"],
                        capture_output=True, text=True)
    if r.returncode != 0: print(f"tasks.py 调用失败: {r.stderr.strip()}", file=sys.stderr)

def sync_before_read():
    """读台账前先对账 herdr 实况;tasks.py 未就绪或调用失败静默跳过,不阻塞主功能。"""
    tasks_py = REPO / "tower_app" / "tasks.py"
    if not tasks_py.exists():
        return
    r = subprocess.run([sys.executable, str(tasks_py), "sync"], capture_output=True, text=True)
    if r.returncode != 0: print(f"[hub_done] sync 失败: {r.stderr.strip()}", file=sys.stderr)

def main():
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("hub"):
        print("总管派活插件没打开，什么都没做", file=sys.stderr)
        sys.exit(1)
    if len(sys.argv) < 2: sys.exit("用法: hub_done.py <id> [--dry]")
    sync_before_read()
    task_id = ids.normalize(sys.argv[1])
    task = load_task(task_id); report_path = task.get("report", "")
    try:
        text = Path(report_path).read_text(encoding="utf-8")
    except OSError as e:
        sys.exit(f"报告文件读取失败: {report_path} ({e})")
    print(build_message(task_id, task.get("title", ""), extract_tldr(text), find_status(text), report_path))
    if "--dry" not in sys.argv[2:]: update_state(task_id)

if __name__ == "__main__":
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    main()
