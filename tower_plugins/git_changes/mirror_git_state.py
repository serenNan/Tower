"""从同一 porcelain v2 输出取得 HEAD 身份与状态；兼容旧 v1 统计/分组解析器。"""
import re

from tower_plugins.git_changes.mirror_git_run import GitError

STATUS_ARGS = ('status', '--porcelain=v2', '--branch', '-z', '--untracked-files=all')
OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')


def read_status(run):
    """run(*argv) -> text；失败沿用调用方异常，不把缺失/坏 header 当作 clean。"""
    headers, rows = {}, []
    entries = iter(run(*STATUS_ARGS).split('\0'))
    for row in entries:
        if not row:
            continue
        if row.startswith('# '):
            key, _, value = row[2:].partition(' ')
            headers[key] = value
        elif row.startswith('? '):
            rows.append('?? ' + row[2:])
        elif row.startswith('! '):
            continue
        elif row[:2] in ('1 ', '2 ', 'u '):
            # v2 的固定列以空格分割，路径列可含空格/换行；rename 的来源路径另占 NUL 项。
            count = {'1': 8, '2': 9, 'u': 10}[row[0]]
            fields = row.split(' ', count)
            if len(fields) != count + 1:
                raise GitError('Git 状态格式异常', incomplete=True)
            rows.append(fields[1].replace('.', ' ') + ' ' + fields[-1])
            if row[0] == '2':
                source = next(entries, None)
                if source is None:
                    raise GitError('Git 状态格式异常', incomplete=True)
                rows.append(source)
        else:
            raise GitError('Git 状态格式异常', incomplete=True)
    branch, head = headers.get('branch.head'), headers.get('branch.oid')
    if not branch or not (head == '(initial)' or OID.fullmatch(head or '')):
        raise GitError('Git HEAD 不可读', incomplete=True)
    detached = branch == '(detached)' and head != '(initial)'
    if branch == '(detached)' and not detached:
        raise GitError('Git HEAD 不可读', incomplete=True)
    return dict(branch='' if detached else branch, head=None if head == '(initial)' else head,
                detached=detached), ''.join(row + '\0' for row in rows)
