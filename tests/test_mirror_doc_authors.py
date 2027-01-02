"""作者主判据：只取写工具，覆盖子代理、Codex、版本缓存与编号兜底。"""
import json
import os
from pathlib import Path
from unittest import mock

from tests.test_mirror_materials import Base, mat


class TestDocAuthors(Base):
    def setUp(self):
        super().setUp()
        self.projects = self.d / 'projects/project'
        self.projects.mkdir(parents=True)
        self.codex = self.d / 'codex/2026/10/22'
        self.codex.mkdir(parents=True)
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_CLAUDE_PROJECTS': str(self.projects.parent), 'TOWER_CODEX_SESSIONS': str(self.d / 'codex')}))
        self.pane = dict(id='w1:p1', name='#B 看板飞书问题页', sid='main', agent='claude')

    def transcript(self, path, rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows))

    def write(self, path, name='Write'):
        return dict(type='assistant', cwd=str(self.h.parent.parent), message=dict(content=[
            dict(type='tool_use', name=name, input=dict(file_path=str(path)))]))

    def test_parent_subagents_and_codex_union_with_fallback(self):
        a = self.page('没有编号 · 父会话.html')
        b = self.page('没有编号 · 子代理.html')
        c = self.page('没有编号 · Codex.html')
        wrong = self.page('只是读取.html')
        fallback = self.page('#B 看板飞书问题页 · 方案.html')
        self.page('#B 台账旧方案.html', age=7200)
        self.transcript(self.projects / 'main.jsonl', [self.write(a), self.write(wrong, 'Read')])
        self.transcript(self.projects / 'main/subagents/agent-a123456.jsonl', [self.write(b, 'MultiEdit')])
        self.transcript(self.codex / 'rollout-test-child.jsonl', [
            dict(type='session_meta', payload=dict(cwd=str(self.h.parent.parent))),
            dict(type='response_item', payload=dict(type='custom_tool_call', name='apply_patch',
                 input=f'*** Begin Patch\n*** Add File: .local/handoff/{c.name}\n+x\n*** End Patch'))])
        pane = dict(self.pane, codex=[dict(sid='child', agent='codex')])
        task = dict(self.task, pane='w1:p1', title='看板飞书问题页')
        ds = mat.for_pane(pane['name'], task, pane=pane)
        self.assertEqual({d['rel'] for d in ds}, {a.name, b.name, c.name, fallback.name})

    def test_unmarked_markdown_ignored_marked_markdown_and_html_kept(self):
        md = self.page('作者记录.md')
        html = self.page('作者记录.html')
        page = self.page('讲解.md')
        page.write_text('<!-- 讲解页 -->\n# 讲解\n', encoding='utf-8')
        self.transcript(self.projects / 'main.jsonl', [self.write(md), self.write(html), self.write(page)])
        self.assertEqual(sorted(d['rel'] for d in mat.for_pane('看板', None, pane=self.pane)), sorted([html.name, page.name]))

    def test_old_authored_and_cache_refresh(self):
        a = self.page('作者记录.html', age=86400 * 100)
        b = self.page('更新.html')
        path = self.projects / 'main.jsonl'
        self.transcript(path, [self.write(a)])
        self.assertEqual([d['rel'] for d in mat.for_pane('看板', None, pane=self.pane)], [a.name])
        with mock.patch('builtins.open', side_effect=AssertionError('缓存不得重读')):
            self.assertEqual([d['rel'] for d in mat.for_pane('看板', None, pane=self.pane)], [a.name])
        self.transcript(path, [self.write(a), self.write(b, 'Edit')])
        self.assertEqual({d['rel'] for d in mat.for_pane('看板', None, pane=self.pane)}, {a.name, b.name})
        self.assertTrue(mat.docs.locate('tower', a.name))

    def test_alphanumeric_stem_and_same_number_unique_owner(self):
        self.assertEqual(mat.stem('#B 看板.html'), '看板')
        self.assertEqual(mat.stem('#2A 看板.html'), '看板')
        self.assertEqual(mat.stem('#23 看板.html'), '看板')

    def test_direct_for_task_resolves_pane_once(self):
        a = self.page('不带编号.html')
        self.transcript(self.projects / 'main.jsonl', [self.write(a)])
        import tower_plugins.docs.mirror_doc_authors as authors
        with mock.patch.object(authors, 'pane_for', return_value=self.pane):
            self.assertEqual([d['rel'] for d in mat.for_task(dict(self.task, pane='w1:p1'))], [a.name])

    def test_codex_exec_wrapped_patch_and_move_only(self):
        a = self.page('包装.html')
        b = self.page('改名.html')
        outside = self.d / 'not-handoff.html'
        script = 'text(await tools.apply_patch(' + json.dumps(
            f'*** Begin Patch\n*** Update File: {a}\n*** Move to: {b}\n*** Add File: {outside}\n*** End Patch') + '));'
        path = self.codex / 'rollout-test-child.jsonl'
        self.transcript(path, [dict(type='response_item', payload=dict(type='custom_tool_call', name='exec', input=script))])
        pane = dict(self.pane, codex=[dict(sid='child', agent='codex')])
        ds = mat.for_pane('看板', None, pane=pane)
        self.assertEqual({d['rel'] for d in ds}, {a.name, b.name})

    def test_thin_priority_item_uses_remembered_full_pane(self):
        import tower_plugins.docs.mirror_docs_view as view
        a = self.page('作者页.html')
        self.transcript(self.projects / 'main.jsonl', [self.write(a)])
        import tower_plugins.docs.mirror_doc_authors as authors
        authors.remember([('测试', [self.pane])])
        self.addCleanup(lambda: authors._PANES.__setitem__(slice(None), [0, {}]))
        item = dict(id='w1:p1', name='看板', state='idle', tier=2, resident=True, company='', wait=0, mine=[], aw='')
        self.assertEqual([d['key'] for d in view._line(item, None, mat.flat_files(), {})['docs']], ['tower/' + a.name])

    def test_letter_fallback_competes_with_historical_other_ledger_id(self):
        now = __import__('time').time()
        fmt = lambda seconds: __import__('time').strftime('%Y-%m-%dT%H:%M', __import__('time').localtime(now - seconds))
        older = dict(self.task, id=8, title='台账旧方案', created=fmt(7200), state='running')
        task = dict(self.task, title='看板飞书问题页', created=fmt(3600), state='running')
        (self.d / 'tasks.json').write_text(json.dumps(dict(tasks=[older, task])))
        a = self.page('#B 看板飞书问题页 · 方案.html')
        self.page('#B 台账旧方案 · 修改方案.html')
        self.assertEqual([d['rel'] for d in mat.for_pane(self.pane['name'], task, pane=self.pane)], [a.name])

    def test_markdown_is_not_enabled_outside_handoff(self):
        (self.d / 'kehu/not-author.md').write_text('私密笔记')
        self.assertIsNone(mat.docs.locate('kehu', 'not-author.md'))

    def test_fallback_cache_reuses_matching_but_invalidates_ledger(self):
        a = self.page('#7 甲公司 · 方案.html')
        task = dict(self.task, title='甲公司')
        ledger = self.d / 'tasks.json'
        ledger.write_text(json.dumps(dict(tasks=[task])))
        files = mat.flat_files()
        self.assertEqual([d['rel'] for d in mat.for_task(task, files)], [a.name])
        with mock.patch.object(mat.stage_bar, 'doc_paths', side_effect=AssertionError('热缓存不得重算归属')):
            self.assertEqual([d['rel'] for d in mat.for_task(task, files)], [a.name])
        rival = dict(task, id=7, title='甲公司', created=__import__('time').strftime('%Y-%m-%dT%H:%M', __import__('time').localtime(__import__('time').time() - 120)))
        ledger.write_text(json.dumps(dict(tasks=[task, rival])))
        self.assertEqual(mat.for_task(task, files), [])

    def test_codex_patch_examples_in_comments_or_strings_do_not_claim_files(self):
        foreign = self.page('其他会话写的.html')
        patch = json.dumps(f'*** Begin Patch\n*** Add File: {foreign}\n+foreign\n*** End Patch')
        example = 'tools.apply_patch(' + patch + ')'
        scripts = ['// Example only: ' + example,
                   '/* Example only: ' + example + ' */',
                   'text(' + json.dumps('Example only: ' + example) + ');',
                   "const example = '" + example.replace('\\', '\\\\').replace("'", "\\'") + "';",
                   'const example = `' + example + '`;']
        path = self.codex / 'rollout-test-child.jsonl'
        pane = dict(self.pane, codex=[dict(sid='child', agent='codex')])
        for script in scripts:
            with self.subTest(script=script):
                self.transcript(path, [dict(type='response_item', payload=dict(type='custom_tool_call', name='exec', input=script))])
                self.assertEqual(mat.for_pane('看板', None, pane=pane), [])

    def test_codex_patch_literals_and_variables_keep_working_with_examples(self):
        import tower_plugins.docs.mirror_doc_authors as authors
        patch = '*** Begin Patch\n*** Add File: /repo/.local/handoff/ours.html\n+x\n*** End Patch'
        quoted = json.dumps(patch)
        prefix = '// tools.apply_patch("fake")\nconst example = \'tools.apply_patch("fake")\';\n'
        scripts = [prefix + 'text(await tools.apply_patch(' + quoted + '));',
                   prefix + "tools.apply_patch('" + patch.replace('\n', '\\n') + "');",
                   prefix + 'tools.apply_patch(`' + patch + '`);',
                   prefix + 'const patch = ' + quoted + '; tools.apply_patch(patch);']
        for script in scripts:
            with self.subTest(script=script):
                self.assertEqual(authors._exec_patches(script), patch)


