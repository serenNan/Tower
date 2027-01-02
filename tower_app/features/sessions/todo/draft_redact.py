"""draft_redact.py — 轮摘要送模型（3425 背后的外部模型）之前的脱敏：密钥、令牌、密码、Authorization、Cookie、JWT、url 里的 user:pass@、
url 里的 token、长随机串换成占位。只做正则替换，宁可多替不漏替；普通文字、路径、会话 id（带连字符）、短 sha、「token 数量」这类词不动。
脱敏发生在截断之前，避免密钥被截成半截漏出去。"""
import re

PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)
COOKIE = re.compile(r"(?i)\b(set-cookie|cookie)\s*[:=]\s*[^\r\n]+")
AUTH = re.compile(r"(?i)authorization\s*[:=]\s*[\"']?\S+(?:\s+[^\s\"']+)?")
BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}")
JWT = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*")
URL_CRED = re.compile(r"(://[^/\s:@]+):[^@\s/]+@")
SK = re.compile(r"\b(?:sk|pk|rk)[_-][A-Za-z0-9_\-]{8,}")
PREFIXED = re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat|xox[abprs]|AKIA|ASIA|AIza)[A-Za-z0-9_\-]{10,}")
# 键名可以带前后缀（ACCESS_TOKEN、DB_PASSWORD、GITHUB_TOKEN），键后可跟引号（JSON），值可以是带引号带空格的整段
KEY = r"[A-Za-z0-9_]*(?:password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key)[A-Za-z0-9_]*"
VALUE = r"(?:\"[^\"]*\"|'[^']*'|[^\s\"',;&}]+)"
KV = re.compile(rf"(?i)({KEY})[\"']?\s*[:=]\s*{VALUE}")
SPACED = re.compile(r"(?i)\b(password|passwd)\s+(?:\"[^\"]*\"|'[^']*')")  # passwd 'x y'：没有冒号/等号，只认带引号的值
CN_KV = re.compile(r"(密码|口令|令牌|密钥)\s*[:：=是为]\s*[^\s，。；,;]+")
CN_SPACED = re.compile(r"(密码|口令|令牌|密钥)\s+[A-Za-z0-9_!@#$%^&*.\-]{4,}")  # 「我的口令 abc123」：空格后是一串 ASCII 才算值
URL_TOKEN = re.compile(r"(?i)([?&](?:token|access_token|key|api_key|apikey|sig|signature|secret|password|auth)=)[^&\s\"']+")
LONG = re.compile(r"\b[A-Za-z0-9]{32,}\b")


def _long(m):
    s = m.group(0)
    return "***" if re.search(r"[A-Za-z]", s) and re.search(r"\d", s) else s  # 纯字母（长单词）或纯数字不当随机串


def redact(text):
    s = str(text or "")
    s = PRIVATE_KEY.sub("***私钥***", s)
    s = COOKIE.sub(lambda m: f"{m.group(1)}: ***", s)
    s = AUTH.sub("Authorization: ***", s)
    s = BEARER.sub("Bearer ***", s)
    s = JWT.sub("***", s)
    s = URL_CRED.sub(lambda m: f"{m.group(1)}:***@", s)
    s = SK.sub("sk-***", s)
    s = PREFIXED.sub("***", s)
    s = KV.sub(lambda m: f"{m.group(1)}=***", s)
    s = SPACED.sub(lambda m: f"{m.group(1)} ***", s)
    s = CN_KV.sub(lambda m: f"{m.group(1)}：***", s)
    s = CN_SPACED.sub(lambda m: f"{m.group(1)} ***", s)
    s = URL_TOKEN.sub(lambda m: m.group(1) + "***", s)
    return LONG.sub(_long, s)
