#import "TowerChromium.h"
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include "include/cef_app.h"
#include "include/cef_application_mac.h"
#include "include/cef_client.h"
#include "include/cef_dialog_handler.h"
#include "include/cef_download_handler.h"
#include "include/cef_devtools_message_observer.h"
#include "include/cef_load_handler.h"
#include "include/cef_parser.h"
#include "include/cef_version.h"
#include "include/wrapper/cef_library_loader.h"
#include <crt_externs.h>
#include <cerrno>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <vector>

@interface TowerCEFApplication : NSApplication <CefAppProtocol>
@property(nonatomic,getter=isHandlingSendEvent) BOOL handlingSendEvent;
@end
@implementation TowerCEFApplication
- (void)sendEvent:(NSEvent *)event {
    CefScopedSendingEvent scope;
    [super sendEvent:event];
}
@end

/// 内核会接管全进程的内存分配，装的时候别的线程正好在释放内存就整个闪退，
/// 所以要在程序刚启动、还没别的线程干活时装好，不能等第一次开网页。
static bool LoadKernel() {
    static CefScopedLibraryLoader loader;
    static bool loaded = loader.LoadInMain();
    return loaded;
}

void TowerPrepareChromiumApplication(void) {
    LoadKernel();
    [TowerCEFApplication sharedApplication];
}

/// 英文在前、补上中文，和常见的 Chrome 设置一致；只有中文版的站点才不会退到别的语言。
static constexpr char kLanguages[] = "en-US,en,zh-CN,zh";
static BOOL (^browserLock)(NSURL *family);
void TowerSetBrowserLock(BOOL (^lock)(NSURL *family)) { browserLock = [lock copy]; }

// 外部消息泵：照 CEF cefclient 的 MainMessageLoopExternalPumpMac。
// 以前是固定 16ms 定时器盲调 CefDoMessageLoopWork 且没开 external_message_pump，
// Chromium 自己的 run loop observer 与定时器在同一主循环里互相重入，久跑会撞内部 CHECK 崩溃。
// 现在由 CEF 通过 OnScheduleMessagePumpWork 告诉宿主何时干活，并挡住重入。
static const int64_t kMaxPumpDelayMs = 1000 / 30;
static const int64_t kPumpPlaceholderDelay = INT32_MAX;
static NSTimer *pumpTimer;
static bool pumpActive = false;
static bool pumpReentered = false;
static bool pumpQueued = false;

static void SchedulePumpWork(int64_t delayMs);

static void KillPumpTimer() {
    [pumpTimer invalidate];
    pumpTimer = nil;
}

static void DoPumpWork() {
    if (pumpActive) { pumpReentered = true; return; }
    pumpReentered = false;
    pumpActive = true;
    CefDoMessageLoopWork();
    pumpActive = false;
    if (pumpReentered) SchedulePumpWork(0);
    else if (!pumpTimer) SchedulePumpWork(kPumpPlaceholderDelay);
}

/// 只在主线程调用。delay<=0 立即干；否则最多等 kMaxPumpDelayMs，保证 CEF 漏报时也有兜底节拍。
static void SchedulePumpWork(int64_t delayMs) {
    if (delayMs == kPumpPlaceholderDelay && pumpTimer) return;
    KillPumpTimer();
    if (delayMs <= 0) {
        // 不在当前栈里直接干：调度可能正发生在 CefDoMessageLoopWork 内部，排到下一轮主循环。
        // 已排队就不再重复排：CEF 高频报 0 时只跑一次。
        if (pumpQueued) return;
        pumpQueued = true;
        dispatch_async(dispatch_get_main_queue(), ^{ pumpQueued = false; DoPumpWork(); });
        return;
    }
    NSTimeInterval seconds = MIN(delayMs, kMaxPumpDelayMs) / 1000.0;
    pumpTimer = [NSTimer timerWithTimeInterval:seconds repeats:NO block:^(NSTimer *) {
        pumpTimer = nil;
        DoPumpWork();
    }];
    [[NSRunLoop mainRunLoop] addTimer:pumpTimer forMode:NSRunLoopCommonModes];
}

class TowerCefApp final : public CefApp, public CefBrowserProcessHandler {
public:
    CefRefPtr<CefBrowserProcessHandler> GetBrowserProcessHandler() override { return this; }
    // CEF 可能在任意线程回调；统一切回主线程再排程。
    void OnScheduleMessagePumpWork(int64_t delay_ms) override {
        dispatch_async(dispatch_get_main_queue(), ^{ SchedulePumpWork(delay_ms); });
    }
private:
    IMPLEMENT_REFCOUNTING(TowerCefApp);
};

/// 清掉已退出进程留下的一次性目录（目录名带 pid，进程还在的不动）。
static void RemoveStaleThrowawayProfiles() {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *tmp = NSTemporaryDirectory();
    for (NSString *name in [fm contentsOfDirectoryAtPath:tmp error:nil]) {
        if (![name hasPrefix:@"tower-chromium-check-"]) continue;
        pid_t pid = (pid_t)[[name substringFromIndex:21] intValue];
        if (pid > 0 && (kill(pid, 0) == 0 || errno == EPERM)) continue;
        [fm removeItemAtPath:[tmp stringByAppendingPathComponent:name] error:nil];
    }
}

/// Tower 退出时不走 CefShutdown，Chromium 的单例锁（SingletonLock → "<主机名>-<pid>"）会留下来。
/// 主机名随网络变化（.local 名 / IP）时，Chromium 把旧锁当成「别的电脑在用」，拒绝启动，右侧整片空白。
/// 启动前看锁里的 pid：进程已不在就把三件套一起删掉；还活着的不动。
static void RemoveStaleSingletonLock(NSString *root) {
    NSFileManager *fm = [NSFileManager defaultManager];
    NSString *lock = [root stringByAppendingPathComponent:@"SingletonLock"];
    NSString *target = [fm destinationOfSymbolicLinkAtPath:lock error:nil];
    if (!target) return;
    NSRange dash = [target rangeOfString:@"-" options:NSBackwardsSearch];
    if (dash.location == NSNotFound) return;
    pid_t pid = (pid_t)[[target substringFromIndex:dash.location + 1] intValue];
    if (pid > 0 && (kill(pid, 0) == 0 || errno == EPERM)) return;
    for (NSString *name in @[@"SingletonLock", @"SingletonCookie", @"SingletonSocket"]) {
        [fm removeItemAtPath:[root stringByAppendingPathComponent:name] error:nil];
    }
}

/// 换了内核版本第一次启动：把上一版的网站登录带过来，不用每家重新登。只从旧版往新版带，新内核认得旧格式，反过来不行。
/// 旧的那份不动，退回旧版还能接着用；先复制到旁边再改名，中途退出不会留下半份。
static void BringProfile(NSURL *dir) {
    NSFileManager *fm = [NSFileManager defaultManager];
    if ([fm fileExistsAtPath:dir.path]) return;
    NSURL *family = dir.URLByDeletingLastPathComponent, *copy = [dir URLByAppendingPathExtension:@"partial"];
    NSString *last = nil;
    for (NSString *name in [fm contentsOfDirectoryAtPath:family.path error:nil]) {
        if (![name containsString:@"+chromium-"] || [name hasSuffix:@".partial"]) continue;
        if ([name compare:dir.lastPathComponent options:NSNumericSearch] != NSOrderedAscending) continue;
        if (!last || [name compare:last options:NSNumericSearch] == NSOrderedDescending) last = name;
    }
    if (!last) return;
    [fm removeItemAtURL:copy error:nil];
    NSError *error = nil;
    if (![fm copyItemAtURL:[family URLByAppendingPathComponent:last] toURL:copy error:&error] || ![fm moveItemAtURL:copy toURL:dir error:&error]) {
        NSLog(@"Tower Chromium: 没能把 %@ 的网站登录带过来，要重新登：%@", last, error.localizedDescription);
        [fm removeItemAtURL:copy error:nil];
        return;
    }
    // 旧进程留下的锁不带过来，不然会当成别人在用。
    for (NSString *name in @[@"SingletonLock", @"SingletonCookie", @"SingletonSocket"]) [fm removeItemAtURL:[dir URLByAppendingPathComponent:name] error:nil];
    NSLog(@"Tower Chromium: 网站登录已从 %@ 带到 %@", last, dir.lastPathComponent);
}

