"""mirror_perf 的纯解析：sysctl / vm_stat / ps 文本 -> 结构化数据，不跑命令。"""
import os
import re
from pathlib import Path


def _bytes(value, unit='B'):
    return float(value) * 1024 ** {'B': 0, 'K': 1, 'M': 2, 'G': 3, 'T': 4}[unit.upper()]


def parse_sysctl(text):
    fields = dict(line.split(':', 1) for line in text.splitlines() if ':' in line)
    swap = fields['vm.swapusage']
    sizes = {k: _bytes(v, unit) for k, v, unit in re.findall(r'(total|used)\s*=\s*([\d.]+)([BKMG])', swap)}
    total, used = sizes['total'], sizes['used']
    pressure = int(fields['kern.memorystatus_vm_pressure_level'])
    return {'pressure': {'value': pressure, 'label': {1: '正常', 2: '警告', 4: '严重'}[pressure]},
            'swap': {'used': used, 'total': total, 'percent': used / total * 100 if total else 0},
            'load': {'one': float(re.search(r'\{\s*([\d.]+)', fields['vm.loadavg'])[1]), 'cores': os.cpu_count() or 1},
            'memory': {'total': int(fields['hw.memsize'])}}


def parse_vm_stat(text, total):
    page = int(re.search(r'page size of (\d+) bytes', text)[1])
    pages = {name: int(value) for name, value in re.findall(r'^([^:\n]+):\s*(\d+)\.', text, re.M)}
    free = (pages['Pages free'] + pages.get('Pages speculative', 0)) * page
    return {'total': total, 'used': max(0, total - free), 'compressed': pages['Pages occupied by compressor'] * page}


def _cpu_time(value):
    days, _, rest = value.rpartition('-')
    parts = [float(n) for n in rest.split(':')]
    return (int(days) * 86400 if days else 0) + sum(n * 60 ** i for i, n in enumerate(reversed(parts)))


_TIME_RE = re.compile(r'^(?:\d+-)?\d+:[\d:.]+$')


def _split_ps_row(line):
    """6 列（pid uid rss cpu time comm）或旧 5 列（无 uid）；uid 可为负数（如 macOS nobody=-2）。"""
    parts = line.split(None, 5)
    if len(parts) == 6 and _TIME_RE.match(parts[4]) and parts[1].lstrip('-').isdigit():
        float(parts[3])
        return parts[0], int(parts[1]), parts[2], parts[3], parts[4], parts[5]
    pid, rss, cpu, used, comm = line.split(None, 4)
    return pid, None, rss, cpu, used, comm


def parse_ps(text):
    rows = []
    for line in text.splitlines():
        try:
            pid, uid, rss, cpu, used, comm = _split_ps_row(line)
            rows.append({'pid': int(pid), 'uid': uid, 'rss': int(rss) * 1024, 'cpu': float(cpu),
                         'time': _cpu_time(used), 'name': Path(comm).name, 'comm': comm})
        except (ValueError, TypeError):
            continue
    return rows
