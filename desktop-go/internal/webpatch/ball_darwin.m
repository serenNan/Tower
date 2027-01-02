// 悬浮的语音小球：球、框、收音、念都是网页那一份（/voice/ball），这里只管透明小窗什么时候出来、怎么拖、放哪。
// 位置和大小由 ball_darwin.go 算好了叫 towerBallPlace。
#import <Cocoa/Cocoa.h>
#include "_cgo_export.h"
#import <QuartzCore/QuartzCore.h>
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

TowerBall *towerBall;
#define ball towerBall

static NSString *const hideBallJS = @"(function(on){var one=document.getElementById('tnBallOut');if(!on){if(one)one.remove()}else if(!one){"
    "one=document.createElement('style');one.id='tnBallOut';one.textContent='tower-voice{visibility:hidden!important}';document.documentElement.append(one)}"
    "try{localStorage.setItem('tower.voice.out',on?'1':'')}catch(e){}dispatchEvent(new Event('tower-ball-out'))})";

WKUserScript *towerBallOutScript(void) {
    NSString *js = [hideBallJS stringByAppendingString:@"((function(){try{return localStorage.getItem('tower.voice.out')==='1'}catch(e){}})())"];
    return [[WKUserScript alloc] initWithSource:js injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES];
}

static void runJS(WKWebView *page, NSString *js) { [page evaluateJavaScript:js completionHandler:nil]; }

// 按住球能拖着走，没动就是点一下；别处照网页原来的来
@implementation TowerBallPage
- (BOOL)acceptsFirstMouse:(NSEvent *)event { return YES; }
- (void)willOpenMenu:(NSMenu *)menu withEvent:(NSEvent *)event { [menu removeAllItems]; }  // 右键菜单用网页里小球自己的
- (void)mouseDown:(NSEvent *)event {
    NSPoint start = NSEvent.mouseLocation;
    BOOL onBall = hypot(start.x - ball.center.x, start.y - ball.center.y) <= ball.size / 2 + 2;
    if (!onBall || ball.sliding || (event.modifierFlags & NSEventModifierFlagControl)) return [super mouseDown:event];
    NSPoint from = self.window.frame.origin;
    while (YES) {
        NSEvent *next = [self.window nextEventMatchingMask:NSEventMaskLeftMouseDragged | NSEventMaskLeftMouseUp];
        if (!next || next.type == NSEventTypeLeftMouseUp) {
            if (ball.dragging) {
                ball.dragging = NO;
                towerBallDropped(self.window.frame.origin.x - from.x, self.window.frame.origin.y - from.y);
            } else {
                [super mouseDown:event];
                if (next) [super mouseUp:next];
            }
            return;
        }
        NSPoint now = NSEvent.mouseLocation;
        if (!ball.dragging && hypot(now.x - start.x, now.y - start.y) < 4) continue;  // 手抖一下还是点
        ball.dragging = YES;
        NSPoint to = NSMakePoint(round(from.x + now.x - start.x), round(from.y + now.y - start.y));
        if (!NSEqualPoints(to, self.window.frame.origin)) [self.window setFrameOrigin:to];
    }
}
@end

@implementation TowerBall

- (BOOL)wanted { return self.enabled && !self.away && !towerLocked(); }

- (void)load {
    [self drop];
    WKWebViewConfiguration *setup = [WKWebViewConfiguration new];
    setup.applicationNameForUserAgent = @"TowerLite/0.1";
    setup.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;  // 回答过几秒才念，等不到点击
    [setup.userContentController addScriptMessageHandler:self name:@"towerBall"];
    if (towerQuiet) {
        [setup.preferences setValue:@YES forKey:@"mockCaptureDevicesEnabled"];
        towerTestBall(setup.userContentController);
    }
    NSRect room = NSMakeRect(0, 0, 920, 640);
    self.page = [[TowerBallPage alloc] initWithFrame:room configuration:setup];
    [self.page setValue:@NO forKey:@"drawsBackground"];
    self.page.underPageBackgroundColor = NSColor.clearColor;
    self.page.navigationDelegate = self;
    self.page.UIDelegate = self;
    self.panel = [[TowerPanel alloc] initWithSize:NSMakeSize(80, 80)];
    self.panel.title = @"Tower Voice Ball";
    NSView *holder = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 80, 80)];
    holder.autoresizesSubviews = NO;
    [holder addSubview:self.page];
    self.panel.contentView = holder;
    [self watchMouse:holder];
    [self open];
}

