"""总管处答题给会话页的样式、脚本和提示条。"""
from tower_plugins.hub_answer import questions, ui


def chat_css():
    return ui.CSS


def chat_js():
    return ui.JS


def asked(pane):
    """给总管右栏用：这条会话在问什么，连「你做」的一起；没在问给空字典。"""
    return questions.read(pane, todo=True) or {}


def no_waitlist(pane):
    """总管页只看下属在问什么，不摆它自己的「在等你」卡。"""
    return bool(questions.boss_hub(pane))


def chat_notice(pane, data, tok, guest):
    return ui.bar(pane["id"]) if tok and not guest and questions.boss_hub(pane) else ""
