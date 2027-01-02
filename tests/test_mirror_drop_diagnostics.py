"""运行生产 Body 与 Bridge 检查段；仅日志出口及 fstat 故障用测试替身。"""
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_mirror_drop_native_bytes import MAC


LOG_SINK = r'''
public struct Logger {
    public init(subsystem: String, category: String) {}
    public func notice(_ value: Message) { print(value.value) }
}
public struct Message: ExpressibleByStringInterpolation {
    public enum Privacy { case `public` }
    public var value: String
    public init(stringLiteral: String) { value = stringLiteral }
    public init(stringInterpolation: StringInterpolation) { value = stringInterpolation.value }
    public struct StringInterpolation: StringInterpolationProtocol {
        var value = ""
        public init(literalCapacity: Int, interpolationCount: Int) {}
        public mutating func appendLiteral(_ text: String) { value += text }
        public mutating func appendInterpolation<T>(_ x: T, privacy: Privacy) { value += String(describing: x) }
    }
}
'''

FSTAT_FAULT = r'''
#include <sys/stat.h>
#include <dlfcn.h>
#include <errno.h>
#include <unistd.h>
int fault_fstat = 0;
int fault_fd = -1;
void set_fault(int enabled) { fault_fstat = enabled; }
int get_fault_fd(void) { return fault_fd; }
int close(int fd) {
    int (*real_close)(int) = dlsym(RTLD_NEXT, "close");
    int result = real_close(fd);
    if (fd == fault_fd) errno = ENOSPC;
    return result;
}
int fstat(int fd, struct stat *buf) {
    if (fault_fstat) { fault_fd = fd; errno = EBADF; return -1; }
    int (*real_fstat)(int, struct stat *) = dlsym(RTLD_NEXT, "fstat");
    return real_fstat(fd, buf);
}
'''

DRIVER = r'''
import Foundation
import Darwin
import os
@_silgen_name("set_fault") func setFault(_ enabled: Int32)
@_silgen_name("get_fault_fd") func getFaultFD() -> Int32
func check(_ yes: Bool, _ message: String) {
    if !yes { fputs("FAIL: " + message + "\n", stderr); exit(1) }
}
let logger = Logger(subsystem: "com.serennan.towermirror", category: "DropImport")
struct Job { let source: URL }
struct Lease { let url: URL }
func fail(_ task: Job, _ reason: String) { print("reason=" + reason) }
func run(_ task: Job, _ lease: Lease?) {
__BRIDGE_CHECKS__
    print("opened=true")
}
let fm = FileManager.default
let root = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
try fm.createDirectory(at: root, withIntermediateDirectories: true)
defer { try? fm.removeItem(at: root) }
let inside = root.appendingPathComponent("scope")
try fm.createDirectory(at: inside, withIntermediateDirectories: true)
let missing = inside.appendingPathComponent("missing.PDF")
let empty = inside.appendingPathComponent("empty.pdf")
let valid = inside.appendingPathComponent("valid.txt")
try Data().write(to: empty)
try Data([1, 2, 3]).write(to: valid)
let lease = Lease(url: inside)
print("case=outside")
run(Job(source: root.appendingPathComponent("missing.pdf")), lease)
let outsideValid = root.appendingPathComponent("outside.pdf")
try Data([4, 5]).write(to: outsideValid)
print("case=outside_valid")
run(Job(source: outsideValid), lease)
print("case=nolease")
run(Job(source: valid), nil)
print("case=missing")
run(Job(source: missing), lease)
check(MacDropImportBody.open(missing) == nil, "missing rejected")
print("case=empty")
check(MacDropImportBody.open(empty) == nil, "empty rejected")
print("case=directory")
check(MacDropImportBody.open(inside) == nil, "directory rejected")
print("case=fstat")
setFault(1)
check(MacDropImportBody.open(valid) == nil, "fstat rejected")
setFault(0)
check(fcntl(getFaultFD(), F_GETFD) == -1 && errno == EBADF, "failed fstat closes descriptor")
print("case=success")
run(Job(source: valid), lease)
guard let source = MacDropImportBody.open(valid) else { exit(1) }
check(source.size == 3 && fcntl(source.descriptor, F_GETFD) >= 0, "success keeps descriptor")
check(MacDropImportBody.unchanged(valid, since: source), "unchanged semantics")
Darwin.close(source.descriptor)
print("case=done")
'''


