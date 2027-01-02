"""mirror_quota_refresh.py — 额度页「立即刷新」按钮的 POST 处理：同步跑一次两个采集器，
把结果写回各自缓存；返回哪个成功哪个失败，前端据此提示。

两个采集器各自有后台线程按周期跑（mirror_usage 每 2 小时、mirror_daily_usage 每 5 分钟），
本模块只是让用户不等周期、手动催一次。ccusage 单次要几十秒，所以前端 fetch 不设短超时，
按钮期间置 disabled 防重复点。
"""
from tower_app.features.web.core import fail_log
import tower_plugins.quota.mirror_daily_usage as mirror_daily_usage
import tower_plugins.quota.mirror_session_days as mirror_session_days
import tower_plugins.quota.mirror_usage as mirror_usage

try:
    import tower_plugins.quota.mirror_agy_quota as mirror_agy_quota  # 版本合入顺序不同，缺了就跳过
except ImportError:
    mirror_agy_quota = None


def post(data):
    """-> (状态码, 正文 JSON)。不收任何字段；每次都跑，不做去重。"""
    if not isinstance(data, dict) or data:
        return 400, "bad request"
    try:
        cost_ok = bool(mirror_usage.refresh())
    except Exception:  # 后台可恢复的异常不该让接口 500
        fail_log.note()
        cost_ok = False
    try:
        daily_ok = bool(mirror_daily_usage.refresh())
    except Exception:
        fail_log.note()
        daily_ok = False
    try:  # agy 要开临时 pane 跑一次 /usage，慢但用户点了就同步催
        agy_ok = bool(mirror_agy_quota and mirror_agy_quota.refresh())
    except Exception:
        fail_log.note()
        agy_ok = False
    try:  # 会话排行：重算今天和昨天（约 20 秒），后台正在跑就不排队
        sess_ok = bool(mirror_session_days.refresh(backfill=0, wait=False))
    except Exception:
        fail_log.note()
        sess_ok = False
    if not (cost_ok or daily_ok or agy_ok or sess_ok):
        return 503, "refresh failed"
    import json
    return 200, json.dumps({"cost": cost_ok, "daily": daily_ok, "agy": agy_ok, "sessions": sess_ok})
