#!/usr/bin/env python3
"""把内核取钥匙用的名字改成 Tower 自己的，打印新名字。用法：rename_keychain_item.py <内核二进制>

原来那个名字本机所有 Chromium 共用，测试用的浏览器、命令行都读得到，等于没锁。
新旧名字一样长，原地替换；要在签名之前做。
"""
import mmap
import sys

OLD = b'Chromium Safe Storage'
NEW = b'TowerWeb Safe Storage'


def rename(path, new=NEW, old=OLD):
    with open(path, 'r+b') as file, mmap.mmap(file.fileno(), 0) as data:
        first = data.find(old)
        if len(new) != len(old) or first < 0 or data.find(old, first + 1) >= 0:
            sys.exit(f'内核里「{old.decode()}」不是正好一处，或新名字长度不对，没敢改：{path}')
        data[first:first + len(old)] = new
    return new.decode()


if __name__ == '__main__':
    print(rename(sys.argv[1]))
