"""M2：结构检查本身也要有门（不然它只是文档里的一句话）。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import v5_lint  # noqa: E402


class LintTests(unittest.TestCase):
    def test_strict_lint_is_green(self):
        self.assertEqual(v5_lint.main(["--strict"]), 0)

    def test_reserved_entity_ids_are_rejected(self):
        seed = {"start_clock": 0, "objects": [{"id": "note", "name": "某物"}]}
        import tempfile

        import yaml
        with tempfile.TemporaryDirectory() as tmp:
            story = Path(tmp) / "zz_probe"
            story.mkdir()
            (story / "seed.yml").write_text(yaml.safe_dump(seed, allow_unicode=True), encoding="utf-8")
            (story / "scenario.py").write_text("# probe\n", encoding="utf-8")
            original = v5_lint.story_dirs
            v5_lint.story_dirs = lambda: [story]
            try:
                fails: list[str] = []
                warns: list[str] = []
                v5_lint.check_seed_shape(fails, warns)
            finally:
                v5_lint.story_dirs = original
        self.assertTrue(any("与引擎词汇同名" in f for f in fails), fails)


class ImperativePrecisionTests(unittest.TestCase):
    """祈使判据要有牙：真祈使照旧抓出，叙述性命中不再算。

    旧判据是纯子串匹配（`if word in text`），所以叙述句「记得住的脸不多」
    「不能让别人替我掩盖来路」「没有让任何人知道」都被判成作者在推角色。
    """

    #: 旧判据抓到过的真阳性：改后必须仍然被抓出（防止把门禁改松）。
    #: 末三条是本轮补的：「别让他碰那批货」「你该问一声」以前漏报；
    #: 「别让雨打湿了那页纸」以前被当成叙述性夹具，其实整句是禁止句。
    TRUE_IMPERATIVES = (
        "让乙把借条交出来。",
        "你必须现在就走。",
        "务必到场。",
        "你应当把门关上。",
        "你应该先问一声。",
        "你得让他去。",
        "要让他自己去问。",
        "记得把门带上。",
        "别让他碰那批货。",
        "你该问一声。",
        "别让雨打湿了那页纸。",
    )

    #: 叙述性命中：改后必须不再被抓出。
    #: 「别让…」已移入真阳性：「别」是禁止副词，不是否定词。
    #: 末两条守住本轮新补的 `得 / 该`：`得` 在「磨得发亮」里是补语标记，
    #: `该` 在「该地」里是指代，两者都不是祈使。
    FALSE_POSITIVES = (
        "你在门口迎客，记得住的脸不多，来的都是客。",
        "不能让别人替我掩盖来路。",
        "没有让任何人知道他回来过。",
        "谁都记得那天下过雨。",
        "他记得起那页纸的味道。",
        "拉链头磨得发亮。",
        "关于该地的说法不一。",
    )

    #: 已知修不掉的：无否定的「你记得…」在不做句法分析时与祈使同形。
    #: 这里**钉住它仍会被报**，不假装已经消除，也不允许将来悄悄变成「已修」。
    KNOWN_AMBIGUOUS = ("你记得交到了柜台。",)

    def test_real_imperatives_are_still_caught(self):
        for sentence in self.TRUE_IMPERATIVES:
            with self.subTest(sentence=sentence):
                self.assertTrue(v5_lint.imperative_hits(sentence), sentence)

    def test_narrative_uses_are_not_flagged(self):
        for sentence in self.FALSE_POSITIVES:
            with self.subTest(sentence=sentence):
                self.assertEqual(v5_lint.imperative_hits(sentence), [], sentence)

    def test_known_ambiguity_is_still_flagged_not_silently_dropped(self):
        for sentence in self.KNOWN_AMBIGUOUS:
            with self.subTest(sentence=sentence):
                self.assertEqual(v5_lint.imperative_hits(sentence), ["记得"], sentence)

    def test_seed_check_flags_the_imperative_and_spares_the_narrative(self):
        """走 check_seed_shape 的真实判罚点，而不是只测辅助函数。"""
        import tempfile

        import yaml
        seed = {
            "start_clock": 0,
            "people": [
                {"id": "a", "name": "甲", "prose": "让乙把借条交出来。"},
                {"id": "b", "name": "乙", "prose": "记得住的脸不多，来的都是客。",
                 "state": {"mood": "不能让别人替我掩盖来路"}},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            story = Path(tmp) / "zz_probe309"
            story.mkdir()
            (story / "seed.yml").write_text(
                yaml.safe_dump(seed, allow_unicode=True), encoding="utf-8")
            (story / "scenario.py").write_text("# probe\n", encoding="utf-8")
            original = v5_lint.story_dirs
            v5_lint.story_dirs = lambda: [story]
            try:
                fails: list[str] = []
                warns: list[str] = []
                v5_lint.check_seed_shape(fails, warns)
            finally:
                v5_lint.story_dirs = original
        imperative_warns = [w for w in warns if "祈使词" in w]
        self.assertEqual(len(imperative_warns), 1, imperative_warns)
        self.assertIn("zz_probe309: a ", imperative_warns[0])
        self.assertIn("让", imperative_warns[0])

    def test_real_corpus_has_no_narrative_false_positive(self):
        fails: list[str] = []
        warns: list[str] = []
        v5_lint.check_seed_shape(fails, warns)
        self.assertEqual([w for w in warns if "祈使词" in w], [])


if __name__ == "__main__":
    unittest.main()
