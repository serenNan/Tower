"""mirror_panel.py — 对话页「资料」面板的核心外壳：公司（公司讲解页 + 资料文件夹）、worktree 和分支名、
手机/窄屏的「资料」「产物」按钮与底部抽屉；讲解页区块与方案按钮由插件通过 docs.panel_section / docs.panel_buttons 提供。
数据随 /s/<pane>/m 的 feed 一起回（mat / matdot），长轮询时整块换。"""
import html

import tower_app.features.web.chat.mirror_materials as mat
import tower_app.features.sessions.launch.mirror_macbtn as mac
import tower_app.features.web.chat.mirror_artifacts as mirror_artifacts
import tower_app.features.web.core.mirror_icons as mirror_icons
import tower_app.features.web.core.mirror_plugins as mirror_plugins

E = html.escape
IC = mirror_icons.svg("book-open")


# 手机/窄屏的「产物」入口：打开资料面板并滚到产物列表；没产物时由前端藏起来，宽屏（右栏常驻）CSS 隐藏
ARTBTN = ('<button type="button" class="pill ico" id="artbtn" aria-label="产物" title="产物" hidden><svg viewBox="0 0 24 24" aria-hidden="true">'
          '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/>'
          '<path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg><i class="rdot" id="artdot" hidden></i></button>')


def _company(co):
    if not co:
        return ""
    rows = ""
    if co["doc"]:
        rows += f'<div class="mrow"><span>{IC}公司讲解页</span><a class="mb" href="{E(co["doc"])}">打开</a>{mac.btn({"doc": co["key"]}, "Mac 上打开", "mb")}</div>'
    if co["folder"]:
        rows += f'<div class="mrow"><span>资料文件夹</span>{mac.btn({"folder": co["name"]}, "Mac 上打开", "mb")}</div>'
    return f'<h4>公司 · {E(co["name"])}</h4>{rows or "<p class=mn>没有公司页和资料文件夹</p>"}'


def _wt(w):
    if not w:
        return ""
    name = w["path"].rstrip("/").rsplit("/", 1)[-1]
    br = f'<div class="mrow"><span>分支</span><code>{E(w["branch"])}</code></div>' if w["branch"] else ""
    return f'<h4>工作目录</h4><div class="mrow"><span>worktree</span><code>{E(name)}</code></div>{br}'


def render(pane, task, bubbles=None):
    """-> (面板 HTML, 有没读的讲解页, 有没有讲解页, reveal_body, 讲解页清单)。"""
    docs_html, dot, has, body, items = mirror_plugins.ask(
        "docs.panel_section", pane, task, bubbles, default=("", False, False, "", []), safe=True
    )
    return (f'{docs_html}{_company(mat.company(task))}{_wt(mat.worktree(task))}', dot, has, body, items)


def buttons(pane_id, dot, has, body=None, docs=None):
    """顶栏入口：插件的「方案」按钮（开着时显示）+ 核心「资料」「产物」按钮。"""
    doc_btns = mirror_plugins.ask("docs.panel_buttons", pane_id, dot, has, body, docs, default="", safe=True) or ""
    return (doc_btns + '<button type="button" class="pill ico" id="matbtn" aria-label="资料" title="资料"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>'
            f'<i class="rdot" id="matdot"{"" if dot else " hidden"}></i></button>' + ARTBTN)


def sheet(inner, codex="", arts=None):
    return (f'<aside class="mat" id="mat"><div class="mh"><b>资料</b><button type="button" class="mx" id="matx" aria-label="关闭">✕</button></div>'
            f'<div class="rtab codexsub-tabs" id="codexsub-tabs"{"" if codex else " hidden"}>'
            '<button type="button" data-codex-view="mat" class="on">资料</button><button type="button" data-codex-view="codex">Codex</button></div>'
            f'<div class="mbody mp" id="matbody">{inner}</div><div class="mbody mp artm" id="artm"></div>{mirror_artifacts.box(arts)}'
            f'<div class="mbody codexsub-body" id="codexsub-body" hidden>{codex}</div></aside>')
