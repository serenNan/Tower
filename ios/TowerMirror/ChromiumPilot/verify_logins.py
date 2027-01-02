"""真内核验收「从 Chrome 带登录」和登录上锁：python3 .../verify_logins.py <隔离构建的 Tower.app>。
只用自建的假 Chrome、假登录、本机测试站；钥匙串里用单独的测试条目，测完由程序自己删；要弹框问用户的一律算失败。
"""
import contextlib
import hashlib
import http.server
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).resolve().parents[1] / 'Scripts')]
import verify_agent_input as base
from rename_keychain_item import NEW, rename

LOCK = 'TowerChk Safe Storage'
KEY = 'fake-chrome-key'
SPACES = {'甲公司': '00000000-0000-4000-8000-00000000000A', '乙公司': '00000000-0000-4000-8000-00000000000B'}
SOON, GONE = int(time.time()) + 30 * 86400, int(time.time()) - 60


def cookie(domain, name, value, **more):
    """一条网站登录，写法同内核命令；没给 expires 就是没写期限的。"""
    return dict(dict(name=name, value=value, domain=domain, path='/', secure=False, httpOnly=True, sameSite='Lax', sourceScheme='NonSecure', sourcePort=80), **more)


# 三种最容易带走样的：没期限又只给一个主机的、来源是加密网站却没标加密的、嵌在别的网站里另存的。
KINDS = [cookie('one.localhost', 'sid', 'a-session'),
         cookie('odd.localhost', 'sid', 'a-odd', expires=SOON, sourceScheme='Secure', sourcePort=443, sameSite='Strict', path='/in'),
         cookie('.frame.localhost', 'part', 'a-part', expires=SOON, secure=True, sameSite='None', sourceScheme='Secure', sourcePort=443,
                partitionKey=dict(topLevelSite='https://top.example', hasCrossSiteAncestor=True))]
CHROME = {'Default': KINDS + [
    cookie('.site.localhost', 'sid', 'a-新=1', expires=SOON), cookie('www.site.localhost', 'seen', 'a-www', expires=SOON, httpOnly=False),
    cookie('.mine.localhost', 'sid', 'a-old', expires=SOON),
    cookie('.cloud.localhost', 'sid', 'a-cloud', expires=SOON), cookie('.cloud.localhost', 'cf_clearance', 'a-bound', expires=SOON),
    cookie('.late.localhost', 'sid', 'a-late', expires=GONE),
    # 名字以 __Secure- 开头却没标加密的，内核不收：half 这个网站就带不全。
    cookie('.half.localhost', 'sid', 'a-half', expires=SOON), cookie('.half.localhost', '__Secure-id', 'a-refused', expires=SOON)],
    # 乙公司最后带；没写期限的那条，刚带好就退出 Tower 也不能丢。
    'Profile 1': [cookie('.site.localhost', 'sid', 'b-new', expires=SOON), cookie('two.localhost', 'sid', 'b-session')]}
# Tower 里原来就有的：site 该换成 Chrome 的、多出来的那条要清掉；mine 在 Tower 里登得更全，留着；own 只有 Tower 有；half 没带全，旧的不清。
TOWER = [cookie('.site.localhost', 'sid', 't-old', expires=SOON), cookie('.site.localhost', 'left', 't-left', expires=SOON, httpOnly=False),
         cookie('.mine.localhost', 'sid', 't-mine', expires=SOON), cookie('.mine.localhost', 'more', 't-more', expires=SOON),
         cookie('.own.localhost', 'sid', 't-own', expires=SOON), cookie('own.localhost', 'temp', 't-session'),
         cookie('.half.localhost', 'left', 't-half', expires=SOON, httpOnly=False)]
ASK = '请到设置里展开 Tower、打开「Google Chrome」，不然苹果系统不让读书签和登录|打开设置|不用'
KEPT = [row for row in TOWER if '.site.' not in row['domain']]
BROUGHT = {'甲公司': KEPT + [row for row in CHROME['Default'] if row['value'] not in ('a-old', 'a-bound', 'a-late', 'a-refused')], '乙公司': CHROME['Profile 1']}


