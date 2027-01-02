"""独立安装包、CAS 安装/回退与协议帧边界；仅临时目录。"""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from tower_app.remote_test import installation, install_bundle, install_apply, wire, wire_frames


class BundleTests(unittest.TestCase):
    def test_sealed_inventory_and_independent_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            home, output = Path(temp) / 'home', Path(temp) / 'bundle'
            home.mkdir()
            bundle = install_bundle.build(home=home, destination=output)
            self.assertTrue(bundle['inventory'])
            self.assertTrue(install_bundle.verify(output))
            launcher = (output / 'payload/launch.py').read_text()
            self.assertIn('__file__', launcher)
            self.assertIn('is_file()', launcher)
            (output / 'payload/tower_app/remote_test/client.py').write_text('tampered')
            with self.assertRaises(ValueError):
                install_bundle.verify(output)

    def test_apply_idempotent_and_rollback_preserves_user_change(self):
        with tempfile.TemporaryDirectory() as temp:
            home, output = Path(temp) / 'home', Path(temp) / 'bundle'
            home.mkdir()
            target = home / '.claude.json'
            target.write_text('{"theme":"dark"}')
            bundle = install_bundle.build(home=home, destination=output)
            install_apply.apply(output)
            self.assertEqual(install_apply.apply(output)['code'], 'already_applied')
            value = json.loads(target.read_text())
            value['theme'] = 'light'
            target.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                install_apply.rollback(output)
            self.assertEqual(json.loads(target.read_text())['theme'], 'light')

    def test_cas_guard_and_exact_original_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            home, output = Path(temp) / 'home', Path(temp) / 'bundle'
            home.mkdir()
            target = home / '.claude.json'
            original = '{"unrelated": {"enabled": true}}\n'
            target.write_text(original)
            install_bundle.build(home=home, destination=output)
            target.write_text(original + ' ')
            with self.assertRaises(ValueError):
                install_apply.apply(output)
            target.write_text(original)
            install_apply.apply(output)
            install_apply.rollback(output)
            self.assertEqual(target.read_text(), original)


class FrameTests(unittest.TestCase):
    def test_manifest_larger_than_result_envelope_is_allowed(self):
        manifest = {'files': [{'path': 'pkg/f%d.py' % n, 'sha256': 'a'*64,
                               'size': 1, 'kind': 'source'} for n in range(10000)]}
        frame = {'action': 'reserve', 'request': {key: 'x' for key in wire_frames.REQUEST_FIELDS}}
        frame['request'].update(manifest=manifest, timeout=300)
        encoded = wire_frames.encode(frame)
        self.assertGreater(len(encoded), 256*1024)
        self.assertEqual(wire_frames.read(io.StringIO(encoded))['action'], 'reserve')

    def test_oversized_metadata_never_reserves(self):
        service = Mock()
        frame = {'action': 'reserve', 'request': {key: 'x' for key in wire_frames.REQUEST_FIELDS}}
        frame['request'].update(manifest={}, timeout=300, test='x' * (64*1024+1))
        raw = json.dumps(frame) + '\n'
        with self.assertRaises(ValueError):
            wire.channel(service, io.StringIO(raw), io.StringIO())
        service.reserve.assert_not_called()

    def test_overlong_line_and_invalid_schema_reject(self):
        for raw in ['x'*(wire_frames.MAX_FRAME+1)+'\n', '{"action":"execute"}\n']:
            with self.assertRaises(ValueError):
                wire_frames.read(io.StringIO(raw))

