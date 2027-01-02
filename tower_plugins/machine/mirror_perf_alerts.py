"""扩展内存异常采集与识别：补足 fseventsd / Finder / 微软更新 / 高并发 pytest 盲区，并附读 iOS 证书剩余天数。"""
import json
import os
import re
import time
from pathlib import Path

from tower_plugins.machine.mirror_perf_apps import is_pytest
import tower_app.features.web.core.mirror_docs as docs

M = 1024 ** 2
G = 1024 ** 3
LARK_WARN = 4 * G    # 飞书全家合计
CHROME_WARN = 8 * G  # 你自己的 Chrome 合计（不含自动化/测试浏览器）
_TOP_MEM_RE = re.compile(r'^\s*(\d+)\s+([\d.]+)([BKMGT]?)[+-]?\s*$', re.M)
_PYTEST_HIGH_N_RE = re.compile(r'-n(?:\s+|=)(auto|[3-9]|\d{2,})(?:\s|$)')
_UNIT = {'': 1, 'B': 1, 'K': 1024, 'M': M, 'G': G, 'T': 1024 ** 4}


def parse_top_mem(text):
    """解析 `top -l 1 -stats pid,mem` 输出 -> {pid: bytes}。"""
    out = {}
    for pid, val, unit in _TOP_MEM_RE.findall(text):
        out[int(pid)] = float(val) * _UNIT[unit.upper()]
    return out


def _fmt_mem(n):
    return f'{n / G:.1f}G' if n >= G else f'{n / M:.0f}M'


def detect_alerts(procs, args, memory, ios_cert=None, pytest_totals=None, app_memory=None):
    """识别导致卡死的典型异常进程及快过期的 iOS 证书，按严重度（critical > warning）与内存降序返回。
    pytest_totals：{pid: 该进程及子孙合计}；app_memory：{'飞书'/'Chrome': 应用合计}。"""
    alerts, pytest_totals, app_memory = [], pytest_totals or {}, app_memory or {}
    pytest_by_n = {}
    for proc in procs:
        pid, name = proc['pid'], proc['name']
        mem = memory.get(pid, proc['rss'])
        cmd = args.get(pid, '')
        if name == 'fseventsd' and mem >= 2 * G:
            lvl = 'critical' if mem >= 5 * G else 'warning'
            alerts.append({'kind': 'fseventsd', 'level': lvl, 'pid': pid, 'memory': mem,
                           'text': f'fseventsd 占 {_fmt_mem(mem)} · 建议重启它'})
        elif name == 'Finder' and mem >= 2 * G:
            lvl = 'critical' if mem >= 5 * G else 'warning'
            alerts.append({'kind': 'finder', 'level': lvl, 'pid': pid, 'memory': mem,
                           'text': f'Finder 占 {_fmt_mem(mem)} · 建议 killall Finder'})
        elif (name == 'Microsoft Update Assistant' or 'Microsoft Update Assistant' in cmd) and mem >= 512 * M:
            alerts.append({'kind': 'ms_update', 'level': 'warning', 'pid': pid, 'memory': mem,
                           'text': f'Microsoft Update Assistant 占 {_fmt_mem(mem)} · 建议禁用自动更新'})
        elif is_pytest(cmd):
            m = _PYTEST_HIGH_N_RE.search(cmd)
            if m:
                n_val = m.group(1)
                is_py = 'python' in name.lower()
                mem = max(mem, pytest_totals.get(pid, 0))
                item = {'kind': 'pytest_high_n', 'level': 'warning', 'pid': pid, 'memory': mem,
                        'text': f'pytest 高并发 (-n {n_val}) 占 {_fmt_mem(mem)}'}
                prev = pytest_by_n.get(n_val)
                # 同并发数去重：优先保留 python 主进程（而非外层 zsh/sh），同级保留内存更大者
                if prev is None or (is_py, mem) > prev[0]:
                    pytest_by_n[n_val] = ((is_py, mem), item)
    alerts.extend(item for _, item in pytest_by_n.values())
    lark, chrome = app_memory.get('飞书', 0), app_memory.get('Chrome', 0)
    if lark >= LARK_WARN:
        alerts.append({'kind': 'lark', 'level': 'warning', 'pid': 0, 'memory': lark,
                       'text': f'飞书 占 {_fmt_mem(lark)} · 建议重启飞书'})
    if chrome >= CHROME_WARN:
        alerts.append({'kind': 'chrome', 'level': 'warning', 'pid': 0, 'memory': chrome,
                       'text': f'Chrome 占 {_fmt_mem(chrome)} · 去 Chrome 菜单 窗口→任务管理器 关大标签'})
    if ios_cert and not ios_cert.get('running') and ios_cert.get('status') in ('soon', 'expired'):
        if ios_cert['status'] == 'expired':
            text = '手机 App 证书已过期 · 建议立即续签'
        else:
            text = f"手机 App 证书仅剩 {ios_cert['left_days']:.1f} 天 · 建议立即续签"
        alerts.append({'kind': 'ios_cert', 'level': 'critical', 'pid': 0, 'memory': 0, 'text': text})
    alerts.sort(key=lambda item: (0 if item['level'] == 'critical' else 1, -item['memory']))
    return alerts