/// 自检与测试进程用一次性目录：与正在用的 Tower 共用同一 Chromium 数据目录会抢单例锁、
/// 互相写对方的 Cookie 和会话。
static bool UsesThrowawayProfile() {
    NSProcessInfo *process = [NSProcessInfo processInfo];
    if (process.environment[@"XCTestConfigurationFilePath"] || process.environment[@"XCTestBundlePath"]) return true;
    for (NSString *arg in process.arguments) {
        if ([arg hasPrefix:@"--verify-chromium-"]) return true;
    }
    return false;
}

static NSString *StartRuntime() {
    static NSString *root;
    static bool attempted = false;
    if (root) return root;
    // CefInitialize 失败后不能重入：会把 flag 重复压进 argv，再在半个运行时上二次初始化。
    if (attempted) return nil;
    attempted = true;
    if (![NSApp conformsToProtocol:@protocol(CefAppProtocol)]) return nil;
    if (!LoadKernel()) return nil;
    NSURL *support = [[NSFileManager defaultManager] URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    // 目录带 CEF 版本号：新旧两版不能共用一份，旧内核读不了新格式。换版本时由 BringProfile 带过来。
    NSString *folder = [NSString stringWithFormat:@"Tower Chromium/%s", CEF_VERSION];
    NSURL *dir = [support URLByAppendingPathComponent:folder];
    if (UsesThrowawayProfile()) {
        RemoveStaleThrowawayProfiles();
        NSString *name = [NSString stringWithFormat:@"tower-chromium-check-%d", getpid()];
        NSLog(@"Profile family: %@", folder);
        dir = [[NSURL fileURLWithPath:[NSTemporaryDirectory() stringByAppendingPathComponent:name] isDirectory:YES] URLByAppendingPathComponent:folder];
    }
    BringProfile(dir);
    if (![[NSFileManager defaultManager] createDirectoryAtURL:dir withIntermediateDirectories:YES attributes:nil error:nil]) return nil;
    char resolved[PATH_MAX];
    if (!realpath(dir.fileSystemRepresentation, resolved)) return nil;
    RemoveStaleSingletonLock([NSString stringWithUTF8String:resolved]);
    CefSettings settings;
    CefString(&settings.root_cache_path) = resolved;
    // 身份用内核自己的「Chrome/版本号」，别设 user_agent_product：它不是追加而是整个顶替，
    // 设了以后网站看不到 Chrome 字样，会当成来路不明的浏览器拦下或报「浏览器不支持」。
    CefString(&settings.accept_language_list) = kLanguages;
    // 内核自带的文字（打不开时的说明、右键菜单、选文件按钮、日期框）跟系统语言走，和用户的 Chrome 一样。
    if ([NSLocale.preferredLanguages.firstObject hasPrefix:@"zh-Hans"]) CefString(&settings.locale) = "zh-CN";
    static std::vector<char *> argv;
    // 平时用不着别人给内核加开关：带着远程调试口启动一次，别的程序就能绕过放行清单读走全部登录。只有自检用得上。
    int argc = UsesThrowawayProfile() ? *_NSGetArgc() : 1;
    char **raw = *_NSGetArgv();
    for (int index = 0; index < argc; ++index) {
        if (strstr(raw[index], "load-extension") || strstr(raw[index], "disable-extensions-except")) continue;
        argv.push_back(raw[index]);
    }
    // 网站登录默认用内核写死的口令锁，谁都解得开；宿主换成系统钥匙串里自己的钥匙后，才让内核去取。
    // 自检用一次性目录，不碰钥匙串，除非专门验这件事。
    NSURL *family = [NSURL fileURLWithPath:[NSString stringWithUTF8String:resolved].stringByDeletingLastPathComponent isDirectory:YES];
    bool locked = browserLock && (!UsesThrowawayProfile() || getenv("TOWER_CHROMIUM_REAL_KEYCHAIN")) && browserLock(family);
    static char flag[] = "--use-mock-keychain";
    if (!locked) argv.push_back(flag);
    // 网站自带的登录框交给 GetAuthCredentials；内核自己那个要整套 Chrome 窗口才弹得出来，在这里只会直接报错。
    static char ownLoginPrompt[] = "--disable-chrome-login-prompt";
    argv.push_back(ownLoginPrompt);
    static char noWebBluetooth[] = "--disable-blink-features=WebBluetooth";
    argv.push_back(noWebBluetooth);
    // 网页由显卡来画：视频占满屏幕时处理器画不过来，1080p60 每秒只剩二十几帧。
    // 内核平时让显卡进程把图层直接挂到窗口上，嵌在别人窗口里（macOS 27 + Apple M5）时窗口收不到，右侧整片空白；
    // 关掉那一条，改成每一帧把画布交给窗口，画面就出来了。窗口一帧只收一块画布，所以 HDR 视频也不能让它单独占一层，不然整页变空白。
    // TOWER_CHROMIUM_GPU_COMPOSITING=0 退回处理器画，只认这一个值。
    const char *gpuCompositing = getenv("TOWER_CHROMIUM_GPU_COMPOSITING");
    static char sharedCanvas[] = "--disable-features=RemoteCoreAnimationAPI,CoreAnimationHDRUnderlays", noGpuCompositing[] = "--disable-gpu-compositing";
    argv.push_back(gpuCompositing && strcmp(gpuCompositing, "0") == 0 ? noGpuCompositing : sharedCanvas);
    settings.external_message_pump = true;
    static CefRefPtr<TowerCefApp> app = new TowerCefApp;
    if (!CefInitialize(CefMainArgs(static_cast<int>(argv.size()), argv.data()), settings, app, nullptr)) return nil;
    root = [NSString stringWithUTF8String:resolved];
    SchedulePumpWork(0);
    return root;
}

@interface TowerChromiumView ()
- (void)browserClosed;
@end

@interface TowerChromiumView (Internal)
- (void)deliverEvaluation:(int)messageID result:(NSDictionary *)result;
- (void)expectPopup;
- (void)adopt:(CefRefPtr<CefBrowser>)browser;
- (BOOL)takesOverClosing;
- (void)finishClosing;
- (void)askLogin:(NSString *)host callback:(CefRefPtr<CefAuthCallback>)callback;
- (void)departed;
- (void)landed:(int)status;
@end

/// 让内核把白底网页画成深色，换页、刷新一直有效。别的网站嵌进来的框架在另一个进程里画，不跟着主网页变，
/// 挂上来一个就单独告诉一个，它里面再套的也一样。session 是框架的编号，空的表示主网页。
/// 系统是浅色时还要说一句「用户要深色」，不然内核会连标了保持原样的块一起变深。系统本来就是深色的不说：
/// 这句话打印时也算数，自带深色的网站会印成满纸黑底。
static void Darken(CefRefPtr<CefBrowser> browser, const std::string &session) {
    static int number = 1 << 30;  // 避开内核自己排的号；回执没人等，到时查无此号就丢掉
    NSAppearanceName system = [NSApp.effectiveAppearance bestMatchFromAppearancesWithNames:@[NSAppearanceNameAqua, NSAppearanceNameDarkAqua]];
    const char *scheme = [system isEqualToString:NSAppearanceNameDarkAqua]
        ? R"("Emulation.setEmulatedMedia","params":{"features":[]})"
        : R"("Emulation.setEmulatedMedia","params":{"features":[{"name":"prefers-color-scheme","value":"dark"}]})";
    for (const char *step : {R"("Emulation.setAutoDarkModeOverride","params":{"enabled":true})", scheme,
                             R"("Target.setAutoAttach","params":{"autoAttach":true,"waitForDebuggerOnStart":false,"flatten":true,"filter":[{"type":"iframe"}]})"}) {
        std::string target = session.empty() ? "" : ",\"sessionId\":\"" + session + "\"";
        std::string message = "{\"id\":" + std::to_string(++number) + target + ",\"method\":" + step + "}";
        browser->GetHost()->SendDevToolsMessage(message.data(), message.size());
    }
}

/// 用 DevTools 协议的 Runtime.evaluate 求值：一次请求一个 id，结果按 id 回填。
/// 比自建 message router 少一整条渲染进程链路，且天然支持 Promise 与按值返回。
class Evaluator final : public CefDevToolsMessageObserver {
public:
    __weak TowerChromiumView *view;
    void OnDevToolsMethodResult(CefRefPtr<CefBrowser>, int messageID, bool success,
                                const void *result, size_t size) override {
        std::string json(static_cast<const char *>(result), size);
        NSString *text = [[NSString alloc] initWithBytes:json.data() length:json.size() encoding:NSUTF8StringEncoding];
        NSDictionary *object = nil;
        if (text) {
            id parsed = [NSJSONSerialization JSONObjectWithData:[text dataUsingEncoding:NSUTF8StringEncoding]
                                                        options:0 error:nil];
            if ([parsed isKindOfClass:NSDictionary.class]) object = parsed;
        }
        TowerChromiumView *target = view;
        if (!target) return;
        NSMutableDictionary *payload = [(object ?: @{}) mutableCopy];
        payload[@"success"] = @(success);
        dispatch_async(dispatch_get_main_queue(), ^{
            [target deliverEvaluation:messageID result:payload];
        });
    }
    void OnDevToolsEvent(CefRefPtr<CefBrowser> browser, const CefString &method, const void *params, size_t size) override {
        if (method != "Target.attachedToTarget") return;
        auto detail = CefParseJSON(params, size, JSON_PARSER_RFC);
        if (detail) Darken(browser, detail->GetDictionary()->GetString("sessionId"));
    }
    IMPLEMENT_REFCOUNTING(Evaluator);
};

class Client final : public CefClient, public CefDisplayHandler, public CefRequestHandler,
                     public CefLifeSpanHandler, public CefLoadHandler,
                     public CefDialogHandler, public CefDownloadHandler, public CefFocusHandler,
                     public CefKeyboardHandler, public CefJSDialogHandler, public CefContextMenuHandler {
public:
    __weak TowerChromiumView *view;
    // 自己留一份引用：CEF 要求最后一个引用保留到 OnBeforeClose，提前放会 UAF。
    CefRefPtr<CefBrowser> browser;
    CefRefPtr<Evaluator> evaluator;
    CefRefPtr<CefRegistration> devToolsRegistration;
    // 已答应、还没建好的新窗口；没建成时要把给它留的标签收掉。
    std::map<int, __weak TowerChromiumView *> popups;
    std::function<void()> born;

    CefRefPtr<CefDisplayHandler> GetDisplayHandler() override { return this; }
    CefRefPtr<CefRequestHandler> GetRequestHandler() override { return this; }
    CefRefPtr<CefLifeSpanHandler> GetLifeSpanHandler() override { return this; }
    CefRefPtr<CefLoadHandler> GetLoadHandler() override { return this; }
    CefRefPtr<CefDialogHandler> GetDialogHandler() override { return this; }
    CefRefPtr<CefDownloadHandler> GetDownloadHandler() override { return this; }
    CefRefPtr<CefFocusHandler> GetFocusHandler() override { return this; }
    CefRefPtr<CefKeyboardHandler> GetKeyboardHandler() override { return this; }
    CefRefPtr<CefJSDialogHandler> GetJSDialogHandler() override { return this; }
    CefRefPtr<CefContextMenuHandler> GetContextMenuHandler() override { return this; }

    // 内核默认的右键菜单对链接只有前进后退，补上 Chrome 里最常用的两项；没有标签的宿主只给复制。
    static constexpr int kOpenLink = MENU_ID_USER_FIRST, kCopyLink = MENU_ID_USER_FIRST + 1;
    void OnBeforeContextMenu(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefContextMenuParams> params,
                             CefRefPtr<CefMenuModel> model) override {
        if (params->GetLinkUrl().empty()) return;
        model->InsertSeparatorAt(0);
        model->InsertItemAt(0, kCopyLink, "复制链接地址");
        if (view.popupHost) model->InsertItemAt(0, kOpenLink, "在新标签页中打开链接");
    }
    bool OnContextMenuCommand(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefContextMenuParams> params,
                              int command, EventFlags) override {
        if (command != kOpenLink && command != kCopyLink) return false;
        NSString *link = @(params->GetLinkUrl().ToString().c_str());
        if (command == kCopyLink) {
            [NSPasteboard.generalPasteboard clearContents];
            [NSPasteboard.generalPasteboard setString:link forType:NSPasteboardTypeString];
            return true;
        }
        auto open = view.popupRequested;
        NSURL *url = [NSURL URLWithString:link];
        if (open && url) open(url);
        return true;
    }
    bool RunContextMenu(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, CefRefPtr<CefContextMenuParams>,
                        CefRefPtr<CefMenuModel> model, CefRefPtr<CefRunContextMenuCallback> callback) override {
        auto choose = view.menuChoice;
        if (!choose) return false;
        NSMutableArray<NSString *> *titles = [NSMutableArray array];
        for (size_t index = 0; index < model->GetCount(); ++index) [titles addObject:@(model->GetLabelAt(index).ToString().c_str())];
        NSInteger index = choose(titles);
        if (index < 0) callback->Cancel(); else callback->Continue(model->GetCommandIdAt(index), EVENTFLAG_NONE);
        return true;
    }

    void OnAfterCreated(CefRefPtr<CefBrowser> created) override {
        browser = created;
        evaluator = new Evaluator;
        evaluator->view = view;
        devToolsRegistration = created->GetHost()->AddDevToolsMessageObserver(evaluator);
        if (view.darkScript) {
            Darken(created, "");
            // 网页开的空白新窗口直接往里写，不换网址，等不到 OnLoadStart。
            created->GetMainFrame()->ExecuteJavaScript(view.darkScript.UTF8String, "", 0);
        }
        if (born) { born(); born = nullptr; }
        [view adopt:created];
    }
    void OnFullscreenModeChange(CefRefPtr<CefBrowser>, bool full) override {
        auto callback = view.fullscreenChanged;
        if (callback) callback(full);
    }
    // 只铺满右侧那一栏时，按 Esc 也要退得出来；内核在这种嵌入方式下不管这件事。输入法选字时报的是别的键码，不会误退。
    bool OnPreKeyEvent(CefRefPtr<CefBrowser> browser, const CefKeyEvent &event, CefEventHandle, bool *) override {
        if (event.type != KEYEVENT_RAWKEYDOWN || event.windows_key_code != 0x1B || !browser->GetHost()->IsFullscreen()) return false;
        browser->GetHost()->ExitFullscreen(true);
        return true;
    }
    // 内核默认会去关整个宿主窗口，也就是把 Tower 关掉；这里只收掉自己这一页。
    bool DoClose(CefRefPtr<CefBrowser>) override {
        TowerChromiumView *target = view;
        if (target && !target.takesOverClosing) return false;
        dispatch_async(dispatch_get_main_queue(), ^{ [target finishClosing]; });
        return true;
    }
    void OnBeforeClose(CefRefPtr<CefBrowser>) override {
        devToolsRegistration = nullptr;
        evaluator = nullptr;
        browser = nullptr;
        auto target = view;
        if (target) [target browserClosed];
    }

    // 建页和跳转会顺带把键盘焦点拉到网页上；用户正在别处打字时不许它抢。返回 true 表示拒绝。
    bool OnSetFocus(CefRefPtr<CefBrowser>, FocusSource source) override {
        if (source != FOCUS_SOURCE_NAVIGATION) return false;
        auto callback = view.mayTakeFocus;
        return callback && !callback();
    }

    // 确认框弹出后整个页面停住，先把文字告诉宿主；窗口照旧由系统弹出，由用户点。
    bool OnJSDialog(CefRefPtr<CefBrowser>, const CefString &, JSDialogType, const CefString &message, const CefString &,
                    CefRefPtr<CefJSDialogCallback>, bool &suppress) override {
        auto callback = view.dialogOpened;
        suppress = callback && callback(@(message.ToString().c_str()));
        return false;
    }
    bool OnBeforeUnloadDialog(CefRefPtr<CefBrowser>, const CefString &, bool, CefRefPtr<CefJSDialogCallback> decision) override {
        auto callback = view.dialogOpened;
        if (!callback || !callback(@"离开此页？未保存的内容会丢失")) return false;
        decision->Continue(false, "");
        return true;
    }

    bool OnBeforeBrowse(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, CefRefPtr<CefRequest> request, bool, bool) override {
        if (!frame->IsMain()) return false;
        auto url = request->GetURL().ToString();
        if (!url.starts_with("http://") && !url.starts_with("https://") && !url.starts_with("blob:") && url != "about:blank") return true;
        [view departed];
        return false;
    }

    // 按着 Command 点链接、中键点链接：另开标签，原网页不动。
    bool OnOpenURLFromTab(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, const CefString &target_url,
                          WindowOpenDisposition disposition, bool) override {
        auto callback = view.popupRequested;
        NSURL *url = [NSURL URLWithString:@(target_url.ToString().c_str())];
        bool apart = disposition == CEF_WOD_NEW_FOREGROUND_TAB || disposition == CEF_WOD_NEW_BACKGROUND_TAB ||
                     disposition == CEF_WOD_NEW_POPUP || disposition == CEF_WOD_NEW_WINDOW;
        if (!apart || !callback || !url) return false;
        callback(url);
        return true;
    }

    // 网站用浏览器自带的登录框（HTTP 认证）：不接就直接是一张 401 白页，永远进不去。
    bool GetAuthCredentials(CefRefPtr<CefBrowser>, const CefString &, bool, const CefString &host, int,
                            const CefString &, const CefString &, CefRefPtr<CefAuthCallback> callback) override {
        NSString *site = @(host.ToString().c_str());
        TowerChromiumView *target = view;
        if (!target) return false;
        dispatch_async(dispatch_get_main_queue(), ^{ [target askLogin:site callback:callback]; });
        return true;
    }

    // 网页自己打印的内容不进内核日志：里面可能带着登录信息。
    bool OnConsoleMessage(CefRefPtr<CefBrowser>, cef_log_severity_t, const CefString &, const CefString &, int) override {
        return true;
    }
    void OnTitleChange(CefRefPtr<CefBrowser> browser, const CefString &title) override {
        name = title.ToString();
        publish(browser);
    }
    // 站内路由（pushState）时 frame 上的网址还是旧的，要用回调带来的新网址。
    void OnAddressChange(CefRefPtr<CefBrowser> browser, CefRefPtr<CefFrame> frame, const CefString &url) override {
        if (frame->IsMain()) publish(browser, url.ToString());
    }

    void OnLoadError(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, ErrorCode errorCode,
                     const CefString &errorText, const CefString &failedUrl) override {
        if (!frame || !frame->IsMain()) return;
        auto callback = view.loadError;
        if (!callback) return;
        NSString *text = errorText.empty() ? @"网页加载失败" : @(errorText.ToString().c_str());
        NSString *url = @(failedUrl.ToString().c_str());
        // 取消必须照常回调：WebKit 是先撤登录票再判取消码，直接 return 会让票留在
        // 已武装状态，下一次普通导航就会误注入登录脚本。这里只是让宿主别提示。
        if (errorCode == ERR_ABORTED) {
            callback(text, url, NO, YES);
            return;
        }
        // 主框架还没提交过导航（URL 为空）说明连文档都没拿到，对应 WebKit 的
        // didFailProvisionalNavigation，要提示用户；已提交后的失败只撤销状态，不打扰。
        callback(text, url, frame->GetURL().empty(), NO);
    }

    // 内嵌框架也各来一次。内核自己的页面（PDF 查看器）不放。
    void OnLoadStart(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, TransitionType) override {
        NSString *script = view.darkScript;
        if (script && !frame->GetURL().ToString().starts_with("chrome")) frame->ExecuteJavaScript(script.UTF8String, "", 0);
    }
    void OnLoadEnd(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame> frame, int status) override {
        if (frame->IsMain()) [view landed:status];
    }

    void OnLoadingStateChange(CefRefPtr<CefBrowser> browser, bool isLoading, bool, bool) override {
        auto callback = view.loadState;
        auto frame = browser->GetMainFrame();
        if (!callback || !frame) return;
        callback(isLoading, @(frame->GetURL().ToString().c_str()), @(name.c_str()));
    }

    // 网页新窗口：让内核把真正的新窗口建在宿主给的标签里。网页要拿得到这个窗口才能往里写、
    // 提交表单、收登录结果；只拿网址另开一个标签，这些全会丢，网页还会以为弹窗被拦了。
    bool OnBeforePopup(CefRefPtr<CefBrowser>, CefRefPtr<CefFrame>, int popup, const CefString &target_url,
                       const CefString &, WindowOpenDisposition disposition, bool gesture, const CefPopupFeatures &,
                       CefWindowInfo &info, CefRefPtr<CefClient> &client, CefBrowserSettings &,
                       CefRefPtr<CefDictionaryValue> &, bool *) override {
        if (auto host = view.popupHost) {
            TowerChromiumView *child = host(!gesture || disposition == CEF_WOD_NEW_BACKGROUND_TAB);
            if (!child) return true;
            [child expectPopup];
            info.SetAsChild((__bridge void *)child, CefRect(0, 0, MAX(1, child.bounds.size.width), MAX(1, child.bounds.size.height)));
            CefRefPtr<Client> next = new Client;
            next->view = child;
            CefRefPtr<Client> opener = this;
            next->born = [opener, popup] { opener->popups.erase(popup); };
            popups[popup] = child;
            client = next;
            return false;
        }
        auto callback = view.popupRequested;
        if (!callback) return false;
        NSURL *url = [NSURL URLWithString:@(target_url.ToString().c_str())];
        if (!url) return false;
        callback(url);
        return true;
    }
    void OnBeforePopupAborted(CefRefPtr<CefBrowser>, int popup) override {
        TowerChromiumView *child = popups[popup];
        popups.erase(popup);
        if (child.closedByPage) child.closedByPage();
    }

    // 文件选择交给系统面板，不再依赖 CEF 自带的对话框。
    // 系统面板必须离开本回调再弹：这里在 CEF 的 UI 线程回调栈里，
    // 直接 runModal 会开嵌套事件循环，重入 CEF 消息泵（拖窗口或点两次就崩）。
    bool OnFileDialog(CefRefPtr<CefBrowser>, FileDialogMode mode, const CefString &title,
                      const CefString &default_file_path, const std::vector<CefString> &accept_filters,
                      const std::vector<CefString> &accept_extensions, const std::vector<CefString> &,
                      CefRefPtr<CefFileDialogCallback> callback) override {
        if (HandedOver(mode, accept_filters, accept_extensions, callback)) return true;
        NSString *path = default_file_path.empty() ? nil : @(default_file_path.ToString().c_str());
        NSString *panelTitle = title.empty() ? nil : @(title.ToString().c_str());
        NSArray<NSString *> *extensions = FilterExtensions(accept_filters);
        BOOL saving = mode == FILE_DIALOG_SAVE;
        // 多选照实支持：之前直接 return false 会落到 CEF 默认对话框（本构建里没有），选了也没反应。
        BOOL multiple = mode == FILE_DIALOG_OPEN_MULTIPLE;
        // webkitdirectory 选的是目录；之前不设 canChooseDirectories 会退化成选文件。
        BOOL folder = mode == FILE_DIALOG_OPEN_FOLDER;
        dispatch_async(dispatch_get_main_queue(), ^{
            NSSavePanel *panel = saving ? [NSSavePanel savePanel] : (NSSavePanel *)[NSOpenPanel openPanel];
            if (!saving) {
                NSOpenPanel *open = (NSOpenPanel *)panel;
                open.allowsMultipleSelection = multiple;
                open.canChooseDirectories = folder;
                open.canChooseFiles = !folder;
            }
            if (panelTitle.length) panel.title = panelTitle;
            if (path.length) panel.directoryURL = [NSURL fileURLWithPath:path].URLByDeletingLastPathComponent;
            if (path.length && saving) panel.nameFieldStringValue = path.lastPathComponent;
            if (extensions.count) {
                NSMutableArray<UTType *> *types = [NSMutableArray array];
                for (NSString *extension in extensions) {
                    UTType *type = [UTType typeWithFilenameExtension:extension];
                    if (type) [types addObject:type];
                }
                if (types.count) panel.allowedContentTypes = types;
            }
            if ([panel runModal] != NSModalResponseOK || panel.URL == nil) { callback->Cancel(); return; }
            std::vector<CefString> files;
            NSArray<NSURL *> *urls = saving ? @[panel.URL] : ((NSOpenPanel *)panel).URLs;
            for (NSURL *url in urls) {
                if (url.path.length) files.push_back(url.path.UTF8String);
            }
            if (files.empty()) { callback->Cancel(); return; }
            callback->Continue(files);
        });
        return true;
    }

    /// upload 登记的文件、会话 AI 点出来的选文件框，由宿主作主；返回 false 照旧弹系统面板。
    bool HandedOver(FileDialogMode mode, const std::vector<CefString> &filters, const std::vector<CefString> &expanded,
                    CefRefPtr<CefFileDialogCallback> callback) {
        auto wanted = view.filesWanted;
        if (!wanted) return false;
        NSMutableArray<NSString *> *accepts = [NSMutableArray array];
        // 类型展开成的扩展名在第二个列表里，头一次回调时还是空的；怎么写的都原样交给宿主去认。
        for (auto *list : {&filters, &expanded}) {
            for (auto &filter : *list) [accepts addObject:@(filter.ToString().c_str())];
        }
        TowerFileMode kind = mode == FILE_DIALOG_OPEN_MULTIPLE ? TowerFileModeMany
            : mode == FILE_DIALOG_OPEN_FOLDER ? TowerFileModeFolder
            : mode == FILE_DIALOG_SAVE ? TowerFileModeSave : TowerFileModeOne;
        NSArray<NSString *> *given = wanted(kind, accepts);
        if (!given) return false;
        // 出了本回调再回话：和系统面板一样，不在内核的回调栈里往下走。
        dispatch_async(dispatch_get_main_queue(), ^{
            std::vector<CefString> files;
            for (NSString *path in given) files.push_back(path.UTF8String);
            if (files.empty()) callback->Cancel(); else callback->Continue(files);
        });
        return true;
    }

    // 和 Chrome 一样直接存进下载目录。弹保存面板会把整个 Tower 卡住，会话 AI 在后台点下载时也没人去点它。
    bool OnBeforeDownload(CefRefPtr<CefBrowser> browser, CefRefPtr<CefDownloadItem> item, const CefString &suggested,
                          CefRefPtr<CefBeforeDownloadCallback> callback) override {
        NSURL *file = UnusedFile(view.downloadDirectory, @(suggested.ToString().c_str()));
        saving[item->GetId()] = file;
        callback->Continue(file.path.UTF8String, false);
        reportDownload(browser, item, file, TowerDownloadStateStarted);
        return true;
    }
    void OnDownloadUpdated(CefRefPtr<CefBrowser> browser, CefRefPtr<CefDownloadItem> item, CefRefPtr<CefDownloadItemCallback>) override {
        bool failed = item->IsCanceled() || item->IsInterrupted();
        auto found = saving.find(item->GetId());
        if ((!item->IsComplete() && !failed) || found == saving.end()) return;
        // 用开始时选好的路径：断掉的下载内核不保证还给得出来。
        NSURL *file = found->second;
        saving.erase(found);
        // 标上「来自网络」，打开程序和脚本时系统照常拦一道。
        if (!failed) [file setResourceValue:@{(__bridge NSString *)kLSQuarantineTypeKey: (__bridge NSString *)kLSQuarantineTypeWebDownload,
                                              (__bridge NSString *)kLSQuarantineAgentNameKey: @"Tower"}
                                     forKey:NSURLQuarantinePropertiesKey error:nil];
        [Taken() removeObject:file.path];
        reportDownload(browser, item, file, failed ? TowerDownloadStateFailed : TowerDownloadStateFinished);
    }

private:
    std::string name;
    // 正在下的文件要存到哪；下完、断了各报一次就去掉。
    std::map<uint32_t, NSURL *> saving;

    void reportDownload(CefRefPtr<CefBrowser> browser, CefRefPtr<CefDownloadItem> item, NSURL *file, TowerDownloadState state) {
        auto callback = view.downloadChanged;
        auto frame = browser->GetMainFrame();
        if (callback) callback(item->GetId(), file, state, browser->IsPopup() && (!frame || frame->GetURL().empty()));
    }

    /// 正在下、还没落到磁盘上的文件名。
    static NSMutableSet<NSString *> *Taken() {
        static NSMutableSet<NSString *> *taken = [NSMutableSet set];
        return taken;
    }

    /// 下载目录里没人用的文件名，重名就加 (1)、(2)。
    static NSURL *UnusedFile(NSURL *directory, NSString *suggested) {
        if (!directory) directory = [NSFileManager.defaultManager URLsForDirectory:NSDownloadsDirectory inDomains:NSUserDomainMask].firstObject;
        NSString *name = suggested.lastPathComponent.length ? suggested.lastPathComponent : @"下载";
        if ([name hasPrefix:@"."]) name = [@"下载" stringByAppendingString:name];
        NSURL *file = [directory URLByAppendingPathComponent:name];
        for (int copy = 1; [Taken() containsObject:file.path] || [NSFileManager.defaultManager fileExistsAtPath:file.path]; copy++) {
            NSString *next = [NSString stringWithFormat:@"%@ (%d)", name.stringByDeletingPathExtension, copy];
            if (name.pathExtension.length) next = [next stringByAppendingPathExtension:name.pathExtension];
            file = [directory URLByAppendingPathComponent:next];
        }
        [Taken() addObject:file.path];
        return file;
    }

    static NSArray<NSString *> *FilterExtensions(const std::vector<CefString> &filters) {
        NSMutableArray<NSString *> *list = [NSMutableArray array];
        for (auto &filter : filters) {
            NSString *text = @(filter.ToString().c_str());
            // CEF 给的是 "*.pdf;*.doc" 这类通配，抽纯扩展名交给系统面板。
            for (NSString *piece in [text componentsSeparatedByString:@";"]) {
                NSString *value = piece.lowercaseString;
                if ([value hasPrefix:@"*."]) [list addObject:[value substringFromIndex:2]];
            }
        }
        return list.count ? list : nil;
    }

    void publish(CefRefPtr<CefBrowser> browser, std::string address = "") {
        auto callback = view.changed;
        auto frame = browser->GetMainFrame();
        if (!callback || !frame) return;
        if (address.empty()) address = frame->GetURL().ToString();
        NSURL *url = [NSURL URLWithString:@(address.c_str())];
        if (url) callback(url, @(name.c_str()), browser->CanGoBack(), browser->CanGoForward());
    }
    IMPLEMENT_REFCOUNTING(Client);
};

/// 登录存到硬盘后叫一声。
class Saved final : public CefCompletionCallback {
public:
    explicit Saved(void (^done)(void)) : done_([done copy]) {}
    void OnComplete() override { dispatch_async(dispatch_get_main_queue(), done_); }
private:
    void (^done_)(void);
    IMPLEMENT_REFCOUNTING(Saved);
};

/// 客户独立 profile 的请求上下文是异步初始化的：没初始化完就建浏览器，
/// 页面永远起不来（右侧整片空白、没有渲染进程）。等这个回调再建。
class ContextReady final : public CefRequestContextHandler {
public:
    explicit ContextReady(void (^ready)(CefRefPtr<CefRequestContext>)) : ready_(ready) {}
    void OnRequestContextInitialized(CefRefPtr<CefRequestContext> context) override {
        void (^ready)(CefRefPtr<CefRequestContext>) = ready_;
        ready_ = nil;
        if (!ready) return;
        CefRefPtr<CefRequestContext> initialized = context;
        dispatch_async(dispatch_get_main_queue(), ^{ ready(initialized); });
    }
private:
    void (^ready_)(CefRefPtr<CefRequestContext>);
    IMPLEMENT_REFCOUNTING(ContextReady);
};

@implementation TowerChromiumView {
    CefRefPtr<CefBrowser> _browser;
    // 等上下文初始化期间：最新要打开的地址、上下文引用（防提前释放）、是否已要求关闭。
    NSURL *_pendingURL;
    CefRefPtr<CefRequestContext> _pendingContext;
    BOOL _closeRequested;
    // 内核正要把网页的新窗口建在本视图里，别再自己建一个。
    BOOL _expectingPopup;
    // 网站要登录时本页没显示在屏幕上，登录框没处弹；_status 是当前整页的 HTTP 状态。
    BOOL _loginMissed;
    int _status;
    // 窗口看得见看不见换过几次。
    NSUInteger _sight;
    // 网页真正露过面没有。
    BOOL _introduced;
    std::map<int, TowerChromiumEvalBlock> _pendingEvaluations;
    std::map<int, TowerChromiumEvalBlock> _agentCommands;
    // DevTools 观察者与宿主发起求值不保证同线程，回填表必须加锁。
    std::mutex _evaluationLock;
}

- (void)navigate:(NSURL *)url profile:(NSString *)profile {
    if (_browser) {
        _browser->GetMainFrame()->LoadURL(url.absoluteString.UTF8String);
        return;
    }
    _closeRequested = NO;
    if (_pendingContext) { _pendingURL = url; return; }
    if (_expectingPopup) { _pendingURL = url; return; }
    NSString *root = StartRuntime();
    if (!root) {
        [self showStartFailure];
        return;
    }
    // 没有客户时 cache_path 留空：每页一个独立的内存上下文，与原行为一致。
    CefRequestContextSettings settings;
    // 每个空间都要再设一遍，否则请求头和网页脚本读到的语言对不上，会被当成伪装。
    // 临时空间等于无痕：内核只把第一种语言交给网页脚本，请求头也得跟着只给这一种。
    CefString(&settings.accept_language_list) = profile ? kLanguages : "en-US,en";
    if (profile) {
        CefString(&settings.cache_path) = [root stringByAppendingPathComponent:profile].UTF8String;
        // 没写期限的登录也存下来：Tower 重启、升级后不用每家重新登。
        settings.persist_session_cookies = true;
    }
    _pendingURL = url;
    __weak TowerChromiumView *weakSelf = self;
    CefRefPtr<ContextReady> handler = new ContextReady(^(CefRefPtr<CefRequestContext> context) {
        TowerChromiumView *strongSelf = weakSelf;
        if (!strongSelf) return;
        NSURL *target = strongSelf->_pendingURL;
        strongSelf->_pendingURL = nil;
        strongSelf->_pendingContext = nullptr;
        if (strongSelf->_closeRequested || !target) return;
        [strongSelf createBrowser:target context:context];
    });
    _pendingContext = CefRequestContext::CreateContext(settings, handler);
    // 兜底：上下文迟迟不回调就放弃这次，提示失败；下次 navigate 可重试。
    CefRefPtr<CefRequestContext> waiting = _pendingContext;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        TowerChromiumView *strongSelf = weakSelf;
        if (!strongSelf || strongSelf->_pendingContext != waiting) return;
        NSLog(@"Tower Chromium: 请求上下文 15 秒未初始化，放弃本次加载");
        strongSelf->_pendingContext = nullptr;
        strongSelf->_pendingURL = nil;
        [strongSelf showStartFailure];
    });
}

