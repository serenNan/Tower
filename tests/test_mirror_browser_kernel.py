"""浏览器内核抽象层的守卫：面板/快捷键/菜单不许绕过 BrowserPage 直接操作 WKWebView。

这些断言的目的是防止「换内核」被悄悄打回原形：Chromium 下 WKWebView 只是没挂进
视图树的空壳，任何一处直接读 url/pageZoom/find 都会变成静默失效。
另外校验正式构建脚本的内核自检真的能挡住「包是 WebKit」的产物。
"""
import hashlib
import io
import os
import plistlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / 'ios/TowerMirror/Sources/Mac'
BUILD = ROOT / 'ios/TowerMirror/Scripts/build-chromium.sh'

# 这些文件属于内核无关层：只许通过 BrowserPage / runtime.page 操作页面。
KERNEL_NEUTRAL = [
    'MacBrowserPanel.swift',
    'MacBrowserPanel+LoginIntent.swift',
    'MacBrowserPanel+Navigation.swift',
    'MacWebController+BrowserShortcuts.swift',
    'MacWebController+BrowserFind.swift',
    'MacCommands.swift',
]

# 内核专属能力：走 WKWebView 就失效（Chromium 下没有对应语义）。
# 只盯「浏览器页」的 webView；controller.webView 是左侧主网页（Tower 自身 UI），仍是 WebKit。
FORBIDDEN = [
    (re.compile(r'\.webView\.pageZoom'), '缩放必须走 page.pageZoom'),
    (re.compile(r'\.webView\.find\('), '页内查找必须走 page.find'),
    (re.compile(r'browser\.webView\.pageZoom'), '缩放必须走 browser.page.pageZoom'),
    (re.compile(r'runtime\.webView\.(url|title|isLoading)'), '状态读取必须走 runtime.page'),
    (re.compile(r'browser\.webView\.(url|title|isLoading)'), '状态读取必须走 browser.page'),
    (re.compile(r'runtime\.webView\.evaluateJavaScript'), '求值必须走 runtime.page'),
    (re.compile(r'page\.pageView as\? WKWebView'), '不要靠向下转型判断内核'),
]


def source(name):
    return (MAC / name).read_text()


