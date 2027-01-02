import AppKit
import AudioToolbox
import CoreAudio
import Darwin
import Foundation
import os

/// 轻量监听白名单音乐软件的音频输出能量（macOS 14.2+ Core Audio Process Tap），驱动悬浮语音球随音乐律动。
/// 仅在白名单音乐播放器正在输出音频时按进程定向挂载 Tap，会议、通话、浏览器与语音球自播一律不监听；
/// 仅在实时音频线程计算 RMS 标量，不留任何音频缓存、不写盘；停止时完整释放所有 Core Audio 对象。
@MainActor
final class SystemAudioTap {
    var onLevel: ((Float) -> Void)?
    private(set) var running = false
    /// 启动失败（如权限未授）时熔断，避免切窗口反复重建 tap；用户重开开关时复位。
    private(set) var failed = false

    private var tapID: AudioObjectID = kAudioObjectUnknown
    private var aggregateID: AudioObjectID = kAudioObjectUnknown
    private var ioProcID: AudioDeviceIOProcID?
    private var tappedProcesses: [AudioObjectID] = []
    private var scanTimer: Timer?
    private var meterTimer: Timer?
    private var rhythm = VoiceBallMusicRhythm()
    private let meterBox = AtomicRMSBox()
    private var lastTick: TimeInterval = 0
    private var appBundleIDCache: [String: String] = [:]
    private var consecutiveFailures = 0

    static var isSupported: Bool {
        if #available(macOS 14.2, *) { return true }
        return false
    }

    func resetFailure() {
        failed = false
        consecutiveFailures = 0
    }

