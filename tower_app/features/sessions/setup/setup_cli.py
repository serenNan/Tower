"""`setup` 子命令：按 setup_items.json 清单给本机已装宿主注册 MCP / hook / 扩展。

用法：
    setup list                     列出配置项，每个宿主装没装、指向哪
    setup enable <id>...           装（可多个；默认所有已装宿主）
    setup disable <id>...          卸（只删自己加的条目）
    setup status [--json]          只看状态
公共选项：--host claude,codex,pi,opencode（可逗号分隔或重复）、--dry-run（只打印要改什么）
退出码：0 成功 / 1 有失败 / 2 参数或配置项有错
"""
import json
import sys

from . import setup_files as files
from . import setup_hosts as hosts

USAGE = __doc__


def _parse(argv):
    """手写解析：只认 setup 的四个子命令 + 两个公共选项。开头多写一个 setup 也认（`setup.py setup list`）。"""
    opts = {"ids": [], "hosts": [], "dry_run": False, "json": False}
    argv = list(argv)
    if argv and argv[0] == "setup":
        argv = argv[1:]
    if not argv:
        return None, opts, "缺子命令"
    cmd, rest = argv[0], argv[1:]
    if cmd in ("-h", "--help", "help"):
        return "help", opts, None
    if cmd not in ("list", "enable", "disable", "status"):
        return None, opts, f"未知子命令 {cmd}"
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--dry-run":
            opts["dry_run"] = True
        elif arg == "--json":
            opts["json"] = True
        elif arg in ("--host", "--hosts"):
            i += 1
            if i >= len(rest):
                return None, opts, "--host 后面要跟宿主名"
            opts["hosts"] += [h.strip() for h in rest[i].split(",") if h.strip()]
        elif arg.startswith("--host=") or arg.startswith("--hosts="):
            opts["hosts"] += [h.strip() for h in arg.split("=", 1)[1].split(",") if h.strip()]
        elif arg.startswith("-"):
            return None, opts, f"未知选项 {arg}"
        else:
            opts["ids"].append(arg)
        i += 1
    if cmd in ("enable", "disable") and not opts["ids"]:
        return None, opts, f"{cmd} 后面要跟至少一个配置项 id"
    bad = [h for h in opts["hosts"] if h not in hosts.HOSTS]
    if bad:
        return None, opts, f"未知宿主 {','.join(bad)}（可选 {','.join(hosts.HOSTS)}）"
    return cmd, opts, None


def _values(item):
    return files.values_for(item)


def _targets(opts):
    """要处理的宿主：显式 --host 优先（没装也照做，方便提前配），否则只用已装的。"""
    if opts["hosts"]:
        return list(dict.fromkeys(opts["hosts"])), []
    found = hosts.installed_hosts()
    missing = [h for h in hosts.HOSTS if h not in found]
    return found, missing


def _host_state(host, item):
    conf = (item.get("per_host") or {}).get(host)
    if not conf:
        return None, "", "不适用"
    ok, detail = hosts.state(host, item, conf)
    return conf, detail, "装了" if ok else "没装"


def cmd_list(items, opts):
    targets, missing = _targets(opts)
    rows = []
    for item in items:
        row = {"id": item["id"], "kind": item["kind"], "title": item.get("title", ""),
               "why": item.get("why", ""), "requires": item.get("requires") or [], "hosts": {}}
        for host in hosts.HOSTS:
            conf, detail, label = _host_state(host, item)
            if conf is None:
                continue
            row["hosts"][host] = {"state": label, "detail": detail, "installed": label == "装了"}
        rows.append(row)
    if opts["json"]:
        print(json.dumps({"items": rows, "hosts": hosts.installed_hosts(),
                          "not_installed": missing}, ensure_ascii=False, indent=2))
        return 0
    for row in rows:
        print(f"{row['id']}（{row['kind']}）{row['title']}")
        if row["why"]:
            print(f"  {row['why']}")
        if row["requires"]:
            print(f"  依赖：{', '.join(row['requires'])}")
        for host, info in row["hosts"].items():
            if host not in targets:
                continue
            extra = f" → {info['detail']}" if info["detail"] else ""
            print(f"  {hosts.HOST_TITLES[host]:<10} {info['state']}{extra}")
        print()
    if missing:
        print(f"没装、已跳过：{', '.join(hosts.HOST_TITLES[h] for h in missing)}")
    print("装：setup enable tower todo-nudge    卸：setup disable tower todo-nudge")
    return 0


def _dep_hints(picked, items, targets):
    """依赖项没装、也没在同一次里装 → 只提示（不报错：提醒不靠它才能活，不装也能装提醒）。"""
    picked_ids = {i["id"] for i in picked}
    hints = []
    for item in picked:
        for dep_id in item.get("requires") or []:
            if dep_id in picked_ids:
                continue
            dep = files.find_item(items, dep_id)
            if dep is None:
                hints.append(f"{item['id']} 依赖的 {dep_id} 不在配置项清单里")
                continue
            for host in targets:
                conf = (dep.get("per_host") or {}).get(host)
                if conf and not hosts.state(host, dep, conf)[0]:
                    hints.append(f"{hosts.HOST_TITLES[host]} 上 {dep_id} 没装，"
                                 f"提醒要能真的列清单才用得上：setup enable {dep_id}")
                    break
    return hints


