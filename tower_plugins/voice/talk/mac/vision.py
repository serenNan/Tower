"""本地视觉识图兜底：标准控件树找不到按钮时，用 macOS Vision 识别窗口截图中的具名文字并点击。"""
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from .. import log, voice_brief as brief
from . import act, apps, press, screen

OCR_TIMEOUT_S = 20
BUILD_TIMEOUT_S = 30
NEAR_PX = 20
EDIT_VERIFY_S = 0.5
BAR_WORDS = 3      # 编辑栏那一行除了格子内容，最多还有格子号和函数按钮
DECOR = re.compile(r'^[\s▶►▷▸•·+×✕🔍⚙★☆♡♥]+|[\s▶►▷▸•·]+$')

SWIFT_SRC = r'''import AppKit
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count >= 2,
      let img = NSImage(contentsOfFile: args[1]),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("invalid image\n", stderr)
    exit(2)
}
let width = Double(cg.width)
let height = Double(cg.height)
let req = VNRecognizeTextRequest()
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.recognitionLevel = .accurate
req.usesLanguageCorrection = true
let handler = VNImageRequestHandler(cgImage: cg, options: [:])
do {
    try handler.perform([req])
} catch {
    fputs("\(error)\n", stderr)
    exit(3)
}
var rows: [[String: Any]] = []
for obs in req.results ?? [] {
    guard let best = obs.topCandidates(1).first else { continue }
    let box = obs.boundingBox
    rows.append([
        "text": best.string,
        "x": Int((box.origin.x + box.size.width / 2.0) * width),
        "y": Int((1.0 - (box.origin.y + box.size.height / 2.0)) * height),
        "w": Int(box.size.width * width),
        "h": Int(box.size.height * height),
        "conf": Double(best.confidence),
    ])
}
let data = try JSONSerialization.data(withJSONObject: rows)
FileHandle.standardOutput.write(data)
'''


class Hit(NamedTuple):
    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float


class AskVisual(press.Ask):
    """视觉命中的高危按钮：记下坐标与全窗文字指纹，用户点头后重新识图核对未换页且同位置仍是同文字再点。"""
    def __init__(self, where, hit, marks, nth=None):
        Exception.__init__(self)
        self.identity = ['mac', 'vision', where.pid, where.id, hit.text, [hit.x, hit.y], marks, time.time()]
        self.name = where.name
        self.text = f'点{"第"+str(nth)+"个" if nth else ""}「{hit.text}」'
        self.prompt = f'要在{where.name}里点{"第"+str(nth)+"个" if nth else ""}「{brief.shorten(hit.text, 20)}」，确认吗？'


class AskVisualEdit(press.Ask):
    """视觉点选改字：强制用户确认，确认后核对未换页再双击选格改字并回读。"""
    def __init__(self, where, hit, marks, value, nth=None, row=None):
        Exception.__init__(self)
        self.identity = ['mac', 'vision_edit', where.pid, where.id, hit.text, [hit.x, hit.y], marks, value, row, time.time()]
        self.name = where.name
        which = (brief.shorten(row, 24)+'那行的' if row else '')+(f'第{nth}个' if nth else '')
        self.text = f'把{which}「{hit.text}」改成「{value}」'
        self.prompt = f'要在{where.name}里把{which}「{brief.shorten(hit.text, 16)}」改成「{brief.shorten(value, 16)}」，确认吗？'


def _bin_path():
    custom = os.environ.get('TOWER_VOICE_OCR_BIN', '').strip()
    if custom:
        return Path(custom)
    root = Path(__file__).resolve().parents[4]
    return root/'.local'/'bin'/'voice-ocr'


