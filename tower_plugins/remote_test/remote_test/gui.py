"""Windows 原生控制窗，不启动网络服务。"""
import threading
import uuid
from . import policy
from .locking import FileLock
from .service import WindowsService


class Controls:
    last = {}  # 上一次读到的状态，点按钮后先用它立刻重画

    def __init__(self, window, root):
        from tkinter import messagebox
        from .gui_view import View
        self.window, self.root, self.messages = window, root, messagebox
        self.instance=uuid.uuid4().hex
        self.closing=False
        self.service=WindowsService(root)
        saved = policy.heartbeat(root,self.instance,restart=True)
        self.generation=saved['stop_generation']
        self.percent, self.enabled = saved['cpu_percent'], False
        self.view = View(window, percent=self.percent, on_switch=self.toggle, on_choose=self.choose, on_stop=self.stop)
        window.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh()

    def toggle(self):
        if not self.closing:
            self.save(enabled=not self.enabled)  # 按用户看到的样子取反

    def choose(self, value):
        if not self.closing:
            self.save(cpu_percent=value)

    def save(self, **changes):
        """只存这次改的那一项：画面可能比 Mac 上刚点的开关旧一秒，一起存会把它改回去。"""
        try:
            saved = policy.update(self.root, expected_generation=self.generation, **changes)
        except (ValueError, OSError) as exc:
            self.messages.showerror('设置失败', str(exc))
            return
        self.enabled, self.percent = saved['enabled'], saved['cpu_percent']
        self.show({**self.last, 'enabled': self.enabled, 'cpu_percent': self.percent})

    def show(self, current, state=None, can_stop=None):
        self.last = current
        active = current.get('active')
        actual = (active or {}).get('cpu_actual')
        known = actual is not None and not current.get('descendants_unconfirmed')
        self.view.show(title='分担已打开' if self.enabled else '分担已关闭', state=state or status_text(current), usage=cpu_line(current),
                       ratio=actual / 100 if known else 0, on=self.enabled, percent=self.percent,
                       can_stop=(bool(active) or self.enabled if can_stop is None else can_stop) and not self.closing)

    def stop(self):
        self.enabled=False
        try:
            threading.Thread(target=self.service.stop,kwargs={'reason':'GUI immediate stop'},
                             daemon=True).start()  # 先停再重画：画面出错也不能耽误停
            self.show(self.last,'正在停止…',can_stop=False)
        except (ValueError, OSError) as exc:
            self.messages.showerror('停止失败', str(exc))

    def refresh(self):
        try:
            policy.heartbeat(self.root,self.instance)
            current = self.service.status()
            if not getattr(self,'cleanup_worker',None) or not self.cleanup_worker.is_alive():
                self.cleanup_worker=threading.Thread(target=self.service.retry_cleanup,daemon=True)
                self.cleanup_worker.start()
            self.generation=current['stop_generation']
            self.enabled=bool(current['enabled'])  # Mac 上开关过也跟着变，避免之后调档位把它存回去
            self.percent=current.get('cpu_percent',self.percent)
            self.show(current,'正在停止当前测试并清理…' if self.closing else None)
        except Exception as exc:
            try:
                self.show({},f'状态更新失败：{str(exc)[:80]}',can_stop=True)  # 看不清状态时更要能停
            except Exception:
                pass  # 控件短暂失效不终止后续刷新。
        finally:
            try:
                self.window.after(1000,self.refresh)
            except Exception:
                pass  # 窗口已经关闭时不再注册回调。

    def close(self):
        if self.closing:
            return
        self.closing=True
        self.enabled=False
        self.close_result=None
        def finish():
            try:
                self.close_result=self.service.stop(reason='GUI closed',wait=5)
            except (OSError,ValueError) as exc:
                self.close_result={'stopped':False,'reason':str(exc)}
        threading.Thread(target=finish,daemon=True).start()
        self.window.after(100,self.wait_closed)
        self.show(self.last,'正在停止当前测试并清理…')

    def wait_closed(self):
        if self.close_result is None:
            self.window.after(100,self.wait_closed)
        elif self.close_result['stopped']:
            self.window.destroy()
        else:
            self.closing=False
            self.show(self.last,'还没确认停下来，等它收尾后再关一次')


def cpu_line(current):
    """占用条上方的文字；没有测试或还没采到数时不编数字。"""
    active=current.get('active')
    if not active:
        return '实际占用 —'
    limit,actual=current.get('cpu_percent'),active.get('cpu_actual')
    if actual is None or current.get('descendants_unconfirmed'):
        return f'实际占用 — / 上限 {limit}%'
    return f'实际占用 {actual}% / 上限 {limit}%'


def status_text(current):
    """标题下面那句：现在在干什么。"""
    if current.get('descendants_unconfirmed'):
        return '上一个测试还没退干净，先不接新的。一直这样就重启一下 Windows'
    active=current.get('active')
    if active:
        stage={'running':'正在运行测试','cleaning':'正在清理测试'}.get(active.get('phase'),'准备测试')
        target=str(active.get('test') or active.get('request_id') or '未知测试')
        return f"{stage} {target.rsplit('/',1)[-1][:60]}"
    return 'Mac 的测试可以过来跑' if current.get('enabled') else '不接新测试'


def main(root=policy.TOOL_ROOT, minimized=False):
    import tkinter as tk
    from tkinter import messagebox
    single = FileLock(root/'gui.lock',blocking=False)  # 开两个会互相抢心跳，把开关不停抹回关闭
    try:
        single.__enter__()
    except OSError:
        if not minimized:  # 用户自己双击的才提示；远程启动时悄悄退出
            hidden = tk.Tk(); hidden.withdraw()
            messagebox.showinfo('为 Mac 分担测试','已经开着了，在任务栏里找一下。')
            hidden.destroy()
        return
    try:
        _run(root,minimized,tk,messagebox)
    finally:
        single.__exit__()


def _run(root, minimized, tk, messagebox):
    from .gui_view import sharp_text
    sharp_text()
    window = tk.Tk()
    try:
        Controls(window, root)
        if minimized:
            window.iconify()  # 登录自启：最小化常驻，心跳照发，不触发关窗停单
    except (ValueError, OSError) as exc:
        messagebox.showerror('配置无法读取', str(exc))
        window.destroy()
        return
    window.mainloop()
