#pragma once
#import <WebKit/WebKit.h>
#include "webpatch_darwin.h"

// 悬浮小球。本体在 ball_darwin.m；飞行、音符、避让各在自己的文件里。
@interface TowerBallPage : WKWebView
@end

@interface TowerBall : NSObject <WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate>
@property NSURL *url;
@property TowerPanel *panel;
@property TowerBallPage *page;
@property NSImageView *cover;     // 球在网页里换地方时临时盖一张照片，不然会闪一下
@property NSPoint center;         // 球心在屏幕哪里
@property CGFloat size;
@property NSPoint told;           // 已经告诉网页球在它里面几成处
@property BOOL enabled, ready, broken, dragging, away;  // away：正用着语音页，那一页中间就是大球
@property BOOL unfolded, sliding;     // unfolded：框、菜单开着或正要打字；sliding：正滑去别处
@property NSUInteger turn, covering;
@property NSString *problem;
@property NSArray *outside;       // 右键菜单开着时才听外面的点击
- (BOOL)wanted;
- (void)refresh;
- (void)hidePageBalls;
@end

@interface TowerBall (Click)
- (void)watchMouse:(NSView *)view;
@end
void towerBallTouch(NSPoint at);     // 鼠标在这儿时，点击该归小球还是穿过去

extern TowerBall *towerBall;
BOOL towerCalm(void);                 // 用户在系统里开了「减弱动态效果」
BOOL towerMainInFront(void);

BOOL towerFlying(void);
void towerFlightEnd(void);

void towerMusicRun(BOOL on);          // 小球露着才听
void towerNotesPulse(double level);
void towerNotesMove(void);
void towerNotesStop(void);

void towerDodgeRun(BOOL on);
