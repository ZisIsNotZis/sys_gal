"""「通用」这一类在概念库上的真实覆盖：一个概念到底被几支故事用到。

为什么需要这个文件：`scripts/v5_lint.py::check_concepts` 的口径是
`len(set(used_by) & story_dirs())`，也就是**同名目录存在**。而
`docs/2_GOAL.md` 第 3 类要求的是「至少被两支故事用到」。#553 量出：
真库在这条门禁下 fail=0 warn=0，而按「脚本里真的调过这个动词」口径，
35 个动词里只有 15 个进了 ≥2 支故事。门禁为 0 不是因为库干净，
而是因为它数的是目录名。

本文件不修门禁（`v5_lint.py` / `test_m2_lint.py` 是 #381 签收字节），
只把**真实覆盖**量出来并钉成棘轮：少一个就红，多一个也要人来改这份名单。

口径的诚实边界：这里读的是 `scenarios/*/scenario.py` 的静态可达动词。
模型回路的动作从库里现取，脚本没列不等于演员没用 —— 所以这是「脚本证据」
不是「全部使用证据」。真使用证据在 `runs/*.jsonl.zst`（#553 的
evidence_real.json）：那里 35 个动词有 29 个进了 ≥2 支故事，剩 6 个只有 1 支
（`consult consume impound introduce prepare shift`），0 个零证据。
两个口径都不完美；本文件选静态口径，因为它**不需要 zstd 二进制**，
能在本机作为门禁一直跑。

反向控制：
R1 棘轮：真库的名单与冻结名单逐名相等（删一个动词的使用、或悄悄给它加新故事
   脚本，两条都会红）。
R2 假库：造一个只在一支脚本里出现的假动词，同一个辅助函数必须把它归到
   「单世界」那侧 —— 防「函数总是返回全集」。
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import v5_lint  # noqa: E402


#: 冻结名单：脚本里可见地进了 ≥2 支故事的动词（#553 亲算，35 个中的 15 个）。
#: 改它必须同时改 `.scratch/553/VERDICT.md` 的读数，否则棘轮就变成橡皮筋。
TWO_OR_MORE_STORIES = frozenset({
    "count", "erase", "examine", "give", "move", "open", "place", "promise",
    "read", "sign", "speak", "take", "unlock", "wait", "write",
})

#: 只在 1 支故事脚本里出现（声明都 ≥2，所以门禁看不见它们）。
#: 这 11 个不是「废物」，它们是**当前只有一种世界的方言**——按 2_GOAL 第 3 类，
#: 一个概念只在一个世界里成立，它就是那个世界的方言。
ONE_STORY_ONLY = frozenset({
    "announce", "call", "copy", "hail", "impound", "knock", "lock",
    "recognize", "retell", "shift", "touch",
})

#: 0 支脚本可见（可能只靠模型回路走到）。
NONE_IN_SCRIPTS = frozenset({
    "consult", "consume", "gesture", "introduce", "leave_scene",
    "prepare", "recall", "reflect", "reenter_scene",
})


def stories_using(verb: str) -> set[str]:
    """哪些故事的 scenario.py 里，这个动词静态可达。"""
    out = set()
    for story in v5_lint.story_dirs():
        module = story / "scenario.py"
        if not module.exists():
            continue
        try:
            verbs = v5_lint.script_verbs(module.read_text(encoding="utf-8"))
        except (SyntaxError, ValueError):
            continue
        if verb in verbs:
            out.add(story.name)
    return out


def split_by_evidence(verbs, story_root):
    """把一个动词集合按「几支脚本用到」分成 0 / 1 / ≥2 三堆。"""
    buckets = {"two_or_more": set(), "one": set(), "none": set()}
    for verb in verbs:
        module_counts = 0
        for story in sorted(p for p in story_root.iterdir() if p.is_dir()):
            module = story / "scenario.py"
            if not module.exists():
                continue
            try:
                found = v5_lint.script_verbs(module.read_text(encoding="utf-8"))
            except (SyntaxError, ValueError):
                continue
            if verb in found:
                module_counts += 1
        buckets["two_or_more" if module_counts >= 2 else
                "one" if module_counts == 1 else "none"].add(verb)
    return buckets


class ConceptEvidenceRatchetTests(unittest.TestCase):
    """真库的覆盖不能无声变动。"""

    def test_two_story_verbs_match_frozen_list(self):
        actual = {v for v in v5_lint.REGISTRY if len(stories_using(v)) >= 2}
        self.assertEqual(actual, set(TWO_OR_MORE_STORIES),
                         "脚本覆盖变了：要判断是进步还是退步，再改冻结名单与 VERDICT 读数")

    def test_one_story_verbs_match_frozen_list(self):
        actual = {v for v in v5_lint.REGISTRY if len(stories_using(v)) == 1}
        self.assertEqual(actual, set(ONE_STORY_ONLY))

    def test_no_story_verbs_match_frozen_list(self):
        actual = {v for v in v5_lint.REGISTRY if not stories_using(v)}
        self.assertEqual(actual, set(NONE_IN_SCRIPTS))

    def test_three_buckets_cover_the_whole_registry(self):
        """分堆不能漏也不能重 —— 防「只查了两堆就以为全查了」。"""
        two, one, none = (set(TWO_OR_MORE_STORIES), set(ONE_STORY_ONLY),
                          set(NONE_IN_SCRIPTS))
        self.assertEqual(two | one | none, set(v5_lint.REGISTRY))
        self.assertEqual(len(two) + len(one) + len(none), len(v5_lint.REGISTRY))

    def test_story_dirs_really_exist(self):
        """防口径反转：脚本读的目录必须就是门禁故事目录。"""
        names = {p.name for p in v5_lint.story_dirs()}
        self.assertTrue({"s1_last_bus", "s7_campus_12d"} <= names, names)


class EvidenceSplitReverseControlTests(unittest.TestCase):
    """R2：同一个分堆函数遇到「只在一支脚本里出现」必须归到 one，不是 two。"""

    SCENARIO = ('SCRIPTS = {"a": [("jia", "probe_only_one", {})]}\n')
    OTHER = 'SCRIPTS = {"a": []}\n'

    def test_single_story_verb_lands_in_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("zz_a", "zz_b"):
                (root / name).mkdir()
            (root / "zz_a" / "scenario.py").write_text(self.SCENARIO, encoding="utf-8")
            (root / "zz_b" / "scenario.py").write_text(self.OTHER, encoding="utf-8")
            buckets = split_by_evidence(["probe_only_one"], root)
        self.assertEqual(buckets, {"two_or_more": set(), "one": {"probe_only_one"},
                                   "none": set()})

    def test_same_verb_in_two_stories_lands_in_two(self):
        """对照组：同一个动词出现在两支脚本里，才该算通用。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("zz_a", "zz_b"):
                (root / name).mkdir()
                (root / name / "scenario.py").write_text(self.SCENARIO, encoding="utf-8")
            buckets = split_by_evidence(["probe_only_one"], root)
        self.assertEqual(buckets["two_or_more"], {"probe_only_one"})

    def test_absent_verb_lands_in_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "zz_a").mkdir()
            (root / "zz_a" / "scenario.py").write_text(self.OTHER, encoding="utf-8")
            buckets = split_by_evidence(["probe_absent"], root)
        self.assertEqual(buckets["none"], {"probe_absent"})


if __name__ == "__main__":
    unittest.main()