def _ensure_bin():
    target = _bin_path()
    digest = hashlib.sha256(SWIFT_SRC.encode()).hexdigest()[:12]
    stamp = target.with_suffix('.sha')
    if target.exists() and stamp.exists() and stamp.read_text(encoding='utf-8').strip() == digest:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_suffix('.lock')
    with lock_path.open('w') as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        if target.exists() and stamp.exists() and stamp.read_text(encoding='utf-8').strip() == digest:
            return target
        src = target.with_suffix('.swift')
        tmp = target.with_suffix('.tmp')
        src.write_text(SWIFT_SRC, encoding='utf-8')
        try:
            proc = subprocess.run(['swiftc', '-O', str(src), '-o', str(tmp)], capture_output=True, text=True, timeout=BUILD_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as error:
            tmp.unlink(missing_ok=True)
            log('动电脑 视觉工具编译 '+type(error).__name__, -1)
            raise act.Failed('本地识图工具不可用') from error
        if proc.returncode or not tmp.exists():
            log('动电脑 视觉工具编译 '+' '.join(proc.stderr.split())[:200], proc.returncode or -1)
            tmp.unlink(missing_ok=True)
            raise act.Failed('本地识图工具不可用')
        os.replace(tmp, target)
        stamp.write_text(digest, encoding='utf-8')
        log('动电脑 视觉工具编译', 0)
        return target


def _clean(text):
    return DECOR.sub('', text.strip())


def read(where):
    """通过驱动截窗口图并跑本地 Vision OCR，返回 Hit 列表。截图用完即删。"""
    binary = _ensure_bin()
    fd, raw = tempfile.mkstemp(prefix='tower-ocr-', suffix='.png')
    os.close(fd)
    png = Path(raw)
    try:
        ask = json.dumps(dict(pid=where.pid, window_id=where.id, include_screenshot=True,
                              include_accessibility_tree=False, session=screen.SESSION))
        act.run('cua-driver', 'call', 'get_window_state', ask, '--screenshot-out-file', str(png),
                sorry='看不清'+where.name+'画面', timeout=6)
        try:
            proc = subprocess.run([str(binary), str(png)], capture_output=True, text=True, timeout=OCR_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as error:
            log('动电脑 视觉识图 '+type(error).__name__, -1)
            raise act.Failed('识图超时，没看清'+where.name) from error
        if proc.returncode:
            log('动电脑 视觉识图 '+' '.join(proc.stderr.split())[:200], proc.returncode)
            raise act.Failed('没看清'+where.name+'画面')
        try:
            rows = json.loads(proc.stdout)
            if not isinstance(rows, list):
                raise ValueError('not a list')
            return [Hit(_clean(str(r.get('text') or '')), int(r['x']), int(r['y']), int(r.get('w', 0)), int(r.get('h', 0)), float(r.get('conf', 0)))
                    for r in rows if isinstance(r, dict) and _clean(str(r.get('text') or ''))]
        except (ValueError, KeyError, TypeError) as error:
            log('动电脑 视觉识图 回话看不懂', -1)
            raise act.Failed('没看清'+where.name+'画面') from error
    finally:
        png.unlink(missing_ok=True)


def _match(where, hits, said, nth=None):
    want = apps.plain(_clean(said))
    if not want:
        return None
    same = [one for one in hits if apps.plain(one.text) == want]
    if not same:
        return None
    same = sorted(same, key=lambda one: (round(one.y/12), one.x))
    if nth:
        if nth > len(same):
            raise act.Failed(f'{where.name}里只有{len(same)}个{said}')
        return same[nth-1]
    if len(same) > 1:
        raise act.Failed(f'{where.name}里有{len(same)}个{said}，说第几个')
    return same[0]


def _level(one, two):
    return abs(one.y-two.y) <= .6*max(one.h, two.h)


def _in_row(where, hits, said, row, nth=None):
    """认准 row 那几个字所在的一行，再在这一行里找 said。编辑栏里也可能写着同样的字，那一行没有 said 就不算。"""
    want, target = apps.plain(_clean(row)), apps.plain(_clean(said))
    anchors = [one for one in hits if want and apps.plain(one.text) == want]
    if not anchors:
        raise act.Failed(f'{where.name}画面里没看到{row}')
    lines = []
    for anchor in anchors:
        beside = [one for one in hits if one != anchor and _level(one, anchor)]
        found = [one for one in beside if apps.plain(one.text) == target]
        if (found or len(beside) >= BAR_WORDS) and found not in lines:      # 编辑栏那一行没几个字；字多又没有 said 的也是表格里的一行
            lines.append(found)
    if len(lines) > 1:
        raise act.Failed(f'{where.name}里不止一行写着{row}，分不清是哪一行')
    if not lines or not lines[0]:
        raise act.Failed(f'{row}那行里没看到{said}')
    return _match(where, lines[0], said, nth)


def _marks(hits):
    """全窗 OCR 文字指纹与是否看清（至少 5 个不同词块才认得出换页）。"""
    words = sorted({screen._calm(one.text) for one in hits if screen._calm(one.text)})
    return dict(page=screen._mark('\n'.join(words))), len(words) >= 5


def _need_confirm(text):
    return press._risky(text) or bool(press.FAST_HOLD.search(re.sub(r'\s', '', text)) or press.FAST_HOLD_EN.search(text))


def _click_hit(where, hit):
    act.tool('click', f'{where.name}里的{brief.shorten(hit.text, 20)}没点成', 6,
             pid=where.pid, window_id=where.id, x=hit.x, y=hit.y, session=screen.SESSION, post_action_wait='none')
    return f'在{where.name}里点了{brief.shorten(hit.text, 20)}'


def click_text(where, said, still, nth=None):
    """标准控件树没找到时的视觉兜底；没找到或受限软件返回 None。"""
    if where.name in screen.HANDS_OFF | {'终端'}:
        return None
    try:
        hits = read(where)
    except act.Failed:
        return None
    hit = _match(where, hits, said, nth)
    if not hit:
        return None
    fast = not _need_confirm(hit.text) and hit.text.strip() in press.SAFE_FAST
    got = None if fast else press._pick(where, f'他要点：{said}', [hit.text])
    ask = False if fast else (not got or got[1])
    if ask or _need_confirm(hit.text):
        marks, clear = _marks(hits)
        if not clear:
            raise act.Failed(f'{where.name}里看不清是哪一页，{hit.text}得你自己点')
        raise AskVisual(where, hit, marks, nth)
    press._go(still)
    return _click_hit(where, hit)


def read_lines(where, max_lines=60, max_chars=1800):
    """按行整理窗口截图里的可见文字，供语音前台读取画布表格或自绘软件内容。"""
    if where.name in screen.HANDS_OFF | {'终端'}:
        raise act.Failed(where.name+'里的画面不直接读')
    hits = read(where)
    if not hits:
        raise act.Failed(where.name+'画面里没认出文字')
    rows = []
    for hit in sorted(hits, key=lambda one: (one.y, one.x)):
        if rows and abs(hit.y-rows[-1][0]) <= 14:
            rows[-1][1].append(hit)
        else:
            rows.append([hit.y, [hit]])
    lines, total = [], 0
    for _, items in rows[:max_lines]:
        line = ' '.join(one.text for one in sorted(items, key=lambda one: one.x))[:120]
        if total+len(line) > max_chars:
            break
        lines.append(line)
        total += len(line)+1
    return '\n'.join(lines)


def edit_text(app, target, value, still, wait=0, nth=None, row=None):
    """在画布表格或自绘界面定位指定文字并准备改为新值，一律先挂起等用户确认。"""
    where = screen.window(app, wait)
    if where.name in screen.HANDS_OFF | {'终端'}:
        raise act.Failed(where.name+'里的我不改')
    hits = read(where)
    hit = _in_row(where, hits, target, row, nth) if row else _match(where, hits, target, nth)
    if not hit:
        raise act.Failed(f'{where.name}画面里没看到{target}')
    marks, clear = _marks(hits)
    if not clear:
        raise act.Failed(f'{where.name}里看不清是哪一页，{hit.text}得你自己改')
    press._go(still)
    raise AskVisualEdit(where, hit, marks, value, nth, row)


def _same_text(a, b):
    pa, pb = apps.plain(a), apps.plain(b)
    return (pa == pb) if (pa or pb) else (' '.join(a.split()) == ' '.join(b.split()))


def _same_cell(old, new):
    """还是原来那一格：同一行，左右叠着。上下隔壁行也可能正好写着新内容，不能算改成了。"""
    return _level(old, new) and abs(old.x-new.x)*2 <= old.w+new.w


def _still_row(hits, hit, row):
    """没说哪一行就不用管；说了，这一格旁边得还写着那几个字。"""
    return not row or any(_level(one, hit) and apps.plain(one.text) == apps.plain(_clean(row)) for one in hits)


def confirmed_edit(item, still):
    """用户点头后核对未换页且原位仍是目标文字，双击选中清空再输入并精确回读核实。"""
    _, _, pid, number, name, at, marks, value, row, asked = item['identity']
    if not 0 <= time.time()-asked <= press.YES_S:
        raise act.Failed('隔太久了，没改，要改就再说一遍')
    if not any((one['pid'], one['window_id']) == (pid, number) and one.get('is_on_screen') for one in act._windows('看不清窗口还在不在，没改')):
        raise act.Failed('那个窗口不在了，没改')
    where = screen.Window(pid, number, item['name'])
    hits = read(where)
    now_marks, _ = _marks(hits)
    same = [one for one in hits if _same_text(one.text, name) and abs(one.x-at[0])+abs(one.y-at[1]) <= NEAR_PX]
    hit = min(same, key=lambda one: abs(one.x-at[0])+abs(one.y-at[1]), default=None)      # 行挨得近时隔壁行也在范围里，取最近的
    if not hit or abs(hit.y-at[1]) > .6*hit.h or not screen.same(marks, now_marks) or not _still_row(hits, hit, row):
        raise act.Failed('窗口里的东西变了，没改，要改就再说一遍')
    press._go(still)
    act.tool('double_click', '没点开格子', 6, pid=where.pid, window_id=where.id, x=hit.x, y=hit.y, session=screen.SESSION, post_action_wait='none')
    act.tool('hotkey', '没选中原内容', 6, pid=where.pid, window_id=where.id, keys=['cmd', 'a'], session=screen.SESSION, post_action_wait='none')
    act.tool('press_key', '没清掉原内容', 6, pid=where.pid, window_id=where.id, key='delete', session=screen.SESSION, post_action_wait='none')
    act.tool('type_text', '新内容没填上', 6, pid=where.pid, window_id=where.id, text=value, session=screen.SESSION, post_action_wait='none')
    act.tool('press_key', '填好了，没确认保存', 6, pid=where.pid, window_id=where.id, key='return', session=screen.SESSION, post_action_wait='none')
    time.sleep(EDIT_VERIFY_S)
    after = read(where)
    if not _still_row(after, hit, row) or not any(_same_cell(hit, one) and _same_text(one.text, value) for one in after):
        raise act.Failed(f'已尝试把「{brief.shorten(name, 16)}」改成「{brief.shorten(value, 16)}」，没核实到变化，请看一眼')
    return f'在{where.name}里把{brief.shorten(row, 24)+"那行的" if row else ""}「{brief.shorten(name, 16)}」改成了「{brief.shorten(value, 16)}」'


def confirmed(item, still):
    """用户点头了：重新识图核对页面指纹未变且原位置仍是同一按钮再点。"""
    _, _, pid, number, name, at, marks, asked = item['identity']
    if not 0 <= time.time()-asked <= press.YES_S:
        raise act.Failed('隔太久了，没点，要点就再说一遍')
    if not any((one['pid'], one['window_id']) == (pid, number) and one.get('is_on_screen') for one in act._windows('看不清窗口还在不在，没点')):
        raise act.Failed('那个窗口不在了，没点')
    where = screen.Window(pid, number, item['name'])
    hits = read(where)
    now_marks, _ = _marks(hits)
    same = [one for one in hits if apps.plain(one.text) == apps.plain(name) and abs(one.x-at[0])+abs(one.y-at[1]) <= NEAR_PX]
    if len(same) != 1 or not screen.same(marks, now_marks):
        raise act.Failed('窗口里的东西变了，没点，要点就再说一遍')
    press._go(still)
    return _click_hit(where, same[0])
