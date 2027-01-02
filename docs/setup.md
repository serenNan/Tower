# 安装、访问与配置

[← 回到首页](../README.md)

## 开关与本机配置

### 开关功能

`.local/features.json` 写 `{"issues": false}` 就关掉问题记录：入口不显示，地址也打不开。没写的一律开着。

### 本地配置（个人/环境标识）

仓库里不放 Telegram 会话号、用户目录、机器地址等个人值：会话号等写进 `.local/tower.env`（`cp tower.env.example .local/tower.env` 后填；`.local/` 已忽略，不入库），优先级 进程环境变量 > 该文件 > 无，缺了就报错或跳过（逐键行为见 `tower.env.example`）。Python 用 `tower_app/local_config.py`，sh 用 `skills/central-hub/scripts/tower_env.sh`。`bark.env`、`stats-progress.env` 仍各管各的，路径与格式不变。

launchd plist 在仓库里只留 `__HOME__`/`__REPO__` 占位符的模板，`install_*_launchd.sh` 经 `skills/central-hub/scripts/render_plist.py` 渲染后写入 `~/Library/LaunchAgents/`；手动安装的（`skills/central-hub/launchd/`）自己跑 `python3 skills/central-hub/scripts/render_plist.py <模板> -o ~/Library/LaunchAgents/<label>.plist`，再 `launchctl bootstrap`。iOS/Mac App 的默认服务器地址见 `ios/TowerMirror/README.md`。

## 手机和 iPad 访问

看板常驻服务（`skills/central-hub/scripts/mirror_server.py`，端口 8792）。要在 iPad、手机上用，安装时选 `wifi` 或 `tailscale`：

```
sh skills/central-hub/scripts/install_mirror_launchd.sh          # 会问谁能打开；也可直接写 local / wifi / tailscale / all
sh skills/central-hub/scripts/uninstall_mirror_launchd.sh
```

选了 `wifi` 后，iPad / 手机连同一 Wi-Fi 直接打开 `http://<本机名>.local:8792/`，不要口令，**同网段谁都能看、也能操作会话**，只在可信的家用网络里用。看板按钮在 iPad 上点会在 Mac 上执行（跳会话/开讲解页），「iPad 看」在 iPad 上看；讲解页本身只读。「会话」页按 space 列会话，点开看对话（只显示对话文字，不含命令输出），新消息 5 秒追加。手机宽度已适配。`.local/ipad-mirror.key` 只当按钮请求的 CSRF 密钥，
走明文 HTTP，只在可信局域网用。

