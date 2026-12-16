"""「通用」这类判据自己也要有牙。

`docs/2_GOAL.md` 第 3 类要求「同一套概念在两个完全不同的世界都成立」。
旧门禁只核 `Rule.used_by` 这个手写元组，所以拿掉一支故事里的真实用法，
门禁不会变红。这里的反向控制证明新检查器抓得住那种情况：
**一个世界不够，两个世界才算数。**

第二条要防的便宜是反方向的：旧门禁在 `len(declared)<2` 时失败，所以在它眼里
多写一个世界名总是安全的。`overclaims()` 把「声明多过证据」也变成可量的一项，
否则门禁在奖励空话。
"""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import concept_general  # noqa: E402
import v5_lint  # noqa: E402
from engine.rules import REGISTRY  # noqa: E402


def _turn(verb: str, ok: bool = True) -> dict:
    return {"kind": "turn", "verb": verb, "ok": ok}


def _fake_story(turns_per_variant: dict[str, list[dict]]) -> types.SimpleNamespace:
    """一个只够检查器读的最小故事模块：SCRIPTS 的键 + play() 返回带 items 的对象。"""
    def play(variant: str):
        return types.SimpleNamespace(items=turns_per_variant[variant])
    return types.SimpleNamespace(SCRIPTS={v: [] for v in turns_per_variant}, play=play)


def _empty() -> dict[str, set[str]]:
    return {verb: set() for verb in REGISTRY}


class _Isolated(unittest.TestCase):
    """把 story_dirs / loader 换掉，不动真仓库。"""

    def setUp(self):
        self._real_dirs = v5_lint.story_dirs
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.modules: dict[str, types.SimpleNamespace] = {}

    def tearDown(self):
        v5_lint.story_dirs = self._real_dirs
        self._tmp.cleanup()

    def install(self, modules: dict[str, types.SimpleNamespace]) -> None:
        dirs = []
        for name in modules:
            path = self.root / name
            path.mkdir(exist_ok=True)   # 同一个测试里可能换一套假世界再跑一次
            dirs.append(path)
        v5_lint.story_dirs = lambda: sorted(dirs)
        self.modules = modules

    def usage(self) -> dict[str, set[str]]:
        return concept_general.scripted_usage(loader=lambda name: self.modules[name])


class ScriptedUsageTests(_Isolated):
    def test_two_worlds_keep_a_concept_general(self):
        self.install({
            "world_a": _fake_story({"only": [_turn("read"), _turn("impound")]}),
            "world_b": _fake_story({"only": [_turn("read")]}),
        })
        used = self.usage()
        self.assertEqual(used["read"], {"world_a", "world_b"})
        self.assertEqual(used["impound"], {"world_a"})
        # 方言集合是「两面都 <2」的全集；其余动词在这个假世界里本就是 0，
        # 所以只断言此时谁在、谁不在，不断言它等于一个单元素列表。
        found = concept_general.dialects(used, {})
        self.assertIn("impound", found)
        self.assertNotIn("read", found)

    def test_dropping_one_world_turns_a_concept_into_a_dialect(self):
        """反向控制：把第二个世界里那一次成功用法拿掉，它必须变成方言。"""
        self.install({
            "world_a": _fake_story({"only": [_turn("read")]}),
            "world_b": _fake_story({"only": [_turn("read")]}),
        })
        self.assertNotIn("read", concept_general.dialects(self.usage(), {}))

        self.install({
            "world_a": _fake_story({"only": [_turn("read")]}),
            "world_b": _fake_story({"only": [_turn("read", ok=False)]}),
        })
        self.assertIn("read", concept_general.dialects(self.usage(), {}))

    def test_declaration_alone_never_counts_as_usage(self):
        """声明两支不算数：没有实跑证据的动词仍是方言。"""
        self.install({"world_a": _fake_story({"only": [_turn("read")]})})
        used = self.usage()
        for verb in ("impound", "shift"):
            self.assertEqual(used[verb], set(), verb)
        self.assertIn("shift", concept_general.dialects(used, {}))

    def test_refused_actions_do_not_count(self):
        self.install({
            "world_a": _fake_story({"only": [_turn("read", ok=False)]}),
            "world_b": _fake_story({"only": [_turn("read", ok=False)]}),
        })
        self.assertEqual(self.usage()["read"], set())

    def test_packed_evidence_alone_can_save_a_concept(self):
        """历史轨迹也算证据：实跑没了但历史两个世界跑过，就不是方言。"""
        self.install({"world_a": _fake_story({"only": [_turn("read")]})})
        used = self.usage()
        packed = _empty()
        packed["read"] = {"world_a", "world_b"}
        self.assertNotIn("read", concept_general.dialects(used, packed))


