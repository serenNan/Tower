"""生成轻外壳 launch.sh：会话启动只挂它（约 1.5MB），第一次真用到工具才原地换成 launch.py（约 15MB）。

打招呼、列工具两件事用装机时存好的固定答案回；别的请求、认不准的写法，一律把这行原样交给 launch.py。
bash 的 read 从管道逐字节读，不会多吞后面的请求，所以换过去之后接着读就行。"""
import json
import shlex

from . import mcp


def answers():
    """-> (打招呼的固定部分, 工具清单)，和 launch.py 自己答的一字不差。"""
    from tower_app.mcp_stdio import StdioMCP
    server = StdioMCP(mcp.NAME, instructions=mcp.INSTRUCTIONS)
    mcp.register_tools(server, None)
    hello = server.handle_message({'id': 0, 'method': 'initialize'})['result']
    hello.pop('protocolVersion')  # 对方报什么版本就回什么版本，现场拼
    return hello, server.handle_message({'id': 0, 'method': 'tools/list'})['result']


def source(python, install):
    hello, tools = (json.dumps(part, ensure_ascii=False) for part in answers())
    launch = shlex.join([str(python), '-I', '-P', str(install / 'launch.py')])
    return f'''#!/bin/bash
# Generated remote-test shim：没用到工具前只有这个外壳
hello={shlex.quote(hello[1:])}
tools={shlex.quote(tools)}
one() {{ [[ $line =~ $1 ]] && got=${{BASH_REMATCH[1]}} && [[ ! ${{line#*"${{BASH_REMATCH[0]}}"}} =~ $1 ]]; }}
real() {{
  (( ${{#line}} > 100000 )) && exec {launch} < <(printf '%s\n' "$line"; exec cat)  # 太长的放不进环境变量
  export {mcp.FIRST}="$line"; exec {launch}
}}
id_re='"id"[[:space:]]*:[[:space:]]*([0-9]+|"[^"\\\\]*")[[:space:]]*[,}}]'
method_re='"method"[[:space:]]*:[[:space:]]*"([^"\\\\]*)"'
proto_re='"protocolVersion"[[:space:]]*:[[:space:]]*"([0-9-]+)"'
while IFS= read -r line || [[ -n $line ]]; do
  [[ $line =~ ^[[:space:]]*$ ]] && continue
  one "$method_re" || real
  method=$got
  [[ $method == notifications/* && ! $line =~ $id_re ]] && continue
  one "$id_re" || real
  id=$got
  case $method in
    initialize) one "$proto_re" || real
      printf '{{"jsonrpc":"2.0","id":%s,"result":{{"protocolVersion":"%s",%s}}\\n' "$id" "$got" "$hello" ;;
    tools/list) printf '{{"jsonrpc":"2.0","id":%s,"result":%s}}\\n' "$id" "$tools" ;;
    ping) printf '{{"jsonrpc":"2.0","id":%s,"result":{{}}}}\\n' "$id" ;;
    *) real ;;
  esac
done
'''
