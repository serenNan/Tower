// 浏览器内核（Chromium）单独编成一个动态库，见 chromium/。主程序编译时不需要它，包里没有时浏览器打不开，别的照常。
#import "../../chromium/TowerChromium.h"

TowerChromiumView *towerNewPage(void);           // 没装内核时是 nil
void towerKernelPrepare(void);                   // 赶在 Wails 建 NSApplication 之前
void towerKernelProfiles(NSString *folder);      // 网站登录存哪
BOOL towerKernelExtension(NSString *folder);     // 给这个进程装一个扩展；没有内核时是 NO