- (void)open { [self.page loadRequest:[NSURLRequest requestWithURL:self.url]]; }

// 网页打开了却一直不说好（脚本坏了、被别的页面顶替），也按没载成算，不然页面里那颗会一直藏着
- (void)waitReady {
    self.ready = NO;
    NSUInteger turn = ++self.turn;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (towerQuiet ? 3 : 15) * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (self.turn == turn && !self.ready) [self again:@"网页打开了但一直没准备好"];
    });
}

- (void)drop {
    self.turn++;
    self.covering++;
    [self listenOutside:NO];
    [self.page.configuration.userContentController removeAllScriptMessageHandlers];
    [self.panel orderOut:nil];
    self.panel = nil, self.page = nil, self.cover = nil;
    self.ready = self.broken = self.dragging = self.unfolded = self.sliding = NO;
    [self busy:NO];
}

// 跟音乐、避让只在小球露着时才开
- (void)busy:(BOOL)on {
    towerMusicRun(on);
    towerDodgeRun(on);
}

// 没载成：页面里那颗先顶上，过一会儿再试
- (void)again:(NSString *)why {
    if (![why isEqualToString:self.problem]) NSLog(@"Tower 悬浮小球没载成，每 10 秒再试: %@", why);
    self.problem = why;
    self.ready = NO, self.broken = YES;
    [self listenOutside:NO];
    [self.panel orderOut:nil];
    [self refresh];
    NSUInteger turn = ++self.turn;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (self.turn == turn) [self open];
    });
}

// 悬浮的这颗在时，主窗口和会话浮窗里那颗藏起来，也不听、不念
- (void)hidePageBalls {
    NSString *js = [NSString stringWithFormat:@"%@(%@)", hideBallJS, self.wanted && !self.broken ? @"true" : @"false"];
    for (WKWebView *page in towerPages())
        if (towerOwnURL(page.URL)) runJS(page, js);
}

- (void)refresh {
    if (towerFlying()) {
        if (towerMainInFront() && self.enabled && !self.broken && !towerLocked()) return;  // 飞完会再叫一次
        towerFlightEnd();
    }
    self.away = towerMainInFront() && [towerMainPage().URL.path isEqualToString:@"/voice"];
    if (!self.enabled) [self drop];
    else if (!self.page) [self load];
    BOOL show = self.wanted && self.ready;
    self.panel.alphaValue = 1;
    if (show) [self.panel orderFrontRegardless];
    else [self.panel orderOut:nil];
    [self busy:show];
    [self hidePageBalls];
    if (!towerQuiet) towerBallTouch(NSEvent.mouseLocation);
}

