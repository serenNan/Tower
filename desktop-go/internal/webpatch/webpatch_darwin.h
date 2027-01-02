#pragma once
#import <WebKit/WebKit.h>

extern BOOL towerQuiet;  // 自动测试：不打开浏览器，不碰菜单栏，只记日志

// 只借用它的方法实现，运行时装到 Wails 的 WailsContext 上，不改 Wails 源码。会话浮窗直接用它的子类。
@interface TowerWebPatch : NSObject <WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate>
@end

// 悬在别的软件上面的透明小窗：跨桌面、全屏也在，不抢当前软件的焦点；关主窗（整个程序藏起来）时它还在。
@interface TowerPanel : NSPanel
@property BOOL typing;  // 平时不收键盘，有字要改时才收
- (instancetype)initWithSize:(NSSize)size;
@end

// 会话浮窗里的网页，比普通的多记一笔拖进来了什么
@interface TowerFloatPage : WKWebView
@end

BOOL towerOwnPage(WKSecurityOrigin *origin);
BOOL towerOwnURL(NSURL *url);
NSHashTable<WKWebView *> *towerPages(void);      // 主窗口和会话浮窗里的网页
WKWebView *towerMainPage(void);
WKUserScript *towerBallOutScript(void);          // 悬浮小球开着时，页面一打开就把里面那颗藏好
void towerPageServe(WKWebView *page, BOOL main);  // 网页设置、拖文件要用的消息口
void towerPageTurn(WKWebView *page, WKNavigationAction *action, void (^done)(WKNavigationActionPolicy));  // 主窗口这次整页跳转怎么放行
void towerPageStarted(void);
void towerPageDropped(WKWebView *page, id<NSDraggingInfo> drag);
const char *towerPageInstall(void);
NSMenu *towerMenu(NSArray<NSDictionary *> *rows);  // 菜单里点哪行都走 towerTrayPick
void towerWatchScreens(void);
void towerMenuInChinese(void);
BOOL towerLocked(void);                            // 上着锁：会话内容都不露
void towerLockRefresh(void);
void towerLockWatch(void);
void towerSessionHide(BOOL hide);
void towerTheaterKeep(NSView *page);
void towerFlightTurn(NSURL *to, void (^go)(void));  // 主窗口要换页：进出语音页时先拍好小球再放行
void towerFlightArrived(void);                     // 主窗口真的换上来了
void towerTestMusic(void);
void towerBallRefresh(void);                       // 主窗口换页、切前后台时叫一次

// 下面几个见 testscreen_darwin.m
void towerTestWebView(WKWebView *webView);  // 装上假麦克风和假拖放
void towerTestBall(WKUserContentController *user);  // 假装拖小球
void towerTestColdClick(void);              // 假装是点通知才打开的
void towerTestPick(void);                   // 关掉窗口，再假装点了菜单栏图标里的一行
NSArray<NSScreen *> *towerScreens(void);    // 能放窗口的屏；测试时只有虚拟屏
NSRect towerTestInside(NSRect frame);       // 挪进虚拟屏
void towerTestGuard(NSWindow *window);      // 离开虚拟屏就退出
