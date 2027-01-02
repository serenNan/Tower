"""分担窗口的外观：只管画和转发点击，开关、停止的规则都在 gui.Controls。

跟随 Windows 的深浅色；尺寸按屏幕缩放换算，配色沿用 Tower 看板。
"""
from . import gui_art as art, policy

FONT = 'Microsoft YaHei UI'
WIDTH, PAD = 440, 20
INNER = WIDTH - PAD * 2
LEVELS = {20: '省着用', 50: '一半', 80: '尽量用'}
LIGHT = {'bg': '#f4f4f4', 'card': '#ffffff', 'line': '#e5e5e5', 'fg': '#0d0d0d', 'mute': '#5d5d5d', 'track': '#d5d5d5',
         'knob': '#ffffff', 'run': '#10a37f', 'pick': '#0d0d0d', 'pick_fg': '#ffffff', 'hover': '#ededed',
         'off': '#9a9a9a', 'danger': '#c62420', 'ring': '#2f6fe4'}
DARK = {'bg': '#181818', 'card': '#232323', 'line': '#363636', 'fg': '#f3f3f3', 'mute': '#b0b0b0', 'track': '#4a4a4a',
        'knob': '#ffffff', 'run': '#19b48d', 'pick': '#f3f3f3', 'pick_fg': '#181818', 'hover': '#303030',
        'off': '#7a7a7a', 'danger': '#ff8a84', 'ring': '#7aa7ff'}


def prefers_dark():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            return winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] == 0
    except (ImportError, OSError):
        return False


def sharp_text():
    """告诉系统本窗口自己处理缩放，否则高分屏上整窗被拉伸发糊；须在建窗口前调用。"""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (ImportError, AttributeError, OSError):
        pass


def dark_title(window):
    try:
        import ctypes
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(ctypes.c_int(1)), 4)
    except (ImportError, AttributeError, OSError):
        pass