    func start() {
        guard !running, !failed else { return }
        guard #available(macOS 14.2, *) else { return }
        guard !ProcessInfo.processInfo.environment.keys.contains("XCTestConfigurationFilePath") else { return }

        running = true
        consecutiveFailures = 0
        rhythm.reset()
        meterBox.reset()
        refreshMusicTap()
        guard running, !failed else { return }
        scanTimer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.refreshMusicTap() }
        }
    }

    func stop() {
        scanTimer?.invalidate()
        scanTimer = nil
        let hadTap = !tappedProcesses.isEmpty
        teardownTap()
        let wasRunning = running
        running = false
        rhythm.reset()
        meterBox.reset()
        if wasRunning || hadTap {
            onLevel?(0)
        }
    }

    private func refreshMusicTap() {
        guard running, !failed else { return }
        guard #available(macOS 14.2, *) else { return }

        let active = activeMusicProcessObjectIDs()
        guard active != tappedProcesses else { return }

        if active.isEmpty {
            teardownTap()
            let wasActive = rhythm.isPlaying || rhythm.level > 0
            rhythm.reset()
            meterBox.reset()
            if wasActive {
                onLevel?(0)
            }
            return
        }

        teardownTap()
        attachTap(to: active)
    }

    @available(macOS 14.2, *)
    private func attachTap(to processes: [AudioObjectID]) {
        let desc = CATapDescription(stereoMixdownOfProcesses: processes)
        desc.name = "Tower Voice Ball Music Rhythm"
        desc.isPrivate = true
        desc.muteBehavior = .unmuted

        var createdTap: AudioObjectID = kAudioObjectUnknown
        let tapStatus = AudioHardwareCreateProcessTap(desc, &createdTap)
        guard tapStatus == noErr, createdTap != kAudioObjectUnknown else {
            NSLog("Tower music rhythm tap unavailable: OSStatus %d", tapStatus)
            handleAttachFailure()
            return
        }
        tapID = createdTap

        let uid = "com.serennan.tower.music-rhythm.\(UUID().uuidString)"
        let tapEntry: [String: Any] = [
            kAudioSubTapUIDKey as String: desc.uuid.uuidString,
            kAudioSubTapDriftCompensationKey as String: true,
        ]
        let aggDesc: [String: Any] = [
            kAudioAggregateDeviceNameKey as String: "Tower Music Rhythm Tap",
            kAudioAggregateDeviceUIDKey as String: uid,
            kAudioAggregateDeviceIsPrivateKey as String: true,
            kAudioAggregateDeviceIsStackedKey as String: false,
            kAudioAggregateDeviceTapAutoStartKey as String: true,
            kAudioAggregateDeviceTapListKey as String: [tapEntry],
        ]

        var createdAgg: AudioObjectID = kAudioObjectUnknown
        let aggStatus = AudioHardwareCreateAggregateDevice(aggDesc as CFDictionary, &createdAgg)
        guard aggStatus == noErr, createdAgg != kAudioObjectUnknown else {
            NSLog("Tower music rhythm aggregate device failed: OSStatus %d", aggStatus)
            handleAttachFailure()
            return
        }
        aggregateID = createdAgg

        let box = meterBox
        var procID: AudioDeviceIOProcID?
        let procStatus = AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, nil) { _, inInputData, _, _, _ in
            let buffers = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: inInputData))
            var peakRMS: Float = 0
            for buffer in buffers {
                guard let mData = buffer.mData, buffer.mDataByteSize >= MemoryLayout<Float>.size else { continue }
                let count = Int(buffer.mDataByteSize) / MemoryLayout<Float>.size
                let ptr = mData.assumingMemoryBound(to: Float.self)
                let rms = VoiceBallMusicRhythm.rms(samples: ptr, count: count)
                if rms > peakRMS { peakRMS = rms }
            }
            box.update(peakRMS)
        }
        guard procStatus == noErr, let procID else {
            NSLog("Tower music rhythm IOProc creation failed: OSStatus %d", procStatus)
            handleAttachFailure()
            return
        }
        ioProcID = procID

        let startStatus = AudioDeviceStart(aggregateID, procID)
        guard startStatus == noErr else {
            NSLog("Tower music rhythm AudioDeviceStart failed: OSStatus %d", startStatus)
            handleAttachFailure()
            return
        }

        consecutiveFailures = 0
        tappedProcesses = processes
        lastTick = ProcessInfo.processInfo.systemUptime
        meterTimer = Timer.scheduledTimer(withTimeInterval: 0.045, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.tick() }
        }
    }

    private func handleAttachFailure() {
        teardownTap()
        consecutiveFailures += 1
        if consecutiveFailures >= 3 {
            failed = true
            stop()
        }
    }

    private func teardownTap() {
        meterTimer?.invalidate()
        meterTimer = nil
        if let procID = ioProcID, aggregateID != kAudioObjectUnknown {
            AudioDeviceStop(aggregateID, procID)
            AudioDeviceDestroyIOProcID(aggregateID, procID)
        }
        ioProcID = nil
        if aggregateID != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(aggregateID)
            aggregateID = kAudioObjectUnknown
        }
        if #available(macOS 14.2, *), tapID != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tapID)
            tapID = kAudioObjectUnknown
        }
        tappedProcesses = []
    }

    private func tick() {
        guard running, !tappedProcesses.isEmpty else { return }
        let now = ProcessInfo.processInfo.systemUptime
        let dt = max(0.01, now - lastTick)
        lastTick = now
        let rms = meterBox.take()
        if let level = rhythm.ingest(rms: rms, dt: dt) {
            onLevel?(level)
        }
    }

    /// 扫描当前正在输出声音的 Core Audio 进程，仅保留白名单音乐软件及其宿主子进程。
    private func activeMusicProcessObjectIDs() -> [AudioObjectID] {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyProcessObjectList,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size) == noErr,
              size > 0 else {
            return []
        }
        let count = Int(size) / MemoryLayout<AudioObjectID>.size
        var objects = [AudioObjectID](repeating: kAudioObjectUnknown, count: count)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &objects) == noErr else {
            return []
        }

        var matched: [AudioObjectID] = []
        for objID in objects where objID != kAudioObjectUnknown {
            guard Self.isRunningOutput(objID) else { continue }
            if let bid = Self.bundleID(forProcessObject: objID), VoiceBallMusicRhythm.isWhitelistedMusicApp(bundleID: bid) {
                matched.append(objID)
                continue
            }
            if let pid = Self.pid(forProcessObject: objID),
               let hostBid = hostAppBundleID(forPID: pid),
               VoiceBallMusicRhythm.isWhitelistedMusicApp(bundleID: hostBid) {
                matched.append(objID)
            }
        }
        return matched.sorted()
    }

    private func hostAppBundleID(forPID pid: pid_t) -> String? {
        if let bid = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier, !bid.isEmpty {
            return bid
        }
        var pathBuf = [CChar](repeating: 0, count: Int(MAXPATHLEN) * 4)
        let len = proc_pidpath(pid, &pathBuf, UInt32(pathBuf.count))
        guard len > 0 else { return nil }
        let execPath = String(cString: pathBuf)
        guard let appPath = VoiceBallMusicRhythm.enclosingAppPath(forExecutablePath: execPath) else { return nil }
        if let cached = appBundleIDCache[appPath] {
            return cached.isEmpty ? nil : cached
        }
        let bid = Bundle(path: appPath)?.bundleIdentifier ?? ""
        appBundleIDCache[appPath] = bid
        return bid.isEmpty ? nil : bid
    }

    private static func isRunningOutput(_ objectID: AudioObjectID) -> Bool {
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyIsRunningOutput,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let status = AudioObjectGetPropertyData(objectID, &address, 0, nil, &size, &value)
        return status == noErr && value != 0
    }

    private static func bundleID(forProcessObject objectID: AudioObjectID) -> String? {
        var cfStr: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyBundleID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let status = AudioObjectGetPropertyData(objectID, &address, 0, nil, &size, &cfStr)
        guard status == noErr, let str = cfStr?.takeRetainedValue() as String?, !str.isEmpty else { return nil }
        return str
    }

    private static func pid(forProcessObject objectID: AudioObjectID) -> pid_t? {
        var value: pid_t = 0
        var size = UInt32(MemoryLayout<pid_t>.size)
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyPID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let status = AudioObjectGetPropertyData(objectID, &address, 0, nil, &size, &value)
        return status == noErr && value > 0 ? value : nil
    }
}

/// 跨实时音频线程与主线程传递单个标量 RMS 值的安全容器（音频回调非阻塞写入）。
private final class AtomicRMSBox: Sendable {
    private let lock = OSAllocatedUnfairLock<Float>(initialState: 0)

    func update(_ rms: Float) {
        lock.withLockIfAvailable { current in
            if rms > current { current = rms }
        }
    }

    func take() -> Float {
        lock.withLock { current in
            defer { current = 0 }
            return current
        }
    }

    func reset() {
        lock.withLock { $0 = 0 }
    }
}
