"""pane 实况查询：按工作区显式列 pane，空/残缺/混别的工作区一律当「无法确认」。"""
import json
import os
import re
import subprocess

import tower_plugins.parking.park_handover as ph

WS = re.compile(r'w[A-Za-z0-9]+')


def _ws_of(pane):
    """pane 号 -> 所属工作区；形如 w3J:p5 才算，拿不准给空串（不猜）。"""
    ws = str(pane or '').split(':', 1)[0]
    return ws if WS.fullmatch(ws) else ''


def pane_live(pane, herdr=None):
    """某个 pane 所属工作区的实时 pane 列表 -> (panes, why)。

    panes is None 表示无法确认（herdr 不可用/列表残缺）；[] 表示工作区已不存在（可信地查过）。
    必须显式带 --workspace 列：默认列表可能只覆盖当前工作区，漏掉的别的 space 会被误判成「已关闭」。
    """
    herdr = herdr or str(ph.os.environ.get('HERDR_BIN_PATH') or 'herdr')
    ws = _ws_of(pane)
    if not ws:
        return None, 'pane 号形如 w3J:p5 才查得出工作区，不能确认窗口状态'
    ok, out, err = _run([herdr, 'workspace', 'list'], timeout=10)
    if not ok:
        return None, 'herdr 不可用或已超时，不能确认窗口状态：' + (err or out).strip()[:120]
    try:
        spaces = json.loads(out)['result']['workspaces']
        ids = [w['workspace_id'] for w in spaces if isinstance(w, dict) and isinstance(w.get('workspace_id'), str)]
    except (ValueError, KeyError, TypeError):
        return None, 'herdr 返回的工作区列表无效，不能确认窗口状态'
    if not ids:
        return None, 'herdr 返回的工作区列表是空的，不能确认窗口状态'
    if ws not in ids:
        return [], ''  # 工作区整个没了（可信列表里确实没有它）
    ok, out, err = _run([herdr, 'pane', 'list', '--workspace', ws], timeout=10)
    if not ok:
        return None, 'herdr 不可用时查不到窗口列表，不能确认窗口状态：' + (err or out).strip()[:120]
    try:
        panes = json.loads(out)['result']['panes']
        if not isinstance(panes, list) or not panes:  # 空列表当「全关」会把别的 space 误判
            return None, 'herdr 返回的窗口列表为空，不能确认窗口状态'
        rows = [p for p in panes if isinstance(p, dict) and isinstance(p.get('pane_id'), str)]
    except (ValueError, KeyError, TypeError):
        return None, 'herdr 返回的窗口列表无效，不能确认窗口状态'
    if len(rows) != len(panes) or [p for p in rows if p.get('workspace_id') not in (None, ws)]:
        return None, 'herdr 返回的窗口列表残缺或混了别的工作区，不能确认窗口状态'
    return rows, ''


def _run(cmd, timeout=45):
    """跑一条外部命令 -> (ok, stdout, stderr)。调用方自己决定失败怎么保守处理。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, '', str(exc) or type(exc).__name__
    return r.returncode == 0, r.stdout or '', r.stderr or ''


def pane_gone(pane, herdr=None):
    """-> (gone, why)。查不到、列表残缺、混了别的工作区一律不算已关闭。"""
    panes, why = pane_live(pane, herdr)
    if panes is None:
        return False, why
    if not panes:
        return True, ''  # 工作区整个没了，可信列表里确实没有它
    ids = {p['pane_id'] for p in panes}
    if str(pane) in ids:
        return False, ''
    return True, ''