- (void)showStartFailure {
    NSTextField *error = [NSTextField labelWithString:@"Chromium 启动失败"];
    [error sizeToFit];
    [self addSubview:error];
}

- (void)createBrowser:(NSURL *)url context:(CefRefPtr<CefRequestContext>)context {
    CefWindowInfo info;
    info.SetAsChild((__bridge void *)self, CefRect(0, 0, MAX(1,self.bounds.size.width), MAX(1,self.bounds.size.height)));
    CefRefPtr<Client> client = new Client;
    client->view = self;
    CefBrowserHost::CreateBrowserSync(info, client, url.absoluteString.UTF8String, CefBrowserSettings(), nullptr, context);
}

- (void)darken {
    if (!_browser || !self.darkScript) return;
    // 内嵌的框架先放开，跟着重新挂上来，再一个个告诉。
    auto off = CefParseJSON(R"({"autoAttach":false,"waitForDebuggerOnStart":false})", JSON_PARSER_RFC);
    _browser->GetHost()->ExecuteDevToolsMethod(0, "Target.setAutoAttach", off->GetDictionary());
    Darken(_browser, "");
}

- (void)departed {
    _loginMissed = NO;
    _status = 0;
    if (self.departing) self.departing();
}
- (void)landed:(int)status {
    _status = status;
    [self askLoginAgain];
}
- (void)viewDidMoveToWindow {
    [super viewDidMoveToWindow];
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    [center removeObserver:self name:NSWindowDidChangeOcclusionStateNotification object:nil];
    if (self.window) [center addObserver:self selector:@selector(sighted) name:NSWindowDidChangeOcclusionStateNotification object:self.window];
    [self sighted];
    [self askLoginAgain];
}
- (void)viewDidHide { [super viewDidHide]; [self sighted]; }
- (void)viewDidUnhide { [super viewDidUnhide]; [self sighted]; }

