# 目录与测试

[← 回到首页](../README.md)

## 目录

每个顶层目录放什么，见[首页的「目录怎么看」](../README.md#目录怎么看)。这里讲往下一层。

`tower_app/features/` 是核心，按大类再按功能分两层：

| 目录 | 放什么 |
|---|---|
| `web/core` | 网页服务底座：路由、导航、插件加载、公共弹窗和图标 |
| `web/home` | 会话列表和首页 |
| `web/chat` | 对话页：气泡、输入框、发送、审批 |
| `sessions/` | 会话的新建、收尾、重启、后台任务，以及各家 AI 的公共读法 |
| `coordination/` | 几个会话配合时的公共件：开子会话、重活排队、夜间测试 |
| `notify/` | 提醒的公共件 |
| `biz/` | 只剩老路径的转接 |

`tower_plugins/<名字>/` 一个功能一个文件夹，写法见[写一个插件](plugins.md)。只剩十几行、开头写着「转接」的文件，是给老命令和老配置留的路，真代码在插件里。

`skills/central-hub/scripts/` 只放被定时任务、会话钩子和技能文档按位置调用的入口，位置不能动；新功能不放这里。

谁能用谁：插件可以用核心，核心不直接用插件，只通过登记的口子问；`tower_app` 不用 `skills/` 下的东西。守卫测试会拦。

## 测试

全量：`./tower test`（等价 `python3 tests/run_all.py`）——按模块 2 进程并发，机器 load>20 先等；跑完打印失败摘要、最慢 10 个模块和总耗时。只跑部分：`./tower test mirror_git oc_` 按模块名子串筛。日常全量默认跳过起真 Chrome 的测试（环境变量 `TOWER_TEST_SKIP_HEAVY=1`），要连它们一起跑加 `--with-heavy`；直接 `python3 -m unittest` 不受影响。

### 每晚全量测试

`com.tower.nightly-test` 每天 03:30 在主干的干净副本上跑一次全量（排队走 `tower-test`，不花 AI 额度）。主干没新提交且上次全好就跳过；失败的单独重跑一次，仍失败才算坏。坏了、没跑起来或连续 3 晚没排上队，按名字发给「个人总管」派人修，送不到就推手机；全好不出声。记录在 `.local/nightly-test.log`，最近一次完整输出在 `.local/nightly-test-last.txt`。

```
python3 skills/central-hub/scripts/render_plist.py skills/central-hub/launchd/com.tower.nightly-test.plist -o ~/Library/LaunchAgents/com.tower.nightly-test.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.tower.nightly-test.plist
launchctl kickstart gui/$(id -u)/com.tower.nightly-test    # 现在就跑一次
launchctl bootout gui/$(id -u)/com.tower.nightly-test      # 停用
```

`com.tower.voice-review` 每天 3、9、15、21 点叫醒 `TOWER_VOICE_REVIEW_SESSION`（写在 `.local/tower.env`）填的会话，查这段时间的语音对话并给优化建议；没填或没人说过话就不叫，没送到就推手机、下次补查。安装、停用同上，把名字换成 `com.tower.voice-review`。
