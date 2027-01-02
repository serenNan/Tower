#import <AppKit/AppKit.h>
NS_ASSUME_NONNULL_BEGIN
// 这一份编成 TowerChromium.dylib，由主程序启动时载入；主程序编译时不需要内核。C 函数都用 dlsym 取。

/// 装内核，要在程序刚启动、还没别的线程干活时叫。
FOUNDATION_EXPORT bool TowerLoadKernel(void);
/// 内核要自己的 NSApplication，得赶在别人建之前叫。
FOUNDATION_EXPORT void TowerPrepareApplication(void);
/// 网站登录存哪；mock 是自动测试，用内核写死的口令，不碰钥匙串。
FOUNDATION_EXPORT void TowerUseProfiles(NSString *folder, BOOL mock);
/// 给这个进程装一个扩展，第一次打开网页前叫。扩展看得到所有网页，只给附加功能另起的单独进程用，工作用的浏览器不装。
FOUNDATION_EXPORT void TowerUseExtension(NSString *folder);

/// 网站登录用什么锁：自己的钥匙、内核写死的口令，或者钥匙读不到先别启动。
typedef NS_ENUM(NSInteger, TowerLock) { TowerLockOwn, TowerLockLoose, TowerLockRefused };
FOUNDATION_EXPORT void TowerSetBrowserLock(TowerLock (^lock)(NSURL *family));

/// 加载态回调：进入新页时 loading=YES，完成或失败时 loading=NO。
typedef void (^TowerChromiumLoadBlock)(BOOL loading, NSString *url, NSString *title);
/// 加载失败：provisional=YES 表示还没拿到文档就失败（DNS/连接），NO 表示文档中途失败，
/// 对应 WKWebView 的 didFailProvisionalNavigation / didFail。
/// cancelled=YES 表示用户/超时取消了这次导航：宿主只该撤登录票，不该弹失败提示。
typedef void (^TowerChromiumLoadErrorBlock)(NSString *errorText, NSString *url,
                                            BOOL provisional, BOOL cancelled);
/// 网页脚本求值：value 是 JSON 解码后的对象，error 非空表示脚本抛错。
typedef void (^TowerChromiumEvalBlock)(id _Nullable value, NSString * _Nullable error);
typedef NS_ENUM(NSInteger, TowerDownloadState) { TowerDownloadStateStarted, TowerDownloadStateFinished, TowerDownloadStateFailed };
typedef NS_ENUM(NSInteger, TowerFileMode) { TowerFileModeOne, TowerFileModeMany, TowerFileModeFolder, TowerFileModeSave };

