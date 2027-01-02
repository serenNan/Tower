"""通知插件：手机 Bark、电脑桌面通知、原生提醒推送、收件箱、总开关与会话单独开关、轮末自动通知。"""
import os
import sys

# 命令行和钩子里单独跑时，核心的 mirror_docs 还要用到脚本目录里的公共件；看板服务里这一条本来就在
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "central-hub", "scripts")))
