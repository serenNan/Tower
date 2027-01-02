import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app.remote_test import attachments


class AttachmentTests(unittest.TestCase):
    def test_paged_roundtrip_and_tampering(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = {'files': ['中' * 1000] * 100}
            descriptor = attachments.write(root, 'manifest', data)
            pages = [attachments.read_page(root, 'manifest', n)
                     for n in range(descriptor['pages'])]
            self.assertEqual(attachments.assemble(pages, descriptor), data)
            self.assertGreater(len(pages), 1)
            pages[0]['data'] = 'YQ=='
            with self.assertRaises(ValueError):
                attachments.assemble(pages, descriptor)

    def test_names_and_quota(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ('../escape', '/tmp/escape', 'foo/bar'):
                with self.assertRaises(ValueError):
                    attachments.write(Path(temp), name, {})

    def test_large_file_table_and_page_bounds(self):
        with tempfile.TemporaryDirectory() as temp:
            data = {'files': [{'path': f'tests/test_{n}.py', 'sha256': 'a' * 64}
                              for n in range(10000)]}
            descriptor = attachments.write(Path(temp), 'manifest', data)
            pages = [attachments.read_page(Path(temp), 'manifest', n)
                     for n in range(descriptor['pages'])]
            import json
            self.assertTrue(all(len(json.dumps(p).encode()) <= 128 * 1024 for p in pages))
            self.assertEqual(attachments.assemble(pages, descriptor), data)
            with self.assertRaises(ValueError):
                attachments.assemble(pages[:-1], descriptor)

    def test_attachment_quota_rejects_without_partial_file(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(attachments, 'LIMIT', 10):
                with self.assertRaises(ValueError):
                    attachments.write(Path(temp), 'report', {'large': 'x' * 100})
            self.assertEqual(list(Path(temp).iterdir()), [])
