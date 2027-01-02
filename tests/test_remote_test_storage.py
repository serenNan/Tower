import tempfile
import unittest
from pathlib import Path
from tower_app.remote_test.storage import copy_run, trim_cache, cleanup

class StorageTests(unittest.TestCase):
    def test_run_is_copy_and_cache_not_mutated(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); cached=root/'snapshots'/'a'; cached.mkdir(parents=True)
            (cached/'test.py').write_text('original')
            first=copy_run(root,cached,'first'); (first/'test.py').write_text('changed')
            second=copy_run(root,cached,'second')
            self.assertEqual((second/'test.py').read_text(),'original')
            self.assertNotEqual((cached/'test.py').stat().st_ino,(second/'test.py').stat().st_ino)
    def test_seven_cache_entries_trim_to_five_preserves_active(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for n in range(7):
                folder=root/'snapshots'/str(n); folder.mkdir(parents=True); (folder/'x').write_bytes(b'x')
            trim_cache(root,active={'0'})
            self.assertEqual(len(list((root/'snapshots').iterdir())),5)
            self.assertTrue((root/'snapshots'/'0').exists())
    def test_cleanup_never_removes_outside_or_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'state'; root.mkdir(); other=Path(temp)/'other';other.mkdir()
            (root/'link').symlink_to(other, target_is_directory=True)
            status={}; cleanup(root,[other,root/'link'],status)
            self.assertTrue(other.exists()); self.assertTrue(status['cleanup_pending'])
    def test_byte_limit_and_active_cache_are_enforced(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ('active','old'):
                folder=root/'snapshots'/name;folder.mkdir(parents=True);(folder/'data').write_bytes(b'xx')
            with patch('tower_app.remote_test.storage.MAX_CACHE_BYTES',3):
                trim_cache(root,active={'active'})
                self.assertTrue((root/'snapshots'/'active').exists())
                self.assertFalse((root/'snapshots'/'old').exists())
                with self.assertRaises(OSError):trim_cache(root,active={'active'},reserve_bytes=2)
    def test_failed_cleanup_can_be_retried(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'owned';path.mkdir();status={}
            with patch('tower_app.remote_test.storage.remove',side_effect=OSError('busy')):
                cleanup(root,[path],status)
            self.assertEqual(status['cleanup_pending'],[str(path)])
            cleanup(root,[path],status)
            self.assertEqual(status['cleanup_pending'],[]);self.assertFalse(path.exists())