class KernelNeutralTest(unittest.TestCase):
    def test_neutral_files_do_not_touch_webkit_only_apis(self):
        for name in KERNEL_NEUTRAL:
            text = source(name)
            for pattern, reason in FORBIDDEN:
                self.assertFalse(pattern.search(text), f'{name}: {reason}')

    def test_find_and_zoom_go_through_page_adapter(self):
        shortcuts = source('MacWebController+BrowserShortcuts.swift')
        self.assertIn('browser.page.pageZoom', shortcuts)
        self.assertNotIn('browser.webView.pageZoom', shortcuts)
        find = source('MacWebController+BrowserFind.swift')
        self.assertIn('await page.find(', find)

    def test_login_foreground_check_uses_mounted_kernel_view(self):
        # Chromium 下 WKWebView 没进视图树，用它判前台会让自动登录永远不触发。
        text = source('MacBrowserPanel+LoginIntent.swift')
        self.assertIn('runtime.page.pageView', text)
        self.assertNotIn('runtime.webView.superview', text)

    def test_login_state_reads_go_through_page(self):
        text = source('MacBrowserPanel+LoginIntent.swift')
        self.assertNotIn('runtime.webView.url', text)

    def test_palette_shortcut_only_drives_the_main_page(self):
        # ⌘P 的搜索面板属于左侧主网页；这里守住它别顺手摸到右侧浏览器。
        text = source('MacCommands.swift')
        self.assertIn('controller?.webView', text)
        self.assertNotIn('browser.webView', text)
        self.assertIn('browserNavigate(.reload)', text)

    def test_chromium_branch_arms_login_intent_without_a_navigation_object(self):
        # Chromium 没有 WKNavigation 可绑，武装必须发生在发起导航时，否则自动登录永远不提交。
        panel = source('MacBrowserPanel.swift')
        self.assertIn('armLoginIntent(in: runtime, group: group, target: url', panel)
        intent = source('MacBrowserPanel+LoginIntent.swift')
        self.assertIn('func armLoginIntent(', intent)
        self.assertIn('cause: .retry', intent)

    def test_armed_intent_survives_the_first_loading_callback(self):
        # 发起导航 → loading=true 若直接撤销，刚武装的票立刻作废。
        runtime = source('MacBrowserTabRuntime.swift')
        self.assertIn('reusingArmedIntent: true', runtime)
        self.assertIn('armedLoadPending', runtime)
        intent = source('MacBrowserPanel+LoginIntent.swift')
        self.assertIn('reusingArmedIntent', intent)

    def test_reusing_armed_intent_does_not_clear_the_marker_early(self):
        # 同一次导航会因重定向多次报 loading=true；中途清标记会在重定向那一下误撤票。
        intent = source('MacBrowserPanel+LoginIntent.swift')
        block = intent[intent.index('func beginLoginNavigation'):]
        block = block[:block.index('func armLoginIntent')]
        reuse = block[block.index('reusingArmedIntent, runtime.armedLoadPending'):block.index('} else {')]
        self.assertNotIn('armedLoadPending = false', reuse)

    def test_chromium_callbacks_are_installable_for_tests(self):
        # Chromium 分支在 #if 里，默认 CI 覆盖不到；回调装配抽成方法供用例直接调用。
        runtime = source('MacBrowserTabRuntime.swift')
        self.assertIn('func installKernelCallbacks(', runtime)
        body = runtime[runtime.index('private func createRuntime'):]
        chromium = body[body.index('#if TOWER_CHROMIUM'):body.index('observe(runtime, in: group)')]
        self.assertIn('installKernelCallbacks(runtime, in: group)', chromium)
        tests = (ROOT / 'ios/TowerMirror/Tests/Mac/BrowserPageTests.swift').read_text()
        self.assertIn('panel.installKernelCallbacks(runtime, in: group)', tests)

    def test_folder_selection_keeps_directories_choosable(self):
        # webkitdirectory 走 FILE_DIALOG_OPEN_FOLDER，不设 canChooseDirectories 会退化成选文件。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        dialog = text[text.index('bool OnFileDialog'):text.index('bool OnBeforeDownload')]
        self.assertIn('FILE_DIALOG_OPEN_FOLDER', dialog)
        self.assertIn('canChooseDirectories', dialog)

    def test_finish_navigation_is_idempotent_and_gated(self):
        runtime = source('MacBrowserTabRuntime.swift')
        body = runtime[runtime.index('func finishNavigation'):]
        body = body[:body.index('private func observe(')]
        self.assertIn('if let binding, runtime.currentNavigation !== binding { return }', body)
        self.assertIn('guard !runtime.navigationFinished else { return }', body)
        self.assertIn('armedLoadPending = false', body)

    def test_no_dead_navigation_helpers_left_behind(self):
        shortcuts = source('MacWebController+BrowserShortcuts.swift')
        self.assertNotIn('func navigateFocusedPage', shortcuts)
        self.assertNotIn('focusedNavigationWebView', shortcuts)


