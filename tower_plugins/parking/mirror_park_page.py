"""停放页 /parking：每条停放一个 uuid 目录、只含一份交接文档；这里只展示与「请求恢复」。

后端合同见 .local/handoff/session-handoff-api.md：`page(rows, csrf)` 渲染整页、`feed(rows)` 给 15 秒轮询。
rows 来自 park_service.list_status()，已脱敏（无 nonce / 无哈希 / 无绝对命令）；缺哪个可选字段就不出那一格，
坏档单独一行降级，整页照常开。恢复只提交请求给总管，页面说「等待总管恢复」，不冒充已恢复。
"""
import html
import time

import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.core.mirror_settings as mirror_settings
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.web.core import mirror_ledger_views as ledger_views

E = lambda value: html.escape(str(value))
UUID_SAFE = set("0123456789abcdef-")

# 状态人话：内部枚举不上页面
STATUS = {"busy": "正在处理", "draft": "准备中", "awaiting_manager": "等确认", "awaiting_close": "等关窗",
          "closing": "正在关窗", "released": "编号已释放", "restored": "已恢复",
          "interrupted": "已中断", "failed": "失败，可重试", "broken": "文档损坏", "parked": "已停放"}
STAGE = {"check": "资格核验", "doc": "会话写交接", "verify": "校验文档", "prepare": "保号准备",
         "close_verified": "关窗复核", "release": "释放编号", "parked": "停放完成"}
HUB = {"work": "工作", "personal": "个人"}
WAIT = {"manager": "等上级", "close": "等关窗", "user": "等你拍", "child": "等会话提交"}
TONE = {"restored": "ok", "broken": "bad", "failed": "bad", "interrupted": "warn",
        "awaiting_manager": "warn", "awaiting_close": "warn", "closing": "warn"}


def _age(seconds):
    if seconds is None:
        return ""
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} 分钟"
    if seconds < 86400:
        return f"{int(seconds // 3600)} 小时"
    return f"{int(seconds // 86400)} 天"


def _since(stamp, now):
    """ISO 时间 -> 停了多久；解析不了就返回空串，不猜。"""
    try:
        return _age(max(0, now - time.mktime(time.strptime(str(stamp)[:19], "%Y-%m-%dT%H:%M:%S"))))
    except (TypeError, ValueError, OverflowError):
        return ""


def _park_id(row):
    got = str(row.get("park_id") or "")
    return got if got and set(got) <= UUID_SAFE and 32 <= len(got) <= 36 else ""


def _origin(row):
    """原模型 / 档位 / 运行时：恢复按这个起会话，所以缺项写明「未记录」，不空着也不编造。"""
    model = str(row.get("model") or "").strip() or "未记录"
    effort = str(row.get("effort") or "").strip() or "未记录"
    bit = [model + (" · " + effort if effort != "未记录" else " · 档位未记录")]
    others = [str(row.get(k) or "").strip() for k in ("runtime", "role")]
    return " · ".join(bit + [o for o in others if o])


def _owner(row):
    bits = [HUB.get(row.get("hub"), str(row.get("hub") or "")),
            str(row.get("company") or ""), str(row.get("cat") or "")]
    return " · ".join(b for b in bits if b)


def _head(row, now, pid):
    task = row.get("task_id")
    title = str(row.get("title") or "").strip() or ("这条的记录读不出来" if str(row.get("status")) == "broken"
                                                    else "（文档里没有标题）")
    num = (f'<span class="pk-num" title="原编号只是历史标识，不占号">原#{E(task)}</span>'
           if task not in (None, "") else "")
    status = str(row.get("status") or "")
    tone = TONE.get(status, "warn" if status else "")
    pill = f'<span class="pk-st {tone}">{E(STATUS.get(status, "状态未知"))}</span>' if status else ""
    age = _since(row.get("created"), now)
    clock = f'<span class="pk-age">停 {E(age)}</span>' if age else ""
    return (f'<div class="pk-head">{num}<b class="pk-title">{E(title)}</b>{pill}{clock}'
            f'<span class="pk-id" title="停放标识，永不复用">{E(pid[:8])}</span></div>')


