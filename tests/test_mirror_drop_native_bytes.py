"""编译当前生产 Body/Scope，纯 TEMP fixture；不等同 App 沙盒或 PDF 解析。"""
import subprocess
import tempfile
import unittest
from pathlib import Path


MAC = Path(__file__).resolve().parents[1] / 'ios/TowerMirror/Sources/Mac'
DRIVER = r'''
import Foundation
import Darwin

let fm = FileManager.default
let root = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
try fm.createDirectory(at: root, withIntermediateDirectories: true)
defer { try? fm.removeItem(at: root) }
let inside = root.appendingPathComponent("授权 目录")
let outside = root.appendingPathComponent("授权 目录Other")
try fm.createDirectory(at: inside, withIntermediateDirectories: true)
try fm.createDirectory(at: outside, withIntermediateDirectories: true)
let payload = Data((0..<(256 * 1024 + 17)).map { UInt8($0 % 251) })
var copies = 0
func checkCopy(_ url: URL) throws {
    precondition(MacDropImportScope.accepts(url, in: inside))
    guard let source = MacDropImportBody.open(url) else { fatalError("open fixture") }
    defer { Darwin.close(source.descriptor) }
    precondition(source.size == Int64(payload.count))
    let body = try MacDropImportBody.copy(source, from: url)
    defer { MacDropImportBody.remove(body) }
    precondition(body != url)
    precondition(try! Data(contentsOf: body) == payload)
    precondition(MacDropImportBody.unchanged(url, since: source))
    copies += 1
}
for ext in ["jpg", "png", "pdf", "txt", "zip", "docx"] {
    for name in ["sample", "中文 空格"] {
        let url = inside.appendingPathComponent(name + "." + ext)
        try payload.write(to: url)
        try checkCopy(url)
    }
}
let empty = inside.appendingPathComponent("empty.pdf")
try Data().write(to: empty)
let missing = inside.appendingPathComponent("missing.pdf")
let fifo = inside.appendingPathComponent("pipe.pdf")
precondition(mkfifo(fifo.path, 0o600) == 0)
for url in [inside, empty, missing, fifo] {
    precondition(MacDropImportBody.open(url) == nil)
}
let external = outside.appendingPathComponent("outside.pdf")
try payload.write(to: external)
let escape = inside.appendingPathComponent("escape.pdf")
try fm.createSymbolicLink(at: escape, withDestinationURL: external)
let internalLink = inside.appendingPathComponent("link.pdf")
try fm.createSymbolicLink(at: internalLink,
                         withDestinationURL: inside.appendingPathComponent("sample.pdf"))
let tooDeep = inside.appendingPathComponent(Array(repeating: "x", count: 129).joined(separator: "/"))
for url in [inside, root, external, escape, tooDeep, URL(string: "https://example.test/a.pdf")!] {
    precondition(!MacDropImportScope.accepts(url, in: inside))
}
precondition(MacDropImportScope.accepts(internalLink, in: inside))
// Scope 只判范围，目录/空文件仍由 Body 拒绝，不能混作权限结论。
precondition(MacDropImportScope.accepts(empty, in: inside))
let mutable = inside.appendingPathComponent("changed.pdf")
try payload.write(to: mutable)
let snapshot = MacDropImportBody.open(mutable)!
try Data([1]).write(to: mutable)
precondition(!MacDropImportBody.unchanged(mutable, since: snapshot))
Darwin.close(snapshot.descriptor)
print("copies=12 body_rejections=4 scope_rejections=6 scope_accepts=2 changed_rejections=1")
'''


class NativeDropBytesTest(unittest.TestCase):
    def test_current_body_copy_and_scope_with_controlled_bytes(self):
        with tempfile.TemporaryDirectory(prefix='tower-drop-bytes-') as tmp:
            main = Path(tmp) / 'main.swift'
            main.write_text(DRIVER)
            binary = Path(tmp) / 'bytes-test'
            compiled = subprocess.run(
                ['swiftc', str(MAC / 'MacDropImportBody.swift'),
                 str(MAC / 'MacDropImportScope.swift'), str(main), '-o', str(binary)],
                capture_output=True, text=True, timeout=60)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'copies=12 body_rejections=4 '
                             'scope_rejections=6 scope_accepts=2 changed_rejections=1')
