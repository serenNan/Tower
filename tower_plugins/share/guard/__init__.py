"""分享沙箱守卫：访客轮内把 Claude 会话的工具调用关进沙箱。

state 记谁在访客轮；policy 决定每个工具调用放行/改写/拒绝；srt_cfg 生成官方沙箱运行器配置；hook 是 Claude Code 钩子入口；install 管全局钩子安装。
钩子只用标准库与本包，不 import 其他 tower_app 模块，保证对所有会话的热路径够快。"""