/// 窗口收起、切到别的桌面、被全挡住，面板收着，或根本没摆进窗口（会话 AI 在后台开的）十秒后网页停画，露出来马上接着画，和 Chrome 一样。
/// 内核只替 Chrome 自己的窗口管这件事；不管的话，动画多的网页会一直占着 CPU。会话 AI 控制期间网页照常工作。
- (void)sighted {
    NSUInteger turn = ++_sight;
    if (!self.hiddenOrHasHiddenAncestor && self.window.occlusionState & NSWindowOcclusionStateVisible) {
        if (_browser) _introduced = YES;
        [self rest:NO];
        return;
    }
    __weak TowerChromiumView *weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        TowerChromiumView *strongSelf = weakSelf;
        if (strongSelf && strongSelf->_sight == turn) [strongSelf rest:YES];
    });
}

/// 从没露过面的网页，内核当它刚建好、马上要显示，说藏起来了也不停。让它进出一次永远不显示的窗口，之后才认。
- (void)introduce:(NSView *)child {
    NSWindow *stage = [[NSWindow alloc] initWithContentRect:self.bounds styleMask:NSWindowStyleMaskBorderless backing:NSBackingStoreBuffered defer:YES];
    stage.releasedWhenClosed = NO;
    [stage.contentView addSubview:child];
    [self addSubview:child positioned:NSWindowBelow relativeTo:nil];
    _introduced = YES;
}