class DropDiagnosticsTest(unittest.TestCase):
    def test_production_adopt_logs_without_changing_save_enable_order(self):
        consent = (MAC / 'MacDropImportConsent.swift').read_text()
        start = consent.index('    static func adopt(directory: URL?)')
        end = consent.index('\n    /// 只由显式启动参数', start)
        driver = r'''
import Foundation
import os
var calls: [String] = []
var fails = false
struct ScopedBookmarkFile {
    init(key: String, defaults: Int) {}
    func save(_ url: URL) throws {
        calls.append("save")
        if fails { throw NSError(domain: NSCocoaErrorDomain, code: 513) }
    }
}
enum Consent {
    static let logger = Logger(subsystem: "test", category: "DropImport")
    static let bookmarkKey = "test"
    static let store = 0
    static func enable() { calls.append("enable") }
__ADOPT__
}
func check(_ yes: Bool) { if !yes { fputs("FAIL: adopt\n", stderr); exit(1) } }
check(!Consent.adopt(directory: nil))
check(!Consent.adopt(directory: URL(string: "https://example.test")!))
check(calls.isEmpty)
check(Consent.adopt(directory: URL(fileURLWithPath: "/")))
check(calls == ["save", "enable"])
fails = true
check(!Consent.adopt(directory: URL(fileURLWithPath: "/")))
check(calls == ["save", "enable", "save"])
'''
        with tempfile.TemporaryDirectory(prefix='tower-adopt-diagnostics-') as tmp:
            tmp = Path(tmp)
            (tmp / 'os.swift').write_text(LOG_SINK)
            (tmp / 'main.swift').write_text(driver.replace('__ADOPT__', consent[start:end]))
            for command in [
                ['swiftc', '-emit-module', '-emit-library', '-module-name', 'os',
                 str(tmp / 'os.swift'), '-o', str(tmp / 'libos.dylib')],
                ['swiftc', '-I', str(tmp), '-L', str(tmp), '-los', '-Xlinker', '-rpath',
                 '-Xlinker', str(tmp), str(tmp / 'main.swift'), '-o', str(tmp / 'test')],
                [str(tmp / 'test')],
            ]:
                result = subprocess.run(command, cwd=tmp, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn('result=ok selected_depth=1 saved=true', lines[0])
            self.assertIn('result=savefail selected_depth=1 saved=false domain=NSCocoaErrorDomain code=513', lines[1])

    def test_production_failure_stages_and_scope_logged_not_rejected(self):
        bridge = (MAC / 'MacDropImportBridge.swift').read_text()
        start = bridge.index('        let accepted = lease.map {')
        end = bridge.index('\n\n        // 打开成功后', start)
        with tempfile.TemporaryDirectory(prefix='tower-drop-diagnostics-') as tmp:
            tmp = Path(tmp)
            (tmp / 'os.swift').write_text(LOG_SINK)
            (tmp / 'fault.c').write_text(FSTAT_FAULT)
            (tmp / 'main.swift').write_text(DRIVER.replace('__BRIDGE_CHECKS__', bridge[start:end]))
            commands = [
                ['swiftc', '-emit-module', '-emit-library', '-module-name', 'os',
                 str(tmp / 'os.swift'), '-o', str(tmp / 'libos.dylib')],
                ['clang', '-c', str(tmp / 'fault.c'), '-o', str(tmp / 'fault.o')],
                ['swiftc', '-I', str(tmp), '-L', str(tmp), '-los',
                 '-Xlinker', '-rpath', '-Xlinker', str(tmp),
                 str(MAC / 'MacDropImportBody.swift'), str(MAC / 'MacDropImportScope.swift'),
                 str(tmp / 'main.swift'), str(tmp / 'fault.o'), '-o', str(tmp / 'test')],
                [str(tmp / 'test')],
            ]
            for command in commands:
                result = subprocess.run(command, cwd=tmp, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 0, result.stderr)
            cases = dict(part.split('\n', 1) for part in result.stdout.split('case=')[1:])
            self.assertIn('accepts=false', cases['outside'])
            # 整盘只读例外后范围外不再拒绝：照常打开，失败按 body 分段回退。
            self.assertNotIn('reason=outside', result.stdout)
            self.assertIn('stage=body step=open errno=2', cases['outside'])
            self.assertIn('reason=open', cases['outside'])
            self.assertIn('accepts=false', cases['outside_valid'])
            self.assertIn('opened=true', cases['outside_valid'])
            self.assertIn('accepts=false scope_depth=0', cases['nolease'])
            self.assertIn('opened=true', cases['nolease'])
            self.assertIn('accepts=true', cases['missing'])
            self.assertIn('file_type=pdf', cases['missing'])
            self.assertIn('reason=open', cases['missing'])
            for case, step, error in [('missing', 'open', 2), ('fstat', 'fstat', 9),
                                      ('directory', 'not_regular', 0), ('empty', 'empty', 0)]:
                self.assertIn(f'stage=body step={step} errno={error}', cases[case])
            self.assertIn('file_type=other', cases['success'])
            self.assertIn('opened=true', cases['success'])
            self.assertNotIn('stage=body', cases['success'])
            self.assertNotIn(str(tmp), result.stdout)


class EntitlementsTest(unittest.TestCase):
    def test_mac_has_no_sandbox_for_chromium_multiprocess(self):
        # CEF 多进程靠 Mach 服务交换句柄，App Sandbox 下被内核拒绝；Mac 壳不开沙盒，
        # 但只保留联网、JIT 与麦克风，不额外声明文件读写或整盘授权。
        ents = plistlib.loads((MAC.parents[1] / 'TowerMac.entitlements').read_bytes())
        self.assertNotIn('com.apple.security.app-sandbox', ents)
        self.assertEqual(sorted(ents), ['com.apple.security.cs.allow-jit', 'com.apple.security.device.audio-input',
                                        'com.apple.security.network.client'])
        self.assertFalse([k for k in ents if 'read-write' in k or 'absolute-path' in k], '不声明文件授权')
