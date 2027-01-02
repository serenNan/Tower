"""给插件用的固定接口：请求和回应。写法见 docs/plugins.md。"""
from dataclasses import dataclass, field

JSON = "application/json"
TEXT = "text/plain; charset=utf-8"


@dataclass(frozen=True)
class Request:
    path: str
    query: dict = field(default_factory=dict)  # parse_qs 的结果，值是列表
    csrf: str = ""  # 页面发 POST 时放进 X-Board-Token
    data: object = None  # POST 的 JSON；没带、超长或坏的是 None
    target: str = ""  # 带参数的完整地址


@dataclass(frozen=True)
class Reply:
    body: object  # 字符串或字节
    status: int = 200
    type: str = "text/html; charset=utf-8"
    headers: tuple = ()


class Refused(Exception):
    """插件正常地拒绝一件事（条件不满足），不算插件出错；文字直接给用户看。"""
