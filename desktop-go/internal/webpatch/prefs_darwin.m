// 设置页要问系统的几样：公网令牌、网页缓存、通知权限。
#import <Cocoa/Cocoa.h>
#import <Security/Security.h>
#import <UserNotifications/UserNotifications.h>
#import <WebKit/WebKit.h>
#include "webpatch_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

// 和原来的 Tower 存在同一处，填过的接着用
static NSDictionary *tokenKey(void) {
    return @{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"com.serennan.towermirror.tunnel", (id)kSecAttrAccount: @"tunnel-token"};
}

char *towerTokenRead(void) {
    NSMutableDictionary *want = [tokenKey() mutableCopy];
    want[(id)kSecReturnData] = @YES;
    CFTypeRef found = NULL;
    if (SecItemCopyMatching((CFDictionaryRef)want, &found) != errSecSuccess) return strdup("");
    return strdup([[NSString alloc] initWithData:CFBridgingRelease(found) encoding:NSUTF8StringEncoding].UTF8String ?: "");
}

// 返回系统给的错误码，0 是成了；空的是删掉
int towerTokenSave(const char *text) {
    OSStatus gone = SecItemDelete((CFDictionaryRef)tokenKey());
    if (!*text) return gone == errSecItemNotFound ? 0 : gone;
    NSMutableDictionary *one = [tokenKey() mutableCopy];
    one[(id)kSecValueData] = [@(text) dataUsingEncoding:NSUTF8StringEncoding];
    one[(id)kSecAttrLabel] = @"Tower 公网令牌";
    return SecItemAdd((CFDictionaryRef)one, NULL);
}

// 从后台线程叫，等系统答完再回
static void waitMain(void (^work)(void (^done)(void))) {
    dispatch_semaphore_t end = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_main_queue(), ^{ work(^{ dispatch_semaphore_signal(end); }); });
    dispatch_semaphore_wait(end, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC));
}

// 网页自己发的请求靠这个小票过关；脚本读不到它，只发给加密的那个地址
void towerTokenCookie(const char *host, const char *token) {
    NSHTTPCookie *one = [NSHTTPCookie cookieWithProperties:@{NSHTTPCookieName: @"tower_t", NSHTTPCookieValue: @(token), NSHTTPCookieDomain: @(host), NSHTTPCookiePath: @"/",
        NSHTTPCookieExpires: [NSDate dateWithTimeIntervalSinceNow:30 * 86400], NSHTTPCookieSecure: @"TRUE", @"HttpOnly": @"TRUE"}];
    if (one) waitMain(^(void (^done)(void)) { [WKWebsiteDataStore.defaultDataStore.httpCookieStore setCookie:one completionHandler:done]; });
}

void towerTokenForget(void) {
    waitMain(^(void (^done)(void)) {
        WKHTTPCookieStore *all = WKWebsiteDataStore.defaultDataStore.httpCookieStore;
        [all getAllCookies:^(NSArray<NSHTTPCookie *> *cookies) {
            dispatch_group_t left = dispatch_group_create();
            for (NSHTTPCookie *one in cookies) {
                if (![one.name isEqual:@"tower_t"]) continue;
                dispatch_group_enter(left);
                [all deleteCookie:one completionHandler:^{ dispatch_group_leave(left); }];
            }
            dispatch_group_notify(left, dispatch_get_main_queue(), done);
        }];
    });
}

void towerCacheClear(void) {
    waitMain(^(void (^done)(void)) {
        [WKWebsiteDataStore.defaultDataStore removeDataOfTypes:[NSSet setWithObjects:WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache, nil]
                                                 modifiedSince:NSDate.distantPast completionHandler:done];
    });
}

// 0 没问过，1 不许，2 许了，-1 读不到
int towerNoticeState(void) {
    if (towerQuiet || !NSBundle.mainBundle.bundleIdentifier) return -1;
    __block int state = -1;
    dispatch_semaphore_t end = dispatch_semaphore_create(0);
    [UNUserNotificationCenter.currentNotificationCenter getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *now) {
        state = now.authorizationStatus == UNAuthorizationStatusNotDetermined ? 0 : now.authorizationStatus == UNAuthorizationStatusDenied ? 1 : 2;
        dispatch_semaphore_signal(end);
    }];
    dispatch_semaphore_wait(end, dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC));
    return state;
}

void towerNoticeSettings(void) {
    NSString *page = [@"x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=" stringByAppendingString:NSBundle.mainBundle.bundleIdentifier ?: @""];
    if (towerQuiet) NSLog(@"Tower 测试，不开系统设置: %@", page);
    else dispatch_async(dispatch_get_main_queue(), ^{ [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:page]]; });
}

// 原来那个 Tower 里填过的几个地址，一行一个
char *towerOldServers(void) {
    NSMutableArray *list = [NSMutableArray new];
    for (id one in [NSUserDefaults.standardUserDefaults arrayForKey:@"candidates"])
        if ([one isKindOfClass:NSString.class]) [list addObject:one];
    return strdup([list componentsJoinedByString:@"\n"].UTF8String);
}
