# 本机测试档位

机器状态提供流畅（2）、均衡（4）、放开（8）。当前 macOS 用户的 Tower 会话和已安装插件的项目共用档位。首次使用为流畅，手动选择保存在用户 Application Support 下，重开会话或锁屏后继续使用。

「已用」统计进入 setup、测试体或 teardown 的用例和运行中的普通包装命令。「启动占位」包括普通包装命令、串行 pytest 和 xdist 为启动和收集预留的并发。普通包装命令同时预留一个执行槽与一个启动槽；仅启动位有下述工作优先例外。xdist 控制器自身也有内存开销。等待中的控制器会载入 pytest 和初始插件，取得启动位后才创建 worker、收集用例。升档后排队的启动可补位，已有 xdist 池保持启动时的大小。降档时允许在途用例收尾，驻留 worker 随套件结束退出。

## 直接跑的 Tower 单测

不走 `tower-test`、直接 `python3 -m unittest tests.…` 的，由 `direct_lane.py` 另设一组位子：流畅 3、均衡 4、放开 8，与上面的执行位互不占用。满了先等，等满 300 秒直接跑，不会返回 75；命令自带超时的要把这段等待算进去。`tests/run_all.py` 整轮只领一次。走 `tower-test` 的、测试里再起的测试进程、xdist worker 都跳过。等过的在同一份日志里记 `direct waited=…`。`TOWER_TEST_DIRECT_LANE=0` 关掉，`TOWER_TEST_DIRECT_WAIT` 改最长等待秒数。

## 先来先跑，一个会话只跑一份

同一归属按开始排队的先后取启动位；工作先于个人，个人让满 600 秒后按到达先后与工作一起排。一个会话（`HERDR_PANE_ID`）同时只跑一份，哪怕位子空着；它的其余几份按先后等，不挡别的会话。没有窗格编号的不限。一份测试里再起的测试（带 `TOWER_TEST_NESTED`）不受此限，也不排在别人后面，免得外层占着位子等它。夜间提速用自己的额度，不和普通份比先后，但一个会话仍只跑一份。

没拿到启动位的在锁目录 `queue/` 下放一张号牌，退出或被强杀即作废，30 秒没动静的不再挡人。在等 Office 互斥锁的（含排在它后面、同样要锁的）不挡不需要锁的，都要锁的仍按先后；在等本会话的不挡别人；因负载过高在等的，只放不看负载的直启 pytest 过去。排队时提示「前面还有几条」。1.2.0 之前的插件不认号牌，仍会插队。先后靠系统启动以来的时钟比较，要用 Python 3.10 以上（系统自带的 3.9 从进程启动算起）。

## 标了「急」的会话优先

用户在 Tower 会话菜单里标「急」的任务线排在最前，个人的「急」也先于普通工作；让步规则和 600 秒上限与下面的工作优先相同，提示「正在让标了「急」的会话先跑」。`tower-test` 跑它的命令时不进后台档。标记按 `HERDR_PANE_ID` 从台账读，`TOWER_TEST_URGENT=1/0` 可临时指定。1.3.0 之前的插件不认「急」，只按工作 / 个人排。

## 工作测试优先

临时指定归属：`TOWER_TEST_HUB=work tower-test -- python3 -m pytest`，个人测试换成 `personal`。直启 pytest 也可在命令前设置。未指定时，先按 `HERDR_PANE_ID` 查 `TOWER_TASKS_FILE`（默认 `~/Projects/Tower/.local/tasks.json`）中运行任务的归属；查不到就按当前目录判断：`~/Projects/Tower` 及其子目录（含工作树）算个人，其余或无法判断算工作。

没有工作排队时个人能用满档位。工作在等时，个人新启动会提示「正在让工作测试先跑」，不打断在跑的命令或用例。工作只在启动阶段等启动位或互斥锁时，已启动的个人套件继续跑用例。工作用例等执行位或互斥锁时，个人套件也要让出下一次用例机会。常规启动位用满时，工作最多多占一路启动位（总数不超过 8），所以 2 档可显示启动占位 3，但仍最多同时执行 2 路。让满 600 秒的个人在有工作等位时，也按先后用这一路；没有工作在等时个人不多占；一份测试里再起的测试总能用，因为外层在干等。

启动让步从开始排队算最多 600 秒，包装入口和插件共用；用例让步按进程累计最多 600 秒。到限后恢复普通竞争，不保证立刻取得位置，`TOWER_TEST_MAX_WAIT` 排队超时仍生效。旧插件共用额度，但不参与优先让步。

普通包装命令内嵌的 pytest 沿用父命令的执行位。标记 `tower_solo` 的用例若还缺 Office 互斥锁，工作方会通知其他个人套件让步；个人方只等锁，不占着已有执行位让步。父命令已持有互斥锁时直接复用。

