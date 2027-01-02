// 会话网页找外壳办的事：网页设置里那几块、拖进来却读不了的文件、选文件框。主窗口和会话浮窗共用。
#import <Cocoa/Cocoa.h>
#import <objc/runtime.h>
#include <libproc.h>
#include <os/log.h>
#include "_cgo_export.h"
#include "webpatch_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static __weak WKWebView *floating;  // 会话浮窗里那一页

static WKWebView *pageOf(int which) { return which ? floating : towerMainPage(); }

@interface TowerPageAsk : NSObject <WKScriptMessageHandler>
@end

@implementation TowerPageAsk
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (!message.frameInfo.isMainFrame || !towerOwnPage(message.frameInfo.securityOrigin) || ![NSJSONSerialization isValidJSONObject:message.body]) return;
    NSString *text = [[NSString alloc] initWithData:[NSJSONSerialization dataWithJSONObject:message.body options:0 error:nil] encoding:NSUTF8StringEncoding];
    towerPageAsked((char *)message.name.UTF8String, message.webView == floating, (char *)message.webView.URL.absoluteString.UTF8String, (char *)text.UTF8String);
}
@end

// 系统默认把跳走的页整份留着备后退，几页下来多占一两百 MB；后退改成重新载入
static void dropOldPages(WKWebView *page) {
    SEL set = NSSelectorFromString(@"_setUsesPageCache:");  // 没公开的开关，哪天没了就照系统默认
    WKPreferences *prefs = page.configuration.preferences;
    if (![prefs respondsToSelector:set]) return NSLog(@"Tower 关不了后退缓存，内存会多占些");
    ((void (*)(id, SEL, BOOL))[prefs methodForSelector:set])(prefs, set, NO);
}

// 系统的网页内核常拆不干净跳走的页，整页跳几十次能多占几百 MB。隔几次换个新的网页进程来载下一页，旧的整个退掉；换的那次会慢零点几秒，所以不每次都换
static const int hopsPerProcess = 8;
static int hops, turning;  // turning 不是 0 就是正等着新进程开始载
static BOOL cannotRenew, heavy;  // heavy：网页进程占得太多，下一次去会话页就换

static BOOL renewable(WKWebView *page, WKNavigationAction *action) {
    NSURL *from = page.URL, *to = action.request.URL;
    if (action.navigationType != WKNavigationTypeOther && action.navigationType != WKNavigationTypeLinkActivated) return NO;
    if (![action.request.HTTPMethod isEqualToString:@"GET"] || !towerOwnURL(from) || !towerOwnURL(to)) return NO;
    if ([from.path isEqualToString:@"/voice"]) return NO;  // 正说着话，别添等待
    if (![to.path isEqualToString:@"/s"] && !([to.path hasPrefix:@"/s/"] && to.pathComponents.count == 3)) return NO;  // 只认会话页；别的链接可能是下载，页面并不走
    NSString *(^bare)(NSURL *) = ^(NSURL *url) { return [url.absoluteString componentsSeparatedByString:@"#"].firstObject; };
    return !to.fragment || ![bare(from) isEqualToString:bare(to)];  // 只是页内跳到某一处
}

static void renew(WKWebView *page, NSURLRequest *request, void (^done)(WKNavigationActionPolicy)) {
    static int turns;
    int mine = turning = ++turns;
    done((WKNavigationActionPolicy)(WKNavigationActionPolicyAllow + 3));  // 没公开的「允许，并用新进程」；哪天不认了，六秒后照常载（电脑很忙时起进程也要几秒，别等太短）
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 6 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (turning != mine) return;
        cannotRenew = YES;
        turning = 0;
        NSLog(@"Tower 换不了网页进程，以后照常载入");
        [page loadRequest:request];
    });
}

void towerPageTurn(WKWebView *page, WKNavigationAction *action, void (^done)(WKNavigationActionPolicy)) {
    if (cannotRenew || !renewable(page, action) || (++hops < hopsPerProcess && !heavy)) return done(WKNavigationActionPolicyAllow);
    hops = 0;
    heavy = NO;
    __block BOOL gone = NO;
    void (^go)(void) = ^{
        if (gone) return;
        gone = YES;
        renew(page, action.request, done);
    };
    // 两个进程各走各的，旧页离开时才存的东西新页可能读不到：先让它（连同里面的内嵌页）存好再走。页面没反应也不干等
    [page evaluateJavaScript:@"(function off(w){try{w.dispatchEvent(new w.PageTransitionEvent('pagehide'));for(var i=0;i<w.length;i++)off(w[i])}catch(e){}})(window)" completionHandler:^(id value, NSError *error) { go(); }];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), go);
}

void towerPageStarted(void) {
    if (turning) NSLog(@"Tower 换了个新的网页进程");
    turning = 0;
}