原生 App：iPhone / iPad 使用 `TowerMirror`（iOS 17+），Mac 使用 `TowerMac`（macOS 14+，产物 `Tower.app`）。Mac 不再用 Catalyst 构建；[构建与合并后安装流程](../ios/TowerMirror/README.md#mac-版原生-macostowermac-target)见 App 文档。

### Tailscale 连接记录

`com.tower.tailscale-watch` 常驻记录各设备走直连还是中继，走中继时当场测延迟丢包，日志 `.local/tailscale-watch.log`（超 5MB 留一份 `.1`）。只记录，不改网络设置。

```
python3 skills/central-hub/scripts/render_plist.py skills/central-hub/launchd/com.tower.tailscale-watch.plist -o ~/Library/LaunchAgents/com.tower.tailscale-watch.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tower.tailscale-watch.plist
launchctl bootout gui/$(id -u)/com.tower.tailscale-watch      # 停用
```

### 公网访问（可选，免费，手机 5G 不开 Tailscale）

Mac 常驻 `cloudflared` quick tunnel（`*.trycloudflare.com`，地址随机、重启会变、无 SLA）。**公网请求**（带 `Cf-Ray`/`Cf-Connecting-Ip` 头，或 Host 为 `*.trycloudflare.com`）必须带令牌 cookie `tower_t`（或 `Authorization: Bearer`），无/错一律 404、失败 5 次/分钟锁 60 秒；Tailscale/局域网/127.0.0.1 不受影响。

```
sh skills/central-hub/scripts/install_tunnel_launchd.sh      # 生成 .local/tunnel-token 并写 plist，不加载；加载命令打在最后，确认要开公网再跑
python3 -m tower_app.features.web.core.mirror_tunnel_auth rotate   # 换令牌，旧令牌立即失效（手机丢了先做这个）
sh skills/central-hub/scripts/uninstall_tunnel_launchd.sh    # 回退：卸载隧道，服务端行为回到只走内网
```

**install 脚本必须在主树 `~/Projects/Tower` 里跑**（它用自身位置推仓库路径，在 worktree 跑会把 worktree 路径写进 plist）。令牌文件 `.local/tunnel-token`、新地址 `.local/tunnel-url`（变了会 Bark 推送）都在 gitignore 里。App 设置页「公网访问」填令牌（存钥匙串），服务器地址填 `xxx.trycloudflare.com`（自动补 https）。风险：**令牌 = 终端远程执行权限**，丢了立刻 rotate；Cloudflare 边缘能看到明文；隧道断了退回 Tailscale。

### 会话页输入框的终端键位

对话页输入框对齐终端 claude（`?` 看完整快捷键表）：`↑/↓` 翻发过的话、`/` 指令面板（`/model` `/clear` `/exit` 发送前确认）、`Esc` 在会话「在跑」时撤回刚发的话（打断，话放回输入框；终端输入框里残留的同一句话用 Ctrl+U 清，读屏对得上才发）、`Esc Esc` 空输入框开 rewind 列表（只开放 Restore conversation / Summarize，不开放 Restore code）、有字则清空并可 `↑` 取回、`Shift+Tab` 切权限模式，`!` 开头的消息拦截不转发。
按键走 `POST /s/<pane>/{key,undo,rewind}`：同样 Host → Origin → CSRF，键名白名单（`esc up down shift+tab tab 1-9`），只对 claude 会话，会话在等确认时一律 409，每步发键前读屏复核。屏幕样本在 `tests/fixtures/claude_*.txt`（临时 pane 实测，claude 版本升级后菜单文字变了就重采）。

### 出问题先看哪

`.local/failures.log`：Tower 各服务、钩子、命令行里失败的外部命令、网页请求（400 以上，404 除外）和被接住的异常，一行一条：时间、服务[进程号]、代码位置、原因。同一处同类失败五分钟记一行并计数，超 5MB 留一份 `.1`。命令参数、报错原文和消息正文不落盘，认不出的报错只写长度，要看原文就重跑那条命令。网络连接看 `.local/tailscale-watch.log`。

## 手机 Bark 通知开关

设置 → 通知（通知列表右上角的「设置」直接到这里）：总开关「推送到手机」，下面按来源分开关。存在 `.local/bark-switch.json`，只记关掉的，文件没有或读不出来都按打开；关着期间的事不补推，电脑桌面通知不受影响。

新加一个推手机的来源：在 `bark_switch.KINDS` 登记类别，发送前用 `tg_bark.key_for('<类别>')` 或 `bark_switch.allowed('<类别>')` 过一道；漏了 `tests/test_bark_switch.py` 会报错。

## 讲解页进 Chrome「会话报告」标签组

`skills/central-hub/chrome-report-group/` 是一个本地 Chrome 扩展（只要 tabs、tabGroups 权限）：本地讲解页
（`.local/handoff`、`.local/companies`、桌面「发客户」下的 html）一加载就归入「会话报告」组并切到前台，open-html 不用改。
装：`cp -R skills/central-hub/chrome-report-group ~/.local/share/tower/`，Chrome 打开 `chrome://extensions` →
开「开发者模式」→「加载已解压的扩展程序」选 `~/.local/share/tower/chrome-report-group`。改了扩展要重新 cp 再点刷新。
