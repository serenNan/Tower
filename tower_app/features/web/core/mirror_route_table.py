"""mirror_route_table.py — mirror_server.Handler 的路由表：路径 -> Handler 方法名（字符串，不 import 任何处理模块）。
GET 先查 GET_EXACT 再按 get_name 的前缀/正则；POST 由 post_target 一次判出白名单与处理方法，顺序同拆分前的 do_POST：
停放发起/恢复/确认删除 > POST_EXACT > /s/<pane>/动作 > 任务中控前缀 > 转发兜底（/focus 与停放状态查询）。
公司 / 问题 / 额度 / 待办 / 停放 / 提醒等业务模块的路由注册集中在 BIZ_GET、BIZ_POST；
按模块开关的路径另登记在 OPTIONAL_GET / OPTIONAL_POST（不进热路径查表，由 mirror_server 分发前统一拦）。"""
import re
from urllib.parse import unquote

import tower_app.features.web.core.mirror_pwa as mirror_pwa
import tower_app.features.web.core.mirror_plugins as plugins
import tower_app.features.web.core.mirror_remote as remote
from tower_app.features.web.core.mirror_session_id import URL_RE

GET_EXACT = {
    "/sessions/directory": "_g_directory",  # 窗格 -> 会话编号，电脑端内置浏览器核对「哪个窗格是哪个会话」
    "/nav.json": "_g_nav", "/models": "_g_models", "/mirror/version": "_g_version", "/mirror/css": "_g_css", "/mirror/changelog": "_g_changelog", "/ui-prefs": "_g_ui_prefs",
    "/plugins": "_g_plugins", "/plugins/m": "_g_plugins_m",  # 转到设置里的「插件」；/m 是那一栏的内容、哪些关着、哪个出过错
    "/themes": "_g_themes",  # 设置 → 外观：主题列表与样式片段
    "/": "_g_home", "/b": "_g_home", "/s": "_g_sess_home", "/palette/m": "_g_palette", "/waitlist/m": "_g_waitlist", "/side/m": "_g_side", "/t": "_g_timing",
    "/open-config": "_g_open_config",  # 「打开方式」配置 + 可选项 + 本机已装 App（设置页、顶栏打开钮、文件卡片共用）
    "/ai-tools": "_g_ai_tools",  # 设置 → AI 工具：装没装、登没登、开着几条会话
    "/small-model": "_g_small_model",  # 核心共用「小模型设置」（地址、模型、钥匙状态）
    "/open-apps": "_g_open_apps",  # 「用 App 打开」下拉：本机已装白名单 App 清单（只读，图标另见 /open-app-icon/）
}
BIZ_GET = {  # 业务模块
}
GET_EXACT.update(BIZ_GET)

POST_EXACT = {
    "/sessions/new": "_p_new_session", "/sessions/tag": "_p_session_tag", "/sessions/meta": "_p_session_meta", "/pins": "_p_pin",
    "/pins/order": "_p_pin_order", "/open": "_p_open", "/open-config": "_p_open_config", "/open-worktree": "_p_open_worktree",
    "/plugins": "_p_plugins",  # 设置 → 插件：开关一个插件
    "/ui-prefs": "_p_ui_prefs",  # 外观偏好多端同步，见 ui_prefs
    "/themes/snippets": "_p_theme_snippets",  # 设置 → 外观：开关样式片段
    "/small-model": "_p_small_model",  # 设置 → 小模型：保存共用小模型配置
    "/table/export": "_p_table_export",  # 表格导出 CSV：本机落盘 ~/Downloads，远程走兼容下载
    "/table/reveal": "_p_table_reveal",  # 表格导出后一键在访达中显示（白名单校验）
}
BIZ_POST = {  # 业务模块
}
POST_EXACT.update(BIZ_POST)
# 受业务开关（mirror_features）管的路径 -> 开关名；关闭时 mirror_server 在分发前按未注册处理（404）。quota 接开关时加在这里
OPTIONAL_GET = {}  # 路径 -> 业务开关名；插件的在下面补进来
OPTIONAL_PREFIX = dict(plugins.PREFIX_OWNER)  # 一类地址（/* 结尾）归哪个插件
OPTIONAL_POST = {}

GET_EXACT.update({path: "_g_plugin" for method, path in plugins.ROUTES if method == "GET"})
POST_EXACT.update({path: "_p_plugin" for method, path in plugins.ROUTES if method == "POST"})
OPTIONAL_GET.update(plugins.OWNER)
OPTIONAL_POST.update(plugins.OWNER)


def optional_get(path):
    """路径归哪个业务开关（不归任何开关返回 None）：精确路径查 OPTIONAL_GET，其次前缀表。"""
    return OPTIONAL_GET.get(path) or next((name for prefix, name in OPTIONAL_PREFIX.items() if path.startswith(prefix)), None)


def optional_post(path):
    return OPTIONAL_POST.get(path) or next((name for prefix, name in OPTIONAL_PREFIX.items() if path.startswith(prefix)), None)


_CLOSE = re.compile(rf"^/s/({URL_RE})/close$")  # 关闭会话：GET 取身份、POST 重核后动作
_SAY = re.compile(rf"^/s/({URL_RE})/(send|send-dismiss|queue-take|aw-done|choose|stop|key|undo|rewind|upload|background|mode|model|modelcancel|gitwt)$")
_S_PLUGIN = re.compile(rf"^/s/({URL_RE})/([a-z][a-z0-9-]*)$")
_SESSIONS_PLUGIN = re.compile(r"^/sessions/([a-z][a-z0-9-]*)$")


def get_name(path):
    """GET_EXACT 没命中时的前缀/正则分发；都不是就当 /f /v 文件路径（认不出由它回 404）。"""
    if path.startswith("/sessions/new/"): return "_g_new_session"
    if path.startswith("/open-app-icon/"): return "_g_open_app_icon"
    if path.startswith("/open-file-icon/"): return "_g_open_file_icon"
    if path.startswith("/_a/"): return "_g_page_asset"  # 各页共用的样式/脚本文件（page_assets）
    if path.startswith("/themes/"): return "_g_theme_file"  # 主题 CSS、静态资源与自定义样式片段
    if path.startswith("/i/"): return "_g_chat_img"  # 气泡里白名单目录的本地图片（mirror_chat_img）
    if plugins.route("GET", path): return "_g_plugin"
    if path in mirror_pwa.FILES: return "_g_pwa"
    if path.startswith("/s/") and _CLOSE.fullmatch(path): return "_g_close"  # 必须先于 _g_session 的兜底
    return "_g_session" if path.startswith("/s/") else "_g_file"


def post_target(path):
    """-> (方法名, 参数)；不在白名单 -> None。方法名 `_p_tasksite` 不过 X-Board-Token（靠 Host + Origin），其余都要过。"""
    if m := _CLOSE.fullmatch(path): return "_p_close", m
    if name := POST_EXACT.get(path): return name, None
    if plugins.route("POST", path): return "_p_plugin", None
    if m := _SAY.match(path): return "_p_say", m
    if m := _S_PLUGIN.fullmatch(path):
        hook = "chat.action." + m.group(2).replace("-", "_")
        if plugins.has(hook):
            return "_p_s_plugin", (unquote(m.group(1)), hook)
    if m := _SESSIONS_PLUGIN.fullmatch(path):
        hook = "sessions.action." + m.group(1).replace("-", "_")
        if plugins.has(hook):
            return "_p_sessions_plugin", hook
    if path in remote.PATHS: return "_p_forward", None
    return None