// 一直在页里切会话不算整页跳，内核用过的内存又不肯还，几个小时能攒到七八百 MB。超过这条线就跟页面说一声，它把下一次切会话改成整页打开，顺带换进程
static const uint64_t heavyMB = 600;
static const NSTimeInterval renewGap = 600;  // 刚换过就又超线，是这页本来就大，别每切一次都换

static void watchWeight(WKWebView *page) {
    SEL ask = NSSelectorFromString(@"_webProcessIdentifier");  // 没公开；哪天没了就只剩按次数换
    if (![page respondsToSelector:ask]) return NSLog(@"Tower 问不到网页进程，不按内存换");
    const char *test = towerQuiet ? getenv("TOWER_LITE_TEST_HEAVY") : NULL;  // 几 MB 算重,隔几秒才许再换
    unsigned long long line = heavyMB;
    double gap = renewGap;
    if (test) sscanf(test, "%llu,%lf", &line, &gap);
    __weak WKWebView *weak = page;
    __block pid_t last = 0;
    __block NSDate *since = nil;
    [NSTimer scheduledTimerWithTimeInterval:test ? .5 : 60 repeats:YES block:^(NSTimer *timer) {
        WKWebView *now = weak;
        if (!now) return [timer invalidate];
        pid_t pid = ((pid_t (*)(id, SEL))[now methodForSelector:ask])(now, ask);
        if (pid != last) {
            last = pid;
            since = NSDate.date;
        }
        struct rusage_info_v0 used;
        if (cannotRenew || pid <= 0 || proc_pid_rusage(pid, RUSAGE_INFO_V0, (rusage_info_t *)&used)) return;
        heavy = used.ri_phys_footprint >> 20 >= line && -since.timeIntervalSinceNow >= gap;
        if (towerOwnURL(now.URL)) [now evaluateJavaScript:[NSString stringWithFormat:@"window.towerHeavy=%d", heavy] completionHandler:nil];
    }];
}

