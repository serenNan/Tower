// 服务端叫弹的通知（到点提醒、窗口没开时的会话消息）：另起一个本程序，弹一条就退出，不开窗口。点了由正开着的那个接。
#import <Cocoa/Cocoa.h>
#import <UserNotifications/UserNotifications.h>
#include <stdbool.h>

// 0 弹了，3 用户没允许通知，4 系统不收，5 等太久
int towerPostNotice(const char *name, const char *title, const char *subtitle, const char *body, const char *path) {
    if (!NSBundle.mainBundle.bundleIdentifier) return 4;
    [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyProhibited];
    UNMutableNotificationContent *content = [UNMutableNotificationContent new];
    content.title = @(title);
    content.subtitle = @(subtitle);
    content.body = @(body);
    content.userInfo = @{@"path": @(path)};
    content.sound = UNNotificationSound.defaultSound;
    UNNotificationRequest *request = [UNNotificationRequest requestWithIdentifier:@(name) content:content
                                                                         trigger:[UNTimeIntervalNotificationTrigger triggerWithTimeInterval:1 repeats:NO]];
    UNUserNotificationCenter *center = UNUserNotificationCenter.currentNotificationCenter;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block int result = 5;
    [center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *now) {
        // 只在用户自己打开程序时问权限，这里不弹询问框
        if (now.authorizationStatus != UNAuthorizationStatusAuthorized && now.authorizationStatus != UNAuthorizationStatusProvisional) {
            result = 3;
            dispatch_semaphore_signal(done);
            return;
        }
        [center addNotificationRequest:request withCompletionHandler:^(NSError *error) {
            result = error ? 4 : 0;
            dispatch_semaphore_signal(done);
        }];
    }];
    dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 7 * NSEC_PER_SEC));
    return result;
}

// 开着窗口的本程序有哪几个，返回一共几个；代弹通知的那种不算
int towerOpenPIDs(int *out, int most) {
    int n = 0;
    for (NSRunningApplication *one in [NSRunningApplication runningApplicationsWithBundleIdentifier:NSBundle.mainBundle.bundleIdentifier ?: @""])
        if (n < most && one.activationPolicy == NSApplicationActivationPolicyRegular) out[n++] = one.processIdentifier;
    return n;
}
