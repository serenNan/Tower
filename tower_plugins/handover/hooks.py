"""交接插件给核心提供的钩子（provides）。"""
from tower_plugins.handover import handover_state, handover_store, mirror_handover_button as button_ui

CHAT_JS = r"""
hooks.push(function(d){var p=d&&d.handover,b=$("handoverbtn");if(!p||!b||b.getAttribute("data-ho-pane")!==P)return;
var ok=p.eligible===true,tip=ok?"一键接管：新会话读完交接书后原地继承位置与状态，再自动关旧窗口":String(p.reason||"现在不能接管").slice(0,120);
b.disabled=!ok;b.setAttribute("data-ho-state",ok?"ready":"blocked");b.title=tip;b.setAttribute("aria-label",tip);
if(b.parentNode){if(ok)b.parentNode.removeAttribute("title");else b.parentNode.setAttribute("title",tip)}
var mo=document.querySelector("[data-ho-more]");if(mo){mo.disabled=!ok;mo.setAttribute("data-ho-state",ok?"ready":"blocked");mo.title=ok?"一键接管这个会话":tip}
var hb=$("ho-confirm"),acts=document.querySelector(".head .acts");
if(ok&&d.handover_dialog&&acts){if(hb&&hb.hidden&&!!hb.querySelector('input[name="ho-hub"]')!==(p.need_hub===true)){hb.remove();hb=null}
if(!hb)acts.insertAdjacentHTML("beforeend",d.handover_dialog)}
else if(!ok&&hb&&hb.hidden)hb.remove()});
"""


def page_css():
    return button_ui.CSS


def page_js():
    return button_ui.JS


def chat_js():
    return CHAT_JS


def chat_feed(pane, part):
    if part:
        return {
            "handover": {"pane": pane["id"], "eligible": False, "status": "loading", "reason": "正在核对接管资格…"},
            "handover_dialog": "",
        }
    try:
        val = handover_state.handover_state(pane["id"], pane=pane)
    except Exception as exc:  # noqa: BLE001 资格算不出来不能让会话页挂掉
        val = {"pane": pane["id"], "eligible": False, "status": "broken", "reason": f"接管资格没算出来：{exc}"}
    return {"handover": val, "handover_dialog": button_ui.dialog(val)}


def _eligible_pane(pane, tok, guest, data):
    return (bool(tok) and not guest and not pane.get("readonly", False)
            and bool(pane.get("sid")) and pane.get("source") != "desktop"
            and isinstance(data, dict) and "handover" in data)


def chat_button(pane, tok, guest, data):
    if not _eligible_pane(pane, tok, guest, data):
        return ""
    return button_ui.button(pane["id"], data.get("handover"))


def chat_menu_item(pane, tok, data):
    if not _eligible_pane(pane, tok, False, data):
        return ""
    if not button_ui.button(pane["id"], data.get("handover")):
        return ""
    return button_ui.menu_item(pane["id"], data.get("handover"))


def chat_dialog(pane, tok, guest, data):
    if not _eligible_pane(pane, tok, guest, data):
        return ""
    if not button_ui.button(pane["id"], data.get("handover")):
        return ""
    return button_ui.dialog(data.get("handover"))


def log(event, fields=None):
    return handover_store.log(event, **(fields or {}))