class OverclaimTests(_Isolated):
    """声明两支、只有一个世界真跑过 ⇒ 那句声明是空话。

    旧门禁的量法只在 `len(declared)<2` 时失败，所以多写一个世界名永远不减分。
    """

    def test_declaring_two_worlds_while_only_one_ran_is_an_overclaim(self):
        self.install({
            "world_a": _fake_story({"only": [_turn("read")]}),
            "world_b": _fake_story({"only": []}),
        })
        used = self.usage()
        declared = _empty()
        declared["read"] = {"world_a", "world_b"}
        self.assertIn("read", concept_general.overclaims(declared, used, {}))

    def test_second_world_running_clears_the_overclaim(self):
        """反向控制的另一半：证据补上，同一句声明就不再是空话。"""
        self.install({
            "world_a": _fake_story({"only": [_turn("read")]}),
            "world_b": _fake_story({"only": [_turn("read")]}),
        })
        used = self.usage()
        declared = _empty()
        declared["read"] = {"world_a", "world_b"}
        self.assertNotIn("read", concept_general.overclaims(declared, used, {}))

    def test_packed_evidence_also_clears_the_overclaim(self):
        self.install({"world_a": _fake_story({"only": [_turn("read")]})})
        used = self.usage()
        declared = _empty()
        declared["read"] = {"world_a", "world_b"}
        packed = _empty()
        packed["read"] = {"world_b"}
        self.assertNotIn("read", concept_general.overclaims(declared, used, packed))

    def test_declaring_exactly_what_ran_is_fine(self):
        """一支世界真的跑过、也只声明一支，不是空话。"""
        self.install({"world_a": _fake_story({"only": [_turn("read")]})})
        used = self.usage()
        declared = _empty()
        declared["read"] = {"world_a"}
        self.assertNotIn("read", concept_general.overclaims(declared, used, {}))