def _trust_hint(host, item, conf):
    if conf.get("type") != "hooks-json" or not conf.get("trust_file"):
        return None
    return hosts.trust_state(item, conf)


TRUST_NOTE = "提醒：Codex 新加的 hook 要进 Codex 敲 /hooks 审核并信任才生效（看 {path} 的 hooks.state）"


def cmd_enable(items, opts):
    picked = []
    for item_id in opts["ids"]:
        item = files.find_item(items, item_id)
        if item is None:
            print(f"没有这个配置项：{item_id}", file=sys.stderr)
            return 2
        picked.append(item)
    targets, missing = _targets(opts)
    if not targets:
        print("这台机器没装支持的宿主，无需安装", file=sys.stderr)
        return 1
    dep_hints = _dep_hints(picked, items, targets)
    confs = {(host, item["id"]): ((item.get("per_host") or {}).get(host))
             for item in picked for host in targets if (item.get("per_host") or {}).get(host)}
    problems = []
    for item in picked:
        per_host = {h: c for (h, i), c in confs.items() if i == item["id"]}
        problems += hosts.precheck(item, per_host)
    if problems and not opts["dry_run"]:  # 缺源文件就整次不动，不留半装状态
        for line in problems:
            print(f"没装：{line}", file=sys.stderr)
        print("有源文件缺失，这次什么都没改", file=sys.stderr)
        return 1
    changes, errors, hints = [], [], []
    for item in picked:
        for host in targets:
            conf = (item.get("per_host") or {}).get(host)
            if not conf:
                continue
            done, failed = hosts.apply(host, item, conf, _values(item), opts["dry_run"])
            changes += done
            errors += failed
            if done:
                trust = _trust_hint(host, item, conf)
                if trust == "pending" and not opts["dry_run"]:
                    hints.append(conf["trust_file"])
    for host in missing:
        if opts["hosts"] and host in opts["hosts"]:
            print(f"{hosts.HOST_TITLES[host]} 没装，已跳过")
    if opts["dry_run"]:
        print("（dry-run，什么都没改）")
    for line in changes:
        print(("将改： " if opts["dry_run"] else "已改： ") + line)
    if not changes and not errors:
        print("已经是装好的状态，无需改动")
    for path in dict.fromkeys(hints):
        print(TRUST_NOTE.format(path=path))
    for line in errors:
        print(line, file=sys.stderr)
    for line in dep_hints:
        print(f"注意：{line}")
    return 1 if errors else 0


def cmd_disable(items, opts):
    picked = []
    for item_id in opts["ids"]:
        item = files.find_item(items, item_id)
        if item is None:
            print(f"没有这个配置项：{item_id}", file=sys.stderr)
            return 2
        picked.append(item)
    targets = opts["hosts"] or list(hosts.HOSTS)
    changes, notes = [], []
    for item in picked:
        for host in targets:
            conf = (item.get("per_host") or {}).get(host)
            if not conf:
                continue
            changed, said = hosts.remove(host, item, conf, opts["dry_run"])
            changes += changed
            notes += said
    if opts["dry_run"]:
        print("（dry-run，什么都没改）")
    for line in changes:
        print(("将删： " if opts["dry_run"] else "已删： ") + line)
    for line in notes:
        print(f"没动：{line}")
    if not changes and not notes:
        print("这些宿主上本来就没有安装项，无需改动")
    return 0


def cmd_status(items, opts):
    targets, missing = _targets(opts)
    report = []
    for item in items:
        entry = {"id": item["id"], "kind": item["kind"], "hosts": {}}
        for host in hosts.HOSTS:
            conf = (item.get("per_host") or {}).get(host)
            if not conf:
                continue
            ok, detail = hosts.state(host, item, conf)
            entry["hosts"][host] = {"installed": ok, "detail": detail,
                                    "trust": _trust_hint(host, item, conf)}
        report.append(entry)
    if opts["json"]:
        print(json.dumps({"items": report, "hosts": targets}, ensure_ascii=False, indent=2))
        return 0
    for entry in report:
        for host, info in entry["hosts"].items():
            if host not in targets:
                continue
            state = "装了" if info["installed"] else "没装"
            trust = {"pending": "，待信任（进 /hooks）",
                     "recorded": "，登记过；改了命令要进 /hooks 确认"}.get(info["trust"], "")
            print(f"{entry['id']:<12}{hosts.HOST_TITLES[host]:<10} {state}{trust}  {info['detail']}")
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd, opts, err = _parse(argv)
    if err:
        print(f"{err}\n\n{USAGE}", file=sys.stderr)
        return 2
    if cmd == "help":
        print(USAGE)
        return 0
    try:
        items = files.load_items()
    except (OSError, ValueError, KeyError) as exc:
        print(f"配置项清单读不了：{exc}", file=sys.stderr)
        return 2
    try:
        if cmd == "list":
            return cmd_list(items, opts)
        if cmd == "enable":
            return cmd_enable(items, opts)
        if cmd == "disable":
            return cmd_disable(items, opts)
        return cmd_status(items, opts)
    except files.ConfigError as exc:  # 配置文件坏了：宁可不写
        print(f"配置读不了，没做任何改动：{exc}", file=sys.stderr)
        return 1
