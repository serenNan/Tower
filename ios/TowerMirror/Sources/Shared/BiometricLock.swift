import LocalAuthentication

enum BiometricLock {
    /// Face ID，失败可回退设备密码；设备没设密码时视为通过，避免把自己锁死。
    static func authenticate() async -> Bool {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthentication, error: &err) else { return true }
        return (try? await ctx.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "解锁 Tower")) ?? false
    }
}
