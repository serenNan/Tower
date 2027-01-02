// 小窗是方的，球是圆的：鼠标在球和展开的框以外的透明处时，让点击穿到下面的软件去。碰到没有由 core.BallSpot.Hit 定。
// 平时什么都不看：鼠标进了小窗才开始，出去就停。穿过去的时候小窗自己收不到鼠标，才定时看一眼它在哪。
#include "_cgo_export.h"
#import "ball_darwin.h"

static NSTimer *watch;

static void rest(void) {
    [watch invalidate];
    watch = nil;
}

void towerBallTouch(NSPoint at) {
    TowerBall *ball = towerBall;
    if (towerFlying()) return rest();  // 飞着时归它管，落地 refresh 会再叫
    BOOL inside = ball.panel.visible && NSPointInRect(at, ball.panel.frame);
    BOOL held = inside && (ball.dragging || ball.sliding || NSEvent.pressedMouseButtons);  // 按着、滑着时不换，先盯着，松开再定
    BOOL through = held ? ball.panel.ignoresMouseEvents : inside && !towerBallHit(at.x, at.y);
    if (ball.panel.ignoresMouseEvents != through) ball.panel.ignoresMouseEvents = through;
    if (!through && !held) return rest();
    if (watch) return;
    watch = [NSTimer timerWithTimeInterval:1. / 30 repeats:YES block:^(NSTimer *timer) { towerBallTouch(NSEvent.mouseLocation); }];
    [NSRunLoop.mainRunLoop addTimer:watch forMode:NSRunLoopCommonModes];
}

@implementation TowerBall (Click)
- (void)watchMouse:(NSView *)view {
    NSTrackingAreaOptions when = NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways | NSTrackingInVisibleRect;
    [view addTrackingArea:[[NSTrackingArea alloc] initWithRect:NSZeroRect options:when owner:self userInfo:nil]];
}
- (void)mouseEntered:(NSEvent *)event { towerBallTouch(NSEvent.mouseLocation); }
- (void)mouseMoved:(NSEvent *)event { towerBallTouch(NSEvent.mouseLocation); }
- (void)mouseExited:(NSEvent *)event {}
@end
