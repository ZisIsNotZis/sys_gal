"""反向控制：v5_lint 的三个判罚点各自必须有东西能让它变红。

`.scratch/general/CENSUS_VERDICT.md` 数出 `check_engine_is_story_blind` /
`check_concepts` / `check_scripts` 在 101 个测试模块里一次都没报过违规，换空实现后
也没有任何测试新变红 —— 按 `docs/2_GOAL.md` 第 2 类，那三条判据等于不存在。

本模块只做一件事：给每个点喂一个**坏库**，断言它真的报，且报出的是具体字样。
坏库在 `TemporaryDirectory` 里造，`story_dirs` / `REGISTRY` / `ROOT` 只在内存里替换，
跑完还原。`scripts/v5_lint.py` 与 `tests/test_m2_lint.py` 一个字节都不动。

为什么不用 `main()` 的退出码：本机没有 zstd 二进制，`evidence_usage()` 在 `main()` 里
必然抛错并追加一条 fail，退出码恒为 1。拿退出码当信号会把「我的反向控制生效」和
「环境缺陷」混成一件事，所以这里一律断言 `fails` / `warns` 的内容。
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
sys.path.insert(0, str(ROOT / "scripts"))

import yaml  # noqa: E402

import v5_lint  # noqa: E402


@contextmanager
def _probe_story(seed: dict | None, scenario: str | None):
    """把 `v5_lint.story_dirs` 换成只含一支临时故事，退出时还原。"""
    with tempfile.TemporaryDirectory() as tmp:
        story = Path(tmp) / "zz_reverse_probe"
        story.mkdir()
        if seed is not None:
            (story / "seed.yml").write_text(
                yaml.safe_dump(seed, allow_unicode=True), encoding="utf-8")
        if scenario is not None:
            (story / "scenario.py").write_text(scenario, encoding="utf-8")
        original = v5_lint.story_dirs
        v5_lint.story_dirs = lambda: [story]
        try:
            yield story
        finally:
            v5_lint.story_dirs = original


def _fake_rule(used_by):
    """一条形状合格（when/atoms/render 都可调用）的假概念。"""
    return SimpleNamespace(
        used_by=list(used_by),
        when=lambda *_a, **_k: True,
        atoms=lambda *_a, **_k: [],
        render=lambda *_a, **_k: "",
    )


class EngineIsStoryBlindTests(unittest.TestCase):
    """引擎里出现故事名词必须报。"""

    def test_engine_literal_story_name_is_reported(self):
        seed = {"start_clock": 0,
                "people": [{"id": "probe_person", "name": "赵三"}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            (root / "engine" / "probe.py").write_text(
                '# 故意把故事名词写死\nLABEL = "赵三"\n', encoding="utf-8")
            with _probe_story(seed, "# probe\n"):
                original_root = v5_lint.ROOT
                v5_lint.ROOT = root
                try:
                    fails: list[str] = []
                    v5_lint.check_engine_is_story_blind(fails)
                finally:
                    v5_lint.ROOT = original_root
        self.assertTrue(any("把故事名词「赵三」写成了字面量" in f for f in fails), fails)

    def test_blind_engine_reports_nothing(self):
        """同一支坏库，把引擎换干净就该安静 —— 否则报的不是「故事名词」。"""
        seed = {"start_clock": 0,
                "people": [{"id": "probe_person", "name": "赵三"}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            (root / "engine" / "probe.py").write_text(
                'LABEL = "actor"\n', encoding="utf-8")
            with _probe_story(seed, "# probe\n"):
                original_root = v5_lint.ROOT
                v5_lint.ROOT = root
                try:
                    fails: list[str] = []
                    v5_lint.check_engine_is_story_blind(fails)
                finally:
                    v5_lint.ROOT = original_root
        self.assertEqual(fails, [])


class ConceptsOrphanGateTests(unittest.TestCase):
    """孤儿禁令：声明不到两支故事必须报 fail，声明两支但只实现一支必须报 warn。"""

    def test_single_world_declaration_is_a_fail(self):
        with _probe_story({"start_clock": 0}, "# probe\n"):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {"probe_verb": _fake_rule(["zz_reverse_probe"])}
            try:
                fails: list[str] = []
                warns: list[str] = []
                v5_lint.check_concepts(fails, warns, strict=True)
            finally:
                v5_lint.REGISTRY = original
        self.assertTrue(any("孤儿禁令要求 ≥2" in f for f in fails), fails)

    def test_declared_two_but_one_present_is_a_warn(self):
        """多写一个世界名不减分，但「只有一支已实现」必须留痕。"""
        with _probe_story({"start_clock": 0}, "# probe\n"):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {
                "probe_verb": _fake_rule(["zz_reverse_probe", "zz_never_built"])}
            try:
                fails: list[str] = []
                warns: list[str] = []
                v5_lint.check_concepts(fails, warns, strict=True)
            finally:
                v5_lint.REGISTRY = original
        self.assertEqual(fails, [])
        self.assertTrue(any("已声明 2 支" in w for w in warns), warns)

    def test_malformed_rule_is_a_fail(self):
        with _probe_story({"start_clock": 0}, "# probe\n"):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {"probe_verb": SimpleNamespace(
                used_by=["a", "b"], when=None, atoms=None, render=None)}
            try:
                fails: list[str] = []
                warns: list[str] = []
                v5_lint.check_concepts(fails, warns, strict=True)
            finally:
                v5_lint.REGISTRY = original
        self.assertTrue(any("缺少 when/atoms/render" in f for f in fails), fails)

    def test_strict_flag_does_not_change_orphan_verdict(self):
        """记下一条已知缺陷：`--strict` 在孤儿检查上是死参数。

        `check_concepts(fails, warns, strict)` 收了 `strict` 却从不读它，所以
        「声明两支、只实现一支」在 strict 与非 strict 下同样只是 warn。模块 docstring
        写的是「--strict：孤儿概念也算失败」，代码里没有这一条。
        要修它得改 `scripts/v5_lint.py`（#381 签收字节）⇒ 本轮只测不改，见
        `.scratch/recheck/REVERSE_VERDICT.md`。
        """
        with _probe_story({"start_clock": 0}, "# probe\n"):
            original = v5_lint.REGISTRY
            v5_lint.REGISTRY = {
                "probe_verb": _fake_rule(["zz_reverse_probe", "zz_never_built"])}
            try:
                results = []
                for strict in (False, True):
                    fails: list[str] = []
                    warns: list[str] = []
                    v5_lint.check_concepts(fails, warns, strict)
                    results.append((fails, warns))
            finally:
                v5_lint.REGISTRY = original
        self.assertEqual(results[0], results[1],
                         "strict 一改就变行为，说明缺陷已被修：该更新本测试与判决")


class ScriptsVerbGateTests(unittest.TestCase):
    """脚本里出现库里没有的动词必须报；缺 scenario.py 也必须报。"""

    def test_unregistered_verb_in_scenario_is_reported(self):
        scenario = (
            'SCRIPTS = {"a": [("jia", "invent_a_verb", {"target": "x"})]}\n')
        with _probe_story({"start_clock": 0}, scenario):
            fails: list[str] = []
            v5_lint.check_scripts(fails)
        self.assertTrue(any("库里没有的动词「invent_a_verb」" in f for f in fails), fails)

    def test_registered_verb_passes(self):
        """同一支假脚本，换成一个真注册过的动词就该安静。"""
        verb = sorted(v5_lint.REGISTRY)[0]
        scenario = f'SCRIPTS = {{"a": [("jia", "{verb}", {{}})]}}\n'
        with _probe_story({"start_clock": 0}, scenario):
            fails: list[str] = []
            v5_lint.check_scripts(fails)
        self.assertEqual(fails, [], f"真库里的动词「{verb}」被误报")

    def test_missing_scenario_is_reported(self):
        with _probe_story({"start_clock": 0}, None):
            fails: list[str] = []
            v5_lint.check_scripts(fails)
        self.assertTrue(any("缺少 scenario.py" in f for f in fails), fails)

    def test_verb_hidden_behind_helper_is_still_seen(self):
        """把未注册动词挪进辅助列表不算躲过门 —— 这正是 docstring 承诺的行为。"""
        scenario = (
            '_HELPER = [("jia", "invent_hidden", {})]\n'
            'SCRIPTS = {"a": [*_HELPER]}\n')
        with _probe_story({"start_clock": 0}, scenario):
            fails: list[str] = []
            v5_lint.check_scripts(fails)
        self.assertTrue(any("invent_hidden" in f for f in fails), fails)


if __name__ == "__main__":
    unittest.main()
