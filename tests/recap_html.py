"""任务卡里「会话概要」那一段的测试助手：老用例断言的是阶段任务/清单那几节，先把它剥掉再断言。"""
import re

MARK = '<div class="rv" data-recap="1">'
NEXT = '<div class="gm"|<div class="gp|<ul class="gl"|<div class="gd"|<div class="ge"'


def without_recap(out):
    """去掉概要段，剩下的就是原来的阶段任务 + 清单 HTML。"""
    return re.sub(re.escape(MARK) + r".*?(?=" + NEXT + r"|$)", "", out, flags=re.S)
