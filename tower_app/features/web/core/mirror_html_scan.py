"""HTML 文本/代码段切分正则（供 mirror_filecard、mirror_chat_img、讲解页 doclink 共用）。"""
import re

# 先完整处理 code；已有链接及 HTML 标签作为不可替换片段，避免改属性或生成嵌套链接。
PARTS = re.compile(r'(<a\b[^>]*>.*?</a>|<(?:script|style)\b[^>]*>.*?</(?:script|style)>|'
                   r'<code\b[^>]*>[^<]*</code>|<!--.*?-->|<(?:[^>"\']|"[^"]*"|\'[^\']*\')+>)', re.I | re.S)
CODE = re.compile(r'<code\b[^>]*>([^<]*)</code>', re.I | re.S)
