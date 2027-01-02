// 进出语音页时，中间的大球和悬浮小球是同一颗：照着眼前那颗拍一张盖在原处，连着缩放滑到另一头，再换成真的。
// 那块透明的窗只在这半秒里有。拍不到、换页没成，就直接换。
#import <QuartzCore/QuartzCore.h>
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static const double flySeconds = .45, fadeSeconds = .15;
static const CGFloat halo = 1.5, rest = .9;  // 连影子一起拍，比球大一圈；画出来的那颗占球框的九成

static int trip, trips, clock_;   // trip：正走着的那一趟，0 是没有
static BOOL entering;
static NSString *shown;           // 主窗口真的换上来的那一页
static NSImage *picture;
static TowerPanel *sky;
static CALayer *disc;

static NSString *const expectJS = @"try{sessionStorage.setItem('tower.voice.fly',String(Date.now()))}catch(e){}";
static NSString *veilJS(BOOL on) { return [NSString stringWithFormat:@"window.__tnBall&&__tnBall.veil&&__tnBall.veil(%@)", on ? @"true" : @"false"]; }

// 等大球摆好，量它的左、上、宽。刚换过来的页面里球正从小放大，大小照摆好的算
static NSString *const measureJS = @"for(let i=0;i<65;i++){const one=location.pathname==='/voice'&&document.getElementById(name),r=one&&one.getBoundingClientRect();"
    "if(r&&r.width&&(!wait||window.__tnBall?.veiled&&__tnBall.layoutReady)){"
    "if(wait){await new Promise(done=>requestAnimationFrame(done));if(!one.isConnected||!__tnBall.veiled)return null}"
    "const at=one.getBoundingClientRect(),full=wait?one.offsetWidth:at.width,m=wait?new DOMMatrix(getComputedStyle(one).transform):new DOMMatrix();"
    "return [at.left+(at.width-full)/2-m.e,at.top+(at.height-full)/2-m.f,full]}"
    "if(!wait)return null;await new Promise(done=>setTimeout(done,16))}return null";

BOOL towerCalm(void) { return !towerQuiet && NSWorkspace.sharedWorkspace.accessibilityDisplayShouldReduceMotion; }

BOOL towerMainInFront(void) {
    NSWindow *window = towerMainPage().window;
    return (NSApp.active || towerQuiet) && window.visible && !window.miniaturized;
}

BOOL towerFlying(void) { return trip != 0; }

static void landSky(void) {
    clock_++;
    [sky orderOut:nil];
    sky = nil, disc = nil;
}

void towerFlightEnd(void) {
    if (!trip) return;
    trip = 0, picture = nil;
    landSky();
    towerBall.panel.ignoresMouseEvents = NO;
    [towerMainPage() evaluateJavaScript:[@"try{sessionStorage.removeItem('tower.voice.fly')}catch(e){};" stringByAppendingString:veilJS(NO)] completionHandler:nil];
}

static void finish(int mine) {
    if (trip != mine) return;
    towerFlightEnd();
    [towerBall refresh];
}

static void after(double seconds, void (^then)(void)) { dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds * NSEC_PER_SEC), dispatch_get_main_queue(), then); }

// 换页被拦下、没连上、页面迟迟没摆好：不等了，露出真的
static void expire(int mine, double seconds) {
    static int waits;
    int turn = ++waits;
    after(seconds, ^{ if (turn == waits) finish(mine); });
}

static void still(void (^change)(void)) {
    [CATransaction begin];
    CATransaction.disableActions = YES;
    change();
    [CATransaction commit];
}

// 盖住眼前那颗
static BOOL cover(NSImage *image, NSRect at, BOOL round) {
    landSky();
    NSScreen *screen;
    for (NSScreen *one in towerScreens()) if (NSPointInRect(NSMakePoint(NSMidX(at), NSMidY(at)), one.frame)) screen = one;
    if (!screen || !image) return NO;
    sky = [[TowerPanel alloc] initWithSize:screen.frame.size];
    sky.ignoresMouseEvents = YES;
    sky.animationBehavior = NSWindowAnimationBehaviorNone;
    [sky setFrame:screen.frame display:NO];
    NSView *all = [[NSView alloc] initWithFrame:(NSRect){NSZeroPoint, sky.frame.size}];
    all.wantsLayer = YES;
    disc = [CALayer layer];
    still(^{
        disc.contents = image;
        disc.contentsGravity = kCAGravityResizeAspectFill;
        disc.bounds = CGRectMake(0, 0, at.size.width, at.size.height);
        disc.position = CGPointMake(NSMidX(at) - sky.frame.origin.x, NSMidY(at) - sky.frame.origin.y);
        disc.cornerRadius = round ? at.size.width / 2 : 0;  // 语音页那颗连底色一起拍的，裁成圆的
        disc.masksToBounds = round;
        [all.layer addSublayer:disc];
    });
    sky.contentView = all;
    [sky orderFrontRegardless];
    return YES;
}