void towerPageServe(WKWebView *page, BOOL main) {
    if (main) watchWeight(page);
    else floating = page;
    dropOldPages(page);
    WKUserContentController *user = page.configuration.userContentController;
    TowerPageAsk *ask = [TowerPageAsk new];
    if (main) [user addScriptMessageHandler:ask name:@"tower"];
    [user addScriptMessageHandler:ask name:@"towerFileAccess"];
    [user addUserScript:[[WKUserScript alloc] initWithSource:@"window.towerDropImportSupported=true" injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
}

void towerPageRun(int which, const char *script) {
    NSString *text = @(script);
    dispatch_async(dispatch_get_main_queue(), ^{ [pageOf(which) evaluateJavaScript:text completionHandler:nil]; });
}

// 松手那一刻记下拖的是哪几个；只有这几个，页面来要时才读
void towerPageDropped(WKWebView *page, id<NSDraggingInfo> drag) {
    if (drag.draggingSource) return;  // 从 Tower 自己里面拖起来的不算用户给的文件
    NSArray<NSURL *> *files = [drag.draggingPasteboard readObjectsForClasses:@[NSURL.class] options:@{NSPasteboardURLReadingFileURLsOnlyKey: @YES}];
    if (!files.count || !towerOwnURL(page.URL)) return;
    NSData *raw = [NSJSONSerialization dataWithJSONObject:[files valueForKey:@"path"] options:0 error:nil];
    towerFilesDropped((char *)page.URL.absoluteString.UTF8String, (char *)[[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding].UTF8String);
}

@implementation TowerFloatPage
- (BOOL)performDragOperation:(id<NSDraggingInfo>)drag {
    towerPageDropped(self, drag);
    return [super performDragOperation:drag];
}
@end

// 主窗口的网页组件是 Wails 建的，换掉它收拖放的那个方法，记完照旧
static void watchDrops(void) {
    Method drop = class_getInstanceMethod(NSClassFromString(@"WailsWebView"), @selector(performDragOperation:));
    if (!drop) return;
    BOOL (*old)(id, SEL, id) = (void *)method_getImplementation(drop);
    method_setImplementation(drop, imp_implementationWithBlock(^BOOL(WKWebView *page, id<NSDraggingInfo> drag) {
        towerPageDropped(page, drag);
        return old(page, @selector(performDragOperation:), drag);
    }));
}

// 外壳也读不了的文件，打开选文件框让用户自己点一下；框直接停在那个文件上
void towerPageHint(int which, const char *idText, const char *file) {
    NSArray *hint = @[@(idText), @(file)];
    NSString *open = [NSString stringWithFormat:@"window.towerDropAccessOpen&&window.towerDropAccessOpen('%s')", idText];
    dispatch_async(dispatch_get_main_queue(), ^{
        WKWebView *page = pageOf(which);
        objc_setAssociatedObject(page, "towerHint", hint, OBJC_ASSOCIATION_RETAIN);
        [page evaluateJavaScript:open completionHandler:nil];
    });
}

static void pickFiles(id self, SEL _cmd, WKWebView *page, WKOpenPanelParameters *want, WKFrameInfo *frame, void (^done)(NSArray<NSURL *> *)) {
    NSArray<NSString *> *hint = objc_getAssociatedObject(page, "towerHint");
    objc_setAssociatedObject(page, "towerHint", nil, OBJC_ASSOCIATION_RETAIN);
    void (^finish)(NSArray<NSURL *> *) = ^(NSArray<NSURL *> *files) {
        done(files);
        if (!hint) [page evaluateJavaScript:@"window.towerDropAccessPickerDone&&window.towerDropAccessPickerDone()" completionHandler:nil];
        else if (!files) [page evaluateJavaScript:[NSString stringWithFormat:@"window.towerDropAccessCancel&&window.towerDropAccessCancel('%@')", hint[0]] completionHandler:nil];
    };
    if (towerQuiet) {  // 弹框会冒到用户的屏上：当作用户点了停着的那个文件
        NSLog(@"Tower 测试，不弹选文件框: %@", [hint[1] lastPathComponent] ?: @"普通的");
        return finish(hint ? @[[NSURL fileURLWithPath:hint[1]]] : nil);
    }
    NSOpenPanel *choose = [NSOpenPanel openPanel];
    choose.allowsMultipleSelection = want.allowsMultipleSelection;
    choose.canChooseDirectories = want.allowsDirectories;
    if (hint) {
        choose.directoryURL = [NSURL fileURLWithPath:hint[1]].URLByDeletingLastPathComponent;
        choose.nameFieldStringValue = [hint[1] lastPathComponent];
        choose.message = [NSString stringWithFormat:@"请选中「%@」再点打开；选好后不会自动发送。", [hint[1] lastPathComponent]];
    }
    [choose beginSheetModalForWindow:page.window completionHandler:^(NSModalResponse said) { finish(said == NSModalResponseOK ? choose.URLs : nil); }];
}

// 别的 App 存的文件，系统要用户亲手选过那个文件夹才让读；选一次就一直算数，程序重开、更新也不用再选
int towerAskFolder(int which, const char *folder, const char *app) {
    NSURL *at = [NSURL fileURLWithPath:@(folder) isDirectory:YES], *owner = [NSWorkspace.sharedWorkspace URLForApplicationWithBundleIdentifier:@(app)];
    NSString *name = owner ? [NSFileManager.defaultManager displayNameAtPath:owner.path].stringByDeletingPathExtension : @"别的 App";
    const char *test = towerQuiet ? getenv("TOWER_LITE_TEST_ASK") : "240";  // 网页等 310 秒就不等了，框要先收起来；测试时写几秒就真弹几秒，窗口本来就在虚拟屏上
    if (!test) return NSLog(@"Tower 测试，不弹选文件夹框: %@", name), 0;
    __block int yes = 0;
    __block NSOpenPanel *choose = nil;
    dispatch_semaphore_t said = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_main_queue(), ^{
        NSWindow *window = pageOf(which).window;
        if (!window) return (void)dispatch_semaphore_signal(said);
        choose = [NSOpenPanel openPanel];
        choose.canChooseDirectories = YES;
        choose.canChooseFiles = NO;
        choose.directoryURL = at;
        choose.prompt = @"以后都允许";
        choose.message = [NSString stringWithFormat:@"系统不让 Tower 读「%@」里的文件，要你允许一次。不用挑，直接点「以后都允许」，下次拖进来就不再问。\nTower 只读你拖进来的那几个。", name];
        [choose beginSheetModalForWindow:window completionHandler:^(NSModalResponse done) {
            yes = done == NSModalResponseOK;
            dispatch_semaphore_signal(said);
        }];
    });
    // 到点就收，也免得窗口没了、框不回话时一直等
    if (!dispatch_semaphore_wait(said, dispatch_time(DISPATCH_TIME_NOW, atoi(test) * NSEC_PER_SEC))) return yes;
    dispatch_async(dispatch_get_main_queue(), ^{
        [choose cancel:nil];
        if (towerQuiet) NSLog(@"Tower 选文件夹框没人点，收起来了 %d", pageOf(which).window.attachedSheet == nil);
    });
    return 0;
}

void towerNote(const char *text) { os_log(OS_LOG_DEFAULT, "Tower %{public}s", text); }

const char *towerPageInstall(void) {
    SEL pick = @selector(webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:);
    Method wails = class_getInstanceMethod(NSClassFromString(@"WailsContext"), pick);
    if (!wails) return "Wails 的选文件框变了，需要重新核对补丁";
    method_setImplementation(wails, (IMP)pickFiles);
    class_addMethod(TowerWebPatch.class, pick, (IMP)pickFiles, method_getTypeEncoding(wails));  // 会话浮窗走这份
    watchDrops();
    return NULL;
}

// 程序包里写的一项，如版本号；没有就是空串
char *towerBundleValue(const char *key) {
    id value = [NSBundle.mainBundle objectForInfoDictionaryKey:@(key)];
    return strdup([value isKindOfClass:NSString.class] ? [value UTF8String] : "");
}
