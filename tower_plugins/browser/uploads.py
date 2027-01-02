"""upload 能传哪些本机文件。网页可能诱导会话 AI 传东西，钥匙、凭据、系统资料一律不给。"""
import codecs
import contextlib
import os
from pathlib import Path
import re
import zipfile
import zlib

MOST = 10
SECRET_ENDINGS = ('.pem', '.key', '.p12', '.pfx', '.keychain', '.keychain-db', '.kdbx', '.env')
SSH_KEYS = ('id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519')
# 账号密码多半记在这几种文件里：先看名字，再看开头写了什么（Tower 的账号文件、Chrome 导出的密码表都在内）。
LISTS = ('.json', '.csv', '.tsv', '.txt', '.md', '.yml', '.yaml', '.ini', '.conf', '.xls', '.xlsx', '.doc', '.docx', '.rtf', '.numbers')
ZIPPED = ('xl/sharedStrings.xml', 'xl/worksheets/sheet1.xml', 'word/document.xml')  # 新格式是压缩包，字放在这几处
OLD = ('.xls', '.doc', '.rtf')
TELLING = ('tenant-accounts', 'password', 'passwd', 'credential', 'secret', 'token', 'service-account', '密码', '口令', '账号', '帐号')
# 三种写法：私钥；「密码：…」；短短一格以密码收尾，多半是表头。
CELL = r'[,;\t|"\'<>]'
WRITTEN = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY'
                     r'|(?:password|passwd|private_key|client_secret|密码|口令)["\']?\s*[:：,=]'
                     rf'|(?:^|{CELL})[^,;\t|"\'<>\n]{{0,8}}(?:password|密码|口令)\s*(?:$|{CELL})', re.I | re.M)
MENTIONED = [word.encode(code).lower() for word in ('密码', '口令', 'password', 'passwd') for code in ('utf-16-le', 'utf-8', 'gb18030')]


def _inside(path, folder):
    """按是不是同一个目录比，不比文字：系统盘不分大小写，同一目录还能有两种写法。"""
    for parent in path.parents:
        with contextlib.suppress(OSError):
            if os.path.samefile(parent, folder):
                return True
    return False


def _start(path):
    """开头写的字。中文 Windows 存的文本多半是 GBK；表格和 Word 是压缩包，打开才看得到字。"""
    if zipfile.is_zipfile(path):
        text = b''
        for name in ZIPPED:
            with contextlib.suppress(KeyError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error), \
                    zipfile.ZipFile(path) as pack, pack.open(name) as file:
                text += file.read(1 << 20)
        return text.decode('utf-8', 'ignore')
    with path.open('rb') as file:
        raw = file.read(65536)
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode('utf-16', 'ignore')
    try:
        return codecs.getincrementaldecoder('utf-8')().decode(raw)  # 末尾切在半个字上不算错
    except UnicodeDecodeError:
        return raw.decode('gb18030', 'ignore')


def _mentions(path):
    """老格式的字分不出一格一格，开头 1M 里提到密码就算。富文本里的中文写成转义码，先还原。"""
    with path.open('rb') as file:
        raw = file.read(1 << 20)
    raw = re.sub(rb'\\u(-?\d{1,6}) ?\??', lambda one: chr(int(one[1]) % 65536).encode('gb18030', 'ignore'), raw)
    raw = re.sub(rb"\\'([0-9a-fA-F]{2})", lambda one: bytes.fromhex(one[1].decode()), raw).lower()
    return any(word in raw for word in MENTIONED)


def _refusal(path):
    """-> 不传的原因；path 已经解过软链接。"""
    name = path.name.lower()
    if any(part.startswith('.') for part in path.parts):
        return '隐藏文件和隐藏目录里的文件不传'
    if _inside(path, Path.home() / 'Library'):
        return '~/Library 下的文件不传'
    if name.endswith(SECRET_ENDINGS) or name.split('.')[0] in SSH_KEYS:
        return '像钥匙或凭据类文件，不传'
    if name.endswith(LISTS) and (any(word in name for word in TELLING) or WRITTEN.search(_start(path)) or name.endswith(OLD) and _mentions(path)):
        return '像是记着账号密码的文件，不传；确实要传请用户自己在网页上选'
    if name.endswith('.numbers'):
        return 'Numbers 表格看不出里面写了什么，不传；导出成 Excel 再传，或请用户自己在网页上选'
    return ''


def check(files):
    """-> 解过软链接的绝对路径。发给 Mac 的就是查过的这一份，之后改链接也换不掉。"""
    if not isinstance(files, list) or not 1 <= len(files) <= MOST:
        raise ValueError(f'upload 需要 files：1–{MOST} 个文件的绝对路径')
    real = []
    for text in files:
        if not isinstance(text, str) or not os.path.isabs(text) or '\0' in text:
            raise ValueError('files 里要写文件的绝对路径')
        path = Path(os.path.realpath(text))
        if not path.is_file():
            raise ValueError(f'找不到这个文件，或它不是普通文件：{text}')
        try:
            reason = _refusal(path)
        except OSError as error:
            raise ValueError(f'读不了这个文件：{text}') from error
        if reason:
            raise ValueError(f'{reason}：{text}')
        real.append(str(path))
    return real