- (void)rest:(BOOL)resting {
    NSView *child = _browser ? (__bridge NSView *)_browser->GetHost()->GetWindowHandle() : nil;
    if (!child || child.hidden == resting) return;
    NSResponder *focus = self.window.firstResponder;
    if (resting && !_introduced) [self introduce:child];
    // 藏之前把键盘焦点接过来；空着不行，窗口再露出来时系统会把空着的焦点塞给会话输入框。
    if (resting && [focus isKindOfClass:NSView.class] && [(NSView *)focus isDescendantOf:child]) [self.window makeFirstResponder:self];
    child.hidden = resting;
    [self passFocus];
}

/// 收按键的是里面的网页。宿主切标签、关查找框时把焦点交到本视图，转给网页，接着打字不用再点一下；
/// 停画期间先拿着，露出来再转，期间给了别处（比如点开会话）就不抢。
- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)becomeFirstResponder {
    dispatch_async(dispatch_get_main_queue(), ^{ [self passFocus]; });
    return YES;
}
- (void)passFocus {
    NSView *child = _browser ? (__bridge NSView *)_browser->GetHost()->GetWindowHandle() : nil;
    if (child && !child.hidden && self.window && self.window.firstResponder == self) _browser->GetHost()->SetFocus(true);
}

/// 上次要登录时没处弹框的，显示出来就再问一次；整页本来就打开了的不刷新，免得丢掉填好的内容。
- (void)askLoginAgain {
    if (!self.window || !_loginMissed || _status != 401) return;
    _loginMissed = NO;
    [self refresh];
}

