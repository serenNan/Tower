"""/voice 下各地址：只放行列出的，录音走自己的读法，其余交给 ui/mirror_voice_routes。"""
import hmac

GETS = frozenset('/voice/'+name for name in ('ball', 'm', 'summary', 'log', 'style', 'rules', 'cue', 'reply', 'mini.js', 'pocket.js')) | {'/voice'}
POSTS = frozenset('/voice/'+name for name in ('start', 'stop', 'call', 'hangup', 'mode', 'speak', 'confirm', 'told', 'news', 'note', 'ear', 'ready', 'talk', 'tts',
                                              'transcribe', 'heard', 'hear', 'style', 'mute', 'wake'))


def _routes():
    from tower_plugins.voice.ui import mirror_voice_routes
    return mirror_voice_routes


def get(handler, path, tok):
    if path not in GETS:
        return handler.reply(404, '没有这个页面', 'text/plain; charset=utf-8')
    if path == '/voice/reply' and not hmac.compare_digest(handler.headers.get('X-Board-Token', '').encode(), tok.encode()):
        return _routes().forbidden(handler)
    return _routes().get(handler, path, tok)


def post(handler, path, _):
    if path not in POSTS:
        handler.close_connection = True      # 正文没读
        return handler.reply(404, '没有这个地址', 'text/plain; charset=utf-8')
    if path == '/voice/transcribe':
        return transcribe(handler)
    return _routes().post(handler, path, handler._json(4096 if path == '/voice/tts' else 8192))


def transcribe(handler):
    """收一段录音，回听到的字。"""
    routes = _routes()
    asr = routes.asr
    try:
        size = int(handler.headers.get('Content-Length', '0'))
    except ValueError:
        size = 0
    if not 0 < size <= asr.MAX_AUDIO_BYTES or handler.headers.get('Transfer-Encoding'):
        handler.close_connection = True
        return routes._reply(handler, 400, dict(ok=False, error='请上传不超过 10 MB 的录音'))
    clip = handler.rfile.read(size)
    if len(clip) != size:
        return routes._reply(handler, 400, dict(ok=False, error='录音不完整，请重试'))
    page, gone = handler.headers.get('X-Voice-Page'), dict(ok=False, quiet=True, elsewhere=True)
    if handler.headers.get('X-Voice-Live'):      # 正说着，只为先显示：不记、不改字，听不了就是空的
        return routes._reply(handler, 200, gone if routes.heard_elsewhere(page) else dict(ok=True, text=asr.glimpse(clip, routes.hints)))
    result = gone if routes.heard_elsewhere(page) else asr.transcribe(clip, handler.headers.get('Content-Type', ''), routes.hints())
    if routes.heard_elsewhere(page):     # 识别途中被别的窗口接走也作废
        return routes._reply(handler, 200, gone)
    if handler.headers.get('X-Voice-Peek') and (result['ok'] or result.get('quiet')):      # 只问有没有人话：不记、不改字、不送出去
        return routes._reply(handler, 200, dict(ok=True, words=result['ok']))
    if result['ok'] and handler.headers.get('X-Voice-Wake'):      # 叫了小克才理：没叫的不润色、不记、不送出去
        rest = routes.wake.strip(result['text'])
        if not rest:
            return routes._reply(handler, 200, dict(ok=False, quiet=True, hailed=rest == ''))
        result['text'] = rest
    if result['ok']:
        sharp = result.get('sharp', False)
        result.update(routes.record.settle(result['text'], '千问听写' if sharp else '电脑听写', sharp, page))
    return routes._reply(handler, 200 if result['ok'] else 400, result)