def _meta(row):
    cells = []
    origin, owner = _origin(row), _owner(row)
    stage = STAGE.get(str(row.get("stage") or ""))
    if stage:
        cells.append(f'<span><i>进度</i>{E(stage)}</span>')
    if origin:
        cells.append(f'<span><i>原会话</i>{E(origin)}</span>')
    if owner:
        cells.append(f'<span><i>归属</i>{E(owner)}</span>')
    wait = WAIT.get(str(row.get("waiting_for") or ""))
    if wait:
        cells.append(f'<span><i>在等</i>{E(wait)}</span>')
    return f'<div class="pk-meta">{"".join(cells)}</div>' if cells else ""


def _new_url(row, restored):
    """新会话链接只认后端拼好的同源站内地址；没有就不给链接，不按旧号/旧 pane 自己拼。"""
    for src in (restored or {}, row):
        got = str(src.get("new_url") or "")
        if got.startswith("/s/") and "//" not in got and not got.startswith("/s/../"):
            return got
    return ""


def _acts(row, pid):
    """查看交接（只读文本）+ 恢复（只提交请求）+ 状态刷新；坏档不给恢复。"""
    if not pid:
        return ""
    status = str(row.get("status") or "")
    out = ([] if status == "broken" else
           [f'<button type="button" class="pk-act" data-pk-doc="{E(pid)}" aria-expanded="false">查看交接</button>'])
    restored = row.get("restored") if isinstance(row.get("restored"), dict) else None
    if restored and (restored.get("pane") or restored.get("task_id")):
        url = _new_url(row, restored)
        link = f'<a class="pk-act" href="{E(url)}">进入新会话</a>' if url else ""
        label = f'已恢复为 #{E(restored["task_id"])}' if restored.get("task_id") is not None else "已恢复（无编号）"
        out.append(f'<span class="pk-st ok">{label}</span>{link}')
    elif status in ("broken", "restored", "released"):
        out.append('<span class="pk-mute">这条不用恢复</span>' if status != "broken"
                   else '<span class="pk-mute">文档坏了，恢复不了；原件还在磁盘上，找总管处理</span>')
    elif status == "parked":
        out.append(f'<button type="button" class="pk-act pk-primary" data-pk-resume="{E(pid)}">恢复</button>')
    if row.get('approval_kind') == 'user' and row.get('can_confirm'):
        label = '重新确认关闭' if status == 'awaiting_close' else '确认并关闭'
        out.append(f'<button type="button" class="pk-act pk-primary" data-pk-confirm="{E(pid)}" data-generation="{E(row.get("generation", ""))}" data-body-sha256="{E(row.get("body_sha256", ""))}">{label}</button>')
    if status in ('parked', 'restored', 'failed') and row.get('can_delete', True):
        out.append(f'<button type="button" class="pk-act" data-pk-delete="{E(pid)}">删除</button>')
    out.append(f'<button type="button" class="pk-act" data-pk-refresh="{E(pid)}">刷新状态</button>')
    return f'<div class="pk-acts">{"".join(out)}</div>'


def _row(row, now):
    pid = _park_id(row)
    broken = str(row.get("status")) == "broken"
    wait = str(row.get("reason") or "").strip()
    explanation = str(row.get('approval_note') or '').strip()
    note = ''.join(f'<p class="pk-why-in">{E(value)}</p>' for value in (explanation, wait) if value)
    if row.get('continue_command') and row.get('approval_kind') != 'user':
        note += f'<p class="pk-why-in">请上级重新执行：<code>{E(row["continue_command"])}</code></p>'
    attrs = f' data-park-id="{E(pid)}"' if pid else ""
    if broken:  # 坏档只留能看的：标题、状态、原因、刷新；不摆空的模型/归属格，也不给文档框
        return (f'<article class="pk-row"{attrs} data-broken=1>{_head(row, now, pid)}{note}'
                f'{_acts(row, pid)}<p class="pk-err" data-pk-error role="status"></p></article>')
    docurl = str(row.get("doc_url") or "")
    if not (docurl.startswith("/parking/") and docurl.endswith("/doc")):
        docurl = f"/parking/{pid}/doc" if pid else ""
    docbox = (f'<div class="pk-doc" data-doc-url="{E(docurl)}" hidden>'
              '<p class="pk-doc-load">正在读交接文档…</p></div>' if docurl else "")
    return (f'<article class="pk-row"{attrs}>'
            f'{_head(row, now, pid)}{note}{_meta(row)}{_acts(row, pid)}{docbox}'
            f'<p class="pk-err" data-pk-error role="status"></p></article>')


