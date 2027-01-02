"""直接跑的单测也领位子：同时最多几条跟着测试档位走（流畅 3、均衡 4、放开 8），多出来的先等。

tests 包一加载就领；全量入口 tests/run_all.py 整轮只领一次。位子是文件锁，进程退出（含被强杀）自动归还；
等满 5 分钟直接放行，不会因为排队跑不成。走 tower-test 的、测试里再起的测试进程、xdist 工作进程都跳过，
免得重复占位、互相等。用户标了「急」的会话在等时，空出来的位子先给它。TOWER_TEST_DIRECT_LANE=0 关掉。等过的记一行到 tower-test 的日志。"""
import os
import sys
import time
import uuid

LANES = 3  # 流畅档；更高的档位按档位数
MAX_WAIT = 300
POLL = .5
HELD = "TOWER_TEST_LANE"  # 子进程据此知道外层已经领过（或等过）
SKIP = (HELD, "TOWER_TEST_RUN_ID", "TOWER_TEST_PARENT_TICKET", "PYTEST_XDIST_WORKER")


def _gate():
    from tower_app.features.coordination import heavy_gate  # 依赖 fcntl，Windows 上不能一开头就导入
    return heavy_gate


def take(urgent=False):
    """领到返回锁的 fd（留着别关，进程退出即归还）；满了、或该让「急」的先领，返回 None。"""
    budget = _gate().budget
    directory = budget.lock_dir()
    directory.mkdir(parents=True, exist_ok=True)
    for _ in range(20):  # 闸门平时几毫秒就放；真被卡住也不死等，算这次没领到
        if (gate := budget.try_lock(directory / "admission.lock")) is not None:
            break
        time.sleep(.05)
    else:
        return None
    try:
        if not urgent and _gate().priority._waiting(directory, "direct", "urgent"):
            return None
        with budget._available(directory, "direct") as free:
            used = max(budget.LIMITS) - len(free)  # 八个都数：降档前领的也算
            return free.pop(0)[1] if used < max(LANES, budget._limit()) else None
    finally:
        os.close(gate)


def install():
    if sys.platform != "darwin" or os.environ.get("TOWER_TEST_DIRECT_LANE") == "0" or any(map(os.environ.get, SKIP)):
        return
    start = time.monotonic()
    limit = float(os.environ.get("TOWER_TEST_DIRECT_WAIT", MAX_WAIT))
    waited, mark = 0, None
    try:
        urgent = _gate().priority.is_urgent()
        while (fd := take(urgent)) is None and waited < limit:
            if not waited:
                if urgent:  # 举着牌子等，别人见了就让
                    mark = _gate().budget.try_lock(_gate().budget.lock_dir() / "urgent-waiting-direct.lock", shared=True)
                print(f"已有 {max(LANES, _gate().budget._limit())} 条测试在直接跑，先等空位（最多 {limit:.0f} 秒，到点直接跑）",
                      file=sys.stderr, flush=True)
            time.sleep(POLL)
            waited = time.monotonic() - start
    except OSError as exc:
        print(f"测试领位子失败，直接跑：{exc}", file=sys.stderr)
        return
    finally:
        if mark is not None:
            os.close(mark)
    os.environ[HELD] = "1"
    if waited:
        _gate()._log(f"[{uuid.uuid4().hex[:8]}] direct waited={waited:.0f}s got={'timeout' if fd is None else 'lane'} "
                     f"cwd={os.getcwd()} cmd={' '.join(sys.argv)[:200]}")
