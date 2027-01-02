# Tower

**给 [herdr](https://github.com/ogulcancelik/herdr) 用的网页、手机和桌面界面。**

你的 AI 编程会话跑在 herdr 里，用 Tower 在浏览器、手机或 Mac 上看进度、回消息、开关会话。支持 Claude Code、Codex、OpenCode、Pi 和 agy。

Tower 是独立的社区项目，与 herdr 官方无关。使用前需先安装 herdr。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/session-dark.png">
  <img src="docs/images/session-light.png" alt="会话页：左边是会话列表，中间是对话，右边是任务和改动">
</picture>

> 这是作者自己每天在用的工具，公开出来供参考和改造。它按 macOS 和作者的工作方式写成，不是开箱即用的产品；界面和文档只有中文。文中截图都是编造的演示数据，会跟着你的浅色或深色设置切换。

## 能做什么

**一眼看清谁在等你。** 左边列出全部会话，图标颜色区分在跑、等你和空闲。

**点进去就能接着聊。** 看对话、发消息、停止、撤回；右边是这个会话的任务进度和它改了哪些文件。

**手机上一样用。** 网页适配了手机，也有 iPhone、iPad 和 Mac App（源码在 [`ios/TowerMirror/`](ios/TowerMirror/README.md)）。

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-list-dark.png">
  <img src="docs/images/phone-list-light.png" alt="手机上的会话列表" width="300">
</picture>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phone-session-dark.png">
  <img src="docs/images/phone-session-light.png" alt="手机上的对话页" width="300">
</picture>
</p>

还有这些：

- **派活**：一个会话当总管，把活派给其他会话并跟进
- **任务和文档**：会话自己维护任务清单，写好的说明在网页里读
- **额度**：看各家账号还剩多少
- **通知**：会话做完或等你时推到手机（Bark）或 Telegram
- **语音**：对着小球说话就能看进度、派活、回消息

核心只有会话列表、对话、开关会话和网页外壳，其余都是插件，不用的在设置里关掉或删掉。

管家、记账、接单、公司进度、问题记录这些页面是作者自用的，代码留着供参考，没配数据时基本是空的。

## 需要什么

- macOS（常驻服务靠 launchd；Linux、Windows 没试过）
- Python 3（只在 3.14 上测过），看板只用标准库
- [herdr](https://github.com/ogulcancelik/herdr)：会话都跑在它的窗格里，Tower 靠它读状态、发消息
- 至少一个 AI 编程命令行，比如 Claude Code

## 安装

> **先看安全**：看板没有登录口令，能打开它的人就能往你的终端发命令。装常驻服务时会问你谁能打开：只有这台电脑（默认）、加上同一 Wi-Fi、加上 Tailscale。

先只在本机打开看看：

```
mkdir -p .local && (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(18))' > .local/ipad-mirror.key)     # 只做一次，页面按钮防伪造用
python3 skills/central-hub/scripts/mirror_server.py --bind 127.0.0.1     # 打开 http://127.0.0.1:8792
```

要长期用再装这些：

```
./install.sh                # 把 skills/ 里每个技能软链到 ~/.claude/skills/
./tower setup list          # 看各命令行的 MCP / hook 装没装
sh skills/central-hub/scripts/install_mirror_launchd.sh     # 常驻服务，会问谁能打开
```

## 目录怎么看

| 目录 | 放什么 |
|---|---|
| `tower_app/` | 核心：会话列表、对话页、网页服务 |
| `tower_plugins/` | 功能插件，一个功能一个文件夹，删掉哪个都不影响核心 |
| `tower_themes/` | 外观主题 |
| `desktop-go/`、`ios/` | 桌面 App（Mac、Windows），iPhone、iPad 和手表 App |
| `skills/` | 教 AI 怎么派活、收尾、交接的说明 |
| `bin/`、`tools/` | 命令行小工具 |
| `docs/`、`tests/` | 文档，测试 |

想加功能，从 `docs/plugin-example/` 抄一份改；想改界面或对话页，看 `tower_app/features/web/`。

代码和界面里会碰到几个叫法：

| 叫法 | 意思 |
|---|---|
| 总管 | 专门派活、跟进的那个会话 |
| 任务线 | 派出去的一件活，对应一个会话 |
| 台账 | 全部任务线的登记表 |
| 停放 | 先把会话存起来关掉，以后原样恢复 |
| 关线 | 活做完了，查清没有遗留再关会话 |
| 讲解页 | AI 写给人看的说明文档，在网页里读 |

## 更多文档

| 想做什么 | 看哪篇 |
|---|---|
| 手机、iPad、公网访问，关掉不用的功能，本机配置，手机通知，出问题先看哪 | [安装、访问与配置](docs/setup.md) |
| 让不同命令行的会话互相发消息 | [跨客户端消息](docs/messaging.md) |
| 让会话自己列任务清单 | [会话待办面板](docs/todo-panel.md) |
| 把重测试分给一台 Windows | [把重测试分给 Windows](docs/remote-test.md) |
| 写一个插件 | [写一个插件](docs/plugins.md) |
| 做一个主题 | [外观主题](docs/themes.md) |
| 看代码怎么放、测试怎么跑 | [目录与测试](docs/development.md) |

重拍截图：`python3 tests/tools/readme_demo.py <空目录>` 起演示看板，再跑 `node tests/tools/readme_shots.mjs http://127.0.0.1:18890 docs/images`。

## 许可

[MIT](LICENSE)。仓库里带的第三方代码各按原许可，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
