#!/usr/bin/env python3
"""close-line 共用只读检查器。实际关闭交给固定 tasks CLI 全流程持锁，无旧 set 降级。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
sys.dont_write_bytecode = True

import argparse
import json
import subprocess
from pathlib import Path

import tower_plugins.hub.closeout.close_line_git as git
import tower_plugins.hub.closeout.close_line_finish as finish
from tower_plugins.hub.closeout.close_line_identity import bound, denies_accept, hub, parent_for, parent_names, read_source, resolve
if Path(__file__).resolve().parent.name != "closeout":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import close_line_adapter as adapter
else:
    from tower_plugins.hub.closeout import close_line_adapter as adapter

capabilities = adapter.capabilities
from tower_plugins.hub.closeout.close_line_steps import ORDER, company_plan, live_peers, peer_key


def markdown(tower):
    return ''  # 退役个人 Markdown 不再作为身份或写入源。


def load_json(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'{path} 顶层须为 JSON object')
    return data


def handoffs(data):
    record = data.get('handoffs')
    if not isinstance(record, dict) or not record.get('reviewed_by'):
        raise ValueError('遗留缺逐项核查人及明确清单，不能默认无遗留')
    read_source(record.get('source'))
    items = record.get('items')
    if not isinstance(items, list):
        raise ValueError('遗留 items 必须显式列出（确无遗留用 []）')
    lines = []
    for item in items:
        if not isinstance(item, dict) or item.get('kind') not in ('未部署', '等客户', '等用户'):
            raise ValueError('遗留类型须为未部署/等客户/等用户')
        if not item.get('text') or not item.get('to') or not item.get('accepted_source'):
            raise ValueError('遗留未写明事项/交给谁/接受依据')
        texts = [Path(read_source(item['accepted_source'])).read_text(encoding='utf-8')]
        if item['to'] == '用户':  # 本线自写文件不能代表用户接手，须有用户原话
            if not str(item.get('accepted_words', '')).strip():
                raise ValueError('交给用户的遗留须 accepted_words（用户明确接手的原话）')
            texts.append(item['accepted_words'])
        if any(denies_accept(t) for t in texts):
            raise ValueError('接受依据明说未接受/未接收，不算交接')
        lines.append(f'{item["kind"]}：{item["text"]}→{item["to"]}')
    outcome = data.get('outcome', 'completed')
    if outcome not in ('completed', 'terminated'):
        raise ValueError('outcome 仅支持 completed/terminated')
    if outcome == 'terminated':
        read_source(data.get('review', {}).get('source'))
        return '；'.join(lines) or '未解决但用户终止；无活动交接事项'
    return '；'.join(lines) or '无（人工逐项核查声明）'


def check(tower, value, data, *, actor='', apply=False, ledger=None, installed=None):
    results = []

    def examine(name, action, describe=str):
        try:
            result = action()
            results.append((name, True, describe(result)))
            return result
        except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            results.append((name, False, str(exc)))
            return None

    tasks = examine('台账只读', lambda: (ledger if ledger is not None else load_json(tower / '.local/tasks.json'))['tasks'],
                    lambda ts: f'直接读取 JSON，{len(ts)} 条记录；未调用 tasks CLI')
    if not isinstance(tasks, list) or any(not isinstance(t, dict) for t in tasks):
        results.append(('身份', False, 'tasks 必须为对象列表'))
        tasks = None
    match = examine('id+pane+created', lambda: resolve(tasks, '', value, data.get('identity', {})),
                    lambda hit: f'#{hit[1]} / {bound(hit[0])}') if tasks is not None else None
    if match:
        task, display = match

        def routing():
            origin = data.get('origin', {})
            if hub(task) != 'personal':
                read_source(origin.get('source'))
            return parent_for(task, origin.get('parent', ''))

        parent = examine('归属上级', routing)
        examine('用户关线原话', lambda: require_words(data))
        if apply:
            examine('上级执行', lambda: require_actor(actor, parent, task))
        def evidence():
            manifest = data.get('mode') == 'no-code'
            declared = [k for k in ('worktree', 'branch', 'base') if task.get(k)]
            if manifest and declared:
                raise ValueError(f'台账已有本线 Git 资源（{"/".join(declared)}），不能按 no-code 跳过')
            return git.verify(data, task=task)

        examine('Git 与人工收尾复核', evidence)
        examine('遗留交接', lambda: handoffs(data))
        examine('授权收尾', lambda: finish.verify(dict(tasks=tasks), task, data))

        def company():
            if hub(task) == 'personal':
                return '个人线无公司动作'
            decision = data.get('company', {})
            read_source(decision.get('source'))
            if not decision.get('reason'):
                raise ValueError('公司状态缺人工核实理由')
            records_path = tower / '.local/companies.md'
            records = records_path.read_text(encoding='utf-8') if records_path.exists() else ''
            peers = live_peers(task, tasks)
            if peers and decision.get('action') == 'wait':
                expected = [peer_key(t) for t in peers]
                if decision.get('covers') != expected:
                    raise ValueError('公司共享 wait 须逐项核实其他未关闭线，covers 身份清单不符')
            return company_plan(task, tasks, records, decision) or '无须更新（个人无公司/公司无记录）'

        examine('公司共享状态', company)
    examine('安全关闭接口', lambda: adapter.validate(installed) if installed is not None else capabilities())
    return results


def require_words(data):
    words = data.get('user_words')
    if not isinstance(words, str) or not words.strip():
        raise ValueError('缺用户在本会话明确关线的原话；实现授权不等于关线授权')
    return f'人工核实本会话原话：{words}'


def require_actor(actor, parent, task):
    own = os.environ.get('HERDR_PANE_ID')
    errors = []
    if not own or own == task['pane']:
        errors.append('拒绝自关当前 pane，或当前 pane 未核实')
    if actor not in parent_names(parent):
        errors.append('仅已核归属上级可执行')
    if errors:
        raise ValueError('；'.join(errors))
    return actor


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('id', help='台账原生数字或字母 ID')
    p.add_argument('--tower', type=Path, default=Path(__file__).resolve().parents[3])
    p.add_argument('--manifest', type=Path, required=True, help='显式身份与证据清单 v1')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='只读检查（默认）')
    mode.add_argument('--dry-run', action='store_true', help='只读检查并展示完整执行顺序')
    mode.add_argument('--snapshot', action='store_true', help='删除前只读快照，仅输出 stdout')
    mode.add_argument('--apply', action='store_true', help='仅上级；固定 tasks CLI 全流程持台账原锁执行')
    p.add_argument('--actor', default='', help='上级名称声明，不能代替运行上下文核实')
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        data = load_json(args.manifest)
        if data.get('version') != 1:
            raise ValueError('manifest 需要 version=1')
        if args.snapshot:
            tasks = load_json(args.tower / '.local/tasks.json')['tasks']
            resolve(tasks, '', args.id, data.get('identity', {}))
            print(json.dumps(git.snapshot(data), ensure_ascii=False, indent=2))
            return 0
        results = check(args.tower, args.id, data, actor=args.actor, apply=args.apply)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        print(f'阻断：{exc}')
        return 2
    print('检查项 | 结果 | 依据/阻塞')
    for name, ok, detail in results:
        print(f'{name} | {"通过" if ok else "阻断"} | {detail}')
    if args.dry_run:
        print('预演（零写入/零外部变更）：授权收尾归档 → 公司 → tasks → herdr')
        print('授权收尾归档 → 授权临时清理 → 公司 wait/done → tasks 条件关闭（退役 Markdown 不读写）→ herdr pane close')
        print('预演不写入；实际执行仅由固定 tasks CLI 在同一原锁内完成所有步骤。')
    if any(not ok for _, ok, _ in results):
        return 2
    if args.apply:
        try:
            return adapter.apply(args, data)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f'关闭未确认完成：{exc}')
            return 4
    return 0


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    sys.exit(main())
