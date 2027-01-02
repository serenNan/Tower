// 网站登录：读写登录空间、读 Chrome 的登录库、接原来那个 Tower 的设置。登录的值只在内存里过手，不进日志。
#import <Security/Security.h>
#import <sqlite3.h>
#include <fcntl.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browserpanel_darwin.h"

static char *text(NSString *s) { return (char *)(s ?: @"").UTF8String; }
static char *json(id value) {
    NSData *raw = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    return strdup([[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding].UTF8String ?: "");
}

// 每个空间开一张空白页当通道：内核正用着的文件不能直接改，得让它自己写
static NSMutableDictionary<NSString *, TowerChromiumView *> *doors(void) {
    static NSMutableDictionary *all;
    if (!all) all = [NSMutableDictionary new];
    return all;
}

static void command(NSString *space, int ticket, NSString *method, NSDictionary *arguments, NSDate *until) {
    TowerChromiumView *door = doors()[space];
    [door loginCommand:method arguments:arguments completion:^(NSDictionary *said, NSString *error) {
        // 空间第一次打开要等内核建好
        if ([error isEqual:@"当前标签不可用"] && until.timeIntervalSinceNow > 0 && doors()[space] == door)
            return dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ command(space, ticket, method, arguments, until); });
        if (error) return towerWebAnswer(ticket, "", text(error));
        char *raw = json(said);
        towerWebAnswer(ticket, raw, "");
        free(raw);
    }];
}

void towerLoginSend(const char *name, int ticket, const char *method, const char *body) {
    NSString *space = @(name), *what = @(method);
    NSDictionary *arguments = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:body length:strlen(body)] options:0 error:nil];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!doors()[space]) {
            TowerChromiumView *made = towerNewPage();
            if (!made) return towerWebAnswer(ticket, "", "没带浏览器内核");
            made.frame = NSMakeRect(0, 0, 1, 1);
            doors()[space] = made;
            [made navigate:[NSURL URLWithString:@"about:blank"] profile:space];
        }
        command(space, ticket, what, arguments ?: @{}, [NSDate dateWithTimeIntervalSinceNow:16]);
    });
}

// 退出时不走内核的收尾，不主动存会丢最近半分钟写的
void towerLoginClose(const char *name) {
    NSString *space = @(name);
    dispatch_async(dispatch_get_main_queue(), ^{
        TowerChromiumView *door = doors()[space];
        [doors() removeObjectForKey:space];
        [door saveLogins:^{ [door closePage]; }];
    });
}

void towerPanelConfirm(int ticket, const char *title, const char *body, const char *yes) {
    NSString *what = @(title), *more = @(body), *go = @(yes);
    dispatch_async(dispatch_get_main_queue(), ^{
        if (towerQuiet || !towerSide.window || towerSide.window.attachedSheet) {
            NSLog(@"Tower 测试，不弹框: %@", what);
            return towerPanelAsked(ticket, "", "", towerQuiet ? "yes" : "");
        }
        NSAlert *alert = [NSAlert new];
        alert.messageText = what;
        alert.informativeText = more;
        [alert addButtonWithTitle:go];
        [alert addButtonWithTitle:@"取消"].keyEquivalent = @"\e";
        [alert beginSheetModalForWindow:towerSide.window completionHandler:^(NSModalResponse said) { towerPanelAsked(ticket, "", "", said == NSAlertFirstButtonReturn ? "yes" : ""); }];
    });
}

// 系统会弹框要开机密码，用户点了才回来
char *towerChromeKey(void) {
    CFTypeRef found = NULL;
    NSDictionary *one = @{(id)kSecClass: (id)kSecClassGenericPassword, (id)kSecAttrService: @"Chrome Safe Storage", (id)kSecAttrAccount: @"Chrome", (id)kSecReturnData: @YES};
    if (SecItemCopyMatching((CFDictionaryRef)one, &found) != errSecSuccess) return strdup("");
    return strdup([[NSString alloc] initWithData:CFBridgingRelease(found) encoding:NSUTF8StringEncoding].UTF8String ?: "");
}

// 在不在、多大都看得到，真去读内容才知道让不让
int towerFileRefused(const char *file) {
    int handle = open(file, O_RDONLY);
    if (handle >= 0) return close(handle);
    return errno != ENOENT;
}