class LauncherTests(unittest.TestCase):
    def test_missing_installed_source_never_falls_back_to_checkout(self):
        import subprocess
        import sys
        with tempfile.TemporaryDirectory() as temp:
            home, output = Path(temp) / 'home', Path(temp) / 'bundle'
            home.mkdir()
            plan = install_bundle.build(home=home, destination=output)
            install_apply.apply(output)
            launcher = Path(plan['tool_copy']) / 'launch.py'
            good = subprocess.run([sys.executable, str(launcher), '--help'], capture_output=True, text=True)
            self.assertEqual(good.returncode, 0, good.stderr)
            source = launcher.parent / 'tower_app/remote_test/client.py'
            source.parent.chmod(0o755)
            source.unlink()
            bad = subprocess.run([sys.executable, str(launcher), '--help'], capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('稳定副本', bad.stderr)

    def test_unicode_metadata_uses_utf8_byte_limit(self):
        frame = {'action': 'reserve', 'request': {key: 'x' for key in wire_frames.REQUEST_FIELDS}}
        frame['request'].update(manifest={}, timeout=300, test='中' * 22000)
        with self.assertRaises(ValueError):
            wire_frames.encode(frame)

class ShimTests(unittest.TestCase):
    """没用到工具前只有一层 bash 外壳；答复和真身一致，真用到时原地换过去、一条请求都不丢。"""

    @classmethod
    def setUpClass(cls):
        import shutil
        cls.temp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.temp, True)
        (cls.temp / 'home').mkdir()
        cls.plan = install_bundle.build(home=cls.temp / 'home', destination=cls.temp / 'bundle')
        install_apply.apply(cls.temp / 'bundle')
        cls.addClassCleanup(install_apply.rollback, cls.temp / 'bundle')
        cls.command = json.loads((cls.temp / 'home/.claude.json').read_text())['mcpServers'][installation.ALIAS]

    def talk(self, *messages, argv=None):
        import os
        import subprocess
        text = ''.join((m if isinstance(m, str) else json.dumps(m, ensure_ascii=False)) + '\n' for m in messages)
        done = subprocess.run(argv or [self.command['command'], *self.command['args']], input=text, capture_output=True, text=True,
                              timeout=30, env={'HOME': str(self.temp / 'home'), 'PATH': os.environ['PATH'], 'PYTHONUTF8': '0'})
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return [json.loads(line) for line in done.stdout.splitlines()]

    def real(self, *messages):
        import sys
        return self.talk(*messages, argv=[sys.executable, '-I', '-P', str(Path(self.plan['tool_copy']) / 'launch.py')])

    HELLO = {'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {'roots': {}},
                                                'clientInfo': {'name': 'claude-code', 'version': '2'}}, 'jsonrpc': '2.0', 'id': 0}
    READY = {'jsonrpc': '2.0', 'method': 'notifications/initialized'}
    LIST = {'jsonrpc': '2.0', 'id': 'a-1', 'method': 'tools/list', 'params': {}}
    PING = '{"jsonrpc" : "2.0", "id" : 7, "method" : "ping"}'

    def test_handshake_matches_the_real_server(self):
        messages = (self.HELLO, self.READY, self.LIST, self.PING)
        got = self.talk(*messages)
        self.assertEqual(got, self.real(*messages))
        self.assertEqual([m['id'] for m in got], [0, 'a-1', 7])

    def test_handshake_never_starts_python(self):
        launch = Path(self.plan['tool_copy']) / 'launch.sh'
        broken = self.temp / 'no-python.sh'
        text = launch.read_text()
        self.assertEqual(text.count('exec /'), 2)
        broken.write_text(text.replace('exec /', 'exec /nonexistent/'))
        self.assertEqual(len(self.talk(self.HELLO, self.READY, self.LIST, argv=['/bin/bash', str(broken)])), 2)

    def test_first_real_call_switches_over_without_losing_requests(self):
        calls = [{'jsonrpc': '2.0', 'id': n, 'method': 'tools/call', 'params': {'name': '没有这个$(x)`y`\\"', 'arguments': {}}}
                 for n in (1, 2)]
        got = self.talk(self.HELLO, self.READY, *calls, self.LIST)
        self.assertEqual([m['id'] for m in got], [0, 1, 2, 'a-1'])
        self.assertIn('没有这个$(x)`y`\\"', got[1]['result']['content'][0]['text'])
        self.assertEqual(got[1]['result'], got[2]['result'])

    def test_huge_first_call_is_not_lost(self):
        call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': '没有', 'arguments': {'x': '长' * 700_000}}}
        got = self.talk(self.HELLO, call, self.LIST)
        self.assertEqual([m['id'] for m in got], [0, 1, 'a-1'])

    def test_unsure_lines_go_to_the_real_server(self):
        for message in ({'jsonrpc': '2.0', 'id': 3, 'method': 'resources/list'}, 'not json',
                        {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/list', 'params': {'_meta': {'id': 9}}},
                        {'jsonrpc': '2.0', 'id': 5, 'method': 'initialize', 'params': {}}, {'jsonrpc': '2.0', 'id': 1.5, 'method': 'ping'}):
            with self.subTest(message=message):
                self.assertEqual(self.talk(message), self.real(message))


class ExistingConfigTests(unittest.TestCase):
    def test_existing_toml_replaces_only_own_command_args_and_keeps_env(self):
        from tower_app.remote_test.install_toml import update
        import tomllib
        before = ('# 用户格式\n[unrelated]\nvalue=7\n\n[mcp_servers.tower-remote-test-v2]\n'
                  'command="old"\nargs = [\n "-m",\n "old",\n]\n'
                  'env={USER_FLAG="keep"}\n\n[mcp_servers.other]\ncommand="other"\n')
        after = update(before, ['/python', '-I', '-P', '/version/launch.py'])
        parsed = tomllib.loads(after)
        self.assertEqual(parsed['unrelated']['value'], 7)
        self.assertEqual(parsed['mcp_servers']['tower-remote-test-v2']['env'], {'USER_FLAG': 'keep'})
        self.assertEqual(parsed['mcp_servers']['other']['command'], 'other')
        self.assertIn('# 用户格式\n[unrelated]\nvalue=7', after)
        self.assertEqual(update(after, ['/python', '-I', '-P', '/version/launch.py']), after)

class AliasTests(unittest.TestCase):
    def test_old_project_name_cannot_shadow_new_global_alias(self):
        from tower_app.remote_test import install_legacy
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '.codex').mkdir()
            old = '[mcp_servers.remote-test]\ncommand="dev-main"\n'
            (root / '.codex/config.toml').write_text(old)
            found = install_legacy.inspect(root)
            self.assertEqual(found[0]['server'], 'remote-test')
            after = installation._config('codex', '', ['/python', '/stable/launch.py'])
            import tomllib
            global_servers = tomllib.loads(after)['mcp_servers']
            project_servers = tomllib.loads(old)['mcp_servers']
            effective = {**global_servers, **project_servers}
            self.assertEqual(effective['tower-remote-test-v2']['command'], '/python')
            self.assertEqual((root / '.codex/config.toml').read_text(), old)

class ExecutableCommandsTests(unittest.TestCase):
    def test_sealed_bundle_apply_and_rollback_commands_execute(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            home, output = Path(temp) / 'home', Path(temp) / 'bundle'
            home.mkdir()
            plan = install_bundle.build(home=home, destination=output)
            applied = subprocess.run(plan['commands']['apply'], capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertTrue((home / '.codex/config.toml').is_file())
            reverted = subprocess.run(plan['commands']['rollback'], capture_output=True, text=True)
            self.assertEqual(reverted.returncode, 0, reverted.stderr)
            self.assertFalse((home / '.codex/config.toml').exists())