class Site(http.server.BaseHTTPRequestHandler):
    """每个网址都回同一页，记下浏览器带来了哪些登录。"""
    seen = {}

    def log_message(self, *_):
        pass

    def do_GET(self):
        Site.seen[self.headers['Host'].split(':')[0]] = sorted((self.headers.get('Cookie') or '').encode('latin1').decode().split('; '))
        body = '<!doctype html><meta charset=utf-8><title>测试站</title><p>到了'.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def aes(data, password, *way):
    key = hashlib.pbkdf2_hmac('sha1', password.encode(), b'saltysalt', 1003, 16)
    return subprocess.run(['openssl', 'enc', '-aes-128-cbc', '-K', key.hex(), '-iv', (b' ' * 16).hex(), *way], input=data, capture_output=True)


def fake_chrome(folder):
    """照 Chrome 的格式存两个身份的登录和一份书签。"""
    for profile, rows in CHROME.items():
        (folder / profile).mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(folder / profile / 'Cookies')) as store, store:
            store.execute('CREATE TABLE cookies(host_key TEXT, name TEXT, value TEXT, encrypted_value BLOB, path TEXT, expires_utc INTEGER, has_expires INTEGER,'
                          ' is_secure INTEGER, is_httponly INTEGER, samesite INTEGER, top_frame_site_key TEXT, has_cross_site_ancestor INTEGER,'
                          ' source_scheme INTEGER, source_port INTEGER)')
            for row in rows:
                sealed = b'v10' + aes(hashlib.sha256(row['domain'].encode()).digest() + row['value'].encode(), KEY).stdout
                part = row.get('partitionKey', {})
                store.execute('INSERT INTO cookies VALUES (?,?,"",?,?,?,?,?,?,?,?,?,?,?)', (
                    row['domain'], row['name'], sealed, row['path'], (row['expires'] + 11644473600) * 1000000 if 'expires' in row else 0, 'expires' in row,
                    row['secure'], row['httpOnly'], ['None', 'Lax', 'Strict'].index(row['sameSite']), part.get('topLevelSite', ''),
                    part.get('hasCrossSiteAncestor', False), ['Unset', 'NonSecure', 'Secure'].index(row['sourceScheme']), row['sourcePort']))
    fake_bookmarks(folder, '客户系统', '运价')


def fake_bookmarks(folder, *names):
    rows = [dict(name=name, type='url', url='https://example.com/') for name in names]
    (folder / 'Default/Bookmarks').write_text(json.dumps(dict(roots=dict(bookmark_bar=dict(name='书签栏', children=rows)))))


def block(folder, on):
    """装成系统不让读 Chrome：看得到文件在不在，读不了内容。"""
    for file in (*folder.glob('chrome/*/Cookies'), folder / 'chrome/Default/Bookmarks'):
        file.chmod(0 if on else 0o600)


def stage(app, folder):
    """复制一份包，钥匙换成测试专用的名字再重新签名：用户真正在用的那把一下都不碰。"""
    copy = folder / 'Tower.app'
    subprocess.run(['cp', '-Rc', app.rstrip('/'), copy], check=True)
    kernel = copy / 'Contents/Frameworks/Chromium Embedded Framework.framework'
    rename(kernel / 'Chromium Embedded Framework', LOCK.encode(), NEW)
    plist = copy / 'Contents/Info.plist'
    info = plistlib.loads(plist.read_bytes())
    assert info['TowerBrowserLock'] == NEW.decode(), info.get('TowerBrowserLock')
    plist.write_bytes(plistlib.dumps(dict(info, TowerBrowserLock=LOCK)))
    names = subprocess.run(['security', 'find-identity', '-v', '-p', 'codesigning'], capture_output=True, text=True).stdout
    identity = os.environ.get('TOWER_CODESIGN_IDENTITY') or names.split('"')[1]
    for bundle in (kernel, copy):
        subprocess.run(['codesign', '--force', '--sign', identity, '--preserve-metadata=entitlements,flags', bundle], check=True, capture_output=True)
    return copy / 'Contents/MacOS/Tower'


