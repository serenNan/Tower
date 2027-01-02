"""在语音专用 Python 环境中运行：先连好在线合成再等文字，把声音写到标准输出；任何失败都以非 0 退出，由调用方按老路重试。"""
import asyncio
import select
import sys
from xml.sax.saxutils import escape

import aiohttp
from edge_tts import communicate as lib
from edge_tts.data_classes import TTSConfig

WAIT_S = 30     # 最多空等多久，没用上就自己退出
# 微软已停用包里的旧地址（一律拒绝），换新地址；密钥沿用包里的
URL = ('wss://api.msedgeservices.com/tts/cognitiveservices/websocket/v1?Ocp-Apim-Subscription-Key='
       + lib.WSS_URL.rsplit('=', 1)[-1])
SETUP = ('Content-Type:application/json; charset=utf-8\r\nPath:speech.config\r\n\r\n'
         '{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"},'
         '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')


async def _connect(session):
    for attempt in range(3):
        try:
            socket = await session.ws_connect(
                f'{URL}&ConnectionId={lib.connect_id()}&Sec-MS-GEC={lib.DRM.generate_sec_ms_gec()}'
                f'&Sec-MS-GEC-Version={lib.SEC_MS_GEC_VERSION}', compress=15,
                headers=lib.DRM.headers_with_muid(lib.WSS_HEADERS), ssl=lib._SSL_CTX)
            await socket.send_str(f'X-Timestamp:{lib.date_to_string()}\r\n{SETUP}')
            return socket
        except aiohttp.WSServerHandshakeError:      # 偶尔限流，稍等再连
            if attempt == 2:
                raise
            await asyncio.sleep(0.4*(attempt+1))


def _text():
    return sys.stdin.read().strip() if select.select([sys.stdin], [], [], WAIT_S)[0] else ''


async def main(voice, pace='+10%', loud='+0%'):
    async with aiohttp.ClientSession(trust_env=True) as session:
        connecting = asyncio.create_task(_connect(session))
        text = await asyncio.to_thread(_text)
        if not text:
            connecting.cancel()
            return b''
        socket = await connecting
        config = TTSConfig(voice, pace, loud, '+0Hz', 'SentenceBoundary')
        await socket.send_str(lib.ssml_headers_plus_data(lib.connect_id(), lib.date_to_string(), lib.mkssml(config, escape(text))))
        sound = b''
        async for message in socket:
            if message.type == aiohttp.WSMsgType.BINARY:
                size = int.from_bytes(message.data[:2], 'big')
                if b'Path:audio' in message.data[2:2+size]:
                    sound += message.data[2+size:]
            elif message.type == aiohttp.WSMsgType.TEXT and 'Path:turn.end' in message.data:
                return sound
        return b''                                  # 没念完就断了


if __name__ == '__main__':
    try:
        data = asyncio.run(main(*sys.argv[1:]))
        sys.stdout.buffer.write(data)
        sys.stdout.flush()
    except Exception as error:
        print(type(error).__name__, file=sys.stderr)
        data = b''
    sys.exit(0 if data else 1)