class RealLibraryTests(unittest.TestCase):
    """拿真库量一遍。棘轮只允许方言与空话变少，不允许新冒出来。"""

    def test_scripted_usage_runs_and_reaches_the_real_stories(self):
        used = concept_general.scripted_usage()
        self.assertIn("read", used)
        self.assertGreaterEqual(len(used["read"]), 2)
        self.assertGreaterEqual(len(used["move"]), 2)

    def test_known_dialects_really_are_single_world_in_scripted_runs(self):
        """棘轮下半：已登记的方言真的最多一支世界跑过，不是记错了。"""
        used = concept_general.scripted_usage()
        for verb in concept_general.KNOWN_DIALECTS:
            with self.subTest(verb=verb):
                self.assertLessEqual(len(used[verb]), 1, verb)

    def test_no_new_dialect_appears_in_the_combined_reading(self):
        """棘轮上半：两面合并后，方言集合不得比 KNOWN_DIALECTS 大。

        需要真能读打包轨迹：有 `zstd` 二进制或有 `zstandard` 模块即可；
        两者都没有时跳过（那是环境缺陷，不是判据成立）。
        """
        try:
            reader, path = concept_general.decompressor()
        except SystemExit as exc:
            self.skipTest(f"本机读不了打包轨迹：{exc}")
        packed, packs, _note = concept_general.packed_usage(reader=reader)
        if packs == 0:
            self.skipTest("没有打包轨迹可读")
        found = concept_general.dialects(concept_general.scripted_usage(), packed)
        unexpected = [v for v in found if v not in concept_general.KNOWN_DIALECTS]
        self.assertEqual(unexpected, [],
                         f"新冒出的方言：{unexpected}（要么给它第二支世界，"
                         f"要么说清为什么降级）｜解压走：{path}")

    def test_known_dialects_are_real_registered_rules(self):
        for verb in concept_general.KNOWN_DIALECTS:
            with self.subTest(verb=verb):
                self.assertIn(verb, REGISTRY)

    def test_known_overclaims_really_do_outrun_the_evidence(self):
        """棘轮下半：登记的空话真的声明多过证据，不是记错了。"""
        used = concept_general.scripted_usage()
        self.assertGreaterEqual(len(used["read"]), 2)
        try:
            reader, _ = concept_general.decompressor()
        except SystemExit as exc:
            self.skipTest(f"本机读不了打包轨迹：{exc}")
        packed, packs, _note = concept_general.packed_usage(reader=reader)
        if packs == 0:
            self.skipTest("没有打包轨迹可读")
        found = concept_general.overclaims(concept_general.declared_usage(), used, packed)
        for verb in concept_general.KNOWN_OVERCLAIMS:
            with self.subTest(verb=verb):
                self.assertIn(verb, found, verb)

    def test_no_new_overclaim_appears_in_the_combined_reading(self):
        """棘轮上半：不得出现 KNOWN_OVERCLAIMS 之外的声明高于证据。"""
        used = concept_general.scripted_usage()
        try:
            reader, path = concept_general.decompressor()
        except SystemExit as exc:
            self.skipTest(f"本机读不了打包轨迹：{exc}")
        packed, packs, _note = concept_general.packed_usage(reader=reader)
        if packs == 0:
            self.skipTest("没有打包轨迹可读")
        found = concept_general.overclaims(concept_general.declared_usage(), used, packed)
        unexpected = [v for v in found if v not in concept_general.KNOWN_OVERCLAIMS]
        self.assertEqual(unexpected, [],
                         f"新的空话：{unexpected}（要么让第二支世界真的用一次，"
                         f"要么把声明改回证据支持的那几支）｜解压走：{path}")

    def test_known_overclaims_are_real_registered_rules(self):
        for verb in concept_general.KNOWN_OVERCLAIMS:
            with self.subTest(verb=verb):
                self.assertIn(verb, REGISTRY)

    def test_used_by_does_not_track_evidence_and_must_not_get_worse(self):
        """`used_by` 既多写没跑过的，也漏写真跑过的：它不是在记证据。

        今天 35 个动词里只有 4 个手写声明与证据完全对得上
        （leave_scene/lock/recognize/reenter_scene）。这个数是棘轮：只能变多。
        所以 `check_concepts` 的孤儿禁令量的不是「通用」，量的是一份不得人的手写账。
        """
        known = {p.name for p in v5_lint.story_dirs()}
        declared = concept_general.declared_usage()
        used = concept_general.scripted_usage()
        try:
            reader, path = concept_general.decompressor()
        except SystemExit as exc:
            self.skipTest(f"本机读不了打包轨迹：{exc}")
        packed, packs, _note = concept_general.packed_usage(reader=reader)
        if packs == 0:
            self.skipTest("没有打包轨迹可读")
        matching = [verb for verb in REGISTRY
                    if declared[verb] == ((used[verb] | packed[verb]) & known)]
        self.assertGreaterEqual(
            len(matching), 4,
            f"声明与证据对得上的动词只剩下 {len(matching)} 个：{sorted(matching)}"
            f"｜解压走：{path}")


if __name__ == "__main__":
    unittest.main()