- (void)leaveFullscreen { if (_browser) _browser->GetHost()->ExitFullscreen(true); }
- (BOOL)isFullscreen { return _browser && _browser->GetHost()->IsFullscreen(); }

- (void)expectPopup { _expectingPopup = YES; }

/// 内核建好浏览器后接手：自己建的和网页弹出的新窗口都从这里进来。
- (void)adopt:(CefRefPtr<CefBrowser>)browser {
    _browser = browser;
    _expectingPopup = NO;
    _introduced = NO;
    NSView *child = (__bridge NSView *)_browser->GetHost()->GetWindowHandle();
    child.frame = self.bounds;
    child.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    if (_closeRequested) { [self closePage]; return; }
    [self sighted];
    [self passFocus];
    if (NSURL *target = _pendingURL) {
        _pendingURL = nil;
        _browser->GetMainFrame()->LoadURL(target.absoluteString.UTF8String);
    }
}

- (void)askLogin:(NSString *)host callback:(CefRefPtr<CefAuthCallback>)callback {
    NSString *title = [host stringByAppendingString:@" 要求输入账号密码"];
    // 没显示在屏幕上就没有窗口可弹：先取消，等切过来再问一次；也让会话 AI 知道原因，别当成一张白页。
    if (!self.window) _loginMissed = YES;
    NSString *note = self.window ? title : [title stringByAppendingString:@"，但网页没显示在屏幕上，没法弹出；切过来会再问"];
    bool hidden = self.dialogOpened && self.dialogOpened(note);
    if (hidden || !self.window) { callback->Cancel(); return; }
    NSTextField *user = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 32, 260, 24)];
    NSSecureTextField *password = [[NSSecureTextField alloc] initWithFrame:NSMakeRect(0, 0, 260, 24)];
    user.placeholderString = @"账号";
    password.placeholderString = @"密码";
    user.nextKeyView = password;
    NSView *form = [[NSView alloc] initWithFrame:NSMakeRect(0, 0, 260, 56)];
    [form addSubview:user];
    [form addSubview:password];
    NSAlert *alert = [NSAlert new];
    alert.messageText = title;
    alert.accessoryView = form;
    [alert addButtonWithTitle:@"登录"];
    [alert addButtonWithTitle:@"取消"];
    alert.window.initialFirstResponder = user;
    [alert beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse response) {
        if (response == NSAlertFirstButtonReturn) callback->Continue(user.stringValue.UTF8String, password.stringValue.UTF8String);
        else callback->Cancel();
    }];
}

