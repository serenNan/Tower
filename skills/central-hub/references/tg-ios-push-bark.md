# iPhone Telegram 不弹通知排查记录 + Bark 兜底（#4，2026-09-13）

## 结论

- 现象：bot 消息能收到，App 图标**有红点**，但**没横幅、没声音、通知中心也没有**。所有聊天（群/话题/私聊/别人发的）都这样；微信、Bark 正常。
- 根因：Telegram iOS 客户端的 bug（通知呈现链回归），不是设置问题，也不是我们代码的问题。
  GitHub [TelegramMessenger/Telegram-iOS#2237](https://github.com/TelegramMessenger/Telegram-iOS/issues/2237)（open，无解；iOS 26.4.1 + Telegram 12.9.1，延续 #2233）。
- 机制推断：Telegram 推送是加密的，要手机上 Telegram 的 Notification Service Extension 解密后才弹；红点随推送载荷由系统直接处理，所以只剩红点。推断，无法直接验证。
- 处理：等官方新版（App Store 有更新就升级再测）；期间用 Bark 兜底关键消息。

## 已排除（别再让用户重试）

| 项 | 结果 |
|---|---|
| 代码侧 disable_notification | 除私聊置顶看板 tg_board.sh 外都没带 |
| 电脑端在线抑制 | Mac 无 Telegram 进程仍不弹 |
| 群 / 话题静音、仅提及 | 都没静音 |
| iOS 通知权限、专注模式、定时摘要、低电量、后台刷新 | 全开 / 全关 |
| Telegram 重置通知、关消息预览 | 无效 |
| 卸载重装、退出重登、终止其他会话、重启手机 | 无效 |
| 关 Shadowrocket | 无效（推送走 APNs 不走 VPN；重启后要手动连 VPN） |

决定性区分：**有红点 = 推送已到机**；通知中心也没有 = 客户端没把通知呈现出来。

## Bark 兜底

- `skills/central-hub/scripts/tg_bark.py`：`bark_notify(title, body)`，直连 `api.day.app`（不走本机代理，代理抖动时 3s 会超时），超时 1.5s，失败只记 `.local/tg-topic-push.log`（`task=bark`）。
- `tg_topic_push.py` 的 `push_text`：`is_key_turn` 命中（独立行 `DONE`/`BLOCKED` 开头，或含「等拍板」「待拍板」；PLAN/REPORT 不算）时，TG 发送之前先调 Bark。标题 `#id 台账标题`，正文取首个非空行。
- key 在 `.local/bark.env`（`BARK_KEY=`，gitignore）；删掉即停用。
- Stop hook 总超时 10s，TG 发送最多 8s，所以 Bark 超时压在 1.5s。
- 单测隔离：`tests/__init__.py` 全局把 `TOWER_BARK_ENV` 指向不存在的文件。没加之前跑全量单测，把假任务「#1 乙方回填」真推到了用户手机上（09-13 18:02）。
- 已知副作用：Telegram 红点 + Bark 横幅会双提醒。用户当时选择「先这样」。
- `tg_topic_push.py` 同时是 #5 的文件；本次改动的 diff 在 `.local/handoff/tg-bark-push.diff`，由调度台在 #5 同步时合进去。

## 没做 / 可选

- 用户可在 Telegram 设置 → 提问 里反馈，附上 #2237。
- 自己编译 Telegram 没用：APNs 跟官方 bundle 证书绑定，自编译版收不到推送。
