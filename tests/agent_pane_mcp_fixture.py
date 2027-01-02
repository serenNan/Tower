"""仅 TEMP stdio 验证用发现器；父绑定调用者真实 SID，子是明确标注的 fixture。"""
import argparse
from tower_app.agent_message_mcp import create_server
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages_parent import FakeTransport
from tests.test_agent_pane_parents import pane


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--db', required=True)
    args = parser.parse_args()
    peers = [pane('fixture-parent', args.session, 'codex'),
             pane('fixture-pending', None, 'claude'), pane('fixture-other','fixture-other','opencode')]
    create_server(MessageService(args.session,Store(args.db),FakeTransport(peers))).run(transport='stdio')


if __name__ == '__main__':
    main()
