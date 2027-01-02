"""额度插件：账号额度、消耗排行与用量采集。"""
import os
import sys

# 命令行和钩子里单独跑时，核心的 mirror_docs 还要用到脚本目录里的公共件；看板服务里这一条本来就在
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "central-hub", "scripts")))
