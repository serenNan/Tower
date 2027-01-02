"""关软件：正常退出、看到真退了才算；哪些不替他关。"""
import os
import re
from pathlib import Path

from . import act

# 和按「退出」一样，没保存的它自己会问；不强关。先按位置找，再按名字，最后才是只在菜单栏的；a[3] 往后是不许碰的进程
QUIT = '''function run(a){ObjC.import('AppKit');var all=()=>{var r=$.NSWorkspace.sharedWorkspace.runningApplications,o=[];for(var i=0;i<r.count;i++)o.push(r.objectAtIndex(i));return o};
var here=p=>a.slice(0,2).includes(ObjC.unwrap(p.bundleURL.path)),now=all().filter(p=>!a.slice(3).includes(String(p.processIdentifier))),mine=[];
[p=>p.activationPolicy==0&&here(p),p=>p.activationPolicy==0&&ObjC.unwrap(p.localizedName)===a[2],p=>p.activationPolicy==1&&here(p)].forEach(is=>{if(!mine.length)mine=now.filter(is)});if(!mine.length)return 'none';
mine.forEach(p=>p.terminate);var ids=mine.map(p=>p.processIdentifier);
for(var end=Date.now()+4000;Date.now()<end;){$.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(.2));if(!all().some(p=>ids.includes(p.processIdentifier)))return 'gone'}return 'still'}'''

TERMINALS = 'Terminal', 'Ghostty', 'iTerm', 'iTerm2', 'kitty', 'WezTerm', 'Alacritty', 'Warp', 'cmux', 'herdr', 'Kaku', 'supaterm', 'Hyper', 'Tabby', 'Orca', 'T3 Code (Beta)'
KEEP = {**dict.fromkeys(TERMINALS, '里跑着会话，关了会全断'), 'Finder': '是系统自带的，关不掉', 'Tower': '关了就听不见你说话了', 'CuaDriver': '是用来摆窗口的',
        'Clash Verge': '关了会断网，会话都得停', **dict.fromkeys(('Tailscale', 'UURemote', 'AweSun', 'CrossDesk'), '关了从外面就连不上这台电脑')}
ROBOT = re.compile(r'\s--(?:user-data-dir|remote-debugging-(?:port|pipe)|headless)\b')      # 会话另开来自动填单的浏览器，不是用户那个


def keep(app):
    """不替他关的，返回为什么。"""
    why = KEEP.get(Path(app.path).stem)
    return why and f'{app.name}{why}，真要关得你自己按'


def close(app):
    sorry, real = app.name+'没关成', os.path.realpath(app.path)
    lines = act.run('ps', '-axww', '-o', 'pid=,args=', sorry=sorry).splitlines()
    robots = [line.split()[0] for line in lines if ROBOT.search(line) and any(re.search(rf'\d {re.escape(path)}/Contents/MacOS/(?![^/]*\.app/)', line) for path in (app.path, real))]      # 只看主程序，自带的帮手不算
    got = act._script(QUIT, app.path, real, app.name, *robots, sorry=sorry)
    if got == 'none':
        raise act.Failed(app.name+('开着的那个是会话在用的，没关' if robots else '没开着'))
    if got != 'gone':
        raise act.Failed(app.name+'还没关上，可能在等你保存或确认，去电脑上看一眼')
    return app.name+'关了'
