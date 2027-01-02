#include "_cgo_export.h"
#include "webpatch_darwin.h"
#import "browser_darwin.h"

NSMutableDictionary<NSNumber *, TowerWeb *> *towerWebs(void) {
    static NSMutableDictionary *all;
    if (!all) all = [NSMutableDictionary new];
    return all;
}

static NSString *darkScript;  // 空的是照网页原样
static NSMutableSet<NSString *> *trusted;  // 用户坚持要开的：登录空间 + 网站

static char *text(NSString *s) { return (char *)(s ?: @"").UTF8String; }

// 内核给的是英文代号，常见的几种用大白话说
static NSString *reason(NSString *code) {
    NSDictionary *known = @{@"NAME_NOT_RESOLVED": @"找不到这个网站", @"CONNECTION_REFUSED": @"网站没有响应", @"ADDRESS_UNREACHABLE": @"网站没有响应", @"CONNECTION_FAILED": @"网站没有响应",
        @"TIMED_OUT": @"等太久没有回应", @"INTERNET_DISCONNECTED": @"这台 Mac 没连上网", @"CONNECTION_RESET": @"连接中途断了", @"CONNECTION_CLOSED": @"连接中途断了", @"NETWORK_CHANGED": @"网络刚变过，再试一次",
        @"SSL_PROTOCOL_ERROR": @"安全连接没建成", @"CERT_DATE_INVALID": @"网站的安全证书过期了", @"CERT_AUTHORITY_INVALID": @"网站的安全证书不可信", @"CERT_COMMON_NAME_INVALID": @"安全证书和这个网址对不上",
        @"TOO_MANY_REDIRECTS": @"网站来回跳转，打不开", @"EMPTY_RESPONSE": @"网站什么都没返回", @"PROXY_CONNECTION_FAILED": @"代理连不上",
        @"HTTP_RESPONSE_CODE_FAILURE": @"网站报错，没给出网页内容", @"INVALID_AUTH_CREDENTIALS": @"账号或密码不对"};
    for (NSString *part in known) if ([code containsString:part]) return known[part];
    return code;
}

@implementation TowerWeb {
    NSString *_failed;
    BOOL _pending, _lost;  // _lost：正停在内核自己的「打不开」那一页
}

- (instancetype)initWithNumber:(int)number space:(NSString *)space {
    self = [super init];
    self.number = number;
    self.space = space;
    self.view = towerNewPage();
    self.view.frame = NSMakeRect(0, 0, 1280, 800);
    self.view.clipsToBounds = YES;
    self.view.darkScript = darkScript;
    towerWebs()[@(number)] = self;
    if (self.view) [self listen];
    return self;
}

- (NSString *)door:(NSString *)url {
    NSURL *at = [NSURL URLWithString:url ?: @""];
    return [NSString stringWithFormat:@"%@ %@:%@", self.space, at.host.lowercaseString, at.port ?: @443];
}
- (void)trust {
    if (!trusted) trusted = [NSMutableSet new];
    if (self.risky && _failed) [trusted addObject:[self door:_failed]];
}

- (void)shut {
    towerTheaterClose(self.view);
    [self.view closePage];
    [self.view removeFromSuperview];
    [towerWebs() removeObjectForKey:@(self.number)];
}

- (void)tell:(const char *)what why:(NSString *)why url:(NSString *)url {
    if (towerWebs()[@(self.number)] == self) towerWebChanged(self.number, (char *)what, text(why), text(url ?: self.address), text(self.title), self.loading, self.back, self.forward);
}

// 几样一起变时合成一次
- (void)tellSoon {
    if (_pending) return;
    _pending = YES;
    dispatch_async(dispatch_get_main_queue(), ^{ self->_pending = NO; [self tell:"" why:nil url:nil]; });
}