@interface TowerChromiumView : NSView
- (void)navigate:(NSURL *)url profile:(NSString * _Nullable)profile;
- (void)back;
- (void)forward;
- (void)refresh;
- (void)stopLoading;
- (void)closePage;
/// 在主页面的主世界执行脚本；自动 JSON 往返，支持 Promise。
- (void)evaluateJavaScript:(NSString *)script completion:(nullable TowerChromiumEvalBlock)completion;
- (void)agentCommand:(NSString *)method arguments:(NSDictionary *)arguments completion:(TowerChromiumEvalBlock)completion NS_SWIFT_NAME(agentCommand(_:arguments:completion:));
/// 读写这个登录空间里的网站登录，只给「从 Chrome 带登录」用；会话 AI 只有 agentCommand 那几条，碰不到。
- (void)loginCommand:(NSString *)method arguments:(NSDictionary *)arguments completion:(TowerChromiumEvalBlock)completion NS_SWIFT_NAME(loginCommand(_:arguments:completion:));
/// 把刚写进去的登录存到硬盘：Tower 退出不走内核的收尾，不存会丢最近半分钟的。
- (void)saveLogins:(void (^)(void))completion NS_SWIFT_NAME(saveLogins(completion:));
/// 页内查找；next 是接着上次的往下找。结果从 found 回来：一共几处，正停在第几处。
- (void)find:(NSString *)text forward:(BOOL)forward next:(BOOL)next;
- (void)stopFind;
@property(nonatomic,copy,nullable) void (^found)(int count, int at);
/// 放大（1）、缩小（-1）、还原（0），返回现在是百分之几。同一个网站一起变，和 Chrome 一样。
- (int)zoom:(int)way;
/// 这个网址证书有问题，用户说过继续没有。
@property(nonatomic,copy,nullable) BOOL (^trusted)(NSString *url);
@property(nonatomic,copy,nullable) void (^changed)(NSURL *, NSString *, BOOL, BOOL);
/// 设了就让内核把白底网页画成深色，并把这段脚本放进每一份网页（含内嵌框架）；第一次打开网页前设好。
@property(nonatomic,copy,nullable) NSString *darkScript;
/// 系统的深浅变了，已经打开的网页重新告诉一遍。
- (void)darken;
@property(nonatomic,copy,nullable) TowerChromiumLoadBlock loadState;
/// 主框架换上了新的一页；载完了。
@property(nonatomic,copy,nullable) void (^committed)(NSString *url);
@property(nonatomic,copy,nullable) void (^finished)(void);
/// 主框架要去新网址时回调；一直在转圈的网页没有新的加载事件，只能靠它知道又出发了。
@property(nonatomic,copy,nullable) void (^departing)(void);
/// 主框架加载失败时回调；取消（ERR_ABORTED）不算失败，与 WebKit 一致地不打扰用户。
@property(nonatomic,copy,nullable) TowerChromiumLoadErrorBlock loadError;
/// 网页要开新窗口时要一个空视图，新窗口就建在里面，和原网页保持联系；返回 nil 表示不开。
/// background=YES 表示网页自己弹的或按着 Command 点的。
@property(nonatomic,copy,nullable) TowerChromiumView * _Nullable (^popupHost)(BOOL background);
/// 网页里的内容（多半是视频）要占满屏幕，或要退回来时回调；不接的话只铺满本视图。
@property(nonatomic,copy,nullable) void (^fullscreenChanged)(BOOL full);
/// 退出网页的全屏，等同用户再点一次播放器上的全屏按钮。
- (void)leaveFullscreen;
@property(nonatomic,readonly,getter=isFullscreen) BOOL fullscreen;
/// 网页自己关掉窗口，或新窗口没建成时回调；不设则按内核默认去关宿主窗口。
@property(nonatomic,copy,nullable) void (^closedByPage)(void);
/// 只要网址、另开标签时回调（Command 点链接、右键「在新标签页中打开」）；没设 popupHost 时新窗口也走这里。
@property(nonatomic,copy,nullable) void (^popupRequested)(NSURL *);
/// 网页因建页或跳转想拿键盘焦点时询问；不设则允许。
@property(nonatomic,copy,nullable) BOOL (^mayTakeFocus)(void);
/// 网页弹出提示或确认框时回调文字；返回 YES 表示不显示、按取消处理。
@property(nonatomic,copy,nullable) BOOL (^dialogOpened)(NSString *);
/// 下载开始、下完或没下成时回调；bare=YES 表示这个新窗口从没打开过网页，只是用来下载。
@property(nonatomic,copy,nullable) void (^downloadChanged)(uint32_t identifier, NSURL *file, TowerDownloadState state, BOOL bare);
/// 自检用：右键菜单不真弹出，把各项文字交出来，按返回的序号选；负数表示不选。
@property(nonatomic,copy,nullable) NSInteger (^menuChoice)(NSArray<NSString *> *titles);
/// 网页要文件时先问宿主：返回文件路径就直接交给网页，空数组按取消处理，nil 照旧弹系统面板。
/// accepts 是网页限定的类型，内核怎么给就怎么转；空的是不限。
@property(nonatomic,copy,nullable) NSArray<NSString *> * _Nullable (^filesWanted)(TowerFileMode mode, NSArray<NSString *> *accepts);
/// 下载落盘目录；不设则用 ~/Downloads。
@property(nonatomic,copy,nullable) NSURL *downloadDirectory;
@end
NS_ASSUME_NONNULL_END