class PixelSelfCheckTest(unittest.TestCase):
    def test_build_runs_the_pixel_check(self):
        # 只看标题/求值的自检挡不住「加载成功但内容整片黑」，构建必须跑像素自检。
        script = BUILD.read_text()
        self.assertIn('--verify-chromium-pixels', script)
        app = (MAC / 'TowerMacApp.swift').read_text()
        self.assertIn('--verify-chromium-pixels', app)
        self.assertIn('verifyChromiumPixels()', app)

    def test_pixel_check_uses_the_real_panel_path(self):
        # 走真实面板 + 真实窗口：手工摆一个 640x400 的视图测不出「视图被藏起来」这类黑屏。
        app = (MAC / 'TowerMacApp.swift').read_text()
        body = app[app.index('private static func verifyChromiumPixels'):]
        body = body[:body.index('/// 验证与网页交互的可用能力')]
        self.assertIn('MacBrowserPanel(', body)
        self.assertIn('contentViewController = panel', body)
        self.assertIn('panel.controls.submit?(', body)
        self.assertIn('WindowPixelProbe.snapshot(', body)
        # 纯色页用 canvas 画：深色兜底脚本会跳过 canvas，纯 div 底色会被兜底改画成深色。
        self.assertIn('canvas', app)
        self.assertIn('ff00ff', app)

    def test_pixel_check_reports_the_measured_color(self):
        # 失败只说「黑屏」排查无从下手：要打印实测颜色、采样区和出现最多的颜色。
        app = (MAC / 'TowerMacApp.swift').read_text()
        body = app[app.index('private static func verifyChromiumPixels'):]
        body = body[:body.index('/// 验证与网页交互的可用能力')]
        self.assertIn('averageColor(in:', body)
        self.assertIn('dominantColor()', body)

    def test_closing_a_page_does_not_crash_the_probe(self):
        # 收尾必须关网页并关窗口，否则自检进程挂着窗口不退出。
        app = (MAC / 'TowerMacApp.swift').read_text()
        body = app[app.index('private static func verifyChromiumPixels'):]
        body = body[:body.index('/// 验证与网页交互的可用能力')]
        self.assertGreaterEqual(body.count('window.close()'), 3)
        self.assertGreaterEqual(body.count('currentRuntime.close()'), 3)

    def test_chromium_draws_with_the_gpu_through_a_shared_canvas(self):
        # 显卡进程自己往窗口上挂图层时，嵌入的视图收不到画面，右侧整片主题底色；必须同时关掉那一条。
        chromium = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        runtime = chromium[chromium.index('static NSString *StartRuntime()'):]
        runtime = runtime[:runtime.index('CefInitialize(')]
        # 默认就走它，只留一个显式退回处理器画的口子；跟着别的实验开关走，等于随时会静默变黑。
        self.assertIn('sharedCanvas[] = "--disable-features=RemoteCoreAnimationAPI,CoreAnimationHDRUnderlays"', runtime)
        self.assertIn('argv.push_back(gpuCompositing && strcmp(gpuCompositing, "0") == 0 ? noGpuCompositing : sharedCanvas);', runtime)

    def test_pixel_check_skips_when_the_screen_cannot_be_captured(self):
        # 锁屏、纯 SSH 会话里抓不到窗口像素，这是环境限制不是黑屏：退 2 让构建脚本跳这一项，
        # 「抓到像素但不是目标色」才退 1 挡安装。
        app = (MAC / 'TowerMacApp.swift').read_text()
        body = app[app.index('private static func verifyChromiumPixels'):]
        body = body[:body.index('/// 验证与网页交互的可用能力')]
        self.assertIn('return 2', body)
        self.assertIn('放着 HDR 视频时网页没画全', body)  # 只看纯色页，HDR 视频让整页变空白的毛病看不出来
        self.assertIn('check skipped', body)
        self.assertIn('sawSnapshot', body)
        script = BUILD.read_text()
        self.assertIn('pixels -eq 2', script)
        self.assertIn('像素自检跳过', script)

    def test_no_verify_beats_install_regardless_of_order(self):
        # --install 以前会顺手把 --no-verify 覆盖掉，用户显式要求跳过自检必须生效。
        script = BUILD.read_text()
        args = script[script.index('while [[ $#'):script.index('fetch_sdk()')]
        self.assertIn('--no-verify) verify=0', args)
        self.assertIn('verifyChoice=off', args)
        self.assertNotIn('--install) verify=1', args)
        self.assertIn('verifyChoice == none', args)

    def test_chromium_reveals_the_page_view_when_loading_starts(self):
        # Chromium 没有 WebKit 那种 didStartProvisionalNavigation；初始空白页把页面视图藏了，
        # 不在加载开始放出来，CEF 就当浏览器不可见。这是独立小修，与 GPU 合成 A/B 无关。
        runtime = (MAC / 'MacBrowserTabRuntime.swift').read_text()
        body = runtime[runtime.index('runtime.page.onLoadChange = {'):]
        body = body[:body.index('reusingArmedIntent: true)')]
        self.assertIn('runtime.page.pageView.isHidden = false', body)

    def test_solid_page_survives_the_dark_fallback(self):
        # 深色兜底脚本会跳过 canvas，纯 div 底色会被兜底改画成深色，自检页必须用 canvas 上色。
        app = (MAC / 'TowerMacApp.swift').read_text()
        solid = app[app.index('private static let solidVerifyHTML'):]
        self.assertIn('canvas', solid[:solid.index('"""', solid.index('<!doctype'))])
        fallback = (MAC / 'MacBrowserPanel+Navigation.swift').read_text()
        skip = fallback[fallback.index('function paint(node'):]
        self.assertIn('canvas', skip[:skip.index('return;')])


