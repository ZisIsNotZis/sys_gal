"""第 4 类「被世界推动」第三条判据：读**角色当回合真正收到的字节**。

`docs/2_GOAL.md` 第 4 类的原文有两半。仓里已有三条判据（`test_trace_grounding.py` 的 s7、
`test_trace_grounding_s6.py` 的 s6、`test_trace_grounding_s1.py` 的 s1）读的都是
`trace_grounding.judge()`，它只问「动手那一刻 target 在手上或看得见吗」——量的是**物体可达性**。
第 4 类的前半句「**由角色当时的上下文推出来**」到今天没有任何命令在验：grep 三个模块的
`context|recent|beliefs|prompt`，零命中。这个文件补的就是那半句。

它读三个包，覆盖两个模型族：
  s1  《末班车》  `github_copilot/gpt-6-luna`  9 turn
  s7  《校园》门廊  deepseek                   30 turn
  s6  《快递站》三日 deepseek                  1343 turn

三条判据（口径写死在 `.scratch/ctx/CRITERIA.md`，本文件只实现）：

 **M1 上下文保真**：某回合 actor 的 `context` 里应当包含「别人在 t 之前告诉过他的最近一句原话」。
    分母 = 之前确实被人告知过的回合。实测 s1 5/5、s7 28/28、s6 1339/1341。
 **M2 说话对象可见**：`speak/to` 的名字必须出现在该 actor 自己的 `glance.here|hands|recent` 里。
    实测 s1 2/2、s7 11/11、s6 182/182。
 **M3 私话不外泄**：一句只有一个人被告知的台词，不得出现在其他任何 actor **之后**的 `prompt` 里。
    实测 s1 0/7、s7 0/47、s6 0/161779 机会（其中单持有者句子 2100 次）。

三条都必须带反向控制，否则 0 与 100% 不可信：
 R1 把「应知集」换成另一个 actor 的 ⇒ M1 必须掉下来（实测 50% / 3.6% / 19.2%）。
 R2 把 `to` 换成世界里不存在的名字 ⇒ M2 必须掉到0。
 R3 把一句私话手工写进别人的某个 prompt ⇒ M3 必须 +1，撤销后回到 0。
 R4 包文件 sha16 前后相同（变异只在内存里）。

为什么 M3 只钉「单持有者」句子：多持有者的句子是**世界里公开说过的**（当场所有人都听见），
别人后来再提到它不叫泄漏。单持有者才是真私话，也只有它泄漏时才无歧义地错。
这一步是**收紧**分母，不是放宽。

`.scratch/ctx/` 里那三次自捕错（853 / 4 / 2949 三个假泄漏）都是同一个病：
`knows` 边扫边建，于是「后来被合法告知」被算成泄漏。本文件用**两遍法**：先收集全部
「」片段作为候选键，再逐个算持有者。改这里之前先读那段。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))


def _zstd() -> str | None:
    """`pack_trajectory` 只认 PATH 上的 zstd；本机的那个在 `v5/.tools/` 且被 gitignore。

    缺它时本文件不能报错：那是**环境缺陷**，不是判据不成立（同 s1/s6 两个模块）。
    """
    found = shutil.which('zstd')
    if found:
        return found
    local = ROOT / '.tools' / ('zstd.exe' if os.name == 'nt' else 'zstd')
    if local.exists():
        os.environ['PATH'] = str(local.parent) + os.pathsep + os.environ.get('PATH', '')
        return str(local)
    return None


import pack_trajectory  # noqa: E402

PACKS = {
    's1': 's1_last_bus-agent-20261023T205621-1483647-github_copilot_gpt-6-luna.jsonl.zst',
    's7': 's7_campus_12d-agent-20261112T071014-5800-adf01f1d-courtyard-pilot.jsonl.zst',
    's6': 's6_parcel_station-agent-20261112T040820-32548-6d9a6eec-parcel-three-day-consequences.jsonl.zst',
}

#: 本单实测的冻结读数。包若被重新打包，这些数字与 sha 会一起变——那时的正确做法是
#: 重跑并改这里，不是把断言放宽。
FROZEN = {
    's1': {'sha16': 'af1ba36fad05c608', 'm1': (5, 5), 'm2': (2, 2), 'leak': (0, 7),
           'private': 0},
    's7': {'sha16': '99763f28cc2df76c', 'm1': (28, 28), 'm2': (11, 11), 'leak': (0, 47),
           'private': 0},
    's6': {'sha16': 'eaf313b584a46310', 'm1': (1339, 1341), 'm2': (182, 182),
           'leak': (0, 161779), 'private': 2100},
}

#: R1 的上限：把应知集换成别人的之后，M1 必须低于这个比例（实测 0.50 / 0.036 / 0.192）。
R1_CEILING = 0.60

QUOTE = re.compile('\u300c([^\u300c\u300d]+)\u300d')

#: M2 的判定面：这些动词带一个「对谁说」的收件人。
SPEAK = ('speak', 'call', 'retell', 'hail', 'promise')


def norm(text) -> str:
    """去空白后比：同一句话在渲染里可能换行或加空格。"""
    return ''.join(str(text).split())


def rows_of(raw: bytes):
    text = raw.decode('utf-8')
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return parsed if isinstance(parsed, list) else [parsed]


def spans(text: str):
    """一句记录里的**全部**「」片段（不是只取第一个）。"""
    return [m.strip() for m in QUOTE.findall(text or '') if len(norm(m.strip())) >= 6]


def prompt_text(turn) -> str:
    prompt = turn.get('prompt') if isinstance(turn.get('prompt'), dict) else {}
    parts = []
    for value in prompt.values():
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(m.get('content', '') for m in value if isinstance(m, dict))
    return '\n'.join(parts)


def context_strings(turn):
    ctx = turn.get('context') if isinstance(turn.get('context'), dict) else {}
    out = [c for c in (ctx.get('recent') or []) if isinstance(c, str)]
    out += [c for c in (ctx.get('beliefs') or []) if isinstance(c, str)]
    glance = ctx.get('glance') if isinstance(ctx.get('glance'), dict) else {}
    for key in ('here', 'hands'):
        out += [c for c in (glance.get(key) or []) if isinstance(c, str)]
    return out


def glance_strings(turn):
    """能带名字的可见串（M2 的判定面）。"""
    ctx = turn.get('context') if isinstance(turn.get('context'), dict) else {}
    out = [c for c in (ctx.get('recent') or []) if isinstance(c, str)]
    glance = ctx.get('glance') if isinstance(ctx.get('glance'), dict) else {}
    for key in ('here', 'hands'):
        out += [c for c in (glance.get(key) or []) if isinstance(c, str)]
    return out


def bare(name: str) -> str:
    """`陈默妈（中年妇人；…）` -> `陈默妈`：glance 里的条目带括号注释。"""
    for sep in ('\uff08', '('):
        cut = name.find(sep)
        if cut > 0:
            name = name[:cut]
    return name.strip()


def load(tag):
    if _zstd() is None:
        raise unittest.SkipTest('本机没有 zstd 二进制（v5/.tools/ 或 PATH）：环境缺陷，不是判据成立')
    path = pack_trajectory.RUNS / PACKS[tag]
    if not path.is_file():
        raise unittest.SkipTest(f'打包件不在仓里：{path.name}')
    before = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    meta, members = pack_trajectory.unpacked(path)
    run = json.loads(members['run.json'].decode('utf-8'))
    items = [i for i in run.get('items') or [] if isinstance(i, dict)]
    turns = [i for i in items if i.get('kind') == 'turn']
    events = [r for r in rows_of(members['events.jsonl']) if isinstance(r, dict)]
    after = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return {'sha16': before, 'sha16_after': after, 'turns': turns, 'events': events}


def remembers(events):
    """(at, 收件人, 事件作者, 去空白正文) —— 每条 remember 原子。

    收件人与作者必须分开带：一条 `{"e":"A","v":...}` 既可能是「别人告诉 A」，
    也可能是「A 自己刚做了某事的回执」。后者不是 A 的应知输入（他自己写的），
    把它算进应知集会把这个回合误判成 miss。本单第一版就死在这里。
    """
    out = []
    for ev in events:
        at = ev.get('at', 0)
        author = ev.get('actor')
        for atom in ev.get('atoms') or []:
            if not isinstance(atom, dict) or atom.get('op') != 'remember':
                continue
            text = atom.get('v')
            if isinstance(text, str) and text:
                out.append((at, atom.get('e'), author, norm(text)))
    return out


def told_latest(entries, actor, at, swap_to=None):
    """M1：别人在 `at` 之前告诉 actor 的**最近一条**原话（排除他自己写的）。"""
    want = swap_to if swap_to is not None else actor
    best, found = None, []
    for when, who, author, text in entries:
        if when >= at or who != want or author == actor:
            continue
        if best is None or when > best:
            best, found = when, [text]
        elif when == best:
            found.append(text)
    return found


def knowledge(events):
    """两遍法（见模块 docstring 末段）：先收集候选键，再逐个算持有者。"""
    entries = remembers(events)
    keys = set()
    for _, _, _, text in entries:
        for span in spans(text):
            keys.add(norm(span))
    knows, first_at = {}, {}
    for key in keys:
        holders, first = set(), None
        for when, who, _, text in entries:
            if key in text:
                holders.add(who)
                if first is None or when < first:
                    first = when
        knows[key] = holders
        first_at[key] = first
    return knows, first_at


def m1_reading(turns, entries, swap=False):
    judged = hit = 0
    for turn in turns:
        actor, at = turn.get('actor'), turn.get('at', 1 << 60)
        chunks = context_strings(turn)
        if swap:
            others = [t.get('actor') for t in turns if t.get('actor') != actor]
            if not others:
                continue
            pool = told_latest(entries, actor, at, swap_to=others[0])
        else:
            pool = told_latest(entries, actor, at)
        if not pool:
            continue
        judged += 1
        if any(norm(a) in norm(b) or norm(b) in norm(a) for a in pool for b in chunks):
            hit += 1
    return hit, judged


def m2_reading(turns, force_to=None):
    judged = hit = 0
    for turn in turns:
        if turn.get('ok') is not True or turn.get('verb') not in SPEAK:
            continue
        to = force_to if force_to is not None else turn.get('to')
        if not isinstance(to, str) or not to.strip():
            continue
        judged += 1
        names = [bare(s) for s in glance_strings(turn)] + glance_strings(turn)
        if any(to in name for name in names):
            hit += 1
    return hit, judged


def m3_reading(turns, knows, first_at, only_private=False):
    """返回 (泄漏数, 机会数, 单持有者机会数, 注入用样例)。"""
    prepared = [(t.get('actor'), t.get('at', 0), norm(prompt_text(t))) for t in turns]
    leaks = 0
    chances = private_chances = 0
    sample = None
    for quote, holders in knows.items():
        first = first_at.get(quote)
        if first is None:
            continue
        private = len([h for h in holders if h]) == 1
        if only_private and not private:
            continue
        has_chance = False
        for actor, at, text in prepared:
            if not text or actor in holders or at <= first:
                continue
            chances += 1
            has_chance = True
            if private:
                private_chances += 1
            if quote in text:
                leaks += 1
        if sample is None and private:
            victim = next((t for t in turns
                           if t.get('actor') not in holders and t.get('at', 0) > first
                           and isinstance(t.get('prompt'), dict)), None)
            if victim is not None:
                sample = (quote, victim)
    return leaks, chances, private_chances, sample


class PackBytesTests(unittest.TestCase):
    """R4：所有变异只在内存里，包文件一个字节都不许动。"""

    def test_pack_bytes_are_untouched_by_this_module(self):
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                self.assertEqual(data['sha16'], data['sha16_after'])
                self.assertEqual(data['sha16'], FROZEN[tag]['sha16'])


class ContextFidelityTests(unittest.TestCase):
    """M1：角色当回合的 context 里得有「别人刚告诉他的那句」。"""

    def test_told_text_reaches_the_actors_own_context(self):
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                entries = remembers(data['events'])
                hit, judged = m1_reading(data['turns'], entries)
                self.assertGreater(judged, 0, '无分母：这个包没有「被告知过」的回合')
                self.assertEqual((hit, judged), FROZEN[tag]['m1'])
                self.assertGreaterEqual(hit / judged, 0.99)

    def test_r1_swapping_the_told_set_drops_the_reading(self):
        """R1：把「应知集」换成另一个 actor 的，M1 必须掉下来。

        这一条是上一份口径（不排自述）的反控；若它不咬，上面的 100% 只是
        「context 里有任意一句账本里出现过的话」的循环自证。
        """
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                entries = remembers(data['events'])
                hit, judged = m1_reading(data['turns'], entries, swap=True)
                self.assertGreater(judged, 0)
                self.assertLess(hit / judged, R1_CEILING,
                                f'{tag}: 换成别人的应知集仍然 {hit}/{judged}，M1 没牙')


class AddresseeVisibilityTests(unittest.TestCase):
    """M2：人物不能在说一个他看不见的人。"""

    def test_addressee_is_in_the_speakers_glance(self):
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                hit, judged = m2_reading(data['turns'])
                self.assertGreater(judged, 0)
                self.assertEqual((hit, judged), FROZEN[tag]['m2'])

    def test_r2_absent_addressee_is_never_visible(self):
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                hit, judged = m2_reading(data['turns'], force_to='__absent_entity__')
                self.assertGreater(judged, 0)
                self.assertEqual(hit, 0)


class PrivateLineTests(unittest.TestCase):
    """M3：只有一个人被告知的台词，不许出现在别人之后的 prompt 里。"""

    def test_a_private_line_never_reaches_another_actors_prompt(self):
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                knows, first_at = knowledge(data['events'])
                leaks, chances, private_chances, _ = m3_reading(data['turns'], knows, first_at)
                self.assertEqual((leaks, chances), FROZEN[tag]['leak'])
                self.assertEqual(private_chances, FROZEN[tag]['private'])

    def test_r3_injecting_a_private_line_is_caught_and_reverts(self):
        """R3：把一句真私话写进别人的 prompt，必须 +1；撤掉必须回到原值。

        没有这一条，上面的 0 可能只是「检测器根本没在看」。
        """
        data = load('s6')
        knows, first_at = knowledge(data['events'])
        base, _, _, sample = m3_reading(data['turns'], knows, first_at, only_private=True)
        self.assertEqual(base, 0)
        self.assertIsNotNone(sample, 's6 里没有可注入的单持有者句子：R3 无分母')
        quote, victim = sample
        saved = json.loads(json.dumps(victim['prompt'], ensure_ascii=False))
        victim['prompt']['turn'] = (victim['prompt'].get('turn') or '') + '\n' + quote
        hot, _, _, _ = m3_reading(data['turns'], knows, first_at, only_private=True)
        victim['prompt'] = saved
        cool, _, _, _ = m3_reading(data['turns'], knows, first_at, only_private=True)
        self.assertEqual(hot, base + 1, '注入一句私话没被报出来：M3 没牙')
        self.assertEqual(cool, base, '撤销注入后没回到原值')

    def test_the_measure_is_not_vacuous(self):
        """0 泄漏只有在「持有者自己的 prompt 确实携带原话」时才有意义。"""
        for tag in PACKS:
            with self.subTest(pack=tag):
                data = load(tag)
                knows, first_at = knowledge(data['events'])
                prepared = [(t.get('actor'), t.get('at', 0), norm(prompt_text(t)))
                            for t in data['turns']]
                confirmed = 0
                total = 0
                for quote, holders in knows.items():
                    first = first_at.get(quote)
                    if first is None or not [h for h in holders if h]:
                        continue
                    total += 1
                    if any(actor in holders and quote in text
                           for actor, at, text in prepared if at > first and text):
                        confirmed += 1
                self.assertGreater(total, 0)
                # s1/s7 各有一句在包里再没被回头看：那是 ">="，不是全部。
                self.assertGreaterEqual(confirmed / total, 0.9,
                                        f'{tag}: 持有者也没在 prompt 里看到原话，说明判据空转')