def fragment(rows, token="", now=None):
    """列表片段：空态说清楚「停放不占编号」，坏档只降级自己那一行。

    第二个位置参数兼容后端的 fragment(rows, token) 调法：不是时间戳就按 token 忽略。
    """
    now = now if isinstance(now, (int, float)) else (token if isinstance(token, (int, float)) else time.time())
    rows = [r for r in rows or [] if isinstance(r, dict)]
    if not rows:
        return ('<div class="pk-empty"><b>还没有停放记录</b>'
                '<p>停放会把这条会话的交接文档存到这里，一条一个目录，目录里只有这一份文档。</p>'
                '<p>停放不占编号：窗口关掉、确认之后编号才释放，文档一直留着。恢复由总管重新分配编号、用原模型新开一个会话读它。</p></div>')
    order = {"failed": 0, "interrupted": 1, "broken": 1, "awaiting_manager": 2, "awaiting_close": 3,
             "closing": 3, "draft": 4, "released": 5, "restored": 5}
    rows = sorted(rows, key=lambda r: (order.get(str(r.get("status") or ""), 2), str(r.get("created") or "")))
    return "".join(_row(r, now) for r in rows)


CSS = TOKENS + mirror_nav.CSS + ledger_views.CSS + """
[hidden]{display:none!important}
.qh{display:flex;align-items:center;min-height:52px;padding:0 2px}.qh h1{font:600 18px/1 var(--sans);margin:0}
/* 窄屏页头：跟额度页同一处理（让出刘海、吸顶垫底色），不然右上角的圈和铃铛会压住下面的筛选。 */
@media(max-width:899px){.lg-wrap.pk{padding-top:0}.pk .qh{position:sticky;top:0;z-index:5;min-height:calc(52px + env(safe-area-inset-top));margin-inline:-16px;padding:env(safe-area-inset-top) 80px 0 18px;background:var(--bg)}}
.pk-sum{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:0 0 12px;color:var(--mute);font-size:var(--fz-s)}.pk-sum b{color:var(--fg);font-size:var(--fz-h)}.pk-sum .pk-refresh{margin-left:auto}
.pk-refresh{font:inherit;font-size:var(--fz-s);background:none;border:1px solid var(--line);color:var(--mute);border-radius:999px;padding:4px 12px}
.pk-row{padding:11px 0 10px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.pk-row[data-broken]{border-left:3px solid var(--old);padding-left:10px}
.pk-head{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 9px}
.pk-num{font:600 var(--fz-xs)/1.6 var(--mono);color:var(--faint);border:1px solid var(--line);border-radius:5px;padding:0 5px;white-space:nowrap}
.pk-title{flex:1;min-width:12em;font-size:var(--fz);font-weight:600}
.pk-st{padding:0 7px;border-radius:999px;border:1px solid var(--line);font-size:var(--fz-xs);white-space:nowrap;color:var(--mute)}
.pk-st.ok{color:var(--run);border-color:color-mix(in srgb,var(--run) 45%,transparent)}
.pk-st.bad{color:var(--old);border-color:color-mix(in srgb,var(--old) 45%,transparent)}
.pk-st.warn{color:var(--wait);border-color:color-mix(in srgb,var(--wait) 45%,transparent)}
.pk-age,.pk-id{color:var(--faint);font-size:var(--fz-xs);white-space:nowrap}.pk-id{font-family:var(--mono)}
.pk-meta{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:5px;font-size:var(--fz-s);color:var(--mute)}
.pk-meta i{font-style:normal;color:var(--faint);margin-right:6px}
.pk-why-in{margin:5px 0 0;font-size:var(--fz-s);color:var(--wait);white-space:pre-wrap}
.pk-acts{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:9px}
.pk-act{display:inline-flex;align-items:center;min-height:32px;padding:0 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);text-decoration:none;cursor:pointer}
.pk-act:hover{background:var(--sunk)}.pk-act:disabled{opacity:.55;cursor:wait}
.pk-primary{border-color:transparent;background:var(--acc);color:var(--acc-fg);font-weight:600}
.pk-mute{color:var(--mute);font-size:var(--fz-s)}
.pk-doc{margin-top:9px;border:1px solid var(--line);border-radius:10px;background:var(--code);padding:10px 12px;max-height:46vh;overflow:auto;overscroll-behavior:contain}
.pk-doc pre{margin:0;font:12.5px/1.6 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;color:var(--fg)}
.pk-doc-load{margin:0;font-size:var(--fz-s);color:var(--mute)}
.pk-err:empty{display:none}.pk-err{margin:7px 0 0;font-size:var(--fz-s);color:var(--old);white-space:pre-wrap}
.pk-err[data-ok="1"]{color:var(--run)}.pk-err a{color:var(--done)}
.pk-empty{padding:26px 4px;color:var(--mute);font-size:var(--fz-s);line-height:1.7}.pk-empty b{display:block;color:var(--fg);font-size:var(--fz);margin-bottom:6px}.pk-empty p{margin:6px 0}
@media (max-width:600px){.pk-meta{gap:3px 12px}.pk-title{min-width:8em}.pk-id{display:none}}
/* 确认层：恢复 / 删除 / 确认并关闭共用一层；单提在 main 外面，列表重绘冲不掉它 */
.pk-cfm-park{position:fixed;inset:0;z-index:60;display:flex;align-items:flex-end;justify-content:center;padding:16px;background:rgba(0,0,0,.45)}
.pk-cfm-park[hidden]{display:none}
.pk-cfm-park .pk-cfm-park-box{width:min(430px,100%);max-height:calc(100dvh - 48px);overflow:auto;padding:16px;border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--fg);box-shadow:0 12px 40px #0003;box-sizing:border-box}
.pk-cfm-park h2{margin:0 0 10px;font:600 var(--fz-t)/1.4 var(--sans);color:var(--fg)}
.pk-cfm-park p{margin:0 0 10px;font-size:var(--fz-s);color:var(--mute);line-height:1.65;overflow-wrap:anywhere}
.pk-cfm-park-row{display:flex;justify-content:flex-end;gap:8px}
.pk-cfm-park-row button{min-height:38px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:var(--fz-s);cursor:pointer}
.pk-cfm-park-row .pk-ok{border-color:transparent;background:var(--fg);color:var(--bg);font-weight:600}
.pk-cfm-park-row button:disabled{opacity:.55;cursor:wait}
@media (min-width:601px){.pk-cfm-park{align-items:center}}
"""