static void fly(NSRect to, BOOL keep, void (^landed)(void), void (^ended)(void)) {
    if (!sky || !NSIntersectsRect(sky.frame, to)) {  // 两头不在一块屏上，直接到
        landed();
        landSky();
        return ended();
    }
    CGPoint from = disc.position, end = CGPointMake(NSMidX(to) - sky.frame.origin.x, NSMidY(to) - sky.frame.origin.y);
    CGFloat scale = to.size.width / disc.bounds.size.width;
    CABasicAnimation *slide = [CABasicAnimation animationWithKeyPath:@"position"], *size = [CABasicAnimation animationWithKeyPath:@"transform.scale"];
    slide.fromValue = [NSValue valueWithPoint:from], slide.toValue = [NSValue valueWithPoint:end];
    size.fromValue = @1, size.toValue = @(scale);
    CAAnimationGroup *both = [CAAnimationGroup animation];
    both.animations = @[slide, size];
    both.duration = flySeconds;
    both.timingFunction = [CAMediaTimingFunction functionWithControlPoints:.4 :0 :.2 :1];
    still(^{
        disc.position = end;
        disc.transform = CATransform3DMakeScale(scale, scale, 1);
        [disc addAnimation:both forKey:@"fly"];
    });
    if (towerQuiet) NSLog(@"Tower 小球飞 %.0f,%.0f 到 %.0f,%.0f 放大 %.2f", from.x, from.y, end.x, end.y, scale);
    int mine = clock_;
    after(flySeconds, ^{
        if (mine != clock_) return;
        landed();
        after(.03, ^{  // 真的那颗先画出来，这张再淡掉
            if (mine != clock_) return;
            if (!keep) {
                CABasicAnimation *fade = [CABasicAnimation animationWithKeyPath:@"opacity"];
                fade.fromValue = @1, fade.toValue = @0, fade.duration = fadeSeconds;
                still(^{
                    disc.opacity = 0;
                    [disc addAnimation:fade forKey:@"fade"];
                });
            }
            after(fadeSeconds, ^{
                if (mine != clock_) return;
                landSky();
                ended();
            });
        });
    });
}

static void measure(NSString *name, BOOL wait, void (^done)(NSRect)) {
    [towerMainPage() callAsyncJavaScript:measureJS arguments:@{@"name": name, @"wait": @(wait)} inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(NSArray *value, NSError *error) {
        BOOL good = [value isKindOfClass:NSArray.class] && value.count == 3 && [value[2] doubleValue] > 0;
        done(good ? NSMakeRect([value[0] doubleValue], [value[1] doubleValue], [value[2] doubleValue], [value[2] doubleValue]) : NSZeroRect);
    }];
}

static NSRect onScreen(NSRect at) {
    WKWebView *page = towerMainPage();
    return [page.window convertRectToScreen:[page convertRect:at toView:nil]];
}

static NSRect aroundBall(CGFloat size) { return NSMakeRect(towerBall.center.x - size / 2, towerBall.center.y - size / 2, size, size); }

static void shootSmall(int mine, void (^leave)(void)) {
    [towerMainPage() evaluateJavaScript:expectJS completionHandler:^(id value, NSError *error) {
        TowerBall *ball = towerBall;
        if (trip != mine || !ball.page) return leave();
        CGFloat size = ball.size * halo;
        NSSize page = ball.page.frame.size;
        WKSnapshotConfiguration *shot = [WKSnapshotConfiguration new];
        shot.rect = NSMakeRect(ball.told.x * page.width - size / 2, ball.told.y * page.height - size / 2, size, size);
        shot.snapshotWidth = @(size * 4);  // 要放大到语音页那么大，照大的画，路上才不糊
        [ball.page takeSnapshotWithConfiguration:shot completionHandler:^(NSImage *image, NSError *error) {
            if (trip == mine) picture = image;
            leave();
        }];
    }];
}

