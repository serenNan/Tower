"""mirror_mask.py — 两套口径：
mask(text) 非展示用途（外发推送、诊断日志、摘要、匹配键）遮账密；
display(text) 本地展示用途（会话正文/回复/工具详情/Git diff）按原文返回——用户明确要求不隐藏。"""
import functools, re, sys

# 首个分支只从字符串/词的起点起算（lookbehind）、尾部用占有量词：无空白长串不会逐起点重扫成 O(n²)，匹配结果不变
_POSS = "+" if sys.version_info >= (3, 11) else ""  # 不回溯的写法老 Python 不认；钩子可能跑在系统自带的 3.9 上
KEY = r"(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]*(?:password|passwd|pwd|token|secret|api[_-]?key|apikey|access[_-]?key)[A-Za-z0-9_\-]*" + _POSS + r"|\S{0,6}(?:密码|口令)"
ASSIGN = re.compile(rf"((?:{KEY})[\"']?[ \t]*[=:：][ \t]*)(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s,;，；\"']+)", re.I)
PLAIN = [
    (re.compile(r"(\bAuthorization[\"']?[ \t]*[:=][ \t]*(?:(?:Bearer|Basic|Token)[ \t]+)?)[^\s\"']+", re.I), r"\1***"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}", re.I), "Bearer ***"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{8,}"), "***"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "***"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "***"),
    (re.compile(r"\bxox[abp]-[A-Za-z0-9\-]{10,}"), "***"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "***"),
    # 只从词起点起算 + 占有量词，无空白长串不会逐起点重扫；分组 1 原样保留，起点前移到词首不改输出
    (re.compile(rf"((?<![A-Za-z0-9+.\-])[0-9+.\-]*{_POSS}[A-Za-z][A-Za-z0-9+.\-]*{_POSS}://[^\s/:@]+:)[^\s/@]+@"), r"\1***@"),
]


def mask(text):
    return _mask(text) if text and isinstance(text, str) else text


@functools.lru_cache(maxsize=32768)  # 同一段文字每次轮询/切会话都会重算，正则是大头
def _mask(text):
    text = ASSIGN.sub(lambda m: m.group(1) + "***", text)
    for rx, rep in PLAIN:
        text = rx.sub(rep, text)
    return text


ATTACH = re.compile(r"\[Image #\d+\]|\[Image: source:[^\]]*\]|\[(?:手机发来|附) \d+ 个文件\][\s\S]*")
PASTED = re.compile(r'</?pasted_content\b[^>]*>')


def display(text):
    """本地展示原文：输入标准化与返回类型同 mask，但不替换任何值。"""
    return text if text and isinstance(text, str) else text


def raw_key(text):
    """气泡的匹配键：去掉附件标记（Claude 会把图片路径改写成 [Image #N] 挪到最前），遮码后空白折成单个空格、取前 200 字。
    页面用它把乐观气泡换成转写里的真消息。"""
    text = PASTED.sub('', text or '')
    return " ".join((mask(ATTACH.sub("", text)) or "").split())[:200]
