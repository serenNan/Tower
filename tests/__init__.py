import atexit
import os
import sys
import tempfile
from pathlib import Path

from tests import _tmp_root
from tower_app import local_config
from tower_app.features.coordination import direct_lane

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = local_config.private_dir()
__path__.append(str(PRIVATE / "tests"))  # 自用部分的测试放那边，同样叫 tests.xxx；没有这个目录就只跑本仓的
sys.path.append(str(PRIVATE / "scripts"))

_tmp_root.install()  # 必须最先：后面建的临时目录都要落在里面
direct_lane.install()  # 直接跑的测试同时最多几条，多的在这里等

os.environ["TOWER_TEST_WHERE"] = "mac"  # 测试里再起 tower-test 时别真去连 Windows

# 只有 macOS 有「路径任何一级都不许是链接」这个选项；个人会话的测试会送到 Windows 上的 Linux 跑，那边用只管末级的代替。
# 真要查中间那几级的用例在那边会红，自动回本机复核。
if not hasattr(os, "O_NOFOLLOW_ANY"):
    os.O_NOFOLLOW_ANY = os.O_NOFOLLOW

# 单测绝不真推 Bark：tg_bark 默认读真实 .local/bark.env，这里全局指向不存在的文件
# （2026-09-13 跑全量单测把假任务「#1 乙方回填」推到了用户手机）。
os.environ.pop("BARK_KEY", None)
os.environ["TOWER_BARK_ENV"] = os.path.join(os.path.dirname(__file__), "_no_bark.env")

# 手机通知的开关：默认指向不存在的文件（等于全开），不读也不写用户真的设置。
if "TOWER_BARK_SWITCH" not in os.environ:
    _switch_tmp = tempfile.TemporaryDirectory(prefix="tower-test-switch-")
    atexit.register(_switch_tmp.cleanup)
    os.environ["TOWER_BARK_SWITCH"] = os.path.join(_switch_tmp.name, "bark-switch.json")

# 会话显示名、分组、标急：默认指向临时文件，不写用户真的那份。
if "TOWER_SESSION_META_FILE" not in os.environ:
    _meta_tmp = tempfile.TemporaryDirectory(prefix="tower-test-meta-")
    atexit.register(_meta_tmp.cleanup)
    os.environ["TOWER_SESSION_META_FILE"] = os.path.join(_meta_tmp.name, "session-meta.json")

# 压好的小图也放临时目录，不碰用户那份。
if "TOWER_SMALL_IMG_DIR" not in os.environ:
    _small_tmp = tempfile.TemporaryDirectory(prefix="tower-test-small-img-")
    atexit.register(_small_tmp.cleanup)
    os.environ["TOWER_SMALL_IMG_DIR"] = os.path.join(_small_tmp.name, "small-img")

# 单测不读真实 .local/tower.env（会话号等个人值）：全局指向不存在的文件，用例要配置时自己设 TOWER_LOCAL_ENV。
os.environ["TOWER_LOCAL_ENV"] = os.path.join(os.path.dirname(__file__), "_no_tower.env")
# 会话号也别从宿主进程环境漏进来：用例需要时自己设（真号下测试可能误发到真实会话）。
os.environ.pop("TOWER_TG_CHAT", None)
os.environ.pop("TELEGRAM_CHAT_ID", None)

# 单测不往真实 .local/mirror-timing.log 写切换耗时
os.environ["TOWER_MIRROR_TIMING"] = os.devnull

# 新增桌面发现只在 fake socket / 显式 fixture 上运行，单测不连接真实 Codex daemon。
os.environ["TOWER_CODEX_SOCKET"] = os.path.join(os.path.dirname(__file__), "_no_codex.sock")

# 导航会建立已读基线，默认只写临时目录；调用方显式配置的隔离目录优先。
if "TOWER_ISSUES_DIR" not in os.environ:
    _issues_tmp = tempfile.TemporaryDirectory(prefix="tower-test-issues-")
    atexit.register(_issues_tmp.cleanup)
    os.environ["TOWER_ISSUES_DIR"] = _issues_tmp.name

# 会话列表未读的已看快照：渲染列表/打开会话都会写，默认只写临时目录；调用方显式配置的优先。
if "TOWER_SESSION_SEEN" not in os.environ:
    _seen_tmp = tempfile.TemporaryDirectory(prefix="tower-test-seen-")
    atexit.register(_seen_tmp.cleanup)
    os.environ["TOWER_SESSION_SEEN"] = os.path.join(_seen_tmp.name, "session_seen.json")

