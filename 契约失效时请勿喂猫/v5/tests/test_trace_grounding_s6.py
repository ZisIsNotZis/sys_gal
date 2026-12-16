"""第 4 类「被世界推动」在**第二个世界**上的读数（s6_parcel_station）。

`tests/test_trace_grounding.py` 只量了 s7_campus_12d 一个世界。`docs/2_GOAL.md` 第 3 类要的
是「同一套概念在两个完全不同的世界都成立」，所以第 4 类不能只有一个世界的证据。
本模块把 s6 的真模型轨迹钉成断言。
四个前提都是量出来的（口径与过程见 `.scratch/next/CRITERIA.md`、`VERDICT.md`）：

1. s6 六条真模型 run 里 **5 条**嵌了 `configured_seed_text` + `configured_seed_sha256`，
   5/5 自洽，正文 5407 字节、sha256 前缀 `6d53e55655114249`（五条同一份）。
   第六条 `first-contact` 连 `provenance` 键都没有（旧格式）。
2. 仓里今天的 `seed.yml` 是 9046 字节，**不是**当时那份 ⇒ 不能用仓内种子复核。
3. 4 条能整条回放（4713 事件），1 条（`parcel-morning-continuity`）断在事件 #528：
   当时引擎把一个物件放进了它自己（`{"e":"counter_pen","op":"move","to":"counter_pen"}`），
   而拒绝这种边的守卫是 2026-11-12 02:22/02:33 两个提交才有的，这条 run 是 02:07 起的。
   所以它是**历史坏账**，不是当前引擎的回归；本测试把「它回放不通」这个事实钉住，
   防止有人把它当成漏掉的证据重新算进去。
4. 4 条上的动作可知性：985 条可判，不可感知 **0**；封祖先容器的反向控制 4/4 变红。

全量实测约 12s（含流式读 431MB run.json），所以默认就跑全量。
"""

from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import trace_grounding as tg  # noqa: E402

STORY = ROOT / 'stories' / 's6_parcel_station'
RUNS = STORY / 'runs'

#: 嵌了种子、且能整条回放通的四条。
REPLAYABLE = (
    'agent-20261111T214326-31096-9cdd49d2-consequences',
    'agent-20261112T011512-4908-ed075b42-parcel-next-morning',
    'agent-20261112T040820-32548-6d9a6eec-parcel-three-day-consequences',
    'agent-20261112T045428-26776-ebe81f62-parcel-accepted-responsibility',
)

#: 有种子（sha 自洽），但当时的世界已经坏了：前 528 个事件对得上，之后自环。
BROKEN_BY_SELF_LOOP = ('agent-20261112T020751-30816-acdc053b-parcel-morning-continuity',)

#: 没有种子：旧格式 run.json，连 provenance 键都没有。
NO_SEED = ('agent-20261111T212848-26028-0fe7ac85-first-contact',)

SEED_TEXT_LEN = 5407
SEED_SHA256 = '6d53e55655114249fb8f70f5106d35d9f1778ab7cab2960f5481b340c9bc444e'
REPO_SEED_SIZE = 9046

FROZEN_EVENTS = {
    'agent-20261111T214326-31096-9cdd49d2-consequences': 371,
    'agent-20261112T011512-4908-ed075b42-parcel-next-morning': 527,
    'agent-20261112T040820-32548-6d9a6eec-parcel-three-day-consequences': 1339,
    'agent-20261112T045428-26776-ebe81f62-parcel-accepted-responsibility': 2476,
}
FROZEN_JUDGED = {
    'agent-20261111T214326-31096-9cdd49d2-consequences': 110,
    'agent-20261112T011512-4908-ed075b42-parcel-next-morning': 147,
    'agent-20261112T040820-32548-6d9a6eec-parcel-three-day-consequences': 317,
    'agent-20261112T045428-26776-ebe81f62-parcel-accepted-responsibility': 411,
}
FROZEN_TOTAL_JUDGED = 985

#: 自环第一次出现的事件下标与那一刻的事件 id（逐原子定位得到）。
SELF_LOOP_EVENT_INDEX = 528
SELF_LOOP_ID = 529


def _seed(run: str):
    return tg.seed_fields(RUNS / run / 'run.json')[:2]


def _prepare(run: str):
    text, _ = _seed(run)
    if text is None:
        raise unittest.SkipTest(f'{run} 没有嵌入种子')
    return tg.build_world(text), tg.load_events(RUNS / run / 'events.jsonl')