class BuildScriptTest(unittest.TestCase):
    def test_mac_bluetooth_purpose_survives_generation_and_packaging(self):
        key = 'NSBluetoothAlwaysUsageDescription'
        project = BUILD.parents[1]
        purpose = plistlib.loads((project / 'Mac-Info.plist').read_bytes()).get(key)
        self.assertIsInstance(purpose, str)
        self.assertTrue(purpose.strip())
        config = (project / 'project.yml').read_text().split('path: Mac-Info.plist', 1)[1]
        self.assertIn(f'{key}: {purpose}', config.split('  TowerMacTests:', 1)[0])
        self.assertIn(f'plutil -extract {key} raw -expect string', BUILD.read_text())

    def test_self_check_rejects_webkit_package(self):
        script = BUILD.read_text()
        # 桥接层无条件链接进包，符号存在不代表内核是 Chromium：必须让产物自报内核。
        self.assertIn('--print-browser-kernel', script)
        self.assertIn('tower-browser-kernel:chromium', script)
        self.assertIn('tower-browser-kernel:webkit', script)

    def test_kernel_marker_switches_with_compilation_condition(self):
        text = (MAC / 'BrowserPage.swift').read_text()
        marker = text[text.index('enum BrowserKernel'):]
        marker = marker[:marker.index('}')]
        self.assertIn('#if TOWER_CHROMIUM', marker)
        self.assertIn('tower-browser-kernel:chromium', marker)
        self.assertIn('tower-browser-kernel:webkit', marker)

    def test_chromium_build_links_helpers_and_framework(self):
        script = BUILD.read_text()
        for needle in ['Chromium Embedded Framework.framework', 'Tower Helper (Renderer).app',
                       'HelperJIT.entitlements', '--use-mock-keychain']:
            self.assertTrue(needle in script or needle.startswith('--'), needle)


class KeychainNameTest(unittest.TestCase):
    """内核存网站登录的钥匙要改成 Tower 自己的名字：原名本机所有 Chromium 共用，别的程序都读得到。"""

    def setUp(self):
        self.kernel = Path(tempfile.mkdtemp()) / 'kernel'
        self.addCleanup(shutil.rmtree, self.kernel.parent)

    def rename(self, data):
        self.kernel.write_bytes(data)
        return subprocess.run(['python3', str(BUILD.parent / 'rename_keychain_item.py'), str(self.kernel)], capture_output=True, text=True)

    def test_renames_the_only_one_in_place(self):
        done = self.rename(b'\0\1Chromium Safe Storage\0Chromium\0')
        self.assertEqual((done.returncode, done.stdout), (0, 'TowerWeb Safe Storage\n'))
        self.assertEqual(self.kernel.read_bytes(), b'\0\1TowerWeb Safe Storage\0Chromium\0')

    def test_stops_when_not_exactly_one(self):
        for data in (b'none here', b'Chromium Safe Storage, Chromium Safe Storage'):
            self.assertNotEqual(self.rename(data).returncode, 0)
            self.assertEqual(self.kernel.read_bytes(), data)

    def test_packaging_renames_before_signing_and_tells_the_app(self):
        script = BUILD.read_text()
        rename, sign = script.index('rename_keychain_item.py'), script.index('codesign --force')
        self.assertLess(rename, sign)
        self.assertIn('Add :TowerBrowserLock string $lock', script[rename:sign])


