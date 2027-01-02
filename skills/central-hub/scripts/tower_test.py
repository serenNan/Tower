#!/usr/bin/env python3
"""tower-test 入口（逻辑在 tower_app/features/coordination/heavy_gate.py）。

    tower-test [--solo] [--] python3 -m pytest -n 2 tests/test_x.py
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根

from tower_app.features.coordination import heavy_gate

if __name__ == "__main__":
    raise SystemExit(heavy_gate.main())
