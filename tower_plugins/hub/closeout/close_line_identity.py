"""close-line 的唯一身份、来源及个人 Markdown 操作。"""
import os
import re
import tempfile
from pathlib import Path
import tower_app.features.coordination.ledger.task_id as ids

hub = ids.hub_of


def bound(task):
    result = {k: task.get(k) for k in ('id', 'pane', 'created')}
    if any(not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v).strip()
           for v in result.values()):
        raise ValueError('缺少稳定身份 id/pane/created')
    result['id'] = ids.normalize(result['id'])
    if any(any(c in str(v) for c in '\r\n|<>') for v in result.values()):
        raise ValueError('身份含不合法分隔符')
    return {k: str(v) for k, v in result.items()}


def matches(pool, expected):
    """按原始 id/pane/created 筛候选；不校验，同号残缺历史项不会抛错。"""
    def same(task):
        try:
            return (str(ids.normalize(task.get('id'))) == expected['id'] and
                    all(str(task.get(k)) == expected[k] for k in ('pane', 'created')))
        except ValueError:
            return False
    return [t for t in pool if same(t)]


def read_source(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError('来源必须是显式绝对文件路径')
    if not Path(value).read_text(encoding='utf-8').strip():
        raise ValueError(f'来源为空：{value}')
    return value


NO_ACCEPT = ('未接受', '未接收', '尚未接受', '尚未接收', '没接收', '不接受')
NO_CLEANUP = ('仍有未提交', '尚未清理', '尚未运行merge_small', '尚未运行 merge_small')


def denies_accept(text):
    """只认明说“未接受/未接收”；不当作肯定证明。"""
    return any(w in text for w in NO_ACCEPT)


def denies_cleanup(text):
    """只认明说未清理/未跑 merge_small；与接收词表分开，互不误伤。"""
    return any(w in text for w in NO_CLEANUP)


def rows(text):
    section = ''
    result = []
    for index, line in enumerate(text.splitlines(keepends=True)):
        if line.startswith('## '):
            section = line.strip()[3:]
        if not line.lstrip().startswith('|'):
            continue
        cells = line.split('|')
        if len(cells) < 6:
            continue
        letter, title, pane, tid = (c.strip() for c in cells[1:5])
        if re.fullmatch('[A-Z]+', letter) and re.fullmatch(r'(?:[1-9]\d*|[A-Z]+)', tid):
            marker = re.search(r'<!-- close-line-created:(.*?) -->', line)
            result.append(dict(index=index, letter=letter, title=title, pane=pane, id=tid,
                               section=section, created=marker.group(1) if marker else ''))
    return result


def row_id_matches(row, task):
    if row['id'] == str(task['id']):
        return True
    return (row['letter'] == str(task['id']) and
            str(task.get('legacy_id', '')) == row['id'])


def resolve(tasks, markdown, value, expected):
    value = str(ids.normalize(value))
    if not re.fullmatch(r'(?:[1-9]\d*|[A-Z]+)', value):
        raise ValueError('编号须为正整数或大写字母')
    expected = bound(expected)
    # Markdown 参数仅保留调用兼容；退役文件不再参与身份或展示编号。
    pool = [t for t in tasks if str(t.get('id')) == value]
    hits = matches(pool, expected)
    if len(hits) != 1 or bound(hits[0]) != expected:
        if not pool:
            raise ValueError(f'台账无 #{value} 这一条，可能编号已变更')
        got = [(t.get('pane'), t.get('created')) for t in pool]
        raise ValueError(f'#{value} 身份不符：请求 pane/created = '
                         f'({expected["pane"]}, {expected["created"]})，台账现值 = {got}')
    task = hits[0]
    if task.get('state') == 'closed' and any(t is not task and t.get('state') != 'closed' for t in pool):
        raise ValueError('编号已有新线，拒绝旧 closed 请求')
    # 与锁内严格 apply 对齐：同 pane 任一其他记录（含已关闭历史）都拒绝，不放宽 apply。
    same_pane = [t for t in tasks if t is not task and t.get('pane') == task.get('pane')]
    if same_pane:
        raise ValueError(f'pane 身份重复：{"、".join(str(t.get("id")) for t in same_pane)}')
    return task, value


# 个人线上级会话名：改名后叫「个人总管」，仍兼容在跑的旧名会话，两边都认
PERSONAL_PARENT = '个人总管'
PERSONAL_PARENT_NAMES = frozenset(('个人总管', '想法总管'))


def parent_names(parent):
    """执行关线时可用哪个名义：个人线两个中文名都认，其余只认登记值本身。"""
    if parent in PERSONAL_PARENT_NAMES:
        return set(PERSONAL_PARENT_NAMES)
    return {parent} if parent else set()


def parent_for(task, origin):
    if hub(task) == 'personal':
        return PERSONAL_PARENT
    if hub(task) != 'work' or origin not in ('问题台', '工作总管'):
        raise ValueError('归属/开线来源不明确，须显式核实上级')
    return origin


def personal_move(text, task, display):
    binding = bound(task)
    matches = [r for r in rows(text) if (r['letter'] == display or r['id'] == binding['id']) and
               r['pane'] == binding['pane'] and (not r['created'] or r['created'] == binding['created'])]
    if len(matches) != 1:
        raise ValueError('个人 Markdown 不是唯一行，不能移动')
    row = matches[0]
    if not row_id_matches(row, task) or (row['pane'], row['letter']) != (binding['pane'], display):
        raise ValueError('个人 Markdown 身份冲突')
    if row['section'] == '已关':
        if row['created'] != binding['created']:
            raise ValueError('已关行缺少匹配的 created，不能认作重复执行')
        return text
    if row['section'] != '在跑' or text.count('## 已关\n') != 1:
        raise ValueError('缺少唯一在跑/已关分区')
    lines = text.splitlines(keepends=True)
    line = lines.pop(row['index']).rstrip('\n')
    line += f" <!-- close-line-created:{binding['created']} -->\n"
    dest = lines.index('## 已关\n') + 1
    lines.insert(dest, line)
    return ''.join(lines)


def move_personal(path, task, display):
    path = Path(path)
    old = path.read_text(encoding='utf-8')
    new = personal_move(old, task, display)
    if new == old:
        return
    fd, tmp = tempfile.mkstemp(prefix='.close-line-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(new)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(tmp, path.stat().st_mode & 0o777)
        if path.read_text(encoding='utf-8') != old:
            raise ValueError('Markdown 并发变化，拒绝覆盖，请重新检查')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
