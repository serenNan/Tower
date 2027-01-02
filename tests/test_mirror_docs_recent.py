"""handoff 索引仅收 60 天，作者旧页仍可列出和只读 GET。"""
import json
import os
import time
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from tests.test_mirror_materials import Base, mat
from tests.test_mirror_nav import Pages, srv
import tower_plugins.docs.mirror_docs_view as view
import tower_app.features.web.home.stage_bar as stage_bar

DAY = 24 * 60 * 60


class TestRecentIndex(Base):
    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.enterContext(mock.patch.object(time, 'time', return_value=self.now))

    def test_scan_boundary_worktrees_and_other_cabinets(self):
        edge = self.page('恰好60天.html', age=60 * DAY)
        self.page('超过60天.html', age=60 * DAY + 1)
        work = self.h.parent.parent / '.claude/worktrees/old/.local/handoff'
        work.mkdir(parents=True)
        self.page('旧worktree.html', age=61 * DAY, where=work)
        fresh = self.page('新worktree.html', age=59 * DAY, where=work)
        self.assertEqual(set(mat.flat_files()), {str(edge.resolve()), str(fresh.resolve())})
        for column in ('kehu', 'lingdao', 'companies'):
            folder = self.d / column
            folder.mkdir(exist_ok=True)
            cabinet = self.page('旧资料.html', age=100 * DAY, where=folder)
            self.assertEqual([row[0] for row in mat.docs.safe_scan(column, folder)], [cabinet.name])


    def test_archive_excludes_old_handoff(self):
        archive = self.h / '归档'
        archive.mkdir()
        self.page('老方案.html', age=61 * DAY, where=archive)
        keep = self.page('新方案.html', age=59 * DAY, where=archive)
        self.assertEqual([d['key'] for d in view._arch({})], ['tower/归档/' + keep.name])

    def test_timeout_cannot_keep_snapshot_after_age_limit(self):
        clock = self.enterContext(mock.patch.object(mat.time, 'monotonic', return_value=100))
        self.page('即将过期.html', age=60 * DAY - 10)
        self.assertEqual(len(mat.flat_files()), 1)
        clock.return_value = 104
        with mock.patch.object(time, 'time', return_value=self.now + 11), mock.patch.object(mat, '_collect', return_value=None):
            self.assertEqual(mat.flat_files(), [])

    def test_stage_bar_direct_scan_has_same_limit_and_inclusive_boundary(self):
        keep = self.page('#7 边界.html', age=60 * DAY)
        self.page('#7 过期.html', age=60 * DAY + 1)
        task = dict(self.task, created='invalid')
        self.assertEqual(stage_bar.doc_paths(task), [str(keep)])
        self.assertEqual(stage_bar.doc(task), str(keep))


class TestOldAuthorHttp(Pages):
    def test_author_old_html_and_codex_worktree_are_listed_and_gettable(self):
        self.line()
        old = self.h / '作者旧方案.html'
        md = self.h / '作者旧记录.md'
        work = self.repo / '.claude/worktrees/old/.local/handoff'
        work.mkdir(parents=True)
        codex_file = work / 'Codex旧方案.html'
        for path in (old, md, codex_file):
            path.write_text('作者旧内容', encoding='utf-8')
            os.utime(path, (time.time() - 100 * DAY,) * 2)
        transcript = self.tmp / 'proj/p/s1.jsonl'
        with transcript.open('a') as target:
            for path in (old, md):
                target.write(json.dumps(dict(type='assistant', message=dict(content=[dict(
                    type='tool_use', name='Write', input=dict(file_path=str(path)))]))) + '\n')
        codex = self.tmp / 'codex/2026/10/22'
        codex.mkdir(parents=True)
        (codex / 'rollout-test-child.jsonl').write_text(json.dumps(dict(type='response_item', payload=dict(
            type='custom_tool_call', name='apply_patch', input=f'*** Begin Patch\n*** Add File: {codex_file}\n+x\n*** End Patch'))))
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': str(self.tmp / 'codex')}))
        panes = json.loads(srv.sess.pb._herdr('pane', 'list'))
        spaces = srv.sess.pb._herdr('workspace', 'list')
        panes['result']['panes'][0]['tab_id'] = 't1'
        panes['result']['panes'].append(dict(pane_id='w1:p2', workspace_id='w1', tab_id='t1', agent='codex',
                                            agent_session=dict(value='child'), agent_status='idle', parent_thread_id='s1'))
        self.enterContext(mock.patch.object(srv.sess.pb, '_herdr', lambda *a: json.dumps(panes) if a[0] == 'pane' else spaces))
        self.assertEqual(mat.flat_files(), [])
        data = view.data()
        line = data['live'][0]
        expected = {'tower/' + old.name, 'tower/@worktree/old/' + codex_file.name}
        self.assertEqual({d['key'] for d in line['docs']}, expected)
        code, body, _ = self.req('GET', '/docs/r?pane=' + quote('w1:p1', safe=''))
        self.assertEqual(code, 200)
        for key in expected:
            self.assertIn(key, body)
        for key in expected | {'tower/' + md.name}:
            code, body, _ = self.req('GET', '/f/' + quote(key, safe='/'))
            self.assertEqual(code, 200, key)
            self.assertIn('作者旧内容', body)
