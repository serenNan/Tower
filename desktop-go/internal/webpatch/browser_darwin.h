// 内置浏览器：网页见 browser_darwin.m，AI 用的那几样见 browseragent_darwin.m，右侧面板见 browserpanel_darwin.m，标签和规矩见 internal/browser。
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import "kernel_darwin.h"

@interface TowerWeb : NSObject
@property int number;
@property NSString *space;                    // 公司登录空间
@property TowerChromiumView *view;
@property NSString *address, *title;          // 已经换上的那一页
@property BOOL loading, back, forward;
@property BOOL risky;                         // 打不开是因为安全证书有问题，用户可以坚持打开
@property NSArray<NSString *> *offer;         // AI 登记好要传的文件
@property NSNumber *world;                    // 这一页里给 AI 脚本用的那个环境，换页作废
@property NSUInteger used;                    // AI 用到第几次，隔一阵没再用就让网页歇着
@end

@interface TowerWeb (Trust)
- (void)trust;  // 用户坚持打开证书有问题的网站，只管这次运行
@end

NSMutableDictionary<NSNumber *, TowerWeb *> *towerWebs(void);
void towerWebPark(NSView *view);        // 不显示、AI 又正用着的网页放在窗口外沿：不露面，照常运转
BOOL towerWebShown(NSView *view);       // 用户这会儿看得见它
void towerTheater(TowerChromiumView *page, BOOL full);  // 网页视频占满屏幕，或退回来
void towerTheaterClose(NSView *page);
void towerTheaterKeep(NSView *page);    // 只许这一页接着占着屏幕，别的退回来
BOOL towerTheaterHolds(NSView *page);
void towerPanelKeys(NSString *json);    // 用户在设置里改过的快捷键
void towerPanelLayout(void);
void towerPanelTheme(NSString *hex);    // 主页面换了底色
void towerPanelTellPage(void);          // 主页面换了，再说一遍右侧开没开着
