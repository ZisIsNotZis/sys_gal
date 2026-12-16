"""「通用」这一类只认模型局时，到底还剩几个概念。

为什么需要这个文件：`scripts/concept_general.py` 原来的「实跑」一列来自
`scenario.py::SCRIPTS`——那是**作者写进脚本的路**。一个动词在两支脚本里出现，
只证明作者能把它写到那个世界，不证明那个世界的人物自己会走到它。
`docs/2_GOAL.md` 第 3 类要的是「两个不同的世界都成立」，而第 4 类的口径是
「轨迹里的动作」——脚本局不是模型证据。两把尺子混用，就把通用性报高了。

校园恢复档纳入后，把 55 个打包件按 `pack_kind` 分成 31 模型局 / 24 脚本局，只认模型局重算：
通用 **22/35**（不是 29/35）。差额 7 个动词的「第二支世界」全部是脚本局。
本文件把这三个数钉成棘轮。

反向控制：
R1 `pack_kind` 负向夹具：`unit="a"` 与 `unit="agent-2026…"` 必须落进不同桶。
R2 `shift` 模型局必须为 0（#577 已量：s4 脚本局 8 次，模型局 0 次）。
R3 两个桶都必须非空且合计等于包总数（防分类器把所有包归到一个桶）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import concept_general  # noqa: E402
from engine.rules import REGISTRY  # noqa: E402

#: 在「模型 ∪ 脚本轨迹」下通用、但只在模型局一列就不通用的 7 个动词。
#: 它们的第二支世界是脚本局：`call`/`lock` 靠 s4，`erase` 靠 s2+s5，
#: `copy` 靠 s2，`hail`/`retell` 靠 s5，`knock` 靠 s1。
#: 这份名单只能变短：变短 = 某个世界真的用模型跑起来了。
SCRIPT_DEPENDENT_GENERAL = (
    "call", "copy", "erase", "hail", "knock", "lock", "retell",
)


def _reader():
    try:
        return concept_general.decompressor()[0]
    except SystemExit as exc:            # 本机读不了打包轨迹：环境缺陷，不是判据成立
        raise unittest.SkipTest(f"本机读不了打包轨迹：{exc}")


class PackKindTests(unittest.TestCase):
    """R1：分类器不许靠猜，两种局的 meta 形状必须分开。"""

    def test_model_and_scripted_meta_land_in_different_buckets(self):
        model = {"unit": "agent-20261112T020751-30816-acdc053b-parcel-morning-continuity",
                 "files": [{"name": "events.jsonl"}, {"name": "run.json"}]}
        scripted = {"unit": "a", "files": [{"name": "a.events.json"}, {"name": "a.json"}]}
        self.assertEqual(concept_general.pack_kind(model), "model")
        self.assertEqual(concept_general.pack_kind(scripted), "scripted")

    def test_file_names_alone_are_enough_when_unit_is_blank(self):
        """`unit` 缺失时也不能把模型局当脚本局：件名是第二个独立信号。"""
        self.assertEqual(concept_general.pack_kind({"files": [{"name": "events.jsonl"}]}),
                         "model")
        self.assertEqual(concept_general.pack_kind({"files": [{"name": "b.json"}]}),
                         "scripted")

    def test_known_rules_are_real_registered_rules(self):
        for verb in (concept_general.KNOWN_MODEL_GENERAL
                     + concept_general.KNOWN_MODEL_SINGLE_WORLD
                     + concept_general.KNOWN_SCRIPT_ONLY):
            with self.subTest(verb=verb):
                self.assertIn(verb, REGISTRY)

    def test_three_buckets_partition_the_registry(self):
        """三段不重不漏：漏了一个动词，就说明有概念没人认领；重了就是自相矛盾。"""
        general = set(concept_general.KNOWN_MODEL_GENERAL)
        single = set(concept_general.KNOWN_MODEL_SINGLE_WORLD)
        script = set(concept_general.KNOWN_SCRIPT_ONLY)
        self.assertEqual(general & single, set())
        self.assertEqual(general & script, set())
        self.assertEqual(single & script, set())
        self.assertEqual(general | single | script, set(REGISTRY))

    def test_script_dependent_verbs_are_registered_rules(self):
        for verb in SCRIPT_DEPENDENT_GENERAL:
            with self.subTest(verb=verb):
                self.assertIn(verb, REGISTRY)


class ModelOnlyReadingTests(unittest.TestCase):
    """真库的模型局读数：棘轮只能变长，不能无声变短。"""

    @classmethod
    def setUpClass(cls):
        cls.model, cls.model_packs, cls.script_packs, cls.path = (
            concept_general.model_usage(reader=_reader()))

    def test_packs_split_both_ways(self):
        """R3：两个桶都必须非空，且加起来是全部包。只报一边就说明分错类了。"""
        self.assertGreater(self.model_packs, 0, "没有任何模型局：分类器把模型包丢了")
        self.assertGreater(self.script_packs, 0, "没有任何脚本局：分类器把脚本包当模型局了")
        total = len(list((ROOT / "runs").glob("*.jsonl.zst")))
        self.assertEqual(self.model_packs + self.script_packs, total)

    def test_known_general_verbs_really_are_general_on_model_runs(self):
        for verb in concept_general.KNOWN_MODEL_GENERAL:
            with self.subTest(verb=verb):
                self.assertGreaterEqual(len(self.model[verb]), 2, verb)

    def test_no_new_model_general_verb_appears(self):
        """棘轮上半：模型证据只会变多。多出来是好事，但要人来改名单与 VERDICT。"""
        found = concept_general.model_general(self.model)
        unexpected = [v for v in found if v not in concept_general.KNOWN_MODEL_GENERAL]
        self.assertEqual(unexpected, [],
                         f"模型局新通用的动词：{unexpected}（这是进步，请改名单与读数）")

    def test_no_model_general_verb_is_lost(self):
        """棘轮下半：模型证据丢了是回归——哪怕总体仍然绿。"""
        found = set(concept_general.model_general(self.model))
        lost = [v for v in concept_general.KNOWN_MODEL_GENERAL if v not in found]
        self.assertEqual(lost, [], f"模型局里不再通用的动词：{lost}｜解压走：{self.path}")

    def test_script_only_verbs_have_zero_model_evidence(self):
        """`erase`/`impound`/`shift` 今天不是库概念，是那几支脚本的方言。

        这一条同时是 R2：`shift` 在模型局为 0（#577 已用脚本局对照量过 8 次）。
        """
        for verb in concept_general.KNOWN_SCRIPT_ONLY:
            with self.subTest(verb=verb):
                self.assertEqual(self.model[verb], set(), verb)

    def test_single_world_verbs_have_exactly_one_model_world(self):
        for verb in concept_general.KNOWN_MODEL_SINGLE_WORLD:
            with self.subTest(verb=verb):
                self.assertEqual(len(self.model[verb]), 1, verb)

    def test_genericity_that_depends_on_scripted_packs_is_named(self):
        """混算把通用性报高了：差额必须正好是这份名单，一个不多一个不少。

        多一个 = 有动词的新「第二支世界」也是脚本局撑的（要从 § 三 的名单里认领）；
        少一个 = 某个世界真的用模型跑起来了（进步，改名单）。
        """
        packed, _count, _note = concept_general.packed_usage(reader=_reader())
        mixed_general = {v for v in REGISTRY if len(packed[v] | set()) >= 2}
        model_general = set(concept_general.model_general(self.model))
        dependent = sorted(mixed_general - model_general)
        self.assertEqual(dependent, sorted(SCRIPT_DEPENDENT_GENERAL),
                         f"靠脚本局才通用的动词变了：{dependent}")
        self.assertEqual(len(model_general), len(concept_general.KNOWN_MODEL_GENERAL))


if __name__ == "__main__":
    unittest.main()
