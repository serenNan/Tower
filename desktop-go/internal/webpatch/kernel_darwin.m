// 装浏览器内核，备好锁网站登录的钥匙。
#import <Cocoa/Cocoa.h>
#import <Security/Security.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include "webpatch_darwin.h"
#import "kernel_darwin.h"

static void *bridge;

// 内核会接管全进程的内存分配，要赶在 Go 的运行时和别的线程之前装好。只弹一条通知就退出的那种启动用不着它。
__attribute__((constructor)) static void loadKernel(int argc, char **argv) {
    if (argc > 1 && strlen(argv[1]) > 7 && !strcmp(argv[1] + strlen(argv[1]) - 7, "-notify")) return;
    char path[PATH_MAX];
    uint32_t size = sizeof(path) - 64;
    if (_NSGetExecutablePath(path, &size)) return;
    char *end = strrchr(path, '/');
    if (!end) return;
    strcpy(end, "/../Frameworks/TowerChromium.dylib");
    if (access(path, R_OK)) return;
    void *found = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!found) return (void)fprintf(stderr, "浏览器内核的接口没载入: %s\n", dlerror());
    bool (*load)(void) = dlsym(found, "TowerLoadKernel");
    if (load && load()) bridge = found;
    else fprintf(stderr, "浏览器内核没装上\n");
}

void towerKernelPrepare(void) {
    void (*prepare)(void) = bridge ? dlsym(bridge, "TowerPrepareApplication") : NULL;
    if (prepare) prepare();
}

BOOL towerKernelExtension(NSString *folder) {
    void (*use)(NSString *) = bridge ? dlsym(bridge, "TowerUseExtension") : NULL;
    if (use) use(folder);
    return use != NULL;
}

TowerChromiumView *towerNewPage(void) { return bridge ? [NSClassFromString(@"TowerChromiumView") new] : nil; }

// 没有开发者签名的包每次构建都算新程序，用钥匙串会次次弹框
static BOOL signedByTeam(void) {
    SecCodeRef code = NULL;
    SecStaticCodeRef file = NULL;
    CFDictionaryRef info = NULL;
    BOOL yes = SecCodeCopySelf(0, &code) == errSecSuccess && SecCodeCopyStaticCode(code, 0, &file) == errSecSuccess
        && SecCodeCopySigningInformation(file, kSecCSSigningInformation, &info) == errSecSuccess && CFDictionaryGetValue(info, kSecCodeInfoTeamIdentifier);
    if (code) CFRelease(code);
    if (file) CFRelease(file);
    if (info) CFRelease(info);
    return yes;
}

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
// 名字和 chromium/rename_keychain_item.py 写进内核的一致；要弹框问用户才拿得到的算拿不到
static TowerLock ownKey(NSURL *family) {
    NSDictionary *one = @{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"TowerWeb Safe Storage", (id)kSecAttrAccount: @"Chromium"};
    NSMutableDictionary *ask = [one mutableCopy];
    ask[(id)kSecReturnAttributes] = @YES;
    CFTypeRef found = NULL;
    BOOL there = SecItemCopyMatching((CFDictionaryRef)ask, &found) != errSecItemNotFound;
    if (found) CFRelease(found);
    if (!signedByTeam()) return there ? TowerLockRefused : TowerLockLoose;
    Boolean asks = true;
    SecKeychainGetUserInteractionAllowed(&asks);
    SecKeychainSetUserInteractionAllowed(false);
    TowerLock lock = TowerLockRefused;
    if (there) {
        ask = [one mutableCopy];
        ask[(id)kSecReturnData] = @YES;
        CFTypeRef key = NULL;
        if (SecItemCopyMatching((CFDictionaryRef)ask, &key) == errSecSuccess) lock = TowerLockOwn;
        if (key) CFRelease(key);
    } else {
        // 已经有用老口令锁着的登录，就接着用老口令；没有才建自己的钥匙
        // 附加功能开的窗口和工作浏览器共用这把钥匙，登录放在旁边的「Tower …」文件夹里，哪边有老的都算：一边建了新钥匙，另一边老的就全读不出了
        BOOL old = NO;
        NSString *support = [family.path substringToIndex:MIN(family.path.length, [family.path rangeOfString:@"/Tower " options:NSBackwardsSearch].location)];
        NSFileManager *disk = NSFileManager.defaultManager;
        for (NSString *place in [disk contentsOfDirectoryAtPath:support error:nil]) {
            if (![place hasPrefix:@"Tower "]) continue;
            NSString *own = [support stringByAppendingPathComponent:place];
            for (NSString *root in @[own, [own stringByAppendingPathComponent:@"Chromium"]])
                for (NSString *name in [disk contentsOfDirectoryAtPath:root error:nil])
                    old |= [disk fileExistsAtPath:[[root stringByAppendingPathComponent:name] stringByAppendingPathComponent:@"Local State"]];
        }
        uint8_t random[16];
        lock = TowerLockLoose;
        if (!old && SecRandomCopyBytes(kSecRandomDefault, sizeof(random), random) == errSecSuccess) {
            ask = [one mutableCopy];
            ask[(id)kSecValueData] = [[NSData dataWithBytes:random length:sizeof(random)] base64EncodedDataWithOptions:0];
            ask[(id)kSecAttrLabel] = @"Tower 内置浏览器";
            if (SecItemAdd((CFDictionaryRef)ask, NULL) == errSecSuccess) lock = TowerLockOwn;
        }
    }
    SecKeychainSetUserInteractionAllowed(asks);
    return lock;
}
#pragma clang diagnostic pop

void towerKernelProfiles(NSString *folder) {
    if (!bridge) return;
    void (*use)(NSString *, BOOL) = dlsym(bridge, "TowerUseProfiles");
    void (*lock)(TowerLock (^)(NSURL *)) = dlsym(bridge, "TowerSetBrowserLock");
    if (use) use(folder, towerQuiet && !getenv("TOWER_LITE_TEST_REAL_KEY"));
    if (lock) lock(^(NSURL *family) {
        TowerLock got = ownKey(family);
        NSLog(@"Tower 浏览器登录的锁: %@", @[@"自己的钥匙", @"内核默认口令", @"钥匙读不到，不启动"][got]);
        return got;
    });
}
