// 放音乐时小球边上飘出来的小音符：单独一块点得穿的透明小窗，没音符时就收掉。
#import <QuartzCore/QuartzCore.h>
#import "ball_darwin.h"

#pragma clang diagnostic ignored "-Wunguarded-availability-new"

static const CGFloat room = 220;
static TowerPanel *sheet;
static int alive, count, era;
static double before;
static NSTimeInterval latest;

static CGPathRef drawNote(CGFloat s, BOOL two) {
    CGMutablePathRef p = CGPathCreateMutable();
    if (two) {
        CGPathAddEllipseInRect(p, NULL, CGRectMake(s * .08, s * .10, s * .30, s * .24));
        CGPathAddEllipseInRect(p, NULL, CGRectMake(s * .56, s * .18, s * .30, s * .24));
        CGPathAddRect(p, NULL, CGRectMake(s * .30, s * .22, s * .10, s * .54));
        CGPathAddRect(p, NULL, CGRectMake(s * .78, s * .30, s * .10, s * .56));
        CGPathMoveToPoint(p, NULL, s * .30, s * .76);
        CGPathAddLineToPoint(p, NULL, s * .88, s * .88);
        CGPathAddLineToPoint(p, NULL, s * .88, s * .74);
        CGPathAddLineToPoint(p, NULL, s * .30, s * .62);
    } else {
        CGPathAddEllipseInRect(p, NULL, CGRectMake(s * .16, s * .10, s * .38, s * .28));
        CGPathAddRoundedRect(p, NULL, CGRectMake(s * .46, s * .24, s * .12, s * .62), s * .05, s * .05);
        CGPathMoveToPoint(p, NULL, s * .52, s * .86);
        CGPathAddQuadCurveToPoint(p, NULL, s * .86, s * .82, s * .86, s * .58);
        CGPathAddQuadCurveToPoint(p, NULL, s * .74, s * .68, s * .52, s * .72);
    }
    CGPathCloseSubpath(p);
    return p;
}

static NSColor *tint(int i) {
    static const CGFloat all[4][3] = {{.25, .85, .78}, {.29, .52, 1}, {.54, .41, 1}, {.97, .98, 1}};
    return [NSColor colorWithSRGBRed:all[i % 4][0] green:all[i % 4][1] blue:all[i % 4][2] alpha:1];
}

void towerNotesMove(void) { [sheet setFrameOrigin:NSMakePoint(round(towerBall.center.x - room / 2), round(towerBall.center.y - room / 2))]; }

static CALayer *board(void) {
    if (!sheet) {
        sheet = [[TowerPanel alloc] initWithSize:NSMakeSize(room, room)];
        sheet.ignoresMouseEvents = YES;
        sheet.animationBehavior = NSWindowAnimationBehaviorNone;
        sheet.contentView = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, room, room)];
        sheet.contentView.wantsLayer = YES;
    }
    towerNotesMove();
    [sheet orderFrontRegardless];
    return sheet.contentView.layer;
}

static CAKeyframeAnimation *frames(NSString *what, NSArray *values, NSArray *times) {
    CAKeyframeAnimation *one = [CAKeyframeAnimation animationWithKeyPath:what];
    one.values = values;
    one.keyTimes = times;
    return one;
}

static void spawn(double level) {
    int i = count++;
    CGFloat side = i % 2 ? -1 : 1, size = 14 + level * 4, out = MAX(20, towerBall.size * .56), lean = .45 + (i % 4) * .34;
    // 贴着屏幕顶时往两边、往下飘，不钻进菜单栏
    BOOL low = NSMaxY(towerBall.panel.screen.visibleFrame) - towerBall.center.y < towerBall.size * 1.15;
    CGFloat angle = low ? -M_PI_2 + side * lean : M_PI_2 - side * lean;
    CGPoint from = CGPointMake(room / 2 + cos(angle) * out, room / 2 + sin(angle) * out);
    CGPoint to = CGPointMake(from.x + side * (16 + level * 16), from.y + (low ? -(16 + level * 14) : 18 + level * 16));
    CAShapeLayer *note = [CAShapeLayer layer];
    CGPathRef shape = drawNote(size, i % 3 == 0);
    note.path = shape;
    CGPathRelease(shape);
    note.bounds = CGRectMake(0, 0, size, size);
    note.position = from;
    note.fillColor = tint(i).CGColor;
    note.shadowColor = tint(2).CGColor;
    note.shadowRadius = 4;
    note.shadowOpacity = .5;
    note.opacity = 0;
    CAKeyframeAnimation *way = [CAKeyframeAnimation animationWithKeyPath:@"position"];
    CGMutablePathRef line = CGPathCreateMutable();
    CGPathMoveToPoint(line, NULL, from.x, from.y);
    CGPathAddQuadCurveToPoint(line, NULL, (from.x + to.x) / 2 + side * 5, (from.y + to.y) / 2, to.x, to.y);
    way.path = line;
    CGPathRelease(line);
    way.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionEaseOut];
    CAAnimationGroup *all = [CAAnimationGroup animation];
    all.animations = @[way, frames(@"opacity", @[@0, @.92, @.72, @0], @[@0, @.18, @.62, @1]), frames(@"transform.scale", @[@.62, @1.05, @.92], @[@0, @.35, @1]),
                       frames(@"transform.rotation.z", @[@0, @(side * .24), @(-side * .1)], @[@0, @.55, @1])];
    all.duration = 1.55;
    alive++;
    int mine = era;
    [CATransaction begin];
    [CATransaction setCompletionBlock:^{
        if (mine != era) return;
        [note removeFromSuperlayer];
        if (--alive == 0) [sheet orderOut:nil];
    }];
    [board() addSublayer:note];
    [note addAnimation:all forKey:@"float"];
    [CATransaction commit];
}

void towerNotesPulse(double level) {
    if (towerCalm()) return towerNotesStop();
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime, gap = now - latest;
    BOOL due = level > .01 && ((level - before >= .07 && gap >= .26) || gap >= .64);
    before = level;
    if (!due || alive >= 6) return;
    latest = now;
    spawn(MIN(1, level));
    if (towerQuiet && count == 1) NSLog(@"Tower 音符飘出来了，点得穿: %d", sheet.ignoresMouseEvents);
}

void towerNotesStop(void) {
    era++;
    alive = 0, before = 0;
    [sheet orderOut:nil];
    sheet = nil;
}