class Tower:
    """起一次测试包；退出后资料留着，下一次接着用，等于用户重启了 Tower。"""

    def __init__(self, program, folder):
        self.program, self.folder = program, folder
        self.kept = base.PROFILES / f'tower-logins-check-{os.getpid()}'

    @contextlib.contextmanager
    def __call__(self, title, locked=True):
        def carry():  # exec 前后进程号不变，正好是它要用的目录
            if self.kept.exists():
                self.kept.rename(base.PROFILES / f'tower-chromium-check-{os.getpid()}')
        env = dict(os.environ, TMPDIR=f'{self.folder}/', TOWER_AGENT_PHASES=str(self.folder))
        env.pop('TOWER_CHROMIUM_REAL_KEYCHAIN', None)
        if locked:
            env['TOWER_CHROMIUM_REAL_KEYCHAIN'] = '1'
        log = self.folder / 'native.log'
        with open(log, 'wb') as output:
            process = subprocess.Popen([self.program, '--verify-chromium-agent-input'], env=env, stdout=output, stderr=subprocess.STDOUT, preexec_fn=carry)
        bench = base.Bench(self.folder, process, ['test:a'])
        try:
            bench.tell('known', panes=bench.sids)
            bench.tell('show', pane='test:a')
            bench.tell('panel', value=1)
            yield bench
            print(f'PASS {title}', flush=True)
        except BaseException:
            sys.stdout.write(log.read_text(errors='replace')[-3000:])
            raise
        finally:
            with contextlib.suppress(Exception):
                (self.folder / 'command').write_text('{"op":"quit"}')
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            with contextlib.suppress(FileNotFoundError):
                (base.PROFILES / f'tower-chromium-check-{process.pid}').rename(self.kept)

    def stores(self, name='Cookies'):
        """存着登录的库：每家公司一个。返回公司 → 每条登录的网站名和密文。"""
        found = {}
        for company, space in SPACES.items():
            for file in self.kept.glob(f'Tower Chromium/*/{space}/{name}'):
                with contextlib.closing(sqlite3.connect(f'file:{file}?mode=ro', uri=True)) as store:
                    found[company] = store.execute('SELECT host_key, encrypted_value FROM cookies').fetchall()
        return found


def common(rows):
    """锁着的还是用内核写死的口令吗：能用它解开的有几条。"""
    return sum(aes(sealed[3:], 'mock_password', '-d').stdout.startswith(hashlib.sha256(host.encode()).digest()) for host, sealed in rows)


def same(found, wanted):
    def plain(rows):
        return sorted(json.dumps(dict({key: value for key, value in row.items() if key != 'url'}, expires=round(row.get('expires', 0)),
                                      sameSite=row.get('sameSite')), ensure_ascii=False, sort_keys=True) for row in rows)
    found, wanted = plain(found), plain(wanted)
    assert found == wanted, '\n'.join(['对不上：'] + [f'  多了 {row}' for row in found if row not in wanted] + [f'  少了 {row}' for row in wanted if row not in found])


def shown(bench, words, where='notice', seconds=40):
    end, now = time.monotonic() + seconds, ''
    while time.monotonic() < end:
        now = bench.tell('state')[where]
        if words in now:
            return now
        time.sleep(.1)
    raise AssertionError(f'等不到「{words}」，现在是「{now}」')


def bring(bench):
    """点提示行里的「带过来…」，看清楚确认框写了什么，再确认。"""
    bench.tell('press', text='带过来…')
    words = bench.tell('press', text='带过来')['value']
    for word in ('2 家公司', '开机密码', '会话 AI', '换成 Chrome 里那份', '另一边也可能要重新登', 'Google'):
        assert word in words, (word, words)