- (void)listen {
    TowerChromiumView *view = self.view;
    __weak TowerWeb *me = self;
    view.changed = ^(NSURL *url, NSString *title, BOOL back, BOOL forward) {
        me.back = back;
        me.forward = forward;
        [me arrived:url.absoluteString title:title];
    };
    view.loadState = ^(BOOL loading, NSString *url, NSString *title) { me.loading = loading; [me tellSoon]; };
    view.departing = ^{ [me departing]; };
    view.committed = ^(NSString *url) { [me committed:url]; };
    view.finished = ^{ [me finished]; };
    view.loadError = ^(NSString *code, NSString *url, BOOL early, BOOL cancelled) { if (!cancelled) [me lost:code url:url]; };
    view.popupHost = ^TowerChromiumView *(BOOL background) { return [me popup:!background].view; };
    view.popupRequested = ^(NSURL *url) { [[me popup:YES].view navigate:url profile:me.space]; };
    view.fullscreenChanged = ^(BOOL full) {
        if (full && !towerWebFullWanted(me.number)) {
            if (towerQuiet) NSLog(@"Tower 会话 AI 点出来的全屏，不让");
            // 内核正说着进全屏，等它说完再退
            dispatch_async(dispatch_get_main_queue(), ^{ [me.view leaveFullscreen]; });
            return;
        }
        towerTheater(me.view, full);
    };
    view.trusted = ^BOOL(NSString *url) { return me && [trusted containsObject:[me door:url]]; };
    view.closedByPage = ^{ towerBrowserPick("close", me.number, ""); };
    view.dialogOpened = ^BOOL(NSString *said) {
        BOOL shown = towerWebShown(me.view);
        towerWebDialog(me.number, text(said), shown);
        if (towerQuiet) NSLog(@"Tower 测试，不弹框: %@", said);
        return towerQuiet || !shown;  // 没开着的网页不能冒出来挡住别的会话
    };
    view.mayTakeFocus = ^BOOL {
        NSResponder *at = me.view.window.firstResponder;
        return towerWebShown(me.view) && (at == me.view.window || ([at isKindOfClass:NSView.class] && [(NSView *)at isDescendantOf:me.view]));
    };
    char *sample = towerDownloadPath("x");
    view.downloadDirectory = [NSURL fileURLWithPath:@(sample).stringByDeletingLastPathComponent];
    free(sample);
    view.downloadChanged = ^(uint32_t which, NSURL *file, TowerDownloadState state, BOOL bare) {
        towerWebDownload(me.number, text(file.path), state == TowerDownloadStateStarted ? "started" : state == TowerDownloadStateFinished ? "finished" : "failed");
        if (state == TowerDownloadStateFinished) [NSDistributedNotificationCenter.defaultCenter postNotificationName:@"com.apple.DownloadFileFinished" object:file.path];
        if (bare && state != TowerDownloadStateStarted) towerBrowserPick("close", me.number, "");  // 只为下载开出来的空窗口
    };
    view.filesWanted = ^NSArray<NSString *> *(TowerFileMode mode, NSArray<NSString *> *accepts) { return [me files:mode]; };
}

- (void)arrived:(NSString *)url title:(NSString *)title {
    if (_lost) return;
    self.address = url;
    self.title = title;
    [self tellSoon];
}
- (void)departing { _lost = self.risky = NO; }
- (void)committed:(NSString *)url {
    self.world = nil;
    if (_lost || [url hasPrefix:@"chrome-error:"]) return;
    self.address = url;
    self.loading = YES;
    [self tell:"commit" why:nil url:nil];
}
- (void)finished {
    if (!_lost) [self tell:"finish" why:nil url:nil];
}
- (void)lost:(NSString *)code url:(NSString *)url {
    _lost = YES;
    self.risky = [code containsString:@"CERT_"];
    _failed = url;
    self.loading = NO;
    [self tell:"fail" why:reason(code) url:url.length ? url : nil];
}
- (TowerWeb *)popup:(BOOL)touched {
    int number = towerWebPopup(self.number, touched);
    return number ? [[TowerWeb alloc] initWithNumber:number space:self.space] : nil;
}