# 外观偏好同步：整页都会带上，测试只看临时的空文件。
if "TOWER_UI_PREFS" not in os.environ:
    _prefs_tmp = tempfile.TemporaryDirectory(prefix="tower-test-ui-prefs-")
    atexit.register(_prefs_tmp.cleanup)
    os.environ["TOWER_UI_PREFS"] = os.path.join(_prefs_tmp.name, "ui-prefs.json")

# 语音主动播报跟踪目录：打开会话会写已读记录，测试不许碰线上 .local/voice-follow。
if "TOWER_VOICE_FOLLOW_DIR" not in os.environ:
    _follow_tmp = tempfile.TemporaryDirectory(prefix="tower-test-voice-follow-")
    atexit.register(_follow_tmp.cleanup)
    os.environ["TOWER_VOICE_FOLLOW_DIR"] = _follow_tmp.name

# 会话停放存档目录：语音前台会读停放清单，测试不许读线上 .local/parking。
if "TOWER_PARKING_ROOT" not in os.environ:
    _parking_tmp = tempfile.TemporaryDirectory(prefix="tower-test-parking-")
    atexit.register(_parking_tmp.cleanup)
    os.environ["TOWER_PARKING_ROOT"] = _parking_tmp.name

# 服务 main() 启动会轮转 launchd 日志；worktree 里 log_dir() 会截回主仓库 .local，真调 main 的测试会把线上日志截空。
# 默认只写临时目录；调用方显式配置的 TOWER_LOG_DIR 优先。
if "TOWER_LOG_DIR" not in os.environ:
    _log_tmp = tempfile.TemporaryDirectory(prefix="tower-test-logs-")
    atexit.register(_log_tmp.cleanup)
    os.environ["TOWER_LOG_DIR"] = _log_tmp.name

# 页面外置出来的样式/脚本文件：默认写主仓库 .local，测试只写临时目录。
if "TOWER_PAGE_ASSETS_DIR" not in os.environ:
    _assets_tmp = tempfile.TemporaryDirectory(prefix="tower-test-assets-")
    atexit.register(_assets_tmp.cleanup)
    os.environ["TOWER_PAGE_ASSETS_DIR"] = _assets_tmp.name

# 发送回执：默认写主仓库 .local，测试不许碰线上那份。
if "TOWER_SEND_RECEIPTS" not in os.environ:
    _receipts_tmp = tempfile.TemporaryDirectory(prefix="tower-test-receipts-")
    atexit.register(_receipts_tmp.cleanup)
    os.environ["TOWER_SEND_RECEIPTS"] = os.path.join(_receipts_tmp.name, "send-receipts.json")

# 切换模型 / 档位的记号：默认写主仓库 .local，测试不许碰线上那份。
if "TOWER_EFFORT_NOTE" not in os.environ:
    _enote_tmp = tempfile.TemporaryDirectory(prefix="tower-test-effort-note-")
    atexit.register(_enote_tmp.cleanup)
    os.environ["TOWER_EFFORT_NOTE"] = os.path.join(_enote_tmp.name, "effort-note.json")

# 管家绑定与同目录的快捷记账库：默认读主仓库真实 .local，页面测试会混进用户真的「待核对」账单。
if "TOWER_STEWARD_FILE" not in os.environ:
    _steward_tmp = tempfile.TemporaryDirectory(prefix="tower-test-steward-")
    atexit.register(_steward_tmp.cleanup)
    os.environ["TOWER_STEWARD_FILE"] = os.path.join(_steward_tmp.name, "steward.json")

# 重启交接缓存用完即删：测试真调 main() 时不许碰线上那份。
os.environ.setdefault("TOWER_WARM_STATE", os.path.join(os.path.dirname(__file__), "_no_warm_state.pickle"))

# 业务模块开关：单测默认全开，不读真实 .local/features.json；要测关闭态的用例自己指向临时文件。
os.environ["TOWER_FEATURES_FILE"] = os.path.join(os.path.dirname(__file__), "_no_features.json")

# 原生回退状态严格隔离真实用户目录。
_canonical_tmp = tempfile.TemporaryDirectory(prefix="tower-test-canonical-")
atexit.register(_canonical_tmp.cleanup)
os.environ["TOWER_CODEX_CANONICAL_DIR"] = _canonical_tmp.name

# 每个页面的导航栏都要数「接单」的新单：默认不读主仓库真实单子，日志也别落进仓库。
if "TOWER_ORDERS_DIR" not in os.environ:
    _orders_tmp = tempfile.TemporaryDirectory(prefix="tower-test-orders-")
    atexit.register(_orders_tmp.cleanup)
    os.environ["TOWER_ORDERS_DIR"] = os.path.join(_orders_tmp.name, "none")
