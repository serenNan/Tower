"""协议测试的进程间假适配；绝不调用真实 Herdr 或连接用户会话。"""
import argparse
import os


class FakeTransport:
    def snapshot(self):
        return [
            dict(session_id="s-opencode", name="OpenCode", runtime="opencode", pane="test:oc", status="idle"),
            dict(session_id="s-codex", name="Codex", runtime="codex", pane="test:cx", status="idle"),
            dict(session_id="s-claude", name="Claude one", runtime="claude", pane="test:c1", status="idle"),
            dict(session_id="s-claude-two", name="Claude two", runtime="claude", pane="test:c2", status="idle"),
        ]

    def roster(self):
        return self.snapshot()

    def deliver(self, recipient, text):
        return {"status": "submitted", "detail": "test-only adapter"}


def main():
    parser = argparse.ArgumentParser(description="隔离消息协议测试 fixture")
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    db = os.environ.get("TOWER_AGENT_MESSAGES_DB")
    if not db:
        parser.error("测试进程必须显式提供 TOWER_AGENT_MESSAGES_DB")
    from tower_plugins.messages.store import Store
    from tower_plugins.messages.service import MessageService
    from tower_app.agent_message_mcp import create_server
    create_server(MessageService(args.session, Store(db), FakeTransport())).run(transport="stdio")


if __name__ == "__main__":
    main()
