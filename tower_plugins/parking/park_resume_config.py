"""恢复参数与来源只读装配。"""
import re

from tower_app.features.sessions import session_panes
import tower_plugins.parking.park_ack as park_ack
import tower_plugins.parking.park_ledger as park_ledger
import tower_plugins.parking.park_store as ps

SAFE = re.compile(r'(?!-)[\w./:@+=-]+')

def _safe(value):
    value = str(value or '')
    return value if SAFE.fullmatch(value) else ''


def _doc_body(park_id):
    return ps.load(park_id)[1]


def _released(park_id):
    """台账里的已释放记录 + 文档元信息：恢复要的 cwd/模型/档位以文档为准（共用 park_ledger 的读法）。"""
    return park_ledger.released(park_id), ps.load(park_id)[0]


_agent_args = session_panes.agent_args  # 拼起会话参数只有一份，接管和停放恢复共用
