"""提醒插件口子实现。"""
import tower_app.features.notify.reminders.mirror_remind_file as rfile
from tower_plugins.remind import (
    mirror_remind as runtime,
    mirror_remind_store as store,
    mirror_ui_remind as ui,
    remind_when,
)


def page_inject():
    return ui.inject


def chat_buttons(pane, tok, guest):
    if not tok or guest or pane.get("readonly"):
        return ""
    return -10, ui.button()


def stamp():
    return runtime.stamp()


def snapshot():
    return runtime.snapshot()


def publish(now=None):
    return runtime.publish(now)


def details(text):
    return store.details(text)


def todo_change(op, idx=None, text="", today=None):
    return store.todo_change(op, idx, text, today)


def edit_todo(idx, original, text, at="", pane=""):
    return store.edit_todo(idx, original, text, at, pane)


def move_pane(old_pane, new_pane):
    def fn(raw, meta):
        hit = [rec for rec in meta if rec.get("pane") == old_pane]
        for rec in hit:
            rec["pane"] = new_pane
        return raw, meta, len(hit)

    moved = rfile.transact(fn)
    if moved:
        runtime.publish()
    return {"ok": True, "moved": moved, **({} if moved else {"not_applicable": True})}


def parse_time(when, now):
    return remind_when.parse_time(when, now)


def refresh(now=None):
    return store.refresh(now)


def create(note, at, pane=None, now=None):
    return store.create(note, at, pane=pane, now=now)


def apply(op, rid, text=None, at=None, now=None):
    return store.apply(op, rid, text=text, at=at, now=now)
