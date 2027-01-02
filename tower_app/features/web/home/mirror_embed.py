"""会话页嵌在别的页面里（?embed=1，管家、运营、接单这些）时补的脚本：字号跟父页走、快速跳转、快捷键、断线提示。"""
import tower_app.features.web.chat.mirror_keys as keys
import tower_app.features.web.chat.mirror_ui_scale as scale
import tower_app.features.web.core.mirror_offline as offline
from tower_app.features.web.home.mirror_ui_palette import PALETTE_JS


def js():
    return scale.EMBED_FZ_JS + PALETTE_JS + keys.js() + offline.HTML + offline.JS