def _ios_state_path():
    override = os.environ.get('TOWER_IOS_REINSTALL_STATE')
    return Path(override) if override else docs.main_repo() / '.local' / 'ios-reinstall.json'


def _ios_running_target(procs, args):
    """-> (是否有续签进程在跑, 若只跑单台则返回其 udid 否则空串)。"""
    for p in (procs or []):
        cmd = (args or {}).get(p['pid'], '')
        if 'ios_reinstall.py' not in cmd:
            continue
        parts = cmd.split()
        for i, tok in enumerate(parts):
            if tok == '--device' and i + 1 < len(parts):
                return True, parts[i + 1]
            if tok.startswith('--device='):
                return True, tok.split('=', 1)[1]
        return True, ''
    return False, ''


def _ios_device_row(udid, info, exp, last_ok, ts, running, running_target):
    name = (info.get('name') or '').strip() if isinstance(info, dict) else ''
    if not name:
        tail = udid[-4:] if len(udid) >= 4 else udid
        name = f'iOS 设备（{tail}）'
    dev_running = running and (not running_target or running_target == udid)
    if not dev_running and isinstance(info, dict) and info.get('status') == 'running':
        dev_running = False  # 进程已结束但状态停在 running，按实际到期日回落
    err = (info.get('error') or '').strip() if isinstance(info, dict) else ''
    raw_status = (info.get('status') or '') if isinstance(info, dict) else ''
    left = round((exp - ts) / 86400, 1) if exp is not None else None
    exp_text = time.strftime('%m-%d %H:%M', time.localtime(exp)) if exp is not None else ''
    if dev_running:
        status, label = 'running', '续签中…'
    elif raw_status == 'failed' and err:
        status = 'failed'
        label = f'续签失败（当前剩 {left:.1f} 天）' if left is not None and exp > ts else ('续签失败（已过期）' if left is not None else '续签失败')
    elif exp is None:
        status, label = 'unknown', '无记录'
    elif exp <= ts:
        status, label = 'expired', '已过期'
    elif left <= 2:
        status, label = 'soon', f'剩余 {left:.1f} 天（快过期）'
    else:
        status, label = 'ok', f'剩余 {left:.1f} 天'
    return {
        'udid': udid,
        'name': name,
        'status': status,
        'label': label,
        'error': err if status == 'failed' else '',
        'left_days': left,
        'expires_at': exp,
        'expires_text': exp_text,
        'last_ok_at': last_ok,
        'running': dev_running,
    }


def ios_cert_status(now=None, procs=None, args=None):
    """读取 .local/ios-reinstall.json，按设备拆出独立续签状态与剩余天数，同时保留汇总字段。"""
    ts = time.time() if now is None else now
    running, running_target = _ios_running_target(procs, args)
    try:
        raw = json.loads(_ios_state_path().read_text(encoding='utf-8'))
        if not isinstance(raw, dict):
            raw = {}
    except (OSError, ValueError, TypeError):
        raw = {}
    expires_map = raw.get('expires') if isinstance(raw.get('expires'), dict) else {}
    dev_map = raw.get('devices') if isinstance(raw.get('devices'), dict) else {}
    udids = []
    for k in list(dev_map.keys()) + list(expires_map.keys()):
        if isinstance(k, str) and k and k not in udids:
            udids.append(k)
    devices = []
    ends = []
    for udid in udids:
        info = dev_map.get(udid) if isinstance(dev_map.get(udid), dict) else {}
        exp_val = expires_map.get(udid)
        if exp_val is None and isinstance(info, dict):
            exp_val = info.get('expires_at')
        try:
            exp = float(exp_val) if exp_val is not None else None
        except (ValueError, TypeError):
            exp = None
        if exp is not None:
            ends.append(exp)
        ok_val = info.get('last_ok_at') if isinstance(info, dict) else None
        if ok_val is None and isinstance(raw.get(udid), (int, float)):
            ok_val = raw.get(udid)
        devices.append(_ios_device_row(udid, info, exp, ok_val, ts, running, running_target))
    left = round((min(ends) - ts) / 86400, 1) if ends else None
    failed_n = sum(1 for d in devices if d['status'] == 'failed')
    ok_n = sum(1 for d in devices if d['status'] == 'ok')
    if running:
        status, label = 'running', '续签重装中…'
    elif left is None and not devices:
        status, label = 'unknown', '无记录'
    elif ends and min(ends) <= ts:
        status, label = 'expired', '已过期'
    elif left is not None and left <= 2:
        status, label = 'soon', f'剩余 {left:.1f} 天（快过期）'
    elif failed_n and ok_n:
        status, label = 'partial', f'{ok_n}/{len(devices)} 台正常 · {failed_n} 台失败'
    elif failed_n:
        status, label = 'failed', f'{failed_n} 台续签失败'
    elif left is not None:
        status, label = 'ok', f'剩余 {left:.1f} 天'
    else:
        status, label = 'unknown', '无记录'
    return {
        'left_days': left,
        'running': running,
        'running_device': running_target,
        'status': status,
        'label': label,
        'devices': devices,
    }
