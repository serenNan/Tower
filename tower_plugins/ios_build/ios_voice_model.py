#!/usr/bin/env python3
"""把听写模型送进手机里的 Tower App：iPhone 17 起送千问，更早的送轻量的（老芯片跑千问一句要好几秒）。

手机里已经有的不重送；最后才写 ready，断在半路 App 当没有，下次整份重来。装机脚本装完会叫它，也能单独跑：
python3 -m tower_app.features.web.core.ios_voice_model <UDID> <机型号，如 iPhone18,3>
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

APP = 'com.serennan.towermirror'
WHERE = 'Library/Application Support/VoiceModel'
COPY_S, ASK_S = 1800, 60


def models():
    return Path(os.getenv('TOWER_PHONE_MODELS') or Path.home()/'Library/Application Support/Tower/voice-asr/phone')


def fits(product):
    """这个机型该用哪种；不是 iPhone 的不送。iPhone18,x 是 iPhone 17。"""
    number = re.fullmatch(r'iPhone(\d+),\d+', product or '')
    return number and ('qwen' if int(number[1]) >= 18 else 'xasr')


def _device(udid, *args, wait=ASK_S):
    try:
        done = subprocess.run(['xcrun', 'devicectl', 'device', *args, '--device', udid, '--domain-type', 'appDataContainer', '--domain-identifier', APP],
                              capture_output=True, text=True, timeout=wait)
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)[-120:]
    return done.returncode == 0, done.stdout if done.returncode == 0 else (done.stderr or done.stdout)[-120:].replace('\n', ' ')


def send(udid, product):
    """返回（成没成，一句说明）。"""
    kind = fits(product)
    if not kind:
        return True, '不是 iPhone，不送听写模型'
    source = models()/kind
    if not source.is_dir():
        return False, f'本机没有听写模型 {source}'
    ok, listing = _device(udid, 'info', 'files')
    if ok and f'{WHERE}/{kind}/ready' in listing:
        return True, '听写模型已经在手机里'
    ok, why = _device(udid, 'copy', 'to', '--source', str(source), '--destination', f'{WHERE}/{kind}', wait=COPY_S)
    if ok:
        with tempfile.TemporaryDirectory() as folder:
            mark = Path(folder)/'ready'
            mark.write_text(kind, encoding='utf-8')
            ok, why = _device(udid, 'copy', 'to', '--source', str(mark), '--destination', f'{WHERE}/{kind}/ready')
    return (True, '听写模型送好了') if ok else (False, f'听写模型没送成：{why}')


if __name__ == '__main__':
    done, said = send(*sys.argv[1:3])
    print(said)
    sys.exit(0 if done else 1)