void towerPrivacySettings(void) {
    if (!towerQuiet) [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:@"x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_FilesAndFolders"]];
}

char *towerChromeRows(const char *file, char **problem) {
    sqlite3 *base = NULL;
    sqlite3_stmt *ask = NULL;
    // 可写打开才接得上它没写完的那几笔；这是副本
    int got = sqlite3_open_v2(file, &base, SQLITE_OPEN_READWRITE, NULL);
    if (got == SQLITE_OK) got = sqlite3_prepare_v2(base, "SELECT host_key, name, value, encrypted_value, path, expires_utc, has_expires, is_secure, is_httponly, samesite, top_frame_site_key, has_cross_site_ancestor, source_scheme, source_port FROM cookies", -1, &ask, NULL);
    NSMutableArray *rows = [NSMutableArray new];
    NSString *(^word)(int) = ^(int at) { return @((const char *)sqlite3_column_text(ask, at) ?: "") ?: @""; };
    while (got == SQLITE_OK || got == SQLITE_ROW) {
        if ((got = sqlite3_step(ask)) != SQLITE_ROW) break;
        NSMutableDictionary *row = [@{@"domain": word(0), @"name": word(1), @"plain": word(2), @"path": word(4), @"secure": @((BOOL)(sqlite3_column_int(ask, 7) == 1)), @"httpOnly": @((BOOL)(sqlite3_column_int(ask, 8) == 1)),
            @"session": @((BOOL)(sqlite3_column_int(ask, 6) != 1)), @"sourcePort": @(sqlite3_column_int(ask, 13))} mutableCopy];
        row[@"sealed"] = [[NSData dataWithBytes:sqlite3_column_blob(ask, 3) length:sqlite3_column_bytes(ask, 3)] base64EncodedStringWithOptions:0];
        row[@"expires"] = @(sqlite3_column_int64(ask, 5) / 1e6 - 11644473600.0);  // 它从 1601 年开始数，单位是百万分之一秒
        row[@"sameSite"] = @{@0: @"None", @1: @"Lax", @2: @"Strict"}[@(sqlite3_column_int(ask, 9))];
        row[@"sourceScheme"] = @{@1: @"NonSecure", @2: @"Secure"}[@(sqlite3_column_int(ask, 12))] ?: @"Unset";
        if (word(10).length) row[@"partitionKey"] = @{@"topLevelSite": word(10), @"hasCrossSiteAncestor": @((BOOL)(sqlite3_column_int(ask, 11) == 1))};
        [rows addObject:row];
    }
    if (got != SQLITE_DONE) *problem = strdup(base ? sqlite3_errmsg(base) : "打不开");
    sqlite3_finalize(ask);
    sqlite3_close(base);
    return got == SQLITE_DONE ? json(rows) : NULL;
}

// 原来那个 Tower 的浏览器设置：公司对应哪个登录空间、账号文件在哪、自己加的常用站
char *towerOldBrowser(void) {
    id (^old)(NSString *) = ^id(NSString *key) { return CFBridgingRelease(CFPreferencesCopyAppValue((CFStringRef)[@"tower.browser." stringByAppendingString:key], CFSTR("com.serennan.towermirror"))); };
    NSMutableDictionary *all = [@{@"asked": @([old(@"tenants.askedChromeLogins") boolValue])} mutableCopy];
    NSDictionary *spaces = old(@"tenants.identifiers");
    if ([spaces isKindOfClass:NSDictionary.class]) all[@"spaces"] = spaces;
    NSData *favorites = old(@"favorites"), *file = old(@"tenantAccounts.bookmark");
    if ([favorites isKindOfClass:NSData.class]) all[@"favorites"] = [NSJSONSerialization JSONObjectWithData:favorites options:0 error:nil];
    if ([file isKindOfClass:NSData.class]) {
        NSURL *url = [NSURL URLByResolvingBookmarkData:file options:NSURLBookmarkResolutionWithSecurityScope | NSURLBookmarkResolutionWithoutUI relativeToURL:nil bookmarkDataIsStale:NULL error:nil]
            ?: [NSURL URLByResolvingBookmarkData:file options:NSURLBookmarkResolutionWithoutUI relativeToURL:nil bookmarkDataIsStale:NULL error:nil];
        if (url.path) all[@"accounts"] = url.path;
    }
    return json([NSJSONSerialization isValidJSONObject:all] ? all : @{});
}
