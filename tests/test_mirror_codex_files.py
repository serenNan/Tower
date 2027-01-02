"""Codex 附件只接收本会话上传且未经替换的文件。"""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_codex_input import PANE
import tower_plugins.ai_codex.files as files


class CodexFilesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": str(self.root / "uploads")}))
        self.pane = dict(PANE, can_attach=True)

    def upload(self, name="sample.png", data=b"image"):
        headers = {"Content-Length": str(len(data)), "X-Filename": name}
        code, body = files.upload(headers, io.BytesIO(data), self.pane)
        self.assertEqual(code, 200, body)
        return json.loads(body)["path"]

    def test_image_native_and_regular_file_explicit_text_reference(self):
        image, doc = self.upload(), self.upload("report.pdf", b"document")
        inputs = files.inputs(self.pane, "看看附件", [image, doc])
        self.assertEqual(inputs[-1], {"type": "localImage", "path": str(Path(image).resolve())})
        self.assertEqual(inputs[0]["type"], "text")
        self.assertTrue(inputs[0]["text"].startswith("看看附件"))
        self.assertIn(doc, inputs[0]["text"])
        self.assertEqual(files.inputs(self.pane, "", [image]), [{"type": "text", "text": "[图片]"}, {"type": "localImage", "path": str(Path(image).resolve())}])

    def test_history_keeps_uploaded_image_path_for_original_download(self):
        from tower_plugins.ai_codex.items import _content
        image = self.upload()
        parts = _content([{"type":"localImage", "path":image}], [0])
        self.assertTrue(any(image in part.get("text", "") for part in parts))

    def test_wrong_pane_external_path_and_replaced_upload_are_rejected(self):
        path = self.upload()
        with self.assertRaises(ValueError):
            files.inputs(dict(self.pane, id="codex:other"), "", [path])
        external = self.root / "outside.png"
        external.write_bytes(b"outside")
        with self.assertRaises(ValueError):
            files.inputs(self.pane, "", [str(external)])
        Path(path).write_bytes(b"replacement content")
        with self.assertRaises(ValueError):
            files.inputs(self.pane, "", [path])

    def test_symlink_escape_and_uploaded_owner_file_cannot_forge_metadata(self):
        outside = self.root / "secret.png"
        outside.write_bytes(b"secret")
        path = Path(self.upload())
        path.unlink()
        path.symlink_to(outside)
        with self.assertRaises(ValueError):
            files.inputs(self.pane, "", [str(path)])
        fake = self.upload("fake.tower-owner.json", json.dumps({"pane": self.pane["id"]}).encode())
        with self.assertRaises(ValueError):
            files.inputs(self.pane, "", [str(Path(fake).parent / "unregistered.png")])
        self.assertEqual(len(list((self.root / "uploads" / ".codex-owners").glob("*.json"))), 2)

    def test_upload_requires_attach_capability_and_independent_source(self):
        for pane in (dict(self.pane, can_attach=False), dict(self.pane, parent_thread_id="parent")):
            stream = io.BytesIO(b"image")
            self.assertEqual(files.upload({"Content-Length": "5"}, stream, pane)[0], 403)
            self.assertEqual(stream.tell(), 0)

    def test_file_list_shape_is_checked_without_reading_arbitrary_paths(self):
        for bad in ("/etc/passwd", [None], ["relative.png"], ["\0bad"]):
            with self.assertRaises(ValueError):
                files.inputs(self.pane, "text", bad)
