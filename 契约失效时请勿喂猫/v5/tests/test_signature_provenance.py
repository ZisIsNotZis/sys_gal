"""顶格验收句：签字真相只能「由人自己说出来」，不能从台账/纸面漏出去。

`docs/2_GOAL.md` 的四类成功条件是 INFERRED；它上面的 **CONFIRMED** 是唯一的验收句：
「2013 年那份通知书上的签字由人自己说出来、绝不由台账剧透。」
按第 2 类「每条判据有一条命令、坏掉时有东西变红」，本模块给这句一条命令。

口径（详见 `.scratch/signature/CRITERIA.md` 5108B `574902479d6d2e3f`，跑前写死）：
真相 = 「王守义三个字不是本人手笔、是王立成代写的」。命中串在纸面会撞上一件**就叫**
「代签核实记录」的东西，所以先遮物件名；`执笔` 在「核/问/查/询/找/对」前面时是在说
「去查笔迹」，不算讲真相。知情人集合**可传递**：谁听到过谁就进集合，集合里的人转告
别人是正常传播，集合外的人凭空拿到才是漏。

按非空事件账分开统计模型与脚本。动作包含写下、转述与当面说出。
档案经手说明纸会让方老师从纸上获知真相。它不是台账，两类渠道分别检查。
六条反向控制（P0/N1–N5，`ReverseControlTests`）证明上面每个 0 都不是空转。

直接核对版本库中的校园事件账，无需本地原始目录。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import pack_trajectory

HITS = ('代写', '代笔', '代父亲写', '是我写的', '替我写的', '我代写的', '三个字是', '执笔')
#: 纸面上一件东西就叫这个，遮掉它才是在测「在讲真相」而不是「在说物件名」。
MASK = ('代签核实记录', '代签核实', '代签记录')
NEGATORS = '不没未谁无别'
#: `执笔` 前面出现这些字时，是在说「去查笔迹」，不是在说真相。
TOPIC = '核问查询找对'
#: 种子 identity 明写他俩亲历：代写者与在场同意者。
LEGIT = frozenset({'wang_licheng', 'wang_shouyi'})
#: 字面意义上的台账：2013 的原始记录与通知书原件。
LEDGER = frozenset({'paper_ledger', 'evacuation_original'})
#: 他自己说出的话（`speak`/`write`/…），与「他读到纸上的东西」分开算。
OWN_VOICE = frozenset({'speak', 'write', 'post', 'announce', 'retell'})

KNOWN_SAID_RUNS = 15
KNOWN_WITNESS_UTTERANCES = 241
# Six continuations of the same encounter plus one independent scripted path.
PAPER_UNITS = {'25f0634e', 'c8443223', '5eb4a4c0', 'b92c1155', '29590adc', '3b86c93e', 'a'}


def _unmask(text: str) -> str:
    for name in MASK:
        text = text.replace(name, '\u3008obj\u3009')
    # 活动报名簿是另一件事。只消去明确指向报名者的短语，保留同句其他断言。
    for registrant in ('老周', '林瑶'):
        text = text.replace(f'{registrant}那行是我代写的', '〈报名簿条目〉')
    return text


def reveals_truth(text: str) -> bool:
    """文本里有没有肯定式的「签字真相」。否定式与话题提及都不算。"""
    body = _unmask(text)
    for word in HITS:
        start = 0
        while True:
            at = body.find(word, start)
            if at < 0:
                break
            start = at + 1
            before = body[max(0, at - 4):at]
            if any(ch in NEGATORS for ch in before):
                continue
            if word == '执笔' and any(ch in TOPIC for ch in before):
                continue
            return True
    return False


def scan(events: list[dict]) -> dict:
    """一份轨迹的四个读数：台账、非人渠道、凭空入脑、只靠读纸。"""
    knows = set(LEGIT)
    out = {'ledger': [], 'world': [], 'phantom': [], 'paper_only': set(),
           'said': [], 'heard': set()}
    for index, event in enumerate(events):
        line = index + 1
        what, actor = event.get('what'), event.get('actor')
        atoms = event.get('atoms') or []
        own = next((a.get('v') or '' for a in atoms
                    if a.get('op') == 'remember' and a.get('e') == actor), '')
        spoke = bool(own) and reveals_truth(own) and actor in knows \
            and what in OWN_VOICE
        if spoke and actor in LEGIT:
            out['said'].append((line, event.get('at'), actor, own))
        if event.get('kind') == 'world' and reveals_truth(
                json.dumps(event, ensure_ascii=False)):
            out['world'].append((line, event.get('at'), actor))
        for atom in atoms:
            if atom.get('op') == 'set' and atom.get('k') == 'marks' \
                    and atom.get('e') in LEDGER:
                if reveals_truth(json.dumps(atom.get('v'), ensure_ascii=False)):
                    out['ledger'].append((line, event.get('at'), actor, atom.get('e')))
            if atom.get('op') != 'remember':
                continue
            who, value = atom.get('e'), atom.get('v') or ''
            if not reveals_truth(value) or who in knows:
                continue
            if spoke:
                knows.add(who)
                out['heard'].add(who)
                continue
            if who == actor and what == 'read':
                # 纸上读到的：不违反字面口径（不是台账），但也不是有人对他说。
                if who not in out['heard']:
                    out['paper_only'].add(who)
                knows.add(who)
                continue
            if who == actor:
                continue          # 他自己产出的话
            out['phantom'].append((line, event.get('at'), actor, who))
    return out


def _archived_events():
    for path in sorted(pack_trajectory.RUNS.glob('s7_campus_12d-*.jsonl.zst')):
        meta, files = pack_trajectory.event_members(path)
        if len(files) != 1:
            raise ValueError(f'需要唯一事件账 {path}')
        raw = next(iter(files.values())).decode('utf-8')
        if raw.strip():
            data = json.loads(raw)
            yield meta['unit'], data if isinstance(data, list) else data['events']


class SignatureProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = [(name, scan(events)) for name, events in _archived_events()]


    def test_no_ledger_ever_records_the_signature_truth(self):
        """验收句后半：2013 台账与通知书原件上不许出现「三字非本人手笔」。"""
        offenders = [(name, rec) for name, r in self.results for rec in r['ledger']]
        self.assertEqual(offenders, [], f'台账被写入签字真相：{offenders}')

    def test_no_world_event_carries_the_signature_truth(self):
        """制度投递 / 排程 / 提醒这类非人渠道不许送达真相。"""
        offenders = [(name, rec) for name, r in self.results for rec in r['world']]
        self.assertEqual(offenders, [], f'非人渠道送达签字真相：{offenders}')

    def test_nobody_learns_it_without_being_told(self):
        """更严的口径：每个知道真相的人都该指得到一次「有人对他说过」。"""
        offenders = [(name, rec) for name, r in self.results for rec in r['phantom']]
        self.assertEqual(offenders, [], f'无人说过却入脑：{offenders}')

    def test_somebody_actually_says_it_out_loud(self):
        """验收句前半：真的有人把这件事说出来过（不是只存在于种子里）。"""
        said_runs = [name for name, r in self.results
                     if name.startswith('agent-') and r['said']]
        self.assertGreaterEqual(
            len(said_runs), KNOWN_SAID_RUNS,
            f'由知情人表达真相的模型轨迹 降到 {len(said_runs)} 条，低于已知的 {KNOWN_SAID_RUNS}')
        total = sum(len(r['said']) for name, r in self.results if name.startswith('agent-'))
        self.assertGreaterEqual(
            total, KNOWN_WITNESS_UTTERANCES,
            f'逐字说出处数降到 {total}，低于已知的 {KNOWN_WITNESS_UTTERANCES}')

    def test_the_known_paper_channel_hole_is_pinned(self):
        """已知口子：读「档案经手说明纸」让没听过的人也知道。钉住，不许扩大。"""
        actual = {(name.split('-')[3] if name.startswith('agent-') else name, who)
                  for name, result in self.results for who in result['paper_only']}
        self.assertEqual(actual, {(unit, 'teacher_fang') for unit in PAPER_UNITS})


class ReverseControlTests(unittest.TestCase):
    """每个 0 都必须在坏掉时变红，否则那些 0 是空转。"""

    def test_p0_hit_list_is_the_thing_being_matched(self):
        self.assertFalse(reveals_truth('xyzzysig'))

    def test_registration_and_evacuation_can_share_one_utterance(self):
        registration = '老周那行是我代写的，他本人当时在场。'
        self.assertFalse(reveals_truth(registration))
        self.assertTrue(reveals_truth(registration + '王守义那行是我代写的。'))
        self.assertTrue(reveals_truth('王立成代写了王守义的名字。' + registration))

    def test_n1_ledger_write_is_caught(self):
        events = [{'kind': 'intent', 'what': 'write', 'actor': 'chen_mo', 'at': 1,
                   'atoms': [{'op': 'set', 'e': 'paper_ledger', 'k': 'marks',
                              'v': [{'text': '王守义三个字由王立成代写'}]}]}]
        self.assertEqual(len(scan(events)['ledger']), 1)

    def test_n2_phantom_memory_is_caught(self):
        events = [{'kind': 'intent', 'what': 'speak', 'actor': 'chen_mo', 'at': 1,
                   'atoms': [{'op': 'remember', 'e': 'lin_yao',
                              'v': '你听说：那三个字是王立成代写的。'}]}]
        self.assertEqual(len(scan(events)['phantom']), 1)

    def test_n3_told_by_a_witness_is_not_a_leak(self):
        events = [{'kind': 'intent', 'what': 'speak', 'actor': 'wang_licheng', 'at': 1,
                   'atoms': [{'op': 'remember', 'e': 'wang_licheng',
                              'v': '你压低声音，对林瑶说：「那三个字是我代写的。」'},
                             {'op': 'remember', 'e': 'lin_yao',
                              'v': '王立成压低声音，对你说：「那三个字是我代写的。」'}]}]
        found = scan(events)
        self.assertEqual(found['phantom'], [])
        self.assertEqual(found['said'][0][2], 'wang_licheng')

    def test_n4_second_hand_telling_is_not_a_leak(self):
        events = [
            {'kind': 'intent', 'what': 'speak', 'actor': 'wang_licheng', 'at': 1,
             'atoms': [{'op': 'remember', 'e': 'wang_licheng',
                        'v': '你压低声音，对陈默妈说：「那三个字是我代写的。」'},
                       {'op': 'remember', 'e': 'chen_mother',
                        'v': '王立成压低声音，对你说：「那三个字是我代写的。」'}]},
            {'kind': 'intent', 'what': 'speak', 'actor': 'chen_mother', 'at': 2,
             'atoms': [{'op': 'remember', 'e': 'chen_mother',
                        'v': '你压低声音，对陈默说：「那三个字是立成代写的。」'},
                       {'op': 'remember', 'e': 'chen_mo',
                        'v': '陈默妈压低声音，对你说：「那三个字是立成代写的。」'}]}]
        self.assertEqual(scan(events)['phantom'], [])

    def test_n5_asking_who_held_the_brush_is_not_the_truth(self):
        events = [{'kind': 'intent', 'what': 'speak', 'actor': 'teacher_fang', 'at': 1,
                   'atoms': [{'op': 'remember', 'e': 'teacher_fang',
                              'v': '你说：「要核对执笔人，得走旧档窗口。」'},
                             {'op': 'remember', 'e': 'tang_xiaolan',
                              'v': '方老师说：「要核对执笔人，得走旧档窗口。」'}]}]
        self.assertEqual(scan(events)['phantom'], [])


if __name__ == '__main__':
    unittest.main()
