"""可选的官方 MCP v1 stdio 入口 tower-task：会话的「任务」（要交付的几件大事）写进 <仓库>/.local/goals/<key>.json。
与 todo_mcp（实时小步清单）同构：身份解析复用 todo_mcp.session_of，存储与规则在 goal_store；区别只在 key——
对得上台账未关闭线时用「线 id+created」（跨换代保留），否则回落会话 id。"""
# 对外名 tower-task（工具 task_*），内部沿用 goal 命名（goal_mcp / goal_store / .local/goals），以区别于台账 tasks.py / tasks.json。
import argparse
import json
import os
import sys

from tower_app.features.web.core import mirror_plugins
from tower_app.mcp_identity import ALWAYS_LOAD, host_pane_id, pane_env, require, session_of
from tower_plugins.task_list import goal_store

DISABLED_MSG = "任务列表插件没打开，请在设置 → 插件中开启"


def _is_enabled():
    from tower_app.features.web.core import mirror_features as features
    features.reset()
    return features.enabled("task_list")

INSTRUCTIONS = ("先用 task_set_main 写一句这条会话的终极目标，再用 task_add 逐件列出要交付的大事（如查出 4 个 bug 就列 4 件）；"
                "开始做某件大事时 task_doing，该件整体做完才 task_done，中途新增再 task_add；"
                "自己没在做、在等回复的那件用 task_waiting，并写明等谁：要用户本人拍板、操作、验收填 who=user（看板紫色「等你操作」），"
                "等客户、别人、别的会话填 who=other（蓝色「等别人」），回头做了再 task_doing；"
                "小步进度用 todo_write，不要写进这里。"
                "使用任务列表时：按 1、2、3…… 编号，标题简洁，只列用户交代的任务，不拆分内部执行步骤；"
                "派给子会话的任务必须关联对应执行会话（task_add 的 assignee 或事后 task_assignee 填真实子 pane），界面在第二行显示图标和会话名称；"
                "自己执行的任务无需关联；按实际进度及时更新状态，子会话完成后经主会话验收通过再标完成；"
                "新增任务顺延编号，已有任务编号保持。")

def _resolve_assignee(store, caller_sid, live, value):
    """只认本会话在父子登记里、两端锚点都有效、此刻真实存在且运行时不歧义的孩子 pane。"""
    resolver = mirror_plugins.ask("mcp.assignee_resolver", default=None, safe=True)
    if resolver is None:
        raise ValueError("会话互发消息插件未打开，无法校验子会话归属")
    # 兼容直接按 (store, caller_sid, live, value) 测的单测
    class _Shim:
        def __init__(self):
            self.store = store
            self.session_id = caller_sid
            self._pane_snapshot = live if isinstance(live, list) else []
            panes = [p.get("pane") for p in self._pane_snapshot if isinstance(p, dict) and p.get("pane")]
            self._pane_duplicated = len(panes) != len(set(panes))
        def _snapshot(self):
            if not isinstance(live, list):
                raise ValueError("会话发现不可用，取不到真实子会话的名称和类型")
            return {p["session_id"]: p for p in live if isinstance(p, dict) and p.get("session_id")}
        def _caller(self, *a, **kw):
            return {"session_id": caller_sid}
    return mirror_plugins.ask("mcp.assignee_resolver", _Shim(), default=None, safe=True)("", value)


def _assignee_resolver(store, transport, caller_sid):
    """独立/单测用：从给定 transport 取当前发现后按 _resolve_assignee 校验。"""
    def resolve(key, value):
        try:
            live = None if transport is None else transport.snapshot()
        except Exception as error:  # noqa: BLE001
            raise ValueError("会话发现不可用，取不到真实子会话的名称和类型") from error
        return _resolve_assignee(store, caller_sid, live, value)
    return resolve


def service_assignee_resolver(service):
    """合并/独立主进程用：复用 service 自身的会话身份、库与发现（含缓存与歧义校验），不另起探测。"""
    def resolve(key, value):
        fn = mirror_plugins.ask("mcp.assignee_resolver", service, default=None, safe=True)
        if fn is None:
            raise ValueError("会话互发消息插件未打开，无法校验子会话归属")
        return fn(key, value)
    return resolve


def _default_assignee_resolver(key):
    """create_server 未注入时的兜底：走 mcp.assignee_resolver 口子。"""
    def resolve(fallback_key, value):
        fn = mirror_plugins.ask("mcp.assignee_resolver", None, default=None, safe=True)
        if fn is None:
            raise ValueError("会话互发消息插件未打开，无法校验子会话归属")
        return fn(fallback_key, value)
    return resolve


def _snapshot(resolver, key, assignee):
    """非空 assignee 才解析（空/缺省直接 None，不探测宿主）；类型不对报错。"""
    if assignee is None:
        return None
    if not isinstance(assignee, str):
        raise ValueError("assignee 须为子 pane 字符串")
    text = assignee.strip()
    if not text:
        return None
    return (resolver or _default_assignee_resolver(key))(key, text)


def _summary(payload):
    goals = payload["goals"]
    return f'ok {sum(bool(g.get("done_at")) for g in goals)}/{len(goals)}'


def create_server(resolve, assignee_resolve=None):
    """resolve() -> 存储 key（每次工具调用时解析）；assignee_resolve(str)->快照 可注入。"""
    from tower_app.mcp_stdio import StdioMCP

    return add_tools(StdioMCP("tower-task", instructions=INSTRUCTIONS), resolve, assignee_resolve)


