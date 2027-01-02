"""台账 released[] 的唯一读法：恢复链与收尾 CLI 共用一份判据，避免两处各读一套 schema。

released[] 是停放释放后原编号的去处（活动 tasks[] 里已经没有这条线）：
  {park_id, task_id, generation, handover, resume?, restored?}
`resume` 记这次恢复绑定的代次与在途资源，`restored` 记收尾结果。
读是只读的；唯一的写是 set_hub（补归属），照规矩走 tasks.py 子进程。
"""
import json
import subprocess
import sys
from pathlib import Path

import tower_plugins.parking.park_store as ps


def _data():
    import tower_app.features.web.home.mirror_docs_index as mirror_docs_index
    try:
        with open(mirror_docs_index.tasks_path(), encoding='utf-8') as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def released(park_id):
    """-> 这条停放的已释放记录；没有或重复（坏档）一律 None。"""
    hits = [r for r in _data().get('released') or []
            if isinstance(r, dict) and str(r.get('park_id')) == str(park_id)]
    return hits[0] if len(hits) == 1 else None


def resume_of(park_id):
    """-> 已绑定的恢复代次与在途资源（没有就空 dict）。"""
    got = (released(park_id) or {}).get('resume')
    return got if isinstance(got, dict) else {}


def restored_of(park_id):
    """-> 台账里的收尾结果（权威）；没写过返回 None，不拿作业文件冒充。"""
    got = (released(park_id) or {}).get('restored')
    return got if isinstance(got, dict) and got else None


# ---- 写回：只跑 tasks.py 子进程 ----
# skills 下的脚本不许 import tower_app（见 AGENTS.md），tasks.py 路径也不写死：优先当前这份代码里的
# （worktree 里跑时主树那份还是旧版、没有 park-* 子命令），否则退回主仓库根下的，跟 park_chain 同一套找法。
HUB_CHOICES = ('work', 'personal')
_HERE = Path(__file__).resolve().parents[2]


def tasks_py():
    local = _HERE / 'tower_app' / 'tasks.py'
    return local if local.is_file() else ps.repo_root() / 'tower_app' / 'tasks.py'


def set_hub(task_id, hub):
    """把归属写回台账；不合法值和不认识的 id 当场拒，返回 tasks.py 的原始输出。"""
    hub = str(hub or '')
    if hub not in HUB_CHOICES:
        raise ValueError(f'归属只能是 work 或 personal，收到 {hub!r}')
    if not str(task_id if task_id is not None else '').strip():
        raise ValueError('这条会话没有台账编号，改不了归属')
    out = subprocess.run([sys.executable, str(tasks_py()), 'set', str(task_id), '--hub', hub],
                         capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise ValueError((out.stderr or out.stdout or '台账没写进去').strip()[:300])
    return out.stdout