// by：从离新位置这么远的地方滑过来；0 就直接到
- (void)place:(NSRect)frame page:(NSRect)page inPage:(NSPoint)at from:(NSSize)by {
    NSRect start = NSOffsetRect(frame, by.width, by.height);
    BOOL moved = !NSEqualPoints(at, self.told);
    void (^put)(void) = ^{
        // 真发了才记：拍照的工夫又来一次摆放时，前一次会作废
        if (moved) runJS(self.page, [NSString stringWithFormat:@"window.__tnFloat&&__tnFloat.move([%f,%f])", at.x, at.y]);
        self.told = at;
        self.page.frame = page;
        [self.panel setFrame:start display:YES];
        if (!NSEqualRects(start, frame)) [self slide:frame];
        if (!towerQuiet) towerBallTouch(NSEvent.mouseLocation);  // 鼠标没动，球或框自己挪开、盖上来了
    };
    [self.cover removeFromSuperview];
    self.cover = nil;
    self.page.alphaValue = 1;
    NSUInteger turn = ++self.covering;
    if (!moved || !self.panel.visible) return put();
    WKSnapshotConfiguration *shot = [WKSnapshotConfiguration new];
    NSRect now = self.page.frame, shown = self.panel.contentView.bounds;
    shot.rect = NSMakeRect(-now.origin.x, NSMaxY(now) - shown.size.height, shown.size.width, shown.size.height);
    NSPoint old = self.panel.frame.origin;
    [self.page takeSnapshotWithConfiguration:shot completionHandler:^(NSImage *image, NSError *error) {
        if (self.covering != turn || self.dragging) return;
        // 照片里的球跟着小窗走到新位置，要减去小窗自己挪的那点
        NSRect at = (NSRect){{old.x - start.origin.x, old.y - start.origin.y}, shown.size};
        put();
        if (!image) return;
        self.cover = [[NSImageView alloc] initWithFrame:at];
        self.cover.image = image;
        self.page.alphaValue = 0;
        [self.panel.contentView addSubview:self.cover];
        void (^show)(id, NSError *) = ^(id value, NSError *error) {
            if (self.covering != turn) return;
            self.page.alphaValue = 1;
            [self.cover removeFromSuperview];
            self.cover = nil;
        };
        [self.page callAsyncJavaScript:@"return await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(1))))" arguments:nil inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:show];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 150 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ show(nil, nil); });
    }];
}

- (void)slide:(NSRect)to {
    NSPanel *panel = self.panel;
    self.sliding = YES;
    __block BOOL over = NO;
    // 系统太忙时可能不来报「滑完了」：到点自己收尾，不然小球会一直不肯动
    void (^stop)(void) = ^{
        if (over || self.panel != panel) return;
        over = YES;
        self.sliding = NO;
        towerBallLay();  // 滑的时候要是又开了框，补摆一次
    };
    [NSAnimationContext runAnimationGroup:^(NSAnimationContext *motion) {
        motion.duration = .28;
        motion.timingFunction = [CAMediaTimingFunction functionWithControlPoints:.32 :.72 :0 :1];
        [panel.animator setFrame:to display:YES];
    } completionHandler:^{ stop(); }];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 600 * NSEC_PER_MSEC), dispatch_get_main_queue(), stop);
}

// 菜单开着时点了别处或按 Esc 要收起，小窗自己收不到这些
- (void)listenOutside:(BOOL)on {
    if (on == (self.outside != nil)) return;
    for (id one in self.outside) [NSEvent removeMonitor:one];
    self.outside = nil;
    if (!on || towerQuiet) return;
    void (^leave)(void) = ^{ runJS(self.page, @"window.__tnFloat&&__tnFloat.leave()"); };
    NSEventMask clicks = NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown;
    id away = [NSEvent addGlobalMonitorForEventsMatchingMask:clicks handler:^(NSEvent *event) { leave(); }];
    id here = [NSEvent addLocalMonitorForEventsMatchingMask:clicks | NSEventMaskKeyDown handler:^NSEvent *(NSEvent *event) {
        BOOL escape = event.type == NSEventTypeKeyDown && event.keyCode == 53;
        if (escape || (event.type != NSEventTypeKeyDown && event.window != self.panel)) leave();
        return escape ? nil : event;
    }];
    self.outside = @[away, here];
}

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    if (!message.frameInfo.isMainFrame || !towerOwnPage(message.frameInfo.securityOrigin) || ![NSJSONSerialization isValidJSONObject:message.body]) return;
    NSData *raw = [NSJSONSerialization dataWithJSONObject:message.body options:0 error:nil];
    towerBallSaid((char *)[[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding].UTF8String);
}

