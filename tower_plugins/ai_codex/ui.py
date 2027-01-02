"""桌面 Codex 专属表单属性、菜单项与点击事件；父会话通用子卡片 UI 留在核心 mirror_ui_subcards。"""
import html


def form_attrs(pane):
    attrs = {"codex": "1", "send-reason": pane.get("send_reason") or "", "send-mode": pane.get("send_mode") or ""}
    attrs.update({name.replace("_", "-"): str(int(pane.get(name) is True))
                  for name in ("can_send", "can_stop", "can_attach")})
    return "".join(f' data-{key}="{html.escape(str(value))}"' for key, value in attrs.items())


def menu_items():
    return ('<button type="button" class="mi codex-control" data-action="mode">权限与计划模式</button>'
            '<button type="button" class="mi codex-control" data-action="rewind">回退对话（不恢复文件）</button>')


JS = r"""
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".codex-control");if(!b||!f||f.dataset.codex!=="1")return;
var m=b.closest("details");if(m)m.open=false;if(b.dataset.action==="mode")mdCycle();else rwOpen()});
"""


def chat_js():
    return JS
