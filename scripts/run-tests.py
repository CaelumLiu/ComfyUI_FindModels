#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一测试入口。

为什么需要它：ComfyUI 的 python_embeded 带 ``python313._pth``，Python 处于 _pth 模式时
既不把当前目录加入 ``sys.path``，也完全忽略 ``PYTHONPATH``。这会让
``python -m unittest discover -s tests`` 在导入阶段失败：

    ModuleNotFoundError: No module named 'plugin_market'

本脚本显式把仓库根插到 ``sys.path[0]``，再按 ``tests/`` 目录 discover，因此在
embedded python 与系统 python 下行为一致。

用法：
    python scripts/run-tests.py              # 全量
    python scripts/run-tests.py test_locate_zoom   # 只跑匹配的测试模块
"""

from __future__ import annotations

import os
import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
TESTS_DIR = REPO_ROOT / "tests"


def main(argv: list[str]) -> int:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    os.chdir(REPO_ROOT)

    pattern = "test_*.py"
    if len(argv) > 1:
        target = argv[1].strip()
        pattern = target if target.endswith(".py") else f"*{target}*.py"

    suite = unittest.defaultTestLoader.discover(str(TESTS_DIR), pattern=pattern)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"RESULT total={result.testsRun} failures={len(result.failures)} errors={len(result.errors)}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
