#!/usr/bin/env python3
"""annot.py — 讲解页批注命令行（会话改完讲解页后自己标完成）。
  annot.py list <讲解页文件名或路径>             列出批注和拍板（编号 状态 类型 原文/问题 意见/答案）
  annot.py done <讲解页文件名或路径> <编号…|all>  标成已完成（all = 所有「已交给」的）
存储见 mirror_annot_store；只用标准库。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features

try:
    import tower_plugins.docs.mirror_annot_store as store
except ModuleNotFoundError as exc:
    if exc.name not in ('tower_plugins', 'tower_plugins.docs', 'tower_plugins.docs.mirror_annot_store'):
        raise
    sys.exit("讲解页插件没装，什么都没做")

ST = {store.DRAFT: "草稿", store.SENT: "已交给", store.DONE: "已完成"}
KD = {"note": "批注", "decide": "拍板"}


def main(argv):
    if len(argv) < 2 or argv[0] not in ("list", "done") or (argv[0] == "done" and len(argv) < 3):
        print(__doc__)
        return 2
    cmd, name, rest = argv[0], argv[1], argv[2:]
    if cmd == "list":
        for it in store.load(name):
            ans = "；补充：".join(x for x in (it.get("pick"), it["note"]) if x) if it["kind"] == "decide" else it["note"]
            print(f"{it['id']}\t{ST.get(it['state'], it['state'])}\t{KD.get(it['kind'], it['kind'])}\t「{it['text'][:60]}」\t{ans}")
        return 0
    try:
        ids = "all" if rest == ["all"] else [int(x) for x in rest]
        items = store.apply(name, "done", {"ids": ids})
    except ValueError as e:
        print(f"失败：{e}", file=sys.stderr)
        return 1
    print("已标完成：" + (" ".join(map(str, ids)) if ids != "all" else "全部已交给的") + f"（共 {sum(x['state'] == store.DONE for x in items)} 条已完成）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
