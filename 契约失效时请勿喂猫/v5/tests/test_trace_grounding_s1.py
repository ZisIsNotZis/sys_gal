"""第 4 类「被世界推动」：这条判据是不是只对 s6/s7 成立。

`docs/2_GOAL.md` 第 4 类要求 `[角色]` 的动作能追溯回它当时的上下文。仓里现有两条
可执行判据（`test_trace_grounding.py` 的 s7、`test_trace_grounding_s6.py` 的 s6）
都只能量 deepseek 时代的两个世界。于是有两个问题从来没被量过：

1. 这条判据本身是**世界无关**的，还是 s6/s7 的方言？
2. 仓里那批更早的模型局（s1/s2，`github_copilot/gpt-6-luna` 与 `baseline`，
   2026-10-20/23）能不能也算第 4 类证据？不加新世界、不花钱。

本文件把量出来的答案钉住，两个方向各一条：

- **s1 能算**：它的唯一模型局（`...github_copilot_gpt-6-luna`）用仓里今天的
  `stories/s1_last_bus/seed.yml` 回放 **10/10** 成功，判据下的 3 条动作
  全部可感知、不可感知 **0**。这是**第二个模型族**上的第 4 类证据。
- **s2 不能算**：它的四条模型局的 `run.json` **都没有嵌入种子**（与 s1 一样），
  而仓里今天的 `stories/s2_borrow_note/seed.yml` 回放它们时**首条就 digest 不符**
  （matched=0）。没有当时那份种子 ⇒ 不可复核 ⇒ 不能当第 4 类证据。

这两个结论放在一起才完整：**能不能回放取决于「仓里种子是不是当时那份」，
不取决于世界**。s1 的种子没变过，所以能；s2 的种子变过，所以不能。

反向控制（否则上面的 0 不可信）：
R1 三种改种子（`start_clock+999` / 拿掉最后一个 object / 翻转一个 closed）
   各自都让回放断在第 1 条 —— 证明 `replay_chain` 真的在比 `digest_after`。
R2 拿一个世界里不存在的 target 去判，必须判「不可感知」。
R3 判据必须真的判了东西（judged>0）：一条全 0 的读数不能当证据。

本机需要 zstd 二进制（`v5/.tools/zstd.exe` 或 PATH 上的 `zstd`）；都没有时跳过，
那是环境缺陷，不是判据成立。
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402
import trace_grounding as tg  # noqa: E402
from engine.core import apply_atom  # noqa: E402
from engine.events import Event  # noqa: E402

PACKS = ROOT / "runs"
S1_PACK = PACKS / "s1_last_bus-agent-20261023T205621-1483647-github_copilot_gpt-6-luna.jsonl.zst"
S2_PACKS = (
    "s2_borrow_note-agent-20261020T234503-2666641-github_copilot_gpt-6-luna.jsonl.zst",
    "s2_borrow_note-agent-20261020T234644-2669938-baseline.jsonl.zst",
    "s2_borrow_note-agent-20261020T234959-2684263-baseline2.jsonl.zst",
    "s2_borrow_note-agent-20261020T235109-2684263-pressure2.jsonl.zst",
)

#: 本单实测的冻结读数（s1 唯一模型局）。
FROZEN_S1 = {"events": 10, "judged": 3, "perceivable": 3, "missing": 0}


def _zstd() -> str | None:
    found = shutil.which("zstd")
    if found:
        return found
    local = ROOT / ".tools" / ("zstd.exe" if os.name == "nt" else "zstd")
    return str(local) if local.exists() else None


ZSTD = _zstd()


def read_pack(path: Path) -> tuple[dict, dict[str, bytes]]:
    raw = subprocess.run([ZSTD, "-d", "-q", "-c", str(path)],
                         capture_output=True, check=True).stdout
    records = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return records[0], {r["name"]: r["text"].encode("utf-8")
                        for r in records[1:] if r.get("type") == "file"}


def parse_events(raw: bytes) -> list[Event]:
    """两种局的件名不同（events.jsonl / *.events.json），内容也可能是一行或一个数组。"""
    text = raw.decode("utf-8").strip()
    if not text:
        return []
    rows: list = []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if data is None:
        for line in text.splitlines():
            if line.strip():
                obj = json.loads(line)
                rows.extend(obj if isinstance(obj, list) else [obj])
    elif isinstance(data, dict):
        rows = data.get("events") or [data]
    else:
        for obj in data:
            rows.extend(obj if isinstance(obj, list) else [obj])
    return [Event.from_json(r) for r in rows if isinstance(r, dict) and "id" in r]


def story_seed(story: str) -> str:
    return (ROOT / "stories" / story / "seed.yml").read_text(encoding="utf-8")


@unittest.skipIf(ZSTD is None, "本机没有 zstd（v5/.tools/ 或 PATH），读不了打包轨迹")
class S1ModelRunIsFourthCategoryEvidenceTests(unittest.TestCase):
    """s1 的唯一模型局：回放闭合、判据有判对象、不可感知为 0。"""

    @classmethod
    def setUpClass(cls):
        cls.meta, cls.files = read_pack(S1_PACK)
        cls.seed = story_seed("s1_last_bus")
        cls.events = parse_events(cls.files["events.jsonl"])

    def test_this_run_was_decided_by_a_model_not_a_script(self):
        """否则「被世界推动」量的是作者的脚本，不是人物的选择。"""
        run = json.loads(self.files["run.json"])
        decided = [item for item in run["items"] if item.get("decided_by") == "agent"]
        self.assertEqual(len(decided), 9, "这一局的 9 个动作必须全部由模型决定")
        self.assertEqual({item.get("context_used") for item in decided}, {True})
        self.assertEqual(run["spend"]["model"], "github_copilot/gpt-6-luna")

    def test_replay_chain_closes_from_the_repo_seed(self):
        """仓里今天的种子就是当时那份，不然这条断言会红。"""
        builder = tg.build_world(self.seed)
        matched, first_bad = tg.replay_chain(builder, self.events)
        self.assertIsNone(first_bad, f"回放断在第 {matched} 条：{first_bad}")
        self.assertEqual(matched, FROZEN_S1["events"])

    def test_no_unperceivable_action(self):
        builder = tg.build_world(self.seed)
        reading = tg.measure(builder, self.events)
        self.assertEqual(reading["judged"], FROZEN_S1["judged"])
        self.assertEqual(reading["perceivable"], FROZEN_S1["perceivable"])
        self.assertEqual(reading["missing"], FROZEN_S1["missing"], reading["missing_rows"])

    def test_the_judgement_actually_judged_something(self):
        """全 0 的读数不能当「没有不可感知动作」的证据。"""
        builder = tg.build_world(self.seed)
        reading = tg.measure(builder, self.events)
        self.assertGreater(reading["judged"], 0)
        self.assertEqual(len(self.events), FROZEN_S1["events"])

    def test_sealing_containers_makes_the_judgement_red(self):
        """反向控制：把 target 的祖先容器全封，不可感知必须离开 0。"""
        builder = tg.build_world(self.seed)
        sealed = tg.seal_targets(builder, self.events)
        self.assertGreater(sealed["mutations"], 0, "变异没施加到任何实体")
        self.assertGreater(sealed["missing"], 0, "封了容器仍全部可感知 ⇒ 判据读不到「看不见」")


@unittest.skipIf(ZSTD is None, "本机没有 zstd（v5/.tools/ 或 PATH），读不了打包轨迹")
class ReplayControlTests(unittest.TestCase):
    """R1：改种子必须让回放断掉；否则上面那个 10/10 是空转。"""

    @classmethod
    def setUpClass(cls):
        _meta, files = read_pack(S1_PACK)
        cls.seed = story_seed("s1_last_bus")
        cls.events = parse_events(files["events.jsonl"])

    def _replay(self, mutated: dict):
        builder = tg.build_world(yaml.safe_dump(mutated, allow_unicode=True))
        return tg.replay_chain(builder, self.events)

    def test_baseline_closes(self):
        matched, first_bad = self._replay(yaml.safe_load(self.seed))
        self.assertIsNone(first_bad)
        self.assertEqual(matched, FROZEN_S1["events"])

    def test_shifting_the_start_clock_breaks_the_replay(self):
        seed = yaml.safe_load(self.seed)
        seed["start_clock"] = seed["start_clock"] + 999
        matched, first_bad = self._replay(seed)
        self.assertIsNotNone(first_bad, "改了起始时钟还能整条回放 ⇒ 回放没在比摘要")
        self.assertLess(matched, FROZEN_S1["events"])

    def test_removing_an_object_breaks_the_replay(self):
        seed = yaml.safe_load(self.seed)
        seed["objects"] = seed["objects"][:-1]
        matched, first_bad = self._replay(seed)
        self.assertIsNotNone(first_bad, "少了一件物件还能整条回放 ⇒ 回放没在比世界")
        self.assertLess(matched, FROZEN_S1["events"])

    def test_flipping_a_closed_state_breaks_the_replay(self):
        seed = copy.deepcopy(yaml.safe_load(self.seed))
        flipped = 0
        for row in seed.get("objects") or []:
            state = row.get("state")
            if isinstance(state, dict) and "closed" in state:
                state["closed"] = not state["closed"]
                flipped += 1
        self.assertGreater(flipped, 0, "这份种子里没有 closed 状态可翻 ⇒ 变异站点写错了")
        matched, first_bad = self._replay(seed)
        self.assertIsNotNone(first_bad, "改了开关状态还能整条回放 ⇒ 回放没在比世界")
        self.assertLess(matched, FROZEN_S1["events"])

    def test_a_target_that_is_not_in_the_world_is_not_perceivable(self):
        """R2：判据对「世界里没有它」必须报不可感知，不能默认放行。"""
        world = tg.build_world(self.seed)()
        actor = self.events[0].actor
        ghost = Event.from_json({"id": 999, "at": 0, "kind": "intent", "actor": actor,
                                "what": "read", "atoms": [],
                                "note": {"target": "__ghost_entity__"}})
        judged, good, detail = tg.judge(world, ghost)
        self.assertTrue(judged)
        self.assertFalse(good, detail)


@unittest.skipIf(ZSTD is None, "本机没有 zstd（v5/.tools/ 或 PATH），读不了打包轨迹")
class S2ModelRunsCannotCountTests(unittest.TestCase):
    """s2 四条模型局：无嵌入种子 + 仓里种子回放不通 ⇒ 不能当第 4 类证据。

    这一组是**负向**的：它钉的是「我们不把不可复核的东西算进分母」。
    谁哪天补上了 s2 当时的种子（或重跑一局带种子的），这里会红并要求更新结论。
    """

    def test_none_of_the_s2_model_packs_embed_a_seed(self):
        for name in S2_PACKS:
            pack = PACKS / name
            self.assertTrue(pack.exists(), name)
            _meta, files = read_pack(pack)
            self.assertIn("run.json", files)
            self.assertNotIn(b"configured_seed_text", files["run.json"],
                             "run.json 里出现了种子字段：更新本类与 VERDICT")

    def test_repo_seed_cannot_replay_any_s2_model_pack(self):
        seed = story_seed("s2_borrow_note")
        for name in S2_PACKS:
            _meta, files = read_pack(PACKS / name)
            events = parse_events(files["events.jsonl"])
            self.assertGreater(len(events), 0, f"{name} 没有事件，就不能当证据")
            matched, first_bad = tg.replay_chain(tg.build_world(seed), events)
            self.assertIsNotNone(
                first_bad,
                f"{name} 竟能用仓里种子整条回放（{matched} 条）：那它就该算第 4 类证据，"
                f"本类与 VERDICT 必须更新")

    def test_s1_and_s2_differ_only_in_whether_the_seed_still_matches(self):
        """两个世界同一批工具、同一种「无嵌入种子」的 run.json；差别只在种子变没变过。"""
        _meta, s1_files = read_pack(S1_PACK)
        self.assertNotIn(b"configured_seed_text", s1_files["run.json"])
        s1_events = parse_events(s1_files["events.jsonl"])
        _m, bad1 = tg.replay_chain(tg.build_world(story_seed("s1_last_bus")), s1_events)
        self.assertIsNone(bad1, "s1 的种子变过的话，它也不该算 —— 这条就是判准")


if __name__ == "__main__":
    unittest.main()