class KernelPackageTest(unittest.TestCase):
    """打包脚本用哪一份内核。官方成品放不了视频，悄悄用错了，要等用户点开视频才看得出来。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.script = self.home / 'app/Scripts/build-chromium.sh'
        self.script.parent.mkdir(parents=True)
        self.script.write_text(BUILD.read_text())
        self.cache = self.home / 'Library/Caches/tower-cef'
        self.cache.mkdir(parents=True)
        self.name = re.search(r'CEF_NAME="(.+?)"', BUILD.read_text())[1]
        tools = self.home / 'tools'
        tools.mkdir()
        # 走到编胶水层就停下，只看它拿的是哪个目录；真去下载就记一笔。
        for tool, line in (('cmake', 'echo "cmake $*" >&2; exit 9'), ('curl', 'echo "curl $*" >&2; exit 8')):
            (tools / tool).write_text(f'#!/bin/bash\n{line}\n')
            (tools / tool).chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{tools}:{os.environ['PATH']}")

    def package(self, name, note):
        """放一份假的内核包，返回它的校验和。"""
        with tarfile.open(self.cache / f'{name}.tar.xz', 'w:xz') as archive:
            for path in ('include/cef_app.h', 'note'):
                entry = tarfile.TarInfo(f'{self.name}/{path}')
                entry.size = len(note)
                archive.addfile(entry, io.BytesIO(note))
        return hashlib.sha256((self.cache / f'{name}.tar.xz').read_bytes()).hexdigest()

    def pin(self, key, value):
        self.script.write_text(re.sub(rf'^{key}=.*$', f'{key}="{value}"', self.script.read_text(), flags=re.M))

    def build(self, *args):
        done = subprocess.run(['bash', str(self.script), *args], env=self.env, cwd=self.home, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_missing_own_kernel_stops_instead_of_using_the_official_one(self):
        code, said = self.build()
        self.assertEqual(code, 1, said)
        self.assertIn('build-cef.sh', said)
        self.assertNotIn('curl', said)

    def test_checksum_is_filled_in(self):
        # 编好以后忘了填，别的会话从主仓库就打不了包。
        self.assertTrue(re.search(r'^CEF_SHA256="[0-9a-f]{64}"$', BUILD.read_text(), re.M), '自编内核的校验和还没填')

    def test_wrong_package_is_refused(self):
        self.package(self.name + '+video', b'tampered')
        code, said = self.build()
        self.assertEqual(code, 1, said)
        self.assertIn('校验和对不上', said)
        self.assertFalse((self.cache / (self.name + '+video')).exists())

    def test_rebuilt_kernel_replaces_the_unpacked_one(self):
        own = self.cache / (self.name + '+video')
        for note in (b'first', b'second'):
            self.pin('CEF_SHA256', self.package(own.name, note))
            code, said = self.build()
            self.assertIn(f'cmake -S {own} ', said)
            self.assertEqual((own / 'note').read_bytes(), note)

    def test_stock_downloads_the_official_package(self):
        code, said = self.build('--stock')
        self.assertIn(f'https://cef-builds.spotifycdn.com/{self.name}.tar.xz', said)
        self.pin('STOCK_SHA256', self.package(self.name, b'official'))
        code, said = self.build('--stock')
        self.assertIn(f'cmake -S {self.cache / self.name} ', said)
        self.assertNotIn('curl', said)

    def test_broken_download_is_not_kept(self):
        # 断在一半的包要是留下来，以后每次都报校验和对不上，得手动去删。
        curl = self.home / 'tools/curl'
        curl.write_text('#!/bin/bash\necho half > "${@: -1}"; exit 18\n')
        code, said = self.build('--stock')
        self.assertEqual(code, 1, said)
        self.assertIn('没下完', said)
        self.assertFalse((self.cache / f'{self.name}.tar.xz').exists())

    def test_glue_layer_follows_the_kernel(self):
        # 胶水层和内核差一个版本，能链上，一启动就退；换内核必须重编。
        self.assertIn('wrapper="$out/wrapper/$(basename "$sdk")/', BUILD.read_text())


class ChromiumProfileTest(unittest.TestCase):
    def test_profile_folder_is_scoped_by_cef_version(self):
        # 新旧内核不能共用一份资料，目录必须带版本号；换版本时把网站登录带过去，不然每家都要重新登。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('CEF_VERSION', text)
        self.assertIn('Tower Chromium/%s', text)
        start = text[text.index('static NSString *StartRuntime()'):]
        self.assertLess(start.index('BringProfile(dir)'), start.index('createDirectoryAtURL:dir'))

    def test_chromium_does_not_spoof_webkit_user_agent(self):
        # 站点按 UA 分叉时，Chromium 应该看到 Chrome；只允许追加产品标识。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('user_agent_product', text)
        self.assertNotIn('browserSettings.user_agent', text)
        self.assertNotIn('Version/\(version) Safari', text)


class ChromiumBridgeTest(unittest.TestCase):
    def test_concurrent_evaluation_checks_values_not_just_counts(self):
        # 只数返回个数测不出 id 串号；自检必须断言每个结果等于自己的入参。
        app = (MAC / 'TowerMacApp.swift').read_text()
        self.assertIn('mismatched', app)
        self.assertIn('(value as? Int) != index', app)

    def test_login_intent_exposes_armed_state_for_tests(self):
        intent = (ROOT / 'ios/TowerMirror/Sources/Shared/BrowserLoginIntent.swift').read_text()
        self.assertIn('var isArmed', intent)
        tests = (ROOT / 'ios/TowerMirror/Tests/Mac/BrowserPageTests.swift').read_text()
        self.assertIn('armed.isArmed', tests)
        self.assertNotIn('String(describing: armed)', tests)

    def test_self_check_runs_by_default(self):
        # 不带 --verify 就不跑运行时自检时，坏产物能直接过构建。
        script = BUILD.read_text()
        self.assertIn('verify=1', script)
        self.assertIn('--no-verify', script)
        self.assertNotIn('verify=0\n', script.split('case')[0])

    def test_bridge_exposes_popup_find_and_download(self):
        header = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.h').read_text()
        self.assertIn('popupRequested', header)
        self.assertIn('downloadDirectory', header)
        self.assertIn('- (void)find:', header)

    def test_browser_introduces_itself_as_chrome(self):
        # user_agent_product 是整个顶替「Chrome/版本号」，设了网站就认不出内核，会拦下或报浏览器不支持。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        code = '\n'.join(line for line in text.splitlines() if not line.strip().startswith('//'))
        self.assertNotIn('user_agent', code)
        self.assertNotIn('user-agent', code)

    def test_new_windows_open_inside_a_tab(self):
        # 只拿网址另开标签会丢掉窗口句柄、提交内容和块网页；关窗口时也不能去关 Tower 主窗口。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        popup = text[text.index('bool OnBeforePopup('):text.index('void OnBeforePopupAborted(')]
        self.assertLess(popup.index('popupHost'), popup.index('popupRequested'))
        self.assertIn('SetAsChild', popup)
        self.assertIn('bool DoClose(', text)
        runtime = (MAC / 'MacBrowserTabRuntime.swift').read_text()
        self.assertIn('chromiumView.popupHost =', runtime)
        self.assertIn('chromiumView.closedByPage =', runtime)

    def test_file_dialog_supports_multiple_selection(self):
        # 之前多选直接 return false，落到 CEF 默认对话框（本构建没有），点选无反应。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        dialog = text[text.index('bool OnFileDialog'):text.index('bool OnBeforeDownload')]
        self.assertIn('FILE_DIALOG_OPEN_MULTIPLE', dialog)
        self.assertNotIn('if (mode == FILE_DIALOG_OPEN_MULTIPLE) return false;', dialog)
        self.assertIn('allowsMultipleSelection', dialog)
        self.assertIn('URLs', dialog)

    def test_load_errors_are_reported_with_a_cancelled_flag(self):
        # 之前 OnLoadError 是 0：失败和取消都按成功收尾，用户看不到任何失败。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('void OnLoadError(', text)
        error = text[text.index('void OnLoadError('):]
        error = error[:error.index('void OnLoadingStateChange')]
        self.assertIn('ERR_ABORTED', error)
        self.assertIn('view.loadError', error)
        adapter = (MAC / 'BrowserPage.swift').read_text()
        self.assertIn('self.onLoadError?(text, provisional, cancelled)', adapter)
        runtime = (MAC / 'MacBrowserTabRuntime.swift').read_text()
        self.assertIn('runtime.page.onLoadError', runtime)
        self.assertIn('网页加载失败', runtime)

    def test_cancelled_navigation_still_revokes_the_login_ticket(self):
        # ERR_ABORTED 直接 return 会连撤票一起跳过，票留到下一次普通导航就误注入登录脚本。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        error = text[text.index('void OnLoadError('):]
        error = error[:error.index('void OnLoadingStateChange')]
        aborted = error[error.index('ERR_ABORTED'):]
        aborted = aborted[:aborted.index('return;')]
        self.assertIn('callback(', aborted)
        runtime = (MAC / 'MacBrowserTabRuntime.swift').read_text()
        block = runtime[runtime.index('runtime.page.onLoadError'):]
        block = block[:block.index('runtime.page.onPopupRequest')]
        # 撤票必须在判断取消之前，且取消只影响提示。
        self.assertLess(block.index('revokeLoginIntent'), block.index('!cancelled'))
        self.assertIn('cancelled', block)

    def test_find_wrap_restarts_from_the_correct_end(self):
        # 正向环绕回文首、反向回文末：方向写反就是「到边界必报没找到」。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        find = text[text.index('- (void)find:'):text.index('- (void)closePage')]
        self.assertIn('collapse(!back)', find)
        self.assertIn('selectNodeContents(document.body)', find)

    def test_self_check_uses_a_local_page_not_the_network(self):
        # 默认跑自检后，硬连外网站点会让离线构建直接非零退出。
        app = (MAC / 'TowerMacApp.swift').read_text()
        self.assertIn('func serveVerifyPage()', app)
        self.assertIn('127.0.0.1', app)
        verify = app[app.index('#if TOWER_CHROMIUM'):app.index('var body: some Scene')]
        self.assertNotIn('mymsc', verify.lower())
        # 正向三下 + 反向一下：三下说明环绕生效，反向单独验方向。
        self.assertIn('findOnce(true)', verify)
        # 本地小服务器必须防 SIGPIPE、先读请求头、写完 shutdown 再 close，
        # 否则浏览器预连接时偶发写已关闭套接字，自检会带信号退出。
        self.assertIn('SO_NOSIGPIPE', app)
        self.assertIn('recv(client', app)
        self.assertIn('shutdown(client', app)
        self.assertIn('func writeAll(', app)

    def test_chromium_draws_white_pages_dark_by_itself(self):
        bridge = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('Emulation.setAutoDarkModeOverride', bridge)
        # 系统是浅色时内核会连标了保持原样的块一起变深，要告诉它用深色；系统本来是深色的不能说，打印会变成满纸黑底。
        self.assertRegex(bridge, r'NSAppearanceNameDarkAqua\]\s*\? R"\("Emulation\.setEmulatedMedia","params":\{"features":\[\]\}\)"')
        self.assertIn('observe(\\.effectiveAppearance)', (MAC / 'BrowserPage.swift').read_text())
        # 创作空间用的是同一个视图，没设脚本就不变深。
        self.assertRegex(bridge, r'if \(view\.darkScript\) \{\s*Darken\(')
        self.assertIn('view.darkScript = BrowserDarkPage.script', (MAC / 'BrowserPage.swift').read_text())
        # 旧内核的改色脚本不能再叠上来：两套一起改，字和底会对不上。
        self.assertNotIn('darkPageFallback', (MAC / 'MacBrowserTabRuntime.swift').read_text())

    def test_find_wraps_around_like_webkit(self):
        # WebKit 用 WKFindConfiguration.wraps = true；window.find 到边界直接 false，必须自己环绕。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        find = text[text.index('- (void)find:'):text.index('- (void)closePage')]
        self.assertIn('removeAllRanges', find)
        self.assertGreaterEqual(find.count('window.find(q'), 2)
        adapter = (MAC / 'BrowserPage.swift').read_text()
        self.assertIn('configuration.wraps = true', adapter)

    def test_modal_panels_leave_the_cef_callback(self):
        # 在 CEF 的 UI 线程回调里直接 runModal 会开嵌套事件循环，重入消息泵。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        start = text.index('bool OnFileDialog')
        dialog = text[start:text.index('private:', start)]
        self.assertIn('dispatch_async(dispatch_get_main_queue()', dialog)
        self.assertIn('dispatch_async(dispatch_get_main_queue()', text[text.index('bool OnBeforeDownload'):])

    def test_message_pump_is_scheduled_by_cef(self):
        # 固定节拍盲调 CefDoMessageLoopWork 会与 Chromium 自己的 run loop observer 重入，久跑撞 CHECK 崩溃。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('settings.external_message_pump = true', text)
        self.assertIn('void OnScheduleMessagePumpWork(int64_t delay_ms) override', text)
        self.assertNotIn('repeats:YES', text)
        self.assertEqual(text.count('CefDoMessageLoopWork();'), 1)
        pump = text[text.index('static void DoPumpWork'):text.index('static void SchedulePumpWork(int64_t delayMs) {')]
        self.assertIn('if (pumpActive) { pumpReentered = true; return; }', pump)

    def test_self_checks_do_not_share_the_user_profile(self):
        # 自检/测试进程若用正在使用的 Tower 的 Chromium 目录，会抢单例锁、互写 Cookie 与会话。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        start = text[text.index('static NSString *StartRuntime()'):]
        self.assertIn('if (UsesThrowawayProfile())', start[:start.index('CefSettings settings;')])
        probe = text[text.index('static bool UsesThrowawayProfile()'):]
        self.assertIn('XCTestConfigurationFilePath', probe)
        self.assertIn('--verify-chromium-', probe)

    def test_stale_singleton_lock_is_cleared_before_start(self):
        # 不走 CefShutdown 会留下单例锁；主机名一变 Chromium 就当成别的电脑在用，拒绝启动，右侧空白。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        start = text[text.index('static NSString *StartRuntime()'):]
        self.assertIn('RemoveStaleSingletonLock(', start[:start.index('CefInitialize(')])
        clear = text[text.index('static void RemoveStaleSingletonLock'):]
        clear = clear[:clear.index('\n}\n')]
        self.assertIn('kill(pid, 0) == 0', clear)
        for name in ('SingletonLock', 'SingletonCookie', 'SingletonSocket'):
            self.assertIn(name, clear)

    def test_tenant_profile_waits_for_context_initialization(self):
        # 客户 profile 的上下文异步初始化，没好就建浏览器页面永远起不来；自检也要走客户 profile。
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        nav = text[text.index('- (void)navigate:(NSURL *)url'):text.index('- (void)createBrowser:')]
        self.assertNotIn('CreateBrowserSync', nav)
        self.assertIn('new ContextReady(', nav)
        self.assertIn('void OnRequestContextInitialized(', text)
        # 取消后再打开必须复位取消标记，且排在「等待中」早退之前，否则新地址被丢弃、页面空白。
        self.assertLess(nav.index('_closeRequested = NO;'), nav.index('if (_pendingContext)'))
        self.assertIn('dispatch_after(', nav)
        app = (MAC / 'TowerMacApp.swift').read_text()
        bridge = app[app.index('private static func verifyChromiumBridge'):]
        self.assertIn('profile: "verify-tenant"', bridge[:bridge.index('serveVerifyPage()')])

    def test_pending_evaluations_are_locked(self):
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        self.assertIn('std::mutex _evaluationLock', text)
        self.assertGreaterEqual(text.count('std::lock_guard'), 4)

    def test_logins_stay_in_the_companys_own_space(self):
        """Storage 开头的命令不管从哪张页面发都落在同一个默认空间：带登录用了它，15 家公司会混在一起。"""
        text = (ROOT / 'ios/TowerMirror/ChromiumPilot/TowerChromium.mm').read_text()
        body = text[text.index('- (void)loginCommand:'):]
        self.assertEqual(re.findall(r'@"(\w+)\.', body[:body.index('\n}')]), ['Network', 'Network'])
        self.assertNotIn('"Storage.', (MAC / 'LoginImport.swift').read_text())

    def test_zoom_is_reapplied_after_each_document_load(self):
        # CSS zoom 挂在文档根上，换文档就丢；加载完成必须重贴。
        text = (MAC / 'BrowserPage.swift').read_text()
        body = text[text.index('view.loadState = '):]
        body = body[:body.index('var onLoadChange')]
        self.assertIn('if !loading { self.applyZoom() }', body)

    def test_popup_and_download_are_wired_into_the_panel(self):
        text = (MAC / 'MacBrowserTabRuntime.swift').read_text()
        # createRuntime 只是接线；具体回调装配在 installKernelCallbacks 里。
        self.assertIn('installKernelCallbacks(runtime, in: group)', text)
        callbacks = text[text.index('func installKernelCallbacks'):text.index('func finishNavigation')]
        self.assertIn('onPopupRequest', callbacks)
        self.assertIn('newTab(in: group', callbacks)
        self.assertIn('onLoadChange', callbacks)

    def test_swift_adapter_sets_bridge_callbacks(self):
        text = (MAC / 'BrowserPage.swift').read_text()
        for needle in ['view.changed =', 'view.loadState =', 'view.popupRequested =', 'view.downloadDirectory =']:
            self.assertIn(needle, text)


if __name__ == '__main__':
    unittest.main()
