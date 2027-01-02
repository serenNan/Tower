"""输入框上方的 Git 胶囊和只读文件浮层；首屏转义，轮询用 textContent。"""
import html

CSS = """.head .hl .nm{flex-shrink:0;min-width:0;max-width:calc(100% - 23px)}
.gitbar{position:relative;display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;min-width:0;margin:6px __COL__ 0}
.gitbar:not(:has(>:not([hidden]))){display:none}
#gitmeta{flex:1 1 auto;min-width:0;font-size:13px;color:var(--mute)}
#gitmeta[hidden]{display:none}
#gitmeta summary{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0;list-style:none;cursor:pointer}
#gitmeta summary::-webkit-details-marker{display:none}
#gitmeta summary>*{white-space:nowrap;flex:none}#gitmeta summary>.git-branch{flex:0 1 auto;min-width:0;max-width:100%}
.git-chip{max-width:100%;border-radius:999px;padding:0 8px;border:1px solid var(--line)}
.git-branch{color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.git-modified{color:var(--wait);border-color:color-mix(in srgb,var(--wait) 45%,transparent)}
.git-new{color:var(--done);border-color:color-mix(in srgb,var(--done) 45%,transparent)}
.git-ahead{color:var(--run);border-color:color-mix(in srgb,var(--run) 45%,transparent)}
.git-pop{position:absolute;left:0;bottom:calc(100% + 6px);z-index:25;width:min(420px,100%);max-height:45vh;overflow:auto;
background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px;box-shadow:0 6px 18px rgba(0,0,0,.25);color:var(--fg);line-height:1.6}
.git-group+ .git-group{margin-top:6px}.git-group b,.git-more{color:var(--mute)}
.git-path{overflow-wrap:anywhere;white-space:pre-wrap}"""


def _counts(git):
    stats = git.get("stats", {})
    return git.get("changed", sum(stats.get(k, 0) for k in ("modified", "added", "deleted"))), stats.get("untracked", 0)


def _labels(git):
    changed, untracked = _counts(git)
    label = ("detached @ " + git["head"][:8] if git.get("detached") and git.get("head")
             else git["branch"] + " 分支")
    labels = [(label, "git-chip git-branch")]
    if changed:
        labels.append((f"{changed} 个改了没提交", "git-chip git-modified"))
    if untracked:
        labels.append((f"{untracked} 个新文件", "git-chip git-new"))
    if not changed and not untracked:
        labels.append(("没有未提交改动", ""))
    if (changed or untracked) and git.get("is_main_worktree"):
        labels.append(("（整个目录）", ""))
    if git.get("ahead", 0) > 0 and git["branch"] not in ("main", "master"):
        labels.append((f"比 main 多 {git['ahead']} 个提交，还没合", "git-chip git-ahead"))
    return labels


def _group(title, paths, total):
    rows = "".join(f'<div class="git-path">{html.escape(path)}</div>' for path in paths[:20])
    if total > len(paths[:20]):
        rows += f'<div class="git-more">另 {total - len(paths[:20])} 个</div>'
    return f'<div class="git-group"><b>{title}</b>{rows or "<div>无</div>"}</div>'


def badge(git):
    """输入框上方的摘要胶囊：点击看改动（宽屏切到右栏 Git 面板的「改动」页签，窄屏开全屏 Git 页），不再渲染第二份文件清单。"""
    summary = ""
    if git:
        summary = "".join(f'<span class="{cls}">{html.escape(label)}</span>' for label, cls in _labels(git))
    title = html.escape(git["text"]) if git else ""
    return (f'<button type="button" id="gitmeta" class="git-capsule" title="{title}"{"" if git else " hidden"}>'
            f'{summary}</button>')


JS = """
function gitNode(tag,text,cls){var e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e}
function gitCapsule(d){
    var e=$("gitmeta");if(!e)return;var g=d.git;
    e.hidden=!g;e.title=g?g.text:"";
    if(!g){e.replaceChildren();return}
    var s=g.stats||{},n=g.changed==null?(s.modified||0)+(s.added||0)+(s.deleted||0):g.changed,u=s.untracked||0,kids=[];
    var label=g.detached&&g.head?"detached @ "+g.head.slice(0,8):g.branch+" 分支";
    kids.push(gitNode("span",label,"git-chip git-branch"));
    if(n)kids.push(gitNode("span",n+" 个改了没提交","git-chip git-modified"));
    if(u)kids.push(gitNode("span",u+" 个新文件","git-chip git-new"));
    if(!n&&!u)kids.push(gitNode("span","没有未提交改动"));
    if(g.ahead>0&&g.branch!=="main"&&g.branch!=="master")kids.push(gitNode("span","比 main 多 "+g.ahead+" 个提交，还没合","git-chip git-ahead"));
    e.replaceChildren.apply(e,kids);
}
hooks.push(gitCapsule);
/* 胶囊：宽屏切到右栏「改动」，窄屏开全屏 Git 页。*/
document.addEventListener("click",function(ev){
    var e=$("gitmeta");if(!e||e.hidden||!e.contains(ev.target))return;
    showFiles();
});
"""