// AI 登记过文件就直接给；AI 点出来的不弹框；返回 nil 是照常让用户选
- (NSArray<NSString *> *)files:(TowerFileMode)mode {
    NSArray *files = self.offer;
    if (files) {
        self.offer = nil;
        NSString *why = mode == TowerFileModeFolder ? @"网页要的是整个文件夹，upload 只能传文件，请用户自己选"
            : files.count > 1 && mode != TowerFileModeMany ? [NSString stringWithFormat:@"网页这里只收一个文件，给了 %lu 个", (unsigned long)files.count] : nil;
        towerWebOffered(self.number, text(why));
        return why ? @[] : files;
    }
    return !towerWebFilesWanted(self.number) || towerQuiet || !towerWebShown(self.view) ? @[] : nil;
}
@end

static void onMain(void (^what)(void)) { dispatch_async(dispatch_get_main_queue(), what); }

void towerWebProfiles(const char *folder) { towerKernelProfiles(@(folder)); }

void towerWebDark(const char *script) {
    NSString *what = *script ? @(script) : nil;
    onMain(^{
        darkScript = what;
        static id watch;
        if (watch) return;
        // 系统换了深浅，开着的网页要重新说一遍；通知来的时候程序自己还没换，等一下
        watch = [NSDistributedNotificationCenter.defaultCenter addObserverForName:@"AppleInterfaceThemeChangedNotification" object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 300 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ for (TowerWeb *web in towerWebs().allValues) [web.view darken]; });
        }];
    });
}

// 坐标就是网页自己量的，放大过也一样
void towerWebMouse(int number, int ticket, double x, double y, bool press) {
    onMain(^{
        TowerWeb *web = towerWebs()[@(number)];
        if (!web.view) return towerWebAnswer(ticket, "", "网页已经关了");
        NSDictionary *at = @{@"x": @(x), @"y": @(y)};
        __block NSString *problem;
        NSMutableArray *steps = [@[@{@"type": @"mouseMoved", @"button": @"none"}] mutableCopy];
        if (press) for (NSString *type in @[@"mousePressed", @"mouseReleased"]) [steps addObject:@{@"type": type, @"button": @"left", @"clickCount": @1}];
        dispatch_group_t all = dispatch_group_create();
        for (NSDictionary *step in steps) {
            NSMutableDictionary *send = [step mutableCopy];
            [send addEntriesFromDictionary:at];
            dispatch_group_enter(all);
            [web.view agentCommand:@"Input.dispatchMouseEvent" arguments:send completion:^(id value, NSString *error) { problem = problem ?: error; dispatch_group_leave(all); }];
        }
        dispatch_group_notify(all, dispatch_get_main_queue(), ^{ towerWebAnswer(ticket, "", text(problem)); });
    });
}

void towerWebOpen(int number, const char *name, const char *address) {
    NSString *where = @(address), *whose = @(name);
    onMain(^{
        TowerWeb *web = towerWebs()[@(number)] ?: [[TowerWeb alloc] initWithNumber:number space:whose];
        if (!web.view) return [web tell:"fail" why:@"这一份 Tower 没带浏览器内核" url:where];
        NSURL *url = where.length ? [NSURL URLWithString:where] : nil;
        if (url) [web.view navigate:url profile:whose];
    });
}

void towerWebGo(int number, const char *step) {
    NSString *what = @(step);
    onMain(^{
        TowerChromiumView *view = towerWebs()[@(number)].view;
        if ([what isEqualToString:@"back"]) [view back];
        else if ([what isEqualToString:@"forward"]) [view forward];
        else if ([what isEqualToString:@"stop"]) [view stopLoading];
        else [view refresh];
    });
}

void towerWebClose(int number) { onMain(^{ [towerWebs()[@(number)] shut]; }); }

void towerWebOffer(int number, const char *json) {
    NSArray *files = [NSJSONSerialization JSONObjectWithData:[@(json) dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    onMain(^{ towerWebs()[@(number)].offer = files.count ? files : nil; });
}
