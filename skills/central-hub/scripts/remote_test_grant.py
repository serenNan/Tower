#!/usr/bin/env python3
"""remote_test_grant.py — UserPromptSubmit hook：用户在输入框说「打开分担」时落一枚一次性授权。

Claude / Codex 共用：`--host claude|codex`，stdin 是宿主 hook JSON（原话取 `prompt`，兼容 `message`）。
任何异常静默 exit 0、不输出，不阻塞宿主。只防误开，不防恶意（详见 openspec remote-test-chat-enable）。
"""
import argparse
import json
import os
import sys


def main():
    try:
        parser = argparse.ArgumentParser()
        parser.add_argument('--host', required=True)
        args, _ = parser.parse_known_args()
        data = json.loads(sys.stdin.read() or '{}')
        if not isinstance(data, dict):
            return 0
        prompt = data.get('prompt', data.get('message'))
        sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', '..', '..')))
        from tower_app.features.web.core import mirror_features as features
        if not features.enabled('remote_test'):
            return 0
        try:
            from tower_plugins.remote_test.remote_test import grants
        except ModuleNotFoundError:
            return 0
        grants.record_if_phrase(args.host, data.get('session_id') or data.get('sessionId'), prompt)
    except BaseException:
        pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
