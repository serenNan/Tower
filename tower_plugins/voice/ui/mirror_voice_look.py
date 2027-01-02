"""语音小球只有这一份样子和动法：网页样式、灵动岛的图和动法说明、电脑悬浮小球都从 LOOKS 来。要改颜色、动法、快慢、幅度只改这里，重启服务就生效。
别的地方不许再写一份，tests/test_voice_ball.py 拦着。"""


def when(phases, *parts):
    """这几种状态下的这几处：拼成一个选择器。"""
    return ','.join(f'[data-phase={phase}] {part}' for phase in phases for part in parts)


def glow(size, at, color, *stops):
    """一团光：几档「浓度 位置」连成平滑的一片，单用两档中间会看出一圈边。"""
    return f'radial-gradient({size} at {at},'+','.join(f'color-mix(in srgb,{color} {deep:g}%,#0000) {far}%' for deep, far in stops)+')'


def mix(one, other, share=50):
    return f'color-mix(in srgb,{one} {share}%,{other})'


BLUE, PURPLE, CYAN, PINK, LIT = (f'var(--ball-{name})' for name in (1, 2, 3, 4, 'lit'))
HALO = mix(PURPLE, '#0000', 38)      # 底下那圈光晕的颜色，多大由放球的地方定
TONES = ('--tone-a', '--tone-b', '--tone-c')
SHIFT = ','.join(f'{name} var(--orb-shift,.25s)' for name in (*TONES, 'filter'))      # 换样子时颜色渐变过去，样子不变就不跑
REST = .9                            # 平时占多大，留出胀起来的地方

# 一行一种样子。on：网页的哪些状态；app：手机 App 的哪些状态。
# a、b、c 是左下、右上、其余三处的颜色；tint 是颜色多浓，shine 是亮光多亮，filter 是褪色；暗的（tint 不到 1）没有光晕、透出底色。
# motion：still 不动，follow 跟着说话声胀，breathe 一起一伏，turn 颜色转、亮光不转；seconds 一轮几秒，peak 最大胀到多大（平时是 REST）。
BASE = dict(app=(), a=CYAN, b=PURPLE, c=BLUE, tint=1, shine=1, filter='none', motion='still')
DIM = {**BASE, 'tint': .42, 'shine': .5}
LOOKS = {
    'listening': {**BASE, 'on': ('listening', 'hearing', 'opening'), 'app': ('listening', 'hearing'), 'motion': 'follow', 'peak': 1.22},
    'thinking': {**BASE, 'on': ('thinking', 'starting', 'recognizing'), 'app': ('thinking',), 'a': PINK, 'b': mix(BLUE, LIT, 82), 'c': mix(PURPLE, LIT, 90),
                 'motion': 'breathe', 'seconds': 1.1, 'peak': 1.1},
    'speaking': {**BASE, 'on': ('speaking',), 'app': ('speaking',), 'b': mix(BLUE, PURPLE), 'c': mix(BLUE, CYAN), 'motion': 'turn', 'seconds': 1.4},
    'standby': {**DIM, 'on': ('standby',), 'app': ('standby',), 'tint': .72},
    'muted': {**DIM, 'on': ('muted',), 'app': ('muted',), 'filter': 'saturate(.45)'},
    'lost': {**DIM, 'on': ('lost', 'away', 'phone', 'elsewhere', 'denied', 'gesture'), 'app': ('lost',)},      # 要用户动手才听得成的也是暗的，靠底下一句话说明
    'off': {**DIM, 'on': ('off',), 'app': ('over',), 'filter': 'grayscale(1)'},
}