- (void)back { if (_browser) _browser->GoBack(); }
- (void)forward { if (_browser) _browser->GoForward(); }
- (void)refresh { if (_browser) _browser->Reload(); }
- (void)stopLoading { if (_browser) _browser->StopLoad(); }

- (void)evaluateJavaScript:(NSString *)script completion:(TowerChromiumEvalBlock)completion {
    if (!_browser) {
        if (completion) completion(nil, @"Chromium 尚未启动");
        return;
    }
    CefRefPtr<CefDictionaryValue> params = CefDictionaryValue::Create();
    params->SetString("expression", script.UTF8String);
    params->SetBool("returnByValue", true);
    params->SetBool("awaitPromise", true);
    int id = _browser->GetHost()->ExecuteDevToolsMethod(0, "Runtime.evaluate", params);
    if (id == 0) {
        if (completion) completion(nil, @"脚本求值未能提交");
        return;
    }
    if (completion) {
        std::lock_guard<std::mutex> guard(_evaluationLock);
        _pendingEvaluations[id] = [completion copy];
    }
}

- (void)agentCommand:(NSString *)method arguments:(NSDictionary *)arguments completion:(TowerChromiumEvalBlock)completion {
    // 只放行会话 AI 操作网页需要的命令；读 Cookie、拦请求、改下载目录之类一律不给。
    static NSSet<NSString *> *allowed = [NSSet setWithArray:@[
        @"Page.getFrameTree", @"Page.createIsolatedWorld", @"Page.getNavigationHistory", @"Page.navigateToHistoryEntry",
        @"Page.captureScreenshot", @"Runtime.evaluate", @"Runtime.callFunctionOn", @"Runtime.releaseObjectGroup",
        @"DOM.resolveNode", @"DOMSnapshot.captureSnapshot", @"Accessibility.getFullAXTree", @"Emulation.setFocusEmulationEnabled",
        @"Input.dispatchMouseEvent", @"Input.dispatchKeyEvent", @"Input.insertText"]];
    [self send:method from:allowed arguments:arguments completion:completion];
}

