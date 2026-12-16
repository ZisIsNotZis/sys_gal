"""孤儿检查的实际口径，不靠 fake registry 也能复核。

背景（#547 钉住、#553 量过、#577 落成断言）：
`scripts/v5_lint.py::check_concepts(fails, warns, strict)` 收了 `strict` 但**从不读它**，
而模块 docstring 写着 `--strict  # 孤儿概念也算失败（M2 起使用）`。
所以 `--strict` 对孤儿判决零作用。

`tests/test_gate_reverse_control.py` 已用**一个假概念**证明了这点。本文件补两件它没盖的：

1. **真库**：在不替换 REGISTRY 的前提下，`strict` 两值给出的 fails/warns 逐字相同；
   并且真库在孤儿检查上**一条都不报** —— 只要这个前提不变，「修 strict」就不会让
   任何现有库变红（#553 的零库变红结论由本断言持续看住）。
2. **两个最小库**（声明≥2/实现 1、声明 1）在不碰真库的情况下各自给出预期判决，
   用来防「真库恰好不报」被误读成「检查存在」。

判据的口径必须写准：`check_concepts` 数的是 `used_by ∩ story_dirs()`（同名目录存在），
不是「被两支故事用到」。#553 量过两者差得多（脚本口径 15/11/9，`used_by` 与真事件账
35 个里 31 个不一致）。本文件不企图修口径，只钉住「它现在实际数的是什么」。

不改 `v5_lint.py` / `test_m2_lint.py`（签收字节），不动库实现。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import yaml  # noqa: E402

import v5_lint  # noqa: E402


@contextmanager
def _only_stories(names: tuple[str, ...]):
    """把 story_dirs 换成一组临时目录（名字给定），退出还原。"""
    with tempfile.TemporaryDirectory() as tmp:
        made = []
        for name in names:
            d = Path(tmp) / name
            d.mkdir()
            (d / 'seed.yml').write_text(
                yaml.safe_dump({'start_clock': 0}, allow_unicode=True), encoding='utf-8')
            made.append(d)
        original = v5_lint.story_dirs
        v5_lint.story_dirs = lambda: list(made)
        try:
            yield made
        finally:
            v5_lint.story_dirs = original


def _rule(used_by):
    return SimpleNamespace(used_by=list(used_by),
                           when=lambda *a, **k: True,
                           atoms=lambda *a, **k: [],
                           render=lambda *a, **k: '')


def _verdicts():
    """在**当前** REGISTRY / story_dirs 下，strict 两个值的判决。"""
    out = []
    for strict in (False, True):
        fails, warns = [], []
        v5_lint.check_concepts(fails, warns, strict)
        out.append((tuple(fails), tuple(warns)))
    return out


class RealLibraryOrphanScopeTests(unittest.TestCase):
    """真库：strict 不改判决，且孤儿检查今天一条都不报。"""

    def test_strict_does_not_change_any_verdict_on_the_real_library(self):
        nonstrict, strict = _verdicts()
        self.assertEqual(nonstrict, strict,
                         'strict 一改就变行为：缺陷已修，请更新本断言与 #553 判决')

    def test_real_library_has_no_orphan_issue_at_all(self):
        """只要这条不变，「修 strict」就不会让任何现有库变红。"""
        fails, warns = _verdicts()[0]
        self.assertEqual(fails, (), f'真库孤儿检查现在报 fail：{fails}')
        self.assertEqual(warns, (), f'真库孤儿检查现在报 warn：{warns}')

    def test_gate_counts_directory_existence_not_actual_use(self):
        """口径钉住：它数的是 `used_by ∩ 故事目录名`，不是真用量。

        做法：声明两支存在的目录，但其中一支从没真用过这个动词——
        门禁看不见这一点（只有 #553 的真事件账口径能看见）。
        """
        with _only_stories(('zz_real_one', 'zz_never_used')):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {'probe_dir_only': _rule(['zz_real_one', 'zz_never_used'])}
            try:
                fails, warns = [], []
                v5_lint.check_concepts(fails, warns, True)
            finally:
                v5_lint.REGISTRY = original
        self.assertEqual(fails, [], '两个目录都在，门禁不该报 fail')
        self.assertEqual(warns, [], '两个目录都在，门禁连 warn 都不该报')


class MinimalLibraryOrphanTests(unittest.TestCase):
    """两个最小库：各自给出预期判决，且 strict 与不 strict 相同。"""

    def _check(self, used_by):
        with _only_stories(('zz_present',)):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {'probe_orphan': _rule(used_by)}
            try:
                return _verdicts()
            finally:
                v5_lint.REGISTRY = original

    def test_declared_two_present_one_is_only_a_warning_in_both_modes(self):
        nonstrict, strict = self._check(['zz_present', 'zz_ghost'])
        for fails, warns in (nonstrict, strict):
            self.assertEqual(fails, ())
            self.assertEqual(len(warns), 1)
            self.assertIn('已声明 2 支', warns[0])
        self.assertEqual(nonstrict, strict)

    def test_declared_one_is_a_failure_in_both_modes(self):
        nonstrict, strict = self._check(['zz_present'])
        for fails, warns in (nonstrict, strict):
            self.assertEqual(len(fails), 1)
            self.assertIn('孤儿禁令要求 ≥2', fails[0])
            self.assertEqual(warns, ())
        self.assertEqual(nonstrict, strict)

    def test_more_world_names_never_costs_anything(self):
        """多写一个世界名不减分：声明 6 支、实现 1 支，仍然是同一句 warn。"""
        many = ['zz_present', 'g1', 'g2', 'g3', 'g4', 'g5']
        nonstrict, strict = self._check(many)
        for fails, warns in (nonstrict, strict):
            self.assertEqual(fails, ())
            self.assertEqual(len(warns), 1)
            self.assertIn('已声明 6 支', warns[0])
        self.assertEqual(nonstrict, strict)


if __name__ == '__main__':
    unittest.main()