- (void)webView:(WKWebView *)page decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))done {
    NSURL *url = action.request.URL;
    BOOL own = towerOwnURL(url), here = own && [url.path isEqualToString:@"/voice/ball"];
    done(here ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
    if (here && action.targetFrame.isMainFrame) [self waitReady];  // 网页换新版时会自己刷新，也算
    // 小球自己不翻页，要去别的页就交给主窗口
    if (here || !own || !self.ready || (action.targetFrame && !action.targetFrame.isMainFrame)) return;
    NSURLComponents *parts = [NSURLComponents componentsWithURL:url resolvingAgainstBaseURL:NO];  // 会话号里的 %3A 要原样留着
    towerTrayPick((char *)(url.query ? [NSString stringWithFormat:@"%@?%@", parts.percentEncodedPath, url.query] : parts.percentEncodedPath).UTF8String);
}

- (void)webView:(WKWebView *)page decidePolicyForNavigationResponse:(WKNavigationResponse *)response decisionHandler:(void (^)(WKNavigationResponsePolicy))done {
    NSInteger code = [response.response isKindOfClass:NSHTTPURLResponse.class] ? ((NSHTTPURLResponse *)response.response).statusCode : 200;
    done(code == 200 ? WKNavigationResponsePolicyAllow : WKNavigationResponsePolicyCancel);
    if (code != 200) [self again:[NSString stringWithFormat:@"HTTP %ld", (long)code]];
}

- (void)failed:(NSError *)error {
    // 自己拦下的（换页、状态码不对）不算没载成
    if ([error.domain isEqualToString:NSURLErrorDomain] && error.code != NSURLErrorCancelled) [self again:error.localizedDescription];
}
- (void)webView:(WKWebView *)page didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error { [self failed:error]; }
- (void)webView:(WKWebView *)page didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error { [self failed:error]; }
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)page { [self again:@"网页进程没了"]; }

- (void)webView:(WKWebView *)page requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin initiatedByFrame:(WKFrameInfo *)frame type:(WKMediaCaptureType)type decisionHandler:(void (^)(WKPermissionDecision))done {
    BOOL allow = type == WKMediaCaptureTypeMicrophone && frame.isMainFrame && towerOwnPage(origin);
    done(allow ? WKPermissionDecisionGrant : WKPermissionDecisionDeny);
}
@end

static void watchWindows(void) {
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    // 等这一拍过去再看：发通知的当口窗口还没真变
    void (^look)(NSNotification *) = ^(NSNotification *note) { dispatch_async(dispatch_get_main_queue(), ^{ towerBallRefresh(); }); };
    for (NSNotificationName name in @[NSApplicationDidBecomeActiveNotification, NSApplicationDidResignActiveNotification, NSApplicationDidHideNotification,
                                      NSApplicationDidUnhideNotification, NSWindowDidMiniaturizeNotification, NSWindowDidDeminiaturizeNotification])
        [center addObserverForName:name object:nil queue:nil usingBlock:look];
}

void towerBallRefresh(void) { if (ball) [ball refresh]; }

void towerShowBall(bool on, const char *url) {
    NSURL *where = [NSURL URLWithString:@(url)];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!ball) {
            ball = [TowerBall new];
            watchWindows();
        }
        if (![ball.url isEqual:where]) [ball drop];
        ball.url = where;
        ball.enabled = on;
        [ball refresh];
    });
}

void towerBallReady(void) {
    ball.ready = YES, ball.broken = NO, ball.problem = nil;
    ball.turn++;  // 等着重试的不用再试
    ball.told = NSMakePoint(-1, -1);  // 刚载好的页面还不知道球该在哪
    if (towerQuiet) NSLog(@"Tower 悬浮小球好了");
}

void towerBallPlace(double x, double y, double w, double h, double px, double py, double pw, double ph,
                    double cx, double cy, double size, double inx, double iny, bool typing, bool menu, bool open, bool slide) {
    if (ball.dragging || ball.sliding) return;  // 拖着、滑着时先不动，停下会再摆一次
    NSSize by = slide && ball.panel.visible && !towerCalm() ? NSMakeSize(ball.center.x - cx, ball.center.y - cy) : NSZeroSize;
    ball.unfolded = open;
    ball.center = NSMakePoint(cx, cy);
    ball.size = size;
    ball.panel.typing = typing;
    [ball place:NSMakeRect(x, y, w, h) page:NSMakeRect(px - x, py - y, pw, ph) inPage:NSMakePoint(inx, iny) from:by];
    towerNotesMove();
    [ball listenOutside:menu];
    if (towerQuiet) NSLog(@"Tower 小球窗口 %.0fx%.0f 球心 %.0f,%.0f 网页里 %.2f,%.2f", w, h, cx, cy, inx, iny);
}
