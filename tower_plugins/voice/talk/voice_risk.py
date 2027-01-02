"""指令里要紧的字：改错字时不许动，长指令念给用户听时一处不落。要不要先问用户由 voice_judge 判断，不看这里。"""
import re
import unicodedata

PEOPLE = '客户|对方|领导|老师|老板|同事|他|她|大家'
PLACES = '群|朋友圈|公众号|小红书|微博|抖音|知乎'
RISKS = {name: re.compile(pattern) for name, pattern in {
    '合并': r'(?<![符适配综整结组])合(?:并|入|了|掉|完|一下|进|回|吧|上去|到主)|并(?:进(?!行)|入)|^(?:请|帮我|把它|先)?合$|merge',
    '部署上线': r'部署|(?<![全内外局])部(?:一下|上去|了|吧)|^(?:请|帮我|再)?部$|上线|发(?:布|版)|deploy|release',
    '推送提交': r'推(?:送|上去|到|一下)|push|提交|commit',
    '删除': r'删|清(?:空|掉|理|除)|移除|卸载|格式化|drop(?!down)|truncate|uninstall',
    '回退': r'重置|回滚|撤销|撤回|还原|回退|覆盖|reset|rollback|revert',
    '停放': r'停放',
    '关停': r'(?<![有无相])关(?:掉|闭|线|了|机|一下|吧|会话)|停(?:掉|止|用|了)|杀掉|kill',
    '重启': r'重启|restart',
    '对外发送': rf'(?<!开)发(?:给(?!我)|送(?!给我)|到|出去|上去|帖|(?:给)?(?:{PEOPLE}|(?:{PLACES})(?!的)))|(?<![开出研触引激没未])发(?:了(?![没吗多哪几])|出来(?!的))|'
            rf'(?:笔记|文章|[这那]篇|稿子?|视频|推文).{{0,4}}(?<![开研没未])发(?!(?:给|送给)?我|现|生|了(?:多|几|哪|没))|(?<![开研出触引激没未])发(?:一下|吧|了吧|出去吧)?$|传给(?:{PEOPLE})|交(?:上去|给(?:{PEOPLE}))|'
            r'(?<!给我)发(?:一?[个条封])?(?:邮件|短信|微信|消息)|寄(?:给|出)|转发|'
            rf'(?:通知|回复|告诉|转告|联系|(?<!访)问|催)(?:一下)?(?:给)?(?:{PEOPLE})|(?:跟|和|给|向|对)(?:{PEOPLE})(?:说|讲|问|发|回|打|确认|汇报)',
    '花钱': r'付款|支付|转账|购买|下单|充值|续费',
    '授权': r'授权|批准|拍板|密码|密钥',
}.items()}
# 「按建议」「继续」「选第一个」这类应答：本身无害，但等于替用户拍板
ASSENT = re.compile(r'^(?:那|就|你|我|请|帮我|嗯|对|是的?|好的?)*(?:按(?![钮扭纽])|照|选|可以|行|好|确认|确定|ok|yes|继续|开始|执行|[a-d]|[1-4一二三四])'
                    r'|建议|同意|没问题|做吧|去做|干吧|弄吧|第[1-4一二三四]')


def words(text):
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', text)).casefold()


def where(text):
    """要先问的那几个字都在哪：[（开头, 结尾）]；有哪一类隔着标点认不准位置，返回空。"""
    found = {name: [one.span() for one in pattern.finditer(text)] for name, pattern in RISKS.items()}
    return [] if any(not found[name] for name in hits(text)) else sorted(span for spans in found.values() for span in spans)


def hits(text):
    plain = words(text)
    return [name for name, pattern in RISKS.items() if pattern.search(plain)]


def assents(text):
    """像在答应、拍板：改错字时不许改没了，也不许凭空多出来。"""
    plain = words(text)
    return len(plain) <= 4 or bool(ASSENT.search(plain))
