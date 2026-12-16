"""第 4 类成功条件「被世界推动」在仓里的一条可执行判据。

`docs/2_GOAL.md`：`[角色]` 的动作要能追溯到它当时的上下文。
这条以前只在 `.scratch/` 里对**一份**轨迹读过：不在仓里、不是判据、无反向控制。

本模块把它做成可重复的断言，对象是**仓里已有**的真模型轨迹
（`stories/s7_campus_12d/runs/agent-*`）。三个前提是本单量出来的事实：

1. 仓里 `seed.yml` 是今天的，不是那些 run 当时用的。用仓里种子重放，**带事件的
   轨迹一条也过不去**（第一条就 digest 不符）；唯一「过」的是一条 0 事件的 run。
   所以本测试用 run.json 里嵌入的那份种子，并单独断言「仓里种子不可复核」这个事实。
2. 20 条真模型 run 里，**14 条**的 run.json 嵌了种子正文 + sha256（两者逐条对得上），
   s6 的 6 条一样都没有。没有种子的轨迹不可复核，不能算进分母。
3. 14 条里有 1 条（`campus-encounter`）events.jsonl 只有 2 字节（0 事件）：
   它没有可判对象，不能充当证据，但可以断言它确实为空。

全量核验实测 **29.2s**（13 条 × 3 种变异 × 12586 事件），所以默认就跑全量 —— 不再
设快/全双轨：一个只跑三条的默认值会让冻结表的其余十行变成没人验过的数字。
可核查的口径在 `tests/trace_grounding.py`（同目录，不引 `.scratch/`）。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import trace_grounding as tg  # noqa: E402

STORY = ROOT / 'stories' / 's7_campus_12d'
RUNS = STORY / 'runs'

#: 有嵌入种子、有事件、且能整条回放通（本单实测的 13 条）。
REPLAYABLE = (
    'agent-20261111T224558-22620-7fbef36b-campus-protocol-resume',
    'agent-20261111T231844-8780-6787cc8f-campus-causal-repair',
    'agent-20261112T002150-20408-5d253584-finite-everyday-choices',
    'agent-20261112T005703-21856-25f0634e-everyday-first-night',
    'agent-20261112T020646-28636-c8443223-continuity-next-morning',
    'agent-20261112T024430-23956-5eb4a4c0-night-affordances-to-morning',
    'agent-20261112T040703-20568-b92c1155-consequences-and-private-memory',
    'agent-20261112T045427-15996-29590adc-living-with-accepted-limits',
    'agent-20261112T055519-22524-3ab5487e-private-stakes-first-day',
    'agent-20261112T071014-5800-adf01f1d-courtyard-pilot',
    'agent-20261112T071404-14616-3b86c93e-campus-claimed-addresses-to-mar20',
    'agent-20261112T073358-26376-00984364-courtyard-pilot',
    'agent-20261112T075951-30820-5ae318f7-private-choices-after-dinner-advice',
)

#: 有嵌入种子但 events.jsonl 为空：零可判对象，不作证据。
ZERO_EVENT_RUNS = ('agent-20261111T223517-20368-79a22ea8-campus-encounter',)

#: 全量冻结读数（本单实测，事件条数 / 可判条数）。
FROZEN_EVENTS = {
    'agent-20261111T224558-22620-7fbef36b-campus-protocol-resume': 141,
    'agent-20261111T231844-8780-6787cc8f-campus-causal-repair': 764,
    'agent-20261112T002150-20408-5d253584-finite-everyday-choices': 214,
    'agent-20261112T005703-21856-25f0634e-everyday-first-night': 743,
    'agent-20261112T020646-28636-c8443223-continuity-next-morning': 954,
    'agent-20261112T024430-23956-5eb4a4c0-night-affordances-to-morning': 1206,
    'agent-20261112T040703-20568-b92c1155-consequences-and-private-memory': 1526,
    'agent-20261112T045427-15996-29590adc-living-with-accepted-limits': 2336,
    'agent-20261112T055519-22524-3ab5487e-private-stakes-first-day': 654,
    'agent-20261112T071014-5800-adf01f1d-courtyard-pilot': 30,
    'agent-20261112T071404-14616-3b86c93e-campus-claimed-addresses-to-mar20': 2955,
    'agent-20261112T073358-26376-00984364-courtyard-pilot': 59,
    'agent-20261112T075951-30820-5ae318f7-private-choices-after-dinner-advice': 1004,
}
FROZEN_JUDGED = {
    'agent-20261111T224558-22620-7fbef36b-campus-protocol-resume': 35,
    'agent-20261111T231844-8780-6787cc8f-campus-causal-repair': 192,
    'agent-20261112T002150-20408-5d253584-finite-everyday-choices': 67,
    'agent-20261112T005703-21856-25f0634e-everyday-first-night': 208,
    'agent-20261112T020646-28636-c8443223-continuity-next-morning': 243,
    'agent-20261112T024430-23956-5eb4a4c0-night-affordances-to-morning': 277,
    'agent-20261112T040703-20568-b92c1155-consequences-and-private-memory': 354,
    'agent-20261112T045427-15996-29590adc-living-with-accepted-limits': 478,
    'agent-20261112T055519-22524-3ab5487e-private-stakes-first-day': 151,
    'agent-20261112T071014-5800-adf01f1d-courtyard-pilot': 2,
    'agent-20261112T071404-14616-3b86c93e-campus-claimed-addresses-to-mar20': 586,
    'agent-20261112T073358-26376-00984364-courtyard-pilot': 3,
    'agent-20261112T075951-30820-5ae318f7-private-choices-after-dinner-advice': 195,
}
FROZEN_TOTAL_JUDGED = 2791

#: 仓里 seed.yml 在这些轨迹上一条也回放不通（本单实测）。
REPO_SEED_REPLAYABLE = 0


def _prepare(name: str):
    d = RUNS / name
    seed_text = tg.embedded_seed_text(d / 'run.json')
    if seed_text is None:
        raise unittest.SkipTest(f'{name} 的 run.json 没有嵌入种子')
    return tg.build_world(seed_text), tg.load_events(d / 'events.jsonl')


class SeedProvenanceTests(unittest.TestCase):
    """先钉住那个前提：仓里种子不能复核这些轨迹，run.json 里的才能。"""

    def test_repo_seed_cannot_replay_any_run_with_events(self):
        story_seed = (STORY / 'seed.yml').read_text(encoding='utf-8')
        builder = tg.build_world(story_seed)
        replays = 0
        for name in REPLAYABLE:
            events = tg.load_events(RUNS / name / 'events.jsonl')
            matched, broken = tg.replay_chain(builder, events)
            if broken is None:
                replays += 1
        self.assertEqual(replays, REPO_SEED_REPLAYABLE,
                         '仓里种子突然能复核了：请重测并更新这条冻结读数')

    def test_embedded_seed_matches_its_own_recorded_sha(self):
        for name in REPLAYABLE + ZERO_EVENT_RUNS:
            with self.subTest(run=name):
                d = RUNS / name
                text, recorded, _ = tg.seed_fields(d / 'run.json')
                self.assertIsNotNone(text, f'{name} 应有嵌入种子正文')
                self.assertIsNotNone(recorded, f'{name} 应记录种子 sha256')
                self.assertEqual(tg.hashlib.sha256(text.encode('utf-8')).hexdigest(),
                                 recorded, f'{name} 嵌入种子与记录的 sha256 不一致')

    def test_zero_event_run_is_not_counted_as_evidence(self):
        """一条零事件的 run 不能充当「动作可追溯」的任何证据。"""
        for name in ZERO_EVENT_RUNS:
            events = tg.load_events(RUNS / name / 'events.jsonl')
            self.assertEqual(len(events), 0, f'{name} 现在有事件了：请重测')


class GroundedActionTests(unittest.TestCase):
    """动作可知性：不可感知必须为 0；反向控制必须让它跳出 0。"""

    def test_replay_chain_closes(self):
        for name in REPLAYABLE:
            with self.subTest(run=name):
                builder, events = _prepare(name)
                self.assertEqual(len(events), FROZEN_EVENTS[name],
                                 f'{name} 事件条数变了：{len(events)}')
                matched, broken = tg.replay_chain(builder, events)
                self.assertIsNone(broken, f'{name} 回放链断了：{broken}')
                self.assertEqual(matched, len(events))

    def test_no_unperceivable_action(self):
        for name in REPLAYABLE:
            with self.subTest(run=name):
                builder, events = _prepare(name)
                r = tg.measure(builder, events)
                self.assertEqual(r['judged'], FROZEN_JUDGED[name],
                                 f'{name} 可判条数变了：{r["judged"]}')
                self.assertEqual(r['missing'], 0,
                                 f'{name} 出现不可感知动作：{r["missing_rows"][:3]}')

    def test_sealing_containers_makes_the_judgement_red(self):
        """反向控制：把 target 的祖先容器全封，可感知必须下降。"""
        seen_teeth = 0
        for name in REPLAYABLE:
            builder, events = _prepare(name)
            base = tg.measure(builder, events)
            if base['judged'] == 0:
                continue
            sealed = tg.seal_targets(builder, events)
            with self.subTest(run=name):
                self.assertGreater(sealed['mutations'], 0, '变异没施加到任何实体')
                self.assertGreater(sealed['missing'], 0,
                                   '封住容器后仍没有任何动作变红：判据没有牙')
            seen_teeth += 1
        self.assertGreater(seen_teeth, 0)


class FrozenTotalsTests(unittest.TestCase):
    """冻结读数自洽：每条 run 的可判数不超过它的事件数，合计对得上。

    它不替代上面的重算（那些断言跑全量）；它防的是「改了名单却没改数字」。
    """

    def test_tables_cover_exactly_the_replayable_runs(self):
        self.assertEqual(set(FROZEN_EVENTS), set(REPLAYABLE))
        self.assertEqual(set(FROZEN_JUDGED), set(REPLAYABLE))

    def test_judged_never_exceeds_events_and_totals_match(self):
        for name in REPLAYABLE:
            self.assertLessEqual(FROZEN_JUDGED[name], FROZEN_EVENTS[name], name)
        self.assertEqual(sum(FROZEN_JUDGED.values()), FROZEN_TOTAL_JUDGED)
        # 实测合计（batch2 逐 run 报出的事件数相加）：13 条共 12586 个事件。
        # 早先这里写过 13586，是我拍脑袋的，不是量出来的 —— 判据自己拓出来了。
        self.assertEqual(sum(FROZEN_EVENTS.values()), 12586)


if __name__ == '__main__':
    unittest.main()
