"""派测试之前看 Windows 还剩多少内存。两条路都用：tower-test 送 Linux 跑（win_lane），这里的 MCP 直接在 Windows 上跑。"""
G = 1024 ** 3
LINUX = 4  # G：那边的 Linux 最多涨到这么多
JOB = 2  # G：这条路一次测试最多用这么多，超了会被掐掉
SPARE = .5  # G：都涨满以后还得给用户剩下的
IDLE = .1  # G：Linux 占得比这少，算没在用
# 只用单引号，好塞进别的命令的双引号里；查不成时给出 0
ASK = ("$f = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory * 1KB; "
       "$v = (Get-Process vmmem* | Measure-Object WorkingSet64 -Sum).Sum; ' ' + [long]$f + ' ' + [long]$v")


def parse(text):
    """ASK 的回答 -> (空闲多少 G, 那边的 Linux 占着多少 G)。"""
    free, linux = (int(one) / G for one in text.split())
    if free <= 0:
        raise ValueError('没查到剩余内存')
    return free, linux


def short(free, linux):
    """放不下这次测试就说明原因，放得下返回空。Linux 正用着的，把它还会涨的那部分也留出来。"""
    need = JOB + SPARE + (max(0, LINUX - linux) if linux >= IDLE else 0)
    return f'Windows 只剩 {int(free * 10) / 10}G 内存，要有 {need:.1f}G 才派' if free < need else ''