class SeedProvenanceTests(unittest.TestCase):
    """先钉前提：种子在 run.json 里且自洽；仓里种子不是当时那份。"""

    def test_five_of_six_runs_carry_a_self_consistent_seed(self):
        names = REPLAYABLE + BROKEN_BY_SELF_LOOP
        self.assertEqual(len(names), 5)
        for run in names:
            with self.subTest(run=run):
                text, recorded = _seed(run)
                self.assertIsNotNone(text, f'{run} 应嵌入种子正文')
                self.assertEqual(len(text), SEED_TEXT_LEN, f'{run} 种子长度变了')
                self.assertEqual(hashlib.sha256(text.encode('utf-8')).hexdigest(),
                                 SEED_SHA256, f'{run} 嵌入种子与冻结的 sha256 不一致')
                self.assertEqual(recorded, SEED_SHA256,
                                 f'{run} 记录的 sha256 与正文不符')

    def test_old_format_run_has_no_seed_at_all(self):
        """first-contact 是旧格式：不是「种子丢了」，是当时就没写 provenance。"""
        for run in NO_SEED:
            with self.subTest(run=run):
                text, recorded = _seed(run)
                self.assertIsNone(text, f'{run} 现在有种子了：请重测并更新本表')
                self.assertIsNone(recorded)

    def test_repo_seed_is_not_that_seed(self):
        seed = STORY / 'seed.yml'
        self.assertEqual(seed.stat().st_size, REPO_SEED_SIZE,
                         '仓里 seed.yml 变了：本表的前提要重测')
        text, _ = _seed(REPLAYABLE[0])
        self.assertNotEqual(seed.read_text(encoding='utf-8'), text,
                            '仓里种子恰好等于当时种子：那 REPO_SEED_SIZE 这条前提就错了')

    def test_seed_far_past_the_first_block_is_still_found(self):
        """回归守卫：种子字段落在 1MB 块边界之后时，仍必须取到。

        `find_string` 旧版算绝对偏移用 `base + at`，忘了减 `carry` 长度（上下块重叠 23 字节）。
        s7 的 14 条种子全在前 1MB 内、carry 为空，所以那个 bug 从没暴露；
        s6 五条种子在 36–427MB 处，每条都偏 23 字节 ⇒ 六条全被判成「没有种子」，
        于是「第二个世界不可复核」这个错结论被写进了上轮交付。
        本测试要求：至少三条 s6 run 的种子字段落在前 1MB 之后，且能取到。
        """
        late = 0
        for run in REPLAYABLE + BROKEN_BY_SELF_LOOP:
            path = RUNS / run / 'run.json'
            text, _, early = tg.seed_fields(path)
            if not early:
                late += 1
                self.assertIsNotNone(text, f'{run} 的种子越过首块后就找不到了')
        self.assertGreaterEqual(late, 3, '没有足够的跨块样本：这条守卫失去对象')


class GroundedActionTests(unittest.TestCase):
    """第二个世界上的动作可知性：不可感知 0；反向控制必须让它变红。"""

    def test_replay_chain_closes(self):
        for run in REPLAYABLE:
            with self.subTest(run=run):
                builder, events = _prepare(run)
                self.assertEqual(len(events), FROZEN_EVENTS[run],
                                 f'{run} 事件条数变了：{len(events)}')
                matched, broken = tg.replay_chain(builder, events)
                self.assertIsNone(broken, f'{run} 回放链断了：{broken}')
                self.assertEqual(matched, len(events))

    def test_no_unperceivable_action(self):
        total = 0
        for run in REPLAYABLE:
            with self.subTest(run=run):
                builder, events = _prepare(run)
                r = tg.measure(builder, events)
                self.assertEqual(r['judged'], FROZEN_JUDGED[run],
                                 f'{run} 可判条数变了：{r["judged"]}')
                self.assertEqual(r['missing'], 0,
                                 f'{run} 出现不可感知动作：{r["missing_rows"][:3]}')
                total += r['judged']
        self.assertEqual(total, FROZEN_TOTAL_JUDGED)

    def test_sealing_containers_makes_the_judgement_red(self):
        red = 0
        for run in REPLAYABLE:
            builder, events = _prepare(run)
            sealed = tg.seal_targets(builder, events)
            with self.subTest(run=run):
                self.assertGreater(sealed['mutations'], 0, '变异没施加到任何实体')
                self.assertGreater(sealed['missing'], 0,
                                   '封住容器后仍没有任何动作变红：判据没有牙')
            red += 1
        self.assertEqual(red, len(REPLAYABLE))


class SelfLoopRunTests(unittest.TestCase):
    """那条 02:07 起的 run 永久不可回放：钉住事实，防被当成漏掉的证据。"""

    def test_it_breaks_on_an_object_placed_into_itself(self):
        from engine.core import apply_atom
        run = BROKEN_BY_SELF_LOOP[0]
        text, _ = _seed(run)
        self.assertIsNotNone(text)
        events = tg.load_events(RUNS / run / 'events.jsonl')
        world = tg.build_world(text)()
        broken_at = None
        atom_seen = None
        for i, ev in enumerate(events):
            for atom in ev.atoms:
                try:
                    apply_atom(world, atom)
                except ValueError:
                    broken_at, atom_seen = i, atom
                    break
            if broken_at is not None:
                break
        self.assertIsNotNone(broken_at, '这条 run 现在能整条回放了：请重测')
        self.assertEqual(atom_seen['op'], 'move')
        self.assertEqual(atom_seen['e'], atom_seen['to'],
                         '这次的失败不是自环：请重新定位')
        self.assertEqual(broken_at, SELF_LOOP_EVENT_INDEX,
                         f'断点位置变了：{broken_at}')
        self.assertEqual(int(events[broken_at].id), SELF_LOOP_ID)

    def test_the_guard_that_would_have_stopped_it_exists_today(self):
        """`place` 规则今天自带「不能放进自身」的拒绝；当时没有。"""
        src = (ROOT / 'library' / 'concepts.py').read_text(encoding='utf-8')
        self.assertIn('不能把物件放进它自身', src,
                      'place 的自环拒绝被删了：那是回归，不是本测试过时')


if __name__ == '__main__':
    unittest.main()