SOFT = ((100, 0), (88, 18), (64, 36), (36, 55), (14, 76), (0, 100))
# 播音乐时在球体周围飘出的精致单/双小音符（全部沿用小球公共色变量，不用 emoji）
NOTE_SINGLE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M15.5 3.5c0-.8-.7-1.4-1.5-1.2l-3.2.7c-.6.1-1 .7-1 1.3v10.2a3.6 3.6 0 1 0 2.1 3.3V8.2l3.6-.8V3.5z"/></svg>'
NOTE_DOUBLE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M19 4.5c0-.8-.7-1.3-1.4-1.1L9.2 5.3c-.6.1-1 .6-1 1.2v9.6a3.4 3.4 0 1 0 2 3.1V9.6l6.8-1.5v6a3.4 3.4 0 1 0 2 3.1V4.5z"/></svg>'
# 休眠时浮在小球右上角逐个往上冒泡消失的 Z：只变暗看不出是休眠还是等人叫名字；不用底框贴纸，浅深色自动适配
_Z_SVG = '<svg viewBox="0 0 16 16" fill="none"><path d="M4 3.5h8l-8 9h8" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>'
REST_MARK = f'<span class="rest-mark" aria-hidden="true"><i>{_Z_SVG}</i><i>{_Z_SVG}</i></span>'
NOTE_COLORS = (CYAN, BLUE, PURPLE, LIT)
# 玻璃珠。会转的一层：中间透亮，青在左下、紫在右上、其余是蓝；不转的一层：左上一个亮点、右下一片透光、边上收暗。边上别再加贴边的反光，缩小后就是一道白线
FIELD = ','.join((glow('70% 66%', '12% 84%', 'var(--tone-a)', *SOFT), glow('72% 72%', '92% 22%', 'var(--tone-b)', *SOFT), 'var(--tone-c)'))      # 电脑上摊成框时也用这几团，见 mirror_voice_box.py
TINT = glow('50% 50%', '50% 50%', LIT, (82, 0), (80, 12), (69, 28), (48, 46), (30, 60), (11, 75), (0, 90))+','+FIELD
SHINE = ','.join((glow('8% 8%', '32% 26%', LIT, *SOFT), glow('36% 24%', '66% 80%', LIT, *((deep*.85, far) for deep, far in SOFT)),
                  glow('50% 50%', '50% 50%', 'var(--ball-edge)', (0, 74), (12, 84), (45, 93), (100, 100))))


def paint(look):
    """这种样子的颜色和明暗。"""
    on = look['on']
    css = when(on, '.ball')+f'{{--tone-a:{look["a"]};--tone-b:{look["b"]};--tone-c:{look["c"]};filter:{look["filter"]}'+(';box-shadow:none;background:var(--card)' if look['tint'] < 1 else '')+'}'
    return css+''.join(when(on, '.ball:'+layer)+f'{{opacity:{look[deep]:g}}}' for layer, deep in (('before', 'tint'), ('after', 'shine')) if look[deep] < 1)


def move(look):
    """这种样子在网页上怎么动：没活动时静止；说话中轻浮跟声、在想立体摇摆配流光、在说轻弹变速转。"""
    ball, tint = when(look['on'], '.ball'), when(look['on'], '.ball:before')
    if look['motion'] == 'follow':
        active = when(('hearing',), '.ball') if 'hearing' in look['on'] else ''
        float_rule = f'\n{active}{{animation:ball-float 1.8s ease-in-out infinite}}' if active else ''
        return f'{ball}{{scale:calc(1 + var(--loud,0)*{look["peak"]/REST-1:.3g});transition:{SHIFT},scale .12s linear}}{float_rule}'      # 平时静止；开口说话（hearing）才轻浮，scale 与 transform 互不打架且全走合成层
    if look['motion'] == 'breathe':
        return f'{ball}{{--peak:{look["peak"]/REST:.4g};animation:ball-breathe {look["seconds"]*1.8:g}s ease-in-out infinite}}\n{tint}{{animation:ball-turn {look["seconds"]*1.35:g}s linear infinite}}'
    if look['motion'] == 'turn':
        return f'{ball}{{animation:ball-bounce {look["seconds"]*0.85:g}s ease-in-out infinite}}\n{tint}{{animation:ball-turn {look["seconds"]:g}s cubic-bezier(.45,.05,.55,.95) infinite}}'
    return ''