class TestIncrementalRead(Base):
    """活跃会话只追加：只读新增字节；半行留待下次；截断/换文件整份重读。"""

    def setUp(self):
        super().setUp()
        import tower_plugins.docs.mirror_doc_authors as authors
        self.authors = authors
        self.authors._CACHE.clear()
        self.path = self.d / 'main.jsonl'

    def row(self, p, name='Write'):
        return json.dumps(dict(type='assistant', cwd='/r', message=dict(content=[
            dict(type='tool_use', name=name, input=dict(file_path=str(p)))])))

    def append(self, *lines, end='\n'):
        with open(self.path, 'ab') as f:
            f.write(('\n'.join(lines) + end).encode())

    def spy(self):
        read = []
        real = open

        def fake(file, mode='r', *a, **k):
            f = real(file, mode, *a, **k)
            if str(file) == str(self.path) and 'b' in mode:
                orig = f.read, f.seek
                f.seek = lambda off, *x: (read.append(off), orig[1](off, *x))[1]
            return f
        return read, mock.patch('builtins.open', fake)

    def test_append_reads_only_new_bytes(self):
        a, b = '/r/.local/handoff/a.html', '/r/.local/handoff/b.html'
        self.append(self.row(a))
        self.assertEqual(self.authors._cached(self.path), {a})
        size = self.path.stat().st_size
        self.append(self.row(b))
        read, patch = self.spy()
        with patch:
            self.assertEqual(self.authors._cached(self.path), {a, b})
        self.assertNotIn(0, read)
        self.assertEqual(read[:2], [size - 64, size])

    def test_partial_last_line_waits_for_newline(self):
        a, b = '/r/.local/handoff/a.html', '/r/.local/handoff/b.html'
        self.append(self.row(a))
        half = self.row(b)
        self.append(half[:30], end='')
        self.assertEqual(self.authors._cached(self.path), {a})
        self.append(half[30:])
        self.assertEqual(self.authors._cached(self.path), {a, b})

    def test_complete_last_line_without_newline_counts(self):
        a = '/r/.local/handoff/a.html'
        self.append(self.row(a), end='')
        self.assertEqual(self.authors._cached(self.path), {a})

    def test_truncate_rereads_from_start(self):
        a, b = '/r/.local/handoff/a.html', '/r/.local/handoff/b.html'
        self.append(self.row(a), self.row(a))
        self.assertEqual(self.authors._cached(self.path), {a})
        self.path.write_text(self.row(b) + '\n')
        self.assertEqual(self.authors._cached(self.path), {b})

    def test_replaced_file_rereads_even_if_larger(self):
        a, b = '/r/.local/handoff/a.html', '/r/.local/handoff/b.html'
        self.append(self.row(a))
        self.assertEqual(self.authors._cached(self.path), {a})
        self.path.unlink()
        self.append(self.row(b), self.row(b))
        self.assertEqual(self.authors._cached(self.path), {b})

    def test_overwrite_in_place_same_inode_larger(self):
        a, b = '/r/.local/handoff/a.html', '/r/.local/handoff/bb.html'
        self.append(self.row(a))
        self.assertEqual(self.authors._cached(self.path), {a})
        with open(self.path, 'r+b') as f:   # 同 inode、变大，但开头内容变了
            f.write((self.row(b) + '\n' + self.row(b) + '\n').encode())
        self.assertEqual(self.authors._cached(self.path), {b})

    def test_cwd_carries_over_increments(self):
        meta = json.dumps(dict(type='session_meta', payload=dict(cwd='/r')))
        patch = '*** Begin Patch\n*** Add File: .local/handoff/c.html\n+x\n*** End Patch'
        item = json.dumps(dict(type='response_item', payload=dict(type='custom_tool_call', name='apply_patch', input=patch)))
        self.append(meta)
        self.assertEqual(self.authors._cached(self.path), set())
        self.append(item)
        self.assertEqual(self.authors._cached(self.path), {'/r/.local/handoff/c.html'})

    def test_non_write_lines_skip_json_parse(self):
        self.append(json.dumps(dict(type='user', message=dict(content='x' * 100))),
                    self.row('/r/.local/handoff/r.html', 'Read'))
        with mock.patch.object(self.authors.json, 'loads', side_effect=AssertionError('不该解析')):
            self.assertEqual(self.authors._cached(self.path), set())


    def test_big_cold_read_runs_in_background(self):
        a = '/r/.local/handoff/a.html'
        self.append(self.row(a))
        with mock.patch.object(self.authors, '_BIG', 10):
            self.assertEqual(self.authors._cached(self.path), set())  # 冷读不阻塞，先给空
            self.authors.wait_background()
            self.assertEqual(self.authors._cached(self.path), {a})
            self.append(self.row('/r/.local/handoff/b.html'))  # 追加量也大：续读放后台，期间沿用旧结果
            self.assertEqual(self.authors._cached(self.path), {a})
            self.authors.wait_background()
            self.assertEqual(self.authors._cached(self.path), {a, '/r/.local/handoff/b.html'})

    def test_background_parse_runs_in_subprocess(self):
        a = '/r/.local/handoff/a.html'
        self.append(self.row(a))
        with mock.patch.object(self.authors, '_BIG', 10), mock.patch.object(self.authors, '_read', side_effect=AssertionError('不该在本进程读')):
            self.authors._cached(self.path)
            self.authors.wait_background()
        self.assertEqual(self.authors._cached(self.path), {a})

    def test_small_cold_read_stays_synchronous(self):
        a = '/r/.local/handoff/a.html'
        self.append(self.row(a))
        self.assertEqual(self.authors._cached(self.path), {a})


class TestMatchesSurviveSnapshot(Base):
    def test_fallback_reused_across_rebuilt_catalog_until_files_change(self):
        a = self.page('#7 甲公司 · 方案.html')
        task = dict(self.task, title='甲公司')
        (self.d / 'tasks.json').write_text(json.dumps(dict(tasks=[task])))
        self.assertEqual([d['rel'] for d in mat.for_task(task, mat.flat_files())], [a.name])
        mat._FLAT_CACHE.clear()  # 3 秒快照过期、重建新 Catalog
        with mock.patch.object(mat.stage_bar, 'doc_paths', side_effect=AssertionError('文件没变不得重算')):
            self.assertEqual([d['rel'] for d in mat.for_task(task, mat.flat_files())], [a.name])
        mat._FLAT_CACHE.clear()
        self.page('#7 甲公司 · 复盘.html')  # 目录内容变了才重算
        self.assertEqual({d['rel'] for d in mat.for_task(task, mat.flat_files())}, {a.name, '#7 甲公司 · 复盘.html'})
