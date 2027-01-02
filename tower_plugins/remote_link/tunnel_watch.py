#!/usr/bin/env python3
"""tunnel_watch.py — 常驻 cloudflared quick tunnel 并监测地址变化。"""
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))
import tower_plugins.remote_link.mirror_tunnel_watch as watch
from tower_app.features.web.core import mirror_features


def main():
    return watch.run(enabled=lambda: mirror_features.enabled("remote_link"))


if __name__ == "__main__":
    sys.exit(main())