- (void)loginCommand:(NSString *)method arguments:(NSDictionary *)arguments completion:(TowerChromiumEvalBlock)completion {
    [self send:method from:[NSSet setWithArray:@[@"Network.getAllCookies", @"Network.setCookies"]] arguments:arguments completion:completion];
}

- (void)saveLogins:(void (^)(void))completion {
    CefRefPtr<CefCookieManager> logins = _browser ? _browser->GetHost()->GetRequestContext()->GetCookieManager(nullptr) : nullptr;
    if (!logins || !logins->FlushStore(new Saved(completion))) completion();
}

- (void)send:(NSString *)method from:(NSSet<NSString *> *)allowed arguments:(NSDictionary *)arguments completion:(TowerChromiumEvalBlock)completion {
    if (!_browser || ![allowed containsObject:method]) {
        completion(nil, @"当前标签不可用");
        return;
    }
    NSData *json = [NSJSONSerialization dataWithJSONObject:arguments options:0 error:nil];
    auto params = CefParseJSON(json.bytes, json.length, JSON_PARSER_RFC);
    int identifier = params ? _browser->GetHost()->ExecuteDevToolsMethod(0, method.UTF8String, params->GetDictionary()) : 0;
    if (!identifier) { completion(nil, @"页面操作未提交"); return; }
    {
        std::lock_guard<std::mutex> guard(_evaluationLock);
        _agentCommands[identifier] = [completion copy];
    }
    // 页面卡死、弹窗开着时内核一直不回：到时按失败了结，并从表里拿掉，迟到的回包找不到人就作废。
    __weak TowerChromiumView *weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [weakSelf expireAgentCommand:identifier];
    });
}

- (void)expireAgentCommand:(int)identifier {
    TowerChromiumEvalBlock late = nil;
    {
        std::lock_guard<std::mutex> guard(_evaluationLock);
        auto found = _agentCommands.find(identifier);
        if (found == _agentCommands.end()) return;
        late = found->second;
        _agentCommands.erase(found);
    }
    late(nil, @"页面没有响应");
}

/// 由 Evaluator 在 UI 线程回调：解出 value / 异常，再交回调用方。
- (void)deliverEvaluation:(int)messageID result:(NSDictionary *)result {
    TowerChromiumEvalBlock completion = nil;
    TowerChromiumEvalBlock agent = nil;
    {
        std::lock_guard<std::mutex> guard(_evaluationLock);
        auto command = _agentCommands.find(messageID);
        if (command != _agentCommands.end()) {
            agent = command->second;
            _agentCommands.erase(command);
        }
        auto found = _pendingEvaluations.find(messageID);
        if (found != _pendingEvaluations.end()) {
            completion = found->second;
            _pendingEvaluations.erase(found);
        }
    }
    if (agent) {
        if (![result[@"success"] boolValue] || result[@"exceptionDetails"]) agent(nil, @"页面操作失败");
        else agent(result, nil);
        return;
    }
    if (!completion) return;
    NSDictionary *exception = result[@"exceptionDetails"];
    if (exception) {
        NSString *text = exception[@"text"] ?: @"脚本抛错";
        NSDictionary *detail = exception[@"exception"];
        if ([detail isKindOfClass:NSDictionary.class] && [detail[@"description"] isKindOfClass:NSString.class]) {
            text = detail[@"description"];
        }
        completion(nil, text);
        return;
    }
    NSDictionary *value = result[@"result"];
    completion(value[@"value"], nil);
}

/// 页内查找：CEF 没有现成 API，用页内 window.find 实现。
/// 它自带选区高亮；不传 wrapAround 时到边界返回 false，这里补一次「清选区再从头找」，
/// 与 WebKit 的 WKFindConfiguration.wraps = true 行为对齐。
/// 同一查询继续查找时保留当前选区，window.find 会从选区往下找。
- (void)find:(NSString *)query backwards:(BOOL)backwards continuing:(BOOL)continuing
  completion:(TowerChromiumFindBlock)completion {
    if (!_browser || query.length == 0) {
        if (completion) completion(NO);
        return;
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:@[query] options:0 error:nil];
    NSString *args = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    NSString *reset = continuing ? @"" : @"var s=window.getSelection;if(s){s().removeAllRanges()}";
    // 环绕要从正确的一端重新开始：正向回文首，反向必须回文末，否则清完选区光标在
    // 文首、反向再找必然不命中，等于「到顶就报没找到」。
    NSString *expression = [NSString stringWithFormat:
        @"(function(){var q=%@[0];var back=%@;%@"
         "if(!window.find){return false}"
         "if(window.find(q,false,back,false,false,false,false)){return true}"
         "var s=window.getSelection;if(s){s().removeAllRanges()}"
         // collapse 的入参是「折叠到起点」：正向环绕要回文首（YES），反向回文末（NO）。
         "var r=document.createRange();r.selectNodeContents(document.body);r.collapse(!back);"
         "s().addRange(r);"
         "return window.find(q,false,back,false,false,false,false)})()",
        args, backwards ? @"true" : @"false", reset];
    [self evaluateJavaScript:expression completion:^(id value, NSString *error) {
        if (completion) completion(error == nil && [value boolValue]);
    }];
}

- (void)closePage {
    _closeRequested = YES;
    _pendingURL = nil;
    // 只发起关闭：视图和引用留到 OnBeforeClose，CEF 关闭是异步的。
    if (_browser) _browser->GetHost()->CloseBrowser(true);
}

- (BOOL)takesOverClosing { return _closeRequested || self.closedByPage != nil; }

/// 网页已经可以关了。宿主要关的：拆掉视图，内核随之销毁；网页自己要关的：告诉宿主去关这个标签。
- (void)finishClosing {
    if (!_closeRequested) { self.closedByPage(); return; }
    if (_browser) [(__bridge NSView *)_browser->GetHost()->GetWindowHandle() removeFromSuperview];
}

/// CEF 关闭完成后回调：这时才能安全拆子视图、丢最后一个引用。
- (void)browserClosed {
    if (!_browser) return;
    NSView *child = (__bridge NSView *)_browser->GetHost()->GetWindowHandle();
    [child removeFromSuperview];
    _browser = nullptr;
    std::map<int, TowerChromiumEvalBlock> orphans;
    {
        std::lock_guard<std::mutex> guard(_evaluationLock);
        orphans.swap(_pendingEvaluations);
        orphans.merge(_agentCommands);
    }
    for (auto &pending : orphans) pending.second(nil, @"页面已关闭");
}

- (void)dealloc {
    if (_browser) _browser->GetHost()->CloseBrowser(true);
    _browser = nullptr;
    std::lock_guard<std::mutex> guard(_evaluationLock);
    _pendingEvaluations.clear();
}
@end
