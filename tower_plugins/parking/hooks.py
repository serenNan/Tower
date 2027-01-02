"""停放插件给核心提供的钩子（provides）与启动收口（start）。"""
import html
import time

from tower_app.features.web.core import fail_log, mirror_plugins
from tower_app.features.web.home import mirror_ui_hub as hub
from tower_plugins.parking import mirror_park_button as park_button
from tower_plugins.parking import mirror_park_page as park_page
from tower_plugins.parking import mirror_park_state as park_state
from tower_plugins.parking import mirror_parked as parked
from tower_plugins.parking import park_service, park_store

CHAT_JS = r"""
hooks.push(function(d){var p=d&&d.park,b=$("parkbtn");if(!p||!b||b.getAttribute("data-pk-pane")!==P)return;
var ok=p.eligible===true,tip=ok?"停放这个会话：先定稿交接文档，再关窗、释放编号":String(p.reason||"现在不能停放").slice(0,120);
b.disabled=!ok;b.setAttribute("data-pk-state",ok?"ready":"blocked");b.title=tip;b.setAttribute("aria-label",tip);
if(b.parentNode){if(ok){b.parentNode.removeAttribute("title");b.parentNode.removeAttribute("data-pk-state")}
else{b.parentNode.setAttribute("title",tip);b.parentNode.setAttribute("data-pk-state","blocked")}}
var m=document.querySelector("[data-pk-more]");if(m){m.removeAttribute("disabled");
m.setAttribute("data-pk-state",ok?"ready":"blocked");m.title=ok?"停放这个会话":tip;
if(ok)m.removeAttribute("aria-disabled");else m.setAttribute("aria-disabled","true")}
var box=$("pk-confirm"),hd=document.querySelector(".head .acts");
if(ok&&d.park_dialog&&hd){var nt=box&&box.querySelector(".pk-note");
if(box&&box.hidden&&(!!box.querySelector('input[name="pk-hub"]')!==(p.need_hub===true)||(nt?nt.textContent:"")!==String(p.notice||""))){box.remove();box=null}
if(!box)hd.insertAdjacentHTML("beforeend",d.park_dialog)}
else if(!ok&&box&&box.hidden)box.remove()});
"""


_recovered = False


def start():
    """进程启动时收口一次在途停放作业；读盘/台账出错不拖死服务。
    同一进程里关了再开不再收口：那时在途的是活作业，不是重启留下的残骸。"""
    global _recovered
    if _recovered:
        return 0
    _recovered = True
    try:
        return park_service.recover()
    except Exception:  # noqa: BLE001 启动路径不许抛
        fail_log.note()
        return 0


def page_css():
    return park_button.CSS


def page_js():
    return park_button.JS


def chat_js():
    return CHAT_JS


def chat_feed(pane, part):
    if part:
        return {
            "park": {"pane": pane["id"], "eligible": False, "status": "loading", "reason": "正在核对停放资格…"},
            "park_dialog": "",
        }
    try:
        val = park_state.park_state(pane["id"], pane=pane)
    except Exception as exc:  # noqa: BLE001 资格算不出来不能让会话页挂掉
        val = {"pane": pane["id"], "eligible": False, "status": "broken", "reason": f"停放资格没算出来：{exc}"}
    return {"park": val, "park_dialog": park_button.dialog(val)}


def list_tail():
    rows_html = parked.rows()
    return {"tab": ("parked", "停放", rows_html.count("data-resume=")), "html": rows_html}


def _unique(records):
    seen, out = set(), []
    for row in records:
        pid = row.get("park_id")
        if park_store.UUID_RE.fullmatch(str(pid or "")):
            if pid in seen:
                continue
            seen.add(pid)
        out.append(row)
    return out, seen


def _legacy_rows(known):
    got = mirror_plugins.ask("hub.ledger", default=None, safe=True)
    if got is None:  # 总管派活插件没开：没有台账，也就没有旧保号行
        return ""
    if not got["ok"]:
        return '<p role="status">台账读不到：' + html.escape(got["error"]) + '</p>'
    rows = [t for t in got["tasks"] if isinstance(t, dict) and t.get("state") == "parked"]
    out = []
    for task in rows:
        held = task.get("parked")
        if isinstance(held, dict) and held.get("park_id") in known:
            continue
        if isinstance(held, dict) and task.get("id") not in (None, ""):
            out.append(parked._row(task, time.time()))
        else:
            title = html.escape(str(task.get("title") or "（无标题）"))
            out.append(f'<p>{title} · 停放信息不完整，请上级核查；未生成恢复身份</p>')
    if not out:
        return ""
    script = ('<script>(function(){var sl=document.getElementById("lg-legacy"),q=null;'
              'function filt(){hubFilter()}' + hub.JS + 'hubChoice="parked";hubFilter()})()</script>')
    return ('<section class="side" aria-label="旧保号停放"><h2>旧保号停放</h2>'
            '<div id="lg-legacy"><button data-hub-tab="parked" hidden></button>'
            + ''.join(out) + '</div></section><style>' + hub.CSS + '</style>' + script)


def ledger_parked_page(raw, csrf, filters):
    records, known = _unique(park_service.list_status())
    return park_page.page(records, csrf, filters=filters, legacy=_legacy_rows(known))


def parked_records():
    return park_store.list_all()


def parked_status(pane):
    return park_service.list_status(pane)