def settled(bench):
    """等「没写期限的登录也留着」这条设置存进盘：内核十秒才存一次，电脑忙时更久。"""
    end = time.monotonic() + 40
    while time.monotonic() < end:
        for file in (base.PROFILES / f'tower-chromium-check-{bench.process.pid}').glob(f'Tower Chromium/*/{SPACES["甲公司"]}/Secure Preferences'):
            with contextlib.suppress(ValueError):
                if json.loads(file.read_text()).get('session', {}).get('restore_on_startup') == 1:
                    return
        time.sleep(.2)
    raise AssertionError('没写期限的登录也留着，这条设置一直没存下来')


def quiet(bench, seconds=2.5):
    """等一会儿也不冒出提示：等着看开关的那个一秒看一次。"""
    time.sleep(seconds)
    assert bench.tell('state')['notice'] == '', bench.tell('state')


def visit(bench, address, company):
    call = bench.session('test:a')
    base.good(call('company', text=company))
    base.good(call('navigate', url=address))
    call('release')


def check(tower, address):
    with tower('没上锁时：存得住登录，但不许往里带', locked=False) as bench:
        same(bench.tell('logins', text='甲公司', cookies=TOWER)['value'], TOWER)
        settled(bench)
        # 打开浏览器就会问一次；锁没上好要在要密码之前说，别让用户白输（这里没给钥匙，先要密码的话会说成点了拒绝）。
        assert shown(bench, '可以把') == '可以把 Chrome 里的登录带过来|带过来…|不用'
        bring(bench)
        assert shown(bench, '没带') == '没带：Tower 存登录的锁还没上好，重启 Tower 再试|重试|关闭'
        same(bench.tell('logins', text='甲公司')['value'], TOWER)
    rows = tower.stores()['甲公司']
    assert common(rows) == len(rows) == len(TOWER), ('没写期限的也该存下来', len(rows))

    with tower('第一次上锁：原来的登录都在，没弹框；带过来的各归各家') as bench:
        same(bench.tell('logins', text='甲公司')['value'], TOWER)
        # 用户点取消、点拒绝，都什么也不改。
        shown(bench, '可以把')
        bench.tell('press', text='带过来…')
        bench.tell('press', text='取消')
        assert bench.tell('state')['notice'].startswith('可以把'), bench.tell('state')
        bring(bench)
        assert shown(bench, '没带成') == '没带成：系统没给 Chrome 的钥匙，可能点了拒绝|重试|关闭'
        same(bench.tell('logins', text='甲公司')['value'], TOWER)
        bench.tell('key', text=KEY)
        bench.tell('press', text='重试')
        assert shown(bench, '带好') == '带好 2 家公司、7 个网站，1 个没带全|刷新网页|知道了'
        for company, rows in BROUGHT.items():
            same(bench.tell('logins', text=company)['value'], rows)
        visit(bench, address, '甲公司')
        assert Site.seen['www.site.localhost'] == ['seen=a-www', 'sid=a-新=1'], Site.seen
        for method in ('Storage.getCookies', 'Storage.setCookies', 'Network.getAllCookies', 'Network.getCookies', 'Network.setCookies'):
            assert bench.tell('spy', text=method)['value'] == '当前标签不可用', ('会话 AI 拿得到网站登录', method)
        # 不再主动问；想再带一次，入口一直在「公司、账号与常用站…」里。
        bench.tell('press', text='知道了')
        for value in (0, 1):
            bench.tell('panel', value=value)
        assert bench.tell('state')['notice'] == '', bench.tell('state')
        assert bench.tell('details')['details']
        bench.tell('press', text='从 Chrome 带登录过来…')
        assert '2 家公司' in bench.tell('press', text='取消')['value']
    for company, rows in tower.stores().items():
        assert len(rows) == len(BROUGHT[company]) and common(rows) == 0, (company, len(rows), common(rows))
    assert common(tower.stores('Cookies.before-lock')['甲公司']) == len(TOWER), '换锁前没留底'

    block(tower.folder, True)
    with tower('系统不让读 Chrome：说清怎么打开，不白要密码；一打开就自己接着带，书签也出来') as bench:
        assert shown(bench, '苹果系统') == ASK
        assert bench.tell('state')['bookmarks'] == '' and not (tower.folder / 'settings').exists()
        bench.tell('press', text='打开设置')
        assert (tower.folder / 'settings').exists(), '点了没带用户去设置'
        block(tower.folder, False)
        assert shown(bench, '可以把') == '可以把 Chrome 里的登录带过来|带过来…|不用'
        assert shown(bench, '客户系统', 'bookmarks', 5) == '客户系统|运价'
        # 这里还没给钥匙：先要密码的话，会说成点了拒绝。点了「不用」就算了，之后打开开关也不许自己带。
        block(tower.folder, True)
        bring(bench)
        assert shown(bench, '苹果系统') == ASK
        bench.tell('press', text='不用')
        block(tower.folder, False)
        quiet(bench)
        # 想再带，从「更多」里点；还没打开就又点一次，也照样接着等。
        block(tower.folder, True)
        bench.tell('key', text=KEY)
        for _ in range(2):
            bench.tell('details')
            bench.tell('press', text='从 Chrome 带登录过来…')
            assert '2 家公司' in bench.tell('press', text='带过来')['value']
            assert shown(bench, '苹果系统') == ASK
        block(tower.folder, False)
        assert shown(bench, '带好') == '带好 2 家公司、7 个网站，1 个没带全|刷新网页|知道了'
        for company, rows in BROUGHT.items():
            same(bench.tell('logins', text=company)['value'], rows)
        assert (tower.folder / 'native.log').read_text(errors='replace').count('带 Chrome 登录') == 2, '两家公司应当各带一遍'

    block(tower.folder, True)
    with tower('重启以后：带来的登录都在，没写期限的也在，留的底已删') as bench:
        for company, rows in BROUGHT.items():
            same(bench.tell('logins', text=company)['value'], rows)
        visit(bench, address, '乙公司')
        assert Site.seen['www.site.localhost'] == ['sid=b-new'], Site.seen
        # 在开关提示上点「不用」，这次启动里不再提；要不要带登录还没问过，不能一起算成不要。
        assert shown(bench, '苹果系统') == ASK
        bench.tell('press', text='不用')
        for value in (0, 1):
            bench.tell('panel', value=value)
        quiet(bench)
        assert not bench.tell('state')['asked']
        assert not list(tower.kept.parent.glob(f'tower-chromium-check-{bench.process.pid}/*/*/*/*.before-lock'))
        # 书签每家公司都一样；在 Chrome 里改了，不用点什么就跟上。
        block(tower.folder, False)
        assert shown(bench, '客户系统', 'bookmarks', 5) == '客户系统|运价'
        assert bench.tell('state')['notice'] == '', bench.tell('state')
        fake_bookmarks(tower.folder / 'chrome', '报关', '客户系统')
        assert shown(bench, '报关', 'bookmarks', 5) == '报关|客户系统'
        assert bench.tell('forget')['value'], '测试钥匙没删掉'


def main():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    public = base.agent.navigation_url
    base.agent.navigation_url = lambda url: '.localhost:' in url or public(url)
    with tempfile.TemporaryDirectory(dir='/tmp') as directory:
        folder = Path(directory)
        fake_chrome(folder / 'chrome')
        (folder / 'history').mkdir()
        (folder / 'history/profiles.json').write_text(json.dumps(dict(defaultProfile='甲公司', profiles={'甲公司': 'Default', '乙公司': 'Profile 1'})))
        for profile in CHROME:
            (folder / f'history/{profile}.json').write_text('[]')
        (folder / 'spaces.json').write_text(json.dumps(SPACES))
        tower = Tower(stage(sys.argv[1], folder), folder)
        try:
            check(tower, f'http://www.site.localhost:{server.server_port}/')
        finally:
            shutil.rmtree(tower.kept, ignore_errors=True)
            if subprocess.run(['security', 'find-generic-password', '-s', LOCK], capture_output=True).returncode == 0:
                print(f'测试钥匙没清掉，请到「钥匙串访问」里删掉 {LOCK}', flush=True)
    print('ALL PASS', flush=True)


if __name__ == '__main__':
    main()
