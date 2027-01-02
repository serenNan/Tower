"""仅替换本工具command/args赋值；其余TOML原文保留。"""
import json
import re
import tomllib

NEXT = re.compile(r'(?m)^[ \t]*\[')
ASSIGN = re.compile(r'(?m)^[ \t]*(command|args)[ \t]*=')


def _spans(body):
    spans = []
    for match in ASSIGN.finditer(body):
        start, end = match.start(), match.end()
        for line in body[end:].splitlines(True):
            end += len(line)
            value = body[match.end():end]
            try:
                tomllib.loads('value = ' + value)
            except tomllib.TOMLDecodeError:
                continue
            spans.append((start, end))
            break
        else:
            raise ValueError('不支持的多行TOML command/args格式')
    return spans


def update(before, command, alias='tower-remote-test-v2'):
    parsed = tomllib.loads(before) if before else {}
    current = parsed.get('mcp_servers', {}).get(alias)
    expected = {'command': command[0], 'args': command[1:]}
    assignments = ('command = ' + json.dumps(command[0], ensure_ascii=False) + '\nargs = '
                   + json.dumps(command[1:], ensure_ascii=False) + '\n')
    if current is None:
        return before.rstrip() + '\n\n[mcp_servers.' + alias + ']\n' + assignments
    if not isinstance(current, dict):
        raise ValueError('宿主MCP TOML能力不支持：remote-test须为表')
    if all(current.get(key) == value for key, value in expected.items()):
        return before
    header_pattern = re.compile(r'(?m)^[ \t]*\[mcp_servers\.' + re.escape(alias) + r'\][^\n]*(?:\n|$)')
    header = header_pattern.search(before)
    if header is None:
        raise ValueError('此TOML表写法须单独审核，不能自动替换')
    following = NEXT.search(before, header.end())
    stop = following.start() if following else len(before)
    body = before[header.end():stop]
    spans = _spans(body)
    if len(spans) != len(set(current) & {'command', 'args'}):
        raise ValueError('无法安全定位TOML本工具字段')
    for start, end in reversed(spans):
        body = body[:start] + body[end:]
    result = before[:header.end()] + assignments + body + before[stop:]
    current.update(expected)
    if tomllib.loads(result) != parsed:
        raise ValueError('TOML变更越出本工具command/args')
    return result