发生让步时，日志记录运行号、阶段、归属、等待和让步时长。直启 pytest 由控制器生成运行号，包装启动沿用入口运行号，xdist 的所有 worker 共用同一个号。日志默认在 `~/Library/Logs/tower-test.log`，可用 `TOWER_TEST_LOG` 指定。

## 夜间空闲提速

只给本次运行用：命令带 `TOWER_TEST_UNTHROTTLED=1`、本地时间在 03:00（含）到 07:00（不含）、
`HIDIdleTime` 连续空闲至少 600 秒，三条同时成立才提速。探测走 `/usr/sbin/ioreg -r -c IOHIDSystem -d 1`，
非零退出、空输出、解析失败一律按「不满足」处理，窗口外不探测。

提速时按请求并发（最多 8）开跑，不加 `taskpolicy`/`nice`；普通路径仍是原包装并交给共享档位决定并发。
临时额度写在使用者私有的临时目录，不改共享档位文件；排队拿到执行位后才创建，起步失败或排队超时都不留残留。
运行中由父进程看门线程每 30 秒复查：条件失效就把额度写回普通档、把已起的子进程树 `renice` 回低优先级并记日志；
写回失败直接删私有额度文件，让额度回落到默认 2。已在跑的 xdist 池不重建，新用例按新额度排队。

`--solo` 的 Office/浏览器互斥、共享 worker/case 锁、load 上限、信号与退出码映射都不变。

## 合入后启用业务项目环境

由组长从 Tower 主树构建 wheel，再使用目标解释器安装。业务项目工作树的 .venv 指向主工作树的共享项目环境，因此使用该环境的其他工作树也会接入。先核对当前解释器、插件版本与 pytest 自动发现设置，已有版本时保留对应 wheel 以便还原。

```sh
cd ~/Projects/Tower
venv_path="$HOME/Projects/<业务项目>/.venv"
"$venv_path/bin/python" -c 'import sys; print(sys.prefix)'
"$venv_path/bin/python" -m pip list | rg '^(pytest|tower-machine-tests)'
```

```sh
cd ~/Projects/Tower
venv_path="$HOME/Projects/<业务项目>/.venv"
wheel_dir=$(mktemp -d)
uv build --offline --wheel tower_app/features/coordination/machine_tests --out-dir "$wheel_dir" &&
  "$venv_path/bin/python" -m pip --isolated install --no-index --no-deps --force-reinstall "$wheel_dir"/tower_machine_tests-*.whl
```

此构建使用本机已有的 hatchling 缓存。插件通过 pytest11 自动发现，同时覆盖 pytest 控制台与 python -m pytest。使用其他虚拟环境时，对该环境单独安装。若项目显式禁用插件自动发现，可在该项目原有 pytest addopts 中追加 `-p tower_machine_tests.plugin`；还原时去掉该选项。包装入口会给直接调用的 pytest 显式加载插件。Windows 远测使用其既有环境。

组长按部署授权重载机器状态镜像。合入的包装脚本在下次调用时生效。

```sh
cd ~/Projects/Tower
python3 skills/central-hub/scripts/restart_mirror.py
```

## 验证与还原

优先级回归测试默认使用当前 Python；若该环境缺少 pytest 或 xdist，请用 `TOWER_TEST_PYTEST_PYTHON` 指向已装两者的解释器，以免跳过端到端测试。测试直接加载本地源码，不安装插件。

在机器状态点开测试档位，分别检查已用和启动占位。以下验收使用真实项目解释器、测试插件的临时安装目录和本机临时 HTTP 实例，读取真实接口结果，记录 worker 收集及测试体的进入和离开。运行结束移除临时目录。

```sh
cd ~/Projects/Tower
python3 tests/tools/machine_test_modes.py "$HOME/Projects/<业务项目>/.venv"
```

首次安装后还原直启入口可用下列命令；若原先已有插件，改为用该解释器重新安装保留的旧版 wheel。完整回退看板和包装入口由部署台还原 Tower 版本并重载镜像。运行中的测试按启动时加载的代码收尾，保留锁文件直到所有测试退出。

```sh
"$HOME/Projects/<业务项目>/.venv/bin/python" -m pip --isolated uninstall -y tower-machine-tests
```

Office 和真浏览器沿用 `tower-test --solo`，套件之间互斥；同套件内普通用例可以并行。需要跨 worker 互斥的用例标记 `@pytest.mark.tower_solo`（可在模块用 pytestmark）；包含未标记 Office 操作而需套件内全串行时，使用 `--solo` 并显式 `-n0`。直接跑单个 Office/浏览器用例时同一标记也会参与互斥。
