"""把已成功的结构化编辑关联到当轮最后一条回复；不读取当前工作区。"""
from html import escape

from tower_app.features.web.core.mirror_mask import mask
from tower_app.features.web.chat.mirror_diff import hidden


def attach(items):
    diffs = []
    reply = None

    def finish():
        if reply is None or not diffs:
            return
        row = items[reply]
        meta = dict(row[6]) if len(row) > 6 else {}
        meta["turn_changes"] = list(diffs)
        items[reply] = (*row[:5], row[5] if len(row) > 5 else None, meta)

    for index, row in enumerate(items):
        if row[0] in ("me", "peer", "compact"):
            finish()
            diffs, reply = [], None
        elif row[0] == "tools":
            changes = [t["diff"] for t in row[1] if t.get("status") == "ok" and t.get("diff")]
            if changes:
                diffs.extend(changes)
                reply = None
        elif row[0] == "ai" and row[2]:
            reply = index
    finish()


def reply_changes(tools, workspace):
    if not workspace:
        return render(tools)
    covered = {path for d in workspace for path in (d["file"], d.get("workspace_path")) if path}
    other = [d for d in tools or [] if d["file"] not in covered]
    return render(workspace, workspace=True) + render(other)


def render(diffs, *, workspace=False):
    if not diffs:
        return ""
    files = {}
    for diff in diffs:
        files.setdefault(diff["file"], []).append(diff)
    label = '本轮期间的工作区变化' if workspace else '本轮改动'
    count = f'{len(files)} 个文件'
    if not workspace:
        count += f' · {len(diffs)} 次编辑'
    parts = [f'<details class="turn-changes"><summary><b>{label}</b>'
             f'<span>{count}</span></summary>']
    budget = 200
    for path, edits in files.items():
        if budget <= 0:
            break
        parts.append(f'<div class="turn-file"><div class="turn-filename">{escape(mask(path))}</div>')
        for edit in edits:
            if hidden(path):
                parts.append('<p>敏感文件，内容已隐藏</p>')
                break
            for hunk in edit["hunks"]:
                if budget <= 0:
                    break
                lines = hunk["lines"][:budget]
                budget -= len(lines)
                parts.append('<div class="md">')
                old, new = hunk["os"], hunk["ns"]
                for sign, text, *_ in lines:
                    number = old if sign == "-" else new
                    old += sign != "+"
                    new += sign != "-"
                    style = {"+": "p", "-": "m"}.get(sign, "")
                    parts.append(f'<div class="r {style}"><i>{number or ""}</i><s>{escape(sign)}</s>'
                                 f'<span>{escape(mask(text))}</span></div>')
                parts.append("</div>")
            if edit.get("trunc"):
                parts.append('<small>长改动仅显示部分片段</small>')
        parts.append('</div>')
    if budget <= 0:
        parts.append('<small>已达到预览行数上限</small>')
    parts.append('</details>')
    return "".join(parts)


CSS = """
.turn-changes{margin:10px 0 2px;min-width:0;max-width:100%;font-size:.94em}
.turn-changes>summary{display:flex;align-items:center;gap:9px;min-height:38px;
  padding:2px 0;list-style:none;cursor:pointer;color:var(--fg)}
.turn-changes>summary::-webkit-details-marker{display:none}
.turn-changes>summary::before{content:"";width:6px;height:6px;flex:none;
  border:solid var(--mute);border-width:0 1.5px 1.5px 0;transform:rotate(-45deg);margin:0 3px}
.turn-changes[open]>summary::before{transform:rotate(45deg)}
.turn-changes>summary:focus-visible{outline:2px solid currentColor;outline-offset:2px}
.turn-changes>summary>b{font-weight:650;color:var(--acc)}
.turn-changes>summary>span{font-size:.84em;color:var(--mute)}
.turn-file{padding:3px 0 9px;min-width:0}
.turn-file+.turn-file{border-top:1px solid var(--line);padding-top:8px}
.turn-filename{font:500 .89em/1.5 var(--mono);color:var(--fg);overflow-wrap:anywhere;margin-bottom:5px}
.turn-file .md{display:block;margin:0;border:0;border-radius:4px;font-size:.87em}
.turn-file .md+.md{margin-top:3px}
.turn-file .md .r{padding-block:2px}
.turn-file .md .r i{width:3ch;font-variant-numeric:tabular-nums}
.turn-file .md .r span{white-space:pre-wrap;overflow-wrap:anywhere}
.turn-changes small{font-size:.8em;color:var(--mute)}
@media(max-width:620px){.turn-changes>summary{min-height:44px}}
"""
