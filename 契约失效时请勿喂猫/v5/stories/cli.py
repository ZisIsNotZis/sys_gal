"""Compatibility routing for story CLIs; experiments have one gated entry point."""
from __future__ import annotations

import os
import re
import sys


def main_for(story: str, argv: list[str] | None = None) -> int:
    """Map legacy ``model turns`` arguments, then use the gated runner unchanged."""
    from scripts import run_experiment

    args = list(sys.argv[1:] if argv is None else argv)
    model = os.environ.get('V5_MODEL', 'deepseek-flash')
    if args and not args[0].startswith('-'):
        model = args.pop(0)
        if args and re.fullmatch(r'[+-]?[0-9]+', args[0]):
            args[:1] = ['--turns', args[0]]
    if model != 'deepseek-flash':
        print('当前统一故事入口仅支持 deepseek-flash（--thinking none 或 low）。'
              '历史模型的一次性授权和价格不会沿用；请指定 deepseek-flash。', file=sys.stderr)
        return 2
    return run_experiment.main([story, *args])
