"""翻看以前的语音对话：一天一页，存在本机。"""
from html import escape

from tower_plugins.voice.talk import voice_diary as diary, voice_habits as habits
from tower_app.features.web.core import mirror_nav, mirror_settings
from tower_app.features.web.core.ui_theme import TOKENS

CSS = '''.vd{max-width:760px;margin:auto;padding:22px 24px 40px;color:var(--fg);font:15px/1.6 var(--sans)}
.vd h1{margin:0 0 4px;font-size:var(--fz-t)}.vd>p,.vd small{color:var(--mute);font-size:var(--fz-s)}
body:has(.tn-wl:not([hidden])) .vd h1{margin-bottom:68px}
.vd{background:var(--card);border-radius:var(--r-lg)}
.vd nav{display:flex;gap:8px;overflow-x:auto;padding:12px 0}.vd nav a{flex:none;display:flex;align-items:center;min-height:44px;padding:0 16px;border:1px solid var(--line);border-radius:22px;color:inherit;text-decoration:none}
.vd nav a[aria-current]{background:var(--acc);border-color:var(--acc);color:var(--acc-fg)}
.vd ol{list-style:none;margin:0;padding:0}.vd ol li{padding:8px 0;border-top:1px solid var(--line)}
.vd article{display:grid;grid-template-columns:5em minmax(0,1fr);gap:2px 12px;padding:6px 0}
.vd article>*{grid-column:2;margin:0;overflow-wrap:anywhere;white-space:pre-line}.vd time{grid-column:1;grid-row:1/3;color:var(--mute);font-size:var(--fz-s);font-variant-numeric:tabular-nums}
.vd time b{display:block;color:var(--fg)}.vd .review{color:var(--wait)}
.vd .find{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:4px 0 12px}
.vd .find input[type=search]{min-width:0;flex:1 1 10em;background:var(--sunk);color:var(--fg);font:inherit;border:1px solid var(--line);border-radius:var(--r-sm);padding:0 10px;height:34px}
.vd .find label{display:flex;align-items:center;gap:4px;min-height:34px;cursor:pointer;font-size:var(--fz-s)}.vd .find input{accent-color:var(--acc)}
.vd output{display:block;color:var(--mute);font-size:var(--fz-s);margin-bottom:8px}
@media(max-width:899px){.vd .find input[type=search],.vd .find label{min-height:44px}.vd article{grid-template-columns:4em minmax(0,1fr)}}
.vd section{margin:12px 0 0;padding:12px 16px;border:1px solid var(--line);border-radius:14px}.vd section h2{margin:0 0 4px;font-size:15px}.vd section ul{margin:0 0 4px;padding-left:1.2em;overflow-wrap:anywhere}
.vd .me p{font-weight:600}.vd .news p{padding-left:12px;border-left:3px solid var(--run)}
@media(max-width:899px){.vd{padding:calc(env(safe-area-inset-top) + 14px) 16px calc(env(safe-area-inset-bottom) + 74px)}.vd h1{padding-right:106px}}'''


def _line(item):
    notes = []
    if item['role'] == 'me':
        notes += [item.get('via')] + (['听成「'+item['raw']+'」，已改'] if item.get('raw') else [])
    elif item.get('ignored'):
        notes.append('未处理：没当成对助手说的话')
    if item.get('how'):
        notes.append({'当场': '当场办的', '前台': '前台答的', '调声音': '当场调的'}[item['how']])
    if item.get('took') is not None:
        notes.append(f"等了 {item['took']} 秒")
    if item.get('failed'):
        notes.append('没发出去')
    if item.get('stale'):
        notes.append('你接着说了别的，这句没念')
    if item.get('cut'):
        notes.append('打断了它')
    note = ' · '.join(part for part in notes if part)
    who = {'me': '我', 'bot': '助手', 'news': '主动消息'}[item['role']]
    style = ' class="review"' if _review(item) else ''
    return (f'<article class="{item["role"]}"><time><b>{who}</b>{escape(item["at"])}</time><p>{escape(item["text"]) or "……"}</p>'
            +(f'<small{style}>{escape(note)}</small>' if note else '')+'</article>')


def _review(item):
    return any(item.get(key) for key in ('raw', 'ignored', 'failed'))


def _entries(items):
    # 旧记录没有问答关联号。多个问题一起等时，保留整段时间线，不猜哪句答哪句。
    groups, waiting = [], 0
    for item in items:
        h, m, s = map(int, item['at'].split(':'))
        now = h*3600 + m*60 + s
        if not waiting or now-start > 180:
            groups.append([])
            start, waiting = now, 0
        groups[-1].append(item)
        if item['role'] == 'me' and not item.get('failed'):
            waiting += 1
        elif item['role'] == 'bot':
            waiting = max(0, waiting-1)
    return ''.join(_group(group) for group in reversed(groups))


def _group(group):
    note = '<small>多条消息交错，按发生顺序显示</small>' if len(group) > 2 else ''
    return f'<li data-review="{int(any(map(_review, group)))}">{note}{"".join(map(_line, group))}</li>'


FIND = '''<div class="find"><input type="search" aria-label="搜索当天对话" placeholder="搜索当天对话或听写原文">
<label><input type="checkbox">只看待复盘</label></div><output aria-live="polite"></output>'''
FILTER = '''<script>(()=>{
 const root=document.querySelector('.vd'),[query,review]=root.querySelectorAll('.find input');
 const rows=Array.from(root.querySelectorAll('li[data-review]'),el=>({el,text:el.textContent.toLowerCase(),flag:el.dataset.review==='1'}));
 function filter(){
  const term=query.value.trim().toLowerCase();let count=0,flagged=0;
  for(const {el,text,flag} of rows){
   el.hidden=review.checked&&!flag||!text.includes(term);
   if(!el.hidden){count++;if(flag)flagged++}
  }
  root.querySelector('output').textContent=count?`共 ${count} 条 · ${flagged} 条待复盘`:
   term?'当天没有匹配的对话，换个词试试。':'当天没有待复盘的对话。';
 }
 query.oninput=review.onchange=filter;filter();
})()</script>'''


def _habits():
    kept = habits.rows()
    return ('<section><h2>它记住的规矩</h2><ul>'+''.join(f'<li>{escape(row)}</li>' for row in kept)
            +'</ul><small>想去掉哪条，跟它说「把……那条忘掉」。</small></section>') if kept else ''


def page(day=''):
    days = diary.days()
    day = day if day in days else days[0] if days else ''
    links = ''.join(f'<a href="/voice/log?day={item}"{" aria-current=page" if item == day else ""}>{int(item[5:7])}月{int(item[8:])}日</a>' for item in days)
    items = diary.read(day) if day else []
    body = f'<nav aria-label="日期">{links}</nav>{FIND}<ol>{_entries(items)}</ol>{FILTER}' if items else '<p>还没有记录，说一句就有了。</p>'
    return mirror_settings.inject('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<title>语音对话日记 · Tower</title><style>'+TOKENS+mirror_nav.CSS+CSS+'</style></head><body class="tn-pad">'+mirror_nav.head('/voice')
            +'<main class="vd"><h1>语音对话日记</h1><p>对话文字保存在这台电脑上，不会自动删。听写有修改、未处理或没发出去的内容会标为待复盘。</p>'+body+_habits()+'</main></body></html>')