class View:
    """一块画布画完整个窗口；on_* 是 Controls 的回调。"""

    def __init__(self, window, *, percent, on_switch, on_choose, on_stop, dark=None):
        import tkinter as tk
        self.tk, self.window = tk, window
        dark = prefers_dark() if dark is None else dark
        self.color = DARK if dark else LIGHT
        self.scale = max(1.0, window.winfo_fpixels('1i') / 96)
        self.images, self.drawn = {}, {}
        self.percent, self.on, self.can_stop = percent, False, False
        self.actions = {'switch': on_switch, 'stop': on_stop, **{f'cpu{n}': (lambda n=n: on_choose(n)) for n in policy.CPU_PRESETS}}
        self.order = ['switch', *(f'cpu{n}' for n in policy.CPU_PRESETS), 'stop']
        self.boxes, self.hover, self.focus = {}, '', ''
        self.canvas = tk.Canvas(window, width=self.px(WIDTH), height=self.px(500), bg=self.color['bg'],
                                highlightthickness=0, bd=0, takefocus=1)
        self.canvas.pack(fill='both', expand=True)
        window.configure(bg=self.color['bg'])
        window.title('为 Mac 分担测试')
        window.resizable(False, False)
        self.icon = tk.PhotoImage(data=art.block(64, 64, self.color['run'], [((10, 20, 54, 44), 12, '#ffffff'),
                                                                             ((32, 22, 52, 42), 10, self.color['run'])]))
        window.iconphoto(True, self.icon)
        if dark:
            dark_title(window)
        self._build()
        self._bind()

    def px(self, n):
        return round(n * self.scale)

    def _build(self):
        self.text('head', PAD, 20, 18, bold=True, value='为 Mac 分担测试')
        self.text('sub', PAD, 50, 12, color='mute', value='Mac 忙的时候，把重的测试放到这台电脑上跑')
        self.card(82, 104)
        self.text('title', PAD + 18, 102, 16, bold=True)
        self.text('state', PAD + 18, 130, 12, color='mute', width=INNER - 122)
        self.boxes['switch'] = (WIDTH - PAD - 18 - 56, 118, 56, 32)
        self.card(200, 172)
        self.text('limit', PAD + 18, 218, 14, bold=True, value='最多用多少处理器')
        width = (INNER - 36 - 16) / 3
        for i, n in enumerate(policy.CPU_PRESETS):
            self.boxes[f'cpu{n}'] = (PAD + 18 + i * (width + 8), 250, width, 52)
        self.text('usage', PAD + 18, 318, 12, color='mute')
        self.boxes['stop'] = (PAD, 388, INNER, 40)
        self.text('foot', PAD, 442, 11, color='mute', width=INNER,
                  value='关掉开关就不再接测试，在 Mac 的看板上也能开关。\n关窗口会把正在跑的也停掉；想让它留在后台，最小化就行。')
        for key in self.order:
            self.control(key)

    def text(self, key, x, y, size, *, color='fg', bold=False, value='', width=0):
        self.canvas.create_text(self.px(x), self.px(y), anchor='nw', text=value, fill=self.color[color], tags=key,
                                width=self.px(width), font=(FONT, -self.px(size), 'bold' if bold else 'normal'))

    def image(self, key, x, y, width, height, name, *args):
        """按参数缓存成图；同一位置参数没变就不重画。"""
        want = (name, round(width), round(height), *args)
        if self.drawn.get(key) == want:
            return
        self.drawn[key] = want
        if want not in self.images:
            if len(self.images) > 160:  # 占用条每秒换一张，旧的不留着
                self.images = {k: v for k, v in self.images.items() if k in self.drawn.values()}
            self.images[want] = self.tk.PhotoImage(data=getattr(art, name)(self.px(width), self.px(height), *args))
        self.canvas.delete(key)
        self.canvas.create_image(self.px(x), self.px(y), anchor='nw', image=self.images[want], tags=key)
        self.canvas.tag_lower(key) if name == 'card' and not key.startswith('btn:') else None

    def card(self, y, height):
        self.image(f'card{y}', PAD, y, INNER, height, 'card', self.px(14), self.color['card'], self.color['line'], self.color['bg'])

    def control(self, key):
        c, (x, y, width, height) = self.color, self.boxes[key]
        ring = c['ring'] if self.focus == key else None
        if key == 'switch':
            self.image('btn:switch', x, y, width, height, 'switch', self.on, c['run'] if self.on else c['track'], c['knob'], c['card'])
        else:
            level = key[3:] if key.startswith('cpu') else ''
            chosen, usable = level == str(self.percent), key != 'stop' or self.can_stop
            under = c['card'] if level else c['bg']
            fill = c['pick'] if chosen else c['hover'] if self.hover == key and usable else c['card']
            self.image('btn:' + key, x, y, width, height, 'card', self.px(10), fill, ring or (fill if chosen else c['line']), under)
            ink = c['pick_fg'] if chosen else c['fg'] if level else c['danger'] if usable else c['off']
            lines = [(level + '%', 15, True, -9), (LEVELS.get(int(level), ''), 11, False, 11)] if level else [('立即停止测试', 13, False, 0)]
            self.canvas.delete('txt:' + key)
            for value, size, bold, shift in lines:
                self.canvas.create_text(self.px(x + width / 2), self.px(y + height / 2 + shift), text=value, fill=ink, tags='txt:' + key,
                                        font=(FONT, -self.px(size), 'bold' if bold else 'normal'))
        self.canvas.delete('ring:' + key)
        if ring and key == 'switch':
            self.canvas.create_rectangle(self.px(x - 5), self.px(y - 5), self.px(x + width + 5), self.px(y + height + 5),
                                         outline=ring, width=self.px(2), tags='ring:' + key)

    def show(self, *, title, state, usage, ratio, on, percent, can_stop):
        self.on, self.percent, self.can_stop = on, percent, can_stop
        for key, value in (('title', title), ('state', state), ('usage', usage)):
            self.canvas.itemconfigure(key, text=value)
        self.canvas.itemconfigure('title', fill=self.color['fg'])
        self.image('usage-bar', PAD + 18, 342, INNER - 36, 8, 'bar', round(ratio, 2), self.color['run'], self.color['track'], self.color['card'])
        for key in self.order:
            self.control(key)

    def _bind(self):
        self.canvas.bind('<Button-1>', lambda e: self._press(self._at(e)))
        self.canvas.bind('<Motion>', lambda e: self._over(self._at(e)))
        self.canvas.bind('<Leave>', lambda e: self._over(''))
        for name in ('<space>', '<Return>'):
            self.window.bind(name, lambda e: self._press(self.focus, keep=True))
        self.window.bind('<Tab>', lambda e: self._move(1))
        self.window.bind('<Shift-Tab>', lambda e: self._move(-1))

    def _at(self, event):
        x, y = event.x / self.scale, event.y / self.scale
        return next((k for k, (left, top, w, h) in self.boxes.items() if left <= x <= left + w and top <= y <= top + h), '')

    def _usable(self, key):
        return key in self.actions and (key != 'stop' or self.can_stop)

    def _press(self, key, keep=False):
        if not keep:
            self._focus('')
        if self._usable(key):
            self.actions[key]()

    def _over(self, key):
        if key != self.hover:
            old, self.hover = self.hover, key
            for name in filter(None, (old, key)):
                self.control(name)
            self.canvas.configure(cursor='hand2' if self._usable(key) else '')

    def _focus(self, key):
        old, self.focus = self.focus, key
        for name in {old, key} - {''}:
            self.control(name)

    def _move(self, step):
        usable = [k for k in self.order if self._usable(k)]
        at = usable.index(self.focus) + step if self.focus in usable else (0 if step > 0 else -1)
        self._focus(usable[at % len(usable)])
        return 'break'