# 圆钮、弹出框、语音页同一颗。渐变只画一次，动的只有位移、大小和角度；--loud 是说话声，0 到 1
BALL = '\n'.join((
    '.ball{position:relative;display:block;flex:none;border-radius:50%;box-shadow:var(--halo,none)}',
    '.ball:before,.ball:after{content:"";position:absolute;inset:0;border-radius:50%}',
    '.beat-halo{position:absolute;inset:-4px;border-radius:50%;pointer-events:none;opacity:0;background:radial-gradient(circle,color-mix(in srgb,var(--ball-2) 45%,#0000) 20%,#0000 72%)}',
    '.beat-notes{position:absolute;inset:0;pointer-events:none;overflow:visible}',
    '.bnote{position:absolute;left:50%;top:50%;margin:-7px 0 0 -7px;width:14px;height:14px;opacity:0;filter:drop-shadow(0 2px 5px color-mix(in srgb,var(--ball-2) 55%,#0000))}',
    '.bnote svg{display:block;width:100%;height:100%}',
    '.rest-mark{position:absolute;right:0;top:4%;width:max(10px,22%);aspect-ratio:1;color:color-mix(in srgb,var(--fg) 76%,var(--ball-2));pointer-events:none;opacity:0}',
    '.rest-mark i{position:absolute;inset:0;display:block;font-style:normal;opacity:0}',
    '.rest-mark i:first-child{opacity:.88}',
    '.rest-mark svg{display:block;width:100%;height:100%;overflow:visible;filter:drop-shadow(0 1px 4px color-mix(in srgb,var(--ball-2) 50%,#0000))}',
    '[data-resting="1"] .rest-mark{opacity:1}',
    f'.ball:before{{background:{TINT}}}', f'.ball:after{{background:{SHINE}}}',
    *map(paint, LOOKS.values()),
    # 平时那么大是直接画出来的，不是缩出来的：缩着再转，每一帧要多合成一遍；各状态画法不一样，换过去球会闪大一下
    '@media(prefers-reduced-motion:no-preference){', f'.ball{{--full:{REST*100:g}%;transition:{SHIFT}}}', '.ball:before,.ball:after{transition:opacity var(--orb-shift,.25s)}', '.rest-mark{transition:opacity .28s ease}', '[data-resting="1"] #orb .ball{animation:rest-bob 3.6s ease-in-out infinite}', '[data-resting="1"] .rest-mark i{animation:rest-rise 4.8s ease-out infinite}', '[data-resting="1"] .rest-mark i:nth-child(2){animation-delay:-2.4s}', *filter(None, map(move, LOOKS.values())), '[data-beat="1"] #orb .ball{scale:calc(1 + var(--beat,0)*.11);translate:0 calc(var(--beat,0)*-2.2px)}', '}',
    '@keyframes rest-bob{0%,100%{transform:translateY(2%)}50%{transform:translateY(-4%)}}'
    '@keyframes rest-rise{0%{transform:translate(0,4px) scale(.42) rotate(-8deg);opacity:0}12%{opacity:.78}46%{opacity:.52}62%,100%{transform:translate(8px,-15px) scale(.95) rotate(10deg);opacity:0}}'
    '@keyframes ball-turn{to{transform:rotate(1turn)}}'
    '@keyframes ball-float{0%,100%{transform:translateY(2%)}50%{transform:translateY(-4%)}}'
    '@keyframes ball-breathe{0%,100%{transform:perspective(180px) translateY(1%) rotateX(0deg) rotateY(-14deg) scale(1.02)}25%{transform:perspective(180px) translateY(-5%) rotateX(12deg) rotateY(0deg) scale(var(--peak))}50%{transform:perspective(180px) translateY(1%) rotateX(0deg) rotateY(14deg) scale(1.04)}75%{transform:perspective(180px) translateY(6%) rotateX(-12deg) rotateY(0deg) scale(var(--peak))}}'
    '@keyframes ball-bounce{0%,100%{transform:translateY(2%) scale(1)}25%{transform:translateY(-5%) scale(1.1,1.06)}50%{transform:translateY(3%) scale(1.04,.96)}75%{transform:translateY(-2%) scale(1.08,1.04)}}', ''))


def cells():
    """给灵动岛的图：一种样子一格；要转的拆成两格，亮光那格盖在上面不转。格子的先后只在这里定，App 照 play() 的号取。"""
    return tuple((name, part) for name, look in LOOKS.items() for part in (('tint', 'shine') if look['motion'] == 'turn' else ('whole',)))


def play():
    """App 每种状态用第几格、怎么动。reach：最多比平时大几成。"""
    order = cells()

    def one(name, look):
        turns = look['motion'] == 'turn'
        found = dict(cell=order.index((name, 'tint' if turns else 'whole')), motion=look['motion'])
        if turns:
            found['light'] = order.index((name, 'shine'))
        if 'seconds' in look:
            found['seconds'] = look['seconds']
        if 'peak' in look:
            found['reach'] = round(look['peak']/REST-1, 3)
        return found
    return {state: one(name, look) for name, look in LOOKS.items() for state in look['app']}