static void coverBig(int mine, void (^leave)(void)) {
    measure(@"ball", NO, ^(NSRect at) {
        if (trip != mine || NSIsEmptyRect(at)) return leave();
        WKSnapshotConfiguration *shot = [WKSnapshotConfiguration new];
        shot.rect = at;
        [towerMainPage() takeSnapshotWithConfiguration:shot completionHandler:^(NSImage *image, NSError *error) {
            if (trip != mine || !cover(image, onScreen(at), YES)) return leave();
            after(.02, ^{
                if (trip == mine) [towerMainPage() evaluateJavaScript:veilJS(YES) completionHandler:nil];
                leave();
            });
        }];
    });
}

// 主窗口要换页了：先把眼前那颗拍好再放行，最多耽误 0.15 秒。不进出语音页就马上放行
void towerFlightTurn(NSURL *to, void (^go)(void)) {
    towerFlightEnd();
    TowerBall *ball = towerBall;
    WKWebView *page = towerMainPage();
    BOOL was = [shown ?: page.URL.path isEqualToString:@"/voice"], will = [to.path isEqualToString:@"/voice"];
    if (was == will || !ball.ready || !ball.enabled || ball.broken || towerLocked() || !towerMainInFront() || towerCalm() || (will && !ball.panel.visible)) return go();
    int mine = trip = ++trips;
    entering = will;
    expire(mine, 2);
    __block BOOL gone = NO;
    void (^leave)(void) = ^{
        if (gone) return;
        gone = YES;
        go();
    };
    after(.15, leave);
    if (will) shootSmall(mine, leave);
    else coverBig(mine, leave);
}

static void flyIn(int mine) {
    TowerBall *ball = towerBall;
    if (!picture || !ball.panel.visible || !cover(picture, aroundBall(ball.size * halo), NO)) return finish(mine);
    towerMusicRun(NO);
    [ball.panel orderOut:nil];
    [ball hidePageBalls];
    expire(mine, 1.5);
    measure(@"orb", YES, ^(NSRect at) {
        if (trip != mine) return;
        if (NSIsEmptyRect(at)) return finish(mine);
        NSRect to = onScreen(at);
        CGFloat more = to.size.width * (halo - 1) / 2;
        expire(mine, 1);
        fly(NSInsetRect(to, -more, -more), NO, ^{ [towerMainPage() evaluateJavaScript:veilJS(NO) completionHandler:nil]; }, ^{ finish(mine); });
    });
}

static void flyOut(int mine) {
    TowerBall *ball = towerBall;
    if (!sky) return finish(mine);
    [ball hidePageBalls];
    if (!ball.panel.visible) {  // 先让藏着的网页醒过来，落地前看不见
        ball.panel.ignoresMouseEvents = YES;
        ball.panel.alphaValue = 0;
        [ball.panel orderFrontRegardless];
    }
    expire(mine, 1.5);
    fly(aroundBall(ball.size * rest), YES, ^{
        [NSAnimationContext runAnimationGroup:^(NSAnimationContext *motion) {
            motion.duration = fadeSeconds;
            ball.panel.animator.alphaValue = 1;
        } completionHandler:nil];
    }, ^{ finish(mine); });
}

// 新页面真的换上来了
void towerFlightArrived(void) {
    WKWebView *page = towerMainPage();
    shown = page.URL.path;
    int mine = trip;
    if (!mine) return [towerBall refresh];
    towerBall.away = [shown isEqualToString:@"/voice"];
    if (entering != towerBall.away) return finish(mine);  // 半路改去了别处
    if (entering) return flyIn(mine);
    if (!sky) return finish(mine);
    expire(mine, 1.5);
    // 这时屏上可能还是上一页，等新页画出来再飞
    NSString *painted = @"if(document.readyState==='loading')await new Promise(done=>document.addEventListener('DOMContentLoaded',done,{once:true}));"
                         "await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done())));return true";
    [page callAsyncJavaScript:painted arguments:nil inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(id value, NSError *error) {
        if (trip != mine) return;
        if (!value || !towerMainInFront()) return finish(mine);
        flyOut(mine);
    }];
}
