#!/usr/bin/env python3
"""tg_lint.py — 校验一条要发的 Telegram MarkdownV2 消息排版，发前跑一遍。
用法: python3 tg_lint.py <文件路径> | cat msg.txt | python3 tg_lint.py [--status|--list|--board]
--list：分块清单格式（一块一个粗体标题），跳过 bold/digits/headline 长度检查，
lines 上限按块数缩放为 5*块数+3；escape/cta/techids/dup 照旧生效。
--board：置顶看板格式（hub_board.py）——固定分区无编号块头、纯展示无 CTA，与 --list
的「一块一个 `*\\#id` 标题」结构不同，块数改按「含粗体片段的可见行数」计（首行+象限标题，
board 固定 5 个），lines 上限同样 5*块数+3；跳过 bold/digits/headline/cta 检查，
escape/techids/dup 照旧生效（唯一比 --list 多放开的是 cta，因为看板不是可回复的动作清单）。
合格打印 PASS(exit 0)，否则逐条打印 FAIL: <规则> — <原因，带实测数字>(exit 1)。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import difflib, re, sys
from pathlib import Path

LAST_FILE = Path(__file__).resolve().parents[2] / ".local" / "tg-last.txt"
EMOJI = r"[\U0001F300-\U0001FAFF☀-➿]"


def visible_lines(text):
    """透明计数：所有行(含空行)都算 1 行；引用块(`>`/`**>...||`，内容不进可见区检查)
    不论几行只算 1 行，并吞掉紧邻上方的分段空行；整行 `_.._` 斜体行不占(SKILL.md:88)，同样吞掉上方空行。"""
    raw = (text[:-1] if text.endswith("\n") else text).split("\n")  # 末尾 \n 不算多一空行
    out, i = [], 0
    while i < len(raw):
        ln = raw[i]
        if re.fullmatch(r"_.+_", ln.strip()): (out.pop() if out and out[-1] == "" else None); i += 1; continue
        if not (ln.startswith(">") or ln.startswith("**>")): out.append(ln); i += 1; continue
        j, fold = i, ln.startswith("**>")
        while j < len(raw) - 1 and (not raw[j].rstrip().endswith("||") if fold else raw[j + 1].startswith(">")): j += 1
        (out.pop() if out and out[-1] == "" else None); out.append(""); i = j + 1
    return out


def collapse_cta(lines):
    """👉 行之后的编号选项行(如 `1 ...`)折成一条，不单独占可见行数。"""
    out, in_opts = [], False
    for ln in lines:
        if ln.lstrip().startswith("👉"):
            out.append(ln); in_opts = True
        elif not (in_opts and re.match(r"^[1-9] ", ln.strip())):
            in_opts = False; out.append(ln)
    return out


def digit_groups(lines):
    """数字团数：跳过行内 code；👉 段落里行首的 `1 `/`2 `/`3 ` 选项序号不算。"""
    n, in_opts = 0, False
    for ln in lines:
        in_opts = in_opts or ln.lstrip().startswith("👉")
        body = re.sub(r"`[^`]*`", "", ln)
        body = re.sub(r"^\s*[1-9] ", "", body) if in_opts else body
        n += len(re.findall(r"\d+", body))
    return n


_RESERVED = set(r"_*[]()~`>#+-=|{}.!")


def unescaped_reserved(lines):
    """可见区(引用块已折叠为空串)里未转义的保留字：先剥行内 code span，
    再剥成对合法标记 *bold*/_italic_/~strike~/||spoiler||，再剥 [文字](链接) 语法字符，
    剩下裸字符里未被 `\\` 前置的保留字才计入。返回 [(行号, 字符), ...]。"""
    hits = []
    for ln_no, ln in enumerate(lines, 1):
        s = re.sub(r"`[^`]*`", "", ln)
        for pat in (r"\*[^*]+\*", r"_[^_]+_", r"~[^~]+~", r"\|\|[^|]+\|\|"):
            s = re.sub(pat, "", s)
        s = re.sub(r"\[[^\]]*\]\([^)]*\)", "", s)
        i = 0
        while i < len(s):
            if s[i] == "\\": i += 2; continue
            if s[i] in _RESERVED: hits.append((ln_no, s[i]))
            i += 1
    return hits


PAGE_SPLIT = re.compile(r"\n+-{3}\n+")


def split_pages(text):
    """按独立一行 `---`（分页符，前后空白吸收进分隔符）切成多段；只有一段时原样返回。"""
    return PAGE_SPLIT.split(text)


def lint(text, status_mode=False, list_mode=False, board_mode=False):
    fails, vis = [], visible_lines(text)
    counted = collapse_cta(vis)
    if list_mode:
        # 分块格式：块数 = 可见行里匹配 `*#`/`*\#`（前面可带一个 emoji + 空格）的标题行数，
        # lines 上限按块数缩放
        blocks = sum(1 for ln in vis if re.match(r"^(?:\S+ )?\*\\?#", ln))
        limit = 5 * blocks + 3
    elif board_mode:
        # 看板无编号块头，块数改按「含粗体片段的可见行数」计（首行+象限标题，固定 5 个）
        blocks = sum(1 for ln in vis if re.search(r"\*[^*]+\*", ln))
        limit = 5 * blocks + 3
    else:
        # 7 = 首行结论/空/正文2行/空/👉/引用块 这个最小结构；status 清单类放宽到 8
        limit = 8 if status_mode else 7
    if len(counted) > limit: fails.append(f"lines — 可见行数 {len(counted)} > {limit}")
    dg = digit_groups(vis)
    if not list_mode and not board_mode and dg > 3: fails.append(f"digits — 可见区数字团 {dg} > 3")
    if not list_mode and not board_mode and len(re.findall(r"\*[^*]+\*", text)) > 2:
        fails.append("bold — 粗体段 > 2")
    if not board_mode and "👉" not in text: fails.append("cta — 全文缺少 👉")
    esc = unescaped_reserved(vis)
    if esc:
        ln_no, ch = esc[0]
        fails.append(f"escape — 可见区未转义保留字 {ch}（第{ln_no}行，共{len(esc)}处）")
    sha = any(re.search("[a-f]", m) for ln in vis for m in re.findall(r"\b[0-9a-f]{7,40}\b", ln))
    hits = [n for n, ok in (("sha", sha), ("路径", any("/Users/" in ln for ln in vis)),
                            ("端口", any(re.search(r":\d{4,5}\b", ln) for ln in vis))) if ok]
    if hits: fails.append(f"techids — 可见区出现{'/'.join(hits)}")
    first = text.split("\n")[0] if text else ""; head = re.sub(r"[\*\s]", "", re.sub(EMOJI, "", first))
    if not list_mode and not board_mode and len(head) > 15: fails.append(f"headline — 首行 {len(head)} 字 > 15")
    if "`" in first: fails.append("headline — 首行含反引号")
    if LAST_FILE.exists():
        ratio = difflib.SequenceMatcher(None, text, LAST_FILE.read_text(encoding="utf-8")).ratio()
        if ratio > 0.9: fails.append(f"dup — 与上条相似度 {ratio:.2f} > 0.9")
    return fails


def lint_pages(text, status_mode=False, list_mode=False, board_mode=False):
    """按独立一行 `---` 切成多段，每段独立跑 lint()；多段时 FAIL 消息前加段号，单段不加。"""
    pages = split_pages(text)
    if len(pages) == 1:
        return lint(text, status_mode, list_mode, board_mode)
    fails = []
    for i, page in enumerate(pages, 1):
        fails += [f"[第{i}段] {f}" for f in lint(page, status_mode, list_mode, board_mode)]
    return fails


def main(argv):
    status_mode, list_mode, board_mode = "--status" in argv, "--list" in argv, "--board" in argv
    args = [a for a in argv if a not in ("--status", "--list", "--board")]
    text = Path(args[0]).read_text(encoding="utf-8") if args else sys.stdin.read()
    fails = lint_pages(text, status_mode, list_mode, board_mode)
    print("PASS" if not fails else "\n".join(f"FAIL: {f}" for f in fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