from tower_plugins.parking.mirror_park_js import JS


def page(rows, csrf="", *, filters="", legacy=""):
    """GET /parking 整页：公共导航 + 列表 + 15 秒只读轮询（hidden 不轮）。"""
    now = time.time()
    rows = [r for r in rows or [] if isinstance(r, dict)]
    total = f'共 <b>{len(rows)}</b> 条' if rows else '还没有记录'
    name = "台账" if filters else "停放"  # 有页签才是台账页里的一栏，否则是停放自己的页面
    return mirror_settings.inject(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
        f'<title>{name}</title><style>{CSS}</style></head><body class="tn-pad" data-csrf="{E(csrf)}">'
        f'<main class="lg-wrap pk"><header class="qh"><h1>{name}</h1></header>{filters}'
        f'<p class="pk-sum" id="pk-sum">{total} · 停放不占编号，文档长期保留'
        '<button type="button" class="pk-refresh" id="pk-refresh">刷新</button></p>'
        f'<div id="pk-list">{fragment(rows, now)}</div>{legacy}</main>'
        f'{dialog()}'
        f'{mirror_nav.head("/ledger")}</body>{JS}</html>')


def dialog():
    """共用的确认层：列表重绘只换 #pk-list 的 innerHTML，层放在 main 外面就不被冲掉。

    文案与按钮字由 JS 按动作填（mirror_park_js.ACTIONS），这里只出骨架；hidden 时不占布局。
    """
    return ('<div class="pk-cfm-park" id="pk-confirm-park" hidden role="dialog" aria-modal="true"'
            ' aria-labelledby="pk-cfm-park-t">'
            '<div class="pk-cfm-park-box"><h2 id="pk-cfm-park-t" data-pk-cfm-title></h2>'
            '<p data-pk-cfm-text></p>'
            '<p class="pk-err" data-pk-cfm-err role="status"></p>'
            '<div class="pk-cfm-park-row"><button type="button" class="pk-cancel">取消</button>'
            '<button type="button" class="pk-ok">确定</button></div></div></div>')


render = page  # 旧调用名


def feed(rows, updated=""):
    """GET /parking/m：同一片段 + 条数 + 脱敏行，页面只换列表不整页刷新。"""
    rows = [r for r in rows or [] if isinstance(r, dict)]
    return {"html": fragment(rows), "rows": rows, "total": len(rows),
            "updated": updated or time.strftime("%Y-%m-%dT%H:%M:%S")}