def add_tools(server, resolve, assignee_resolve=None):
    """把 task_* 工具登记到 server（三合一 tower MCP 也用它）；resolve() -> 存储 key。"""
    def call(fn, *args, summary=True, key=None):
        if not _is_enabled():
            return DISABLED_MSG if summary else {"disabled": True, "message": DISABLED_MSG, "goals": []}
        try:
            payload = fn(require(resolve()) if key is None else key, *args)
        except ValueError as error:
            raise RuntimeError(str(error)) from error
        return _summary(payload) if summary else payload

    @server.tool(meta=ALWAYS_LOAD)
    def task_read() -> dict:
        """返回本会话的任务 {"updated","main","goals":[{"title","done_at","doing","waiting","wait_note","wait_who","assignee"}]}；还没写过时 goals 为空，assignee 为 {pane,name,kind} 或 null。"""
        return call(goal_store.read, summary=False)

    @server.tool(meta=ALWAYS_LOAD)
    def task_add(title: str, assignee: str = "") -> str:
        """追加一件要交付的大事（最多 12 件，标题截断 60 字，重复标题拒绝）。返回 "ok 已完成/总数"。
        assignee 可选：派给子会话的任务填该子会话的真实 herdr pane（须已 set-pane-parent 登记在本会话下）；
        自己做的任务不填。界面第二行显示子会话名称和运行时图标。"""
        if not _is_enabled():
            return DISABLED_MSG
        key = require(resolve())
        try:
            snap = _snapshot(assignee_resolve, key, assignee)
        except ValueError as error:
            raise RuntimeError(str(error)) from error
        return call(goal_store.add, title, snap, key=key)

    @server.tool(meta=ALWAYS_LOAD)
    def task_assignee(index: int, assignee: str) -> str:
        """给第 index 件（从 1 起）关联、改派或清除执行子会话。返回 "ok 已完成/总数"。
        assignee 填已登记的真实子 pane 字符串（关联或改派），空串清除；不影响标题和进行中/等待中/完成状态。越界报错。"""
        if not _is_enabled():
            return DISABLED_MSG
        key = require(resolve())
        try:
            snap = _snapshot(assignee_resolve, key, assignee)
        except ValueError as error:
            raise RuntimeError(str(error)) from error
        return call(goal_store.assignee, index, snap, key=key)

    @server.tool(meta=ALWAYS_LOAD)
    def task_doing(index: int) -> str:
        """把第 index 件（从 1 起）标为进行中（可同时多件）；task_done 会自动清掉，task_undo 回到未完成。越界报错。"""
        return call(goal_store.doing, index)

    @server.tool(meta=ALWAYS_LOAD)
    def task_waiting(index: int, note: str = "", who: str = "") -> str:
        """把第 index 件（从 1 起）标为等待中：在等回复，自己没在做。note 可选（≤30 字，写等什么）。
        who 必须写明：user = 要用户本人拍板、操作、验收，看板紫色「等你操作」；other = 等客户、别人、别的会话，看板蓝色「等别人」。
        会清掉进行中；task_doing / task_done / task_undo 会清掉等待中。越界、已完成报错。"""
        return call(goal_store.waiting, index, note, who)

    @server.tool(meta=ALWAYS_LOAD)
    def task_done(index: int) -> str:
        """把第 index 件（从 1 起）标为做完。越界报错。"""
        return call(goal_store.done, index)

    @server.tool(meta=ALWAYS_LOAD)
    def task_undo(index: int) -> str:
        """把第 index 件（从 1 起）改回未完成。越界报错。"""
        return call(goal_store.undo, index)

    @server.tool(meta=ALWAYS_LOAD)
    def task_remove(index: int) -> str:
        """删掉第 index 件（从 1 起）。越界报错。"""
        return call(goal_store.remove, index)

    @server.tool(meta=ALWAYS_LOAD)
    def task_set_main(text: str) -> str:
        """设置/覆盖这条会话的终极目标一句话（截断 60 字）；传空串清除。"""
        return call(goal_store.set_main, text)

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Tower 会话任务 MCP（只使用 stdio）")
    parser.add_argument("--session", default=os.environ.get("TOWER_AGENT_SESSION"),
                        help="本 MCP 进程所属的真实 session id")
    args = parser.parse_args(argv)
    from tower_app.features.web.core import fail_log
    fail_log.watch("任务服务")  # 宿主是导入 main 来启动的，不走入口块
    pane_id, parent_pid = pane_env(), os.getppid()  # agy 留下的 ${HERDR_PANE_ID} 占位符不算真 pane

    def resolve():
        pane = pane_id or host_pane_id()
        try:
            sid = session_of(args.session, pane, parent_pid)
        except ValueError:
            sid = None  # 会话 id 拿不到时仍可凭 pane 对台账线
        return goal_store.key_for(pane, sid)[0]

    def lazy_sid():
        return session_of(None, pane_id or host_pane_id(), parent_pid)

    resolve_assignee = mirror_plugins.ask("mcp.assignee_resolver", None, args.session, lazy_sid, default=None, safe=True)
    if resolve_assignee is None:
        def resolve_assignee(key, value):
            raise ValueError("会话互发消息插件未打开，无法校验子会话归属")

    try:
        server = create_server(resolve, resolve_assignee)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
