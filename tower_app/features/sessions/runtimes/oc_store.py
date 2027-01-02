"""oc 的会话台账、回答落盘和屏幕摘要。"""
import json, re

SUMMARY_LINES = 15

def load_sessions(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save_sessions(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def save_answer(root, slug, record, res, secs):
    out = root / f".local/handoff/oc-{slug}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    head = f"<!-- oc {slug} session={res['session']} agent={record['agent']} {secs:.0f}s tokens={res['tokens']} -->\n"
    question = record.get("question")
    q = f"\n\n---\n### 追问\n{question}\n\n" if question is not None else ""
    with out.open("a" if question is not None else "w") as f:
        f.write(q + head + res["answer"] + "\n")
    return out


def summarize(answer):
    m = re.search(r"^##\s*TL;DR\s*\n(.*?)(?=^##\s|\Z)", answer, re.S | re.M)
    lines = (m.group(1) if m else answer).strip().splitlines()
    return "\n".join(lines[:SUMMARY_LINES]) + ("\n…(截断，全文见落盘)" if len(lines) > SUMMARY_LINES else "")

