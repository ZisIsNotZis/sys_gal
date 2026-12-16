"""「动作能追溯到它当时的上下文」的可执行判据（零网络、只读）。

判据：一条 `kind=="intent"` 的带实体目标动作，在应用它的原子之前，
target 必须已经「在 actor 手上」或「actor 看得见」。世界状态不靠我手写回放：
用 `engine.core.apply_atom` 逐事件重演，并逐事件比对 `note.digest_after`；
任何一步不符就抛 —— 这样「那一刻的世界」是引擎自己算出来的。

为什么要从 run.json 里拿种子：仓里 `stories/<story>/seed.yml` 是**今天**的种子，
不是那次运行用的。run.json 的 provenance 存了当时那份的正文与 sha256。

也被 v5/tests/test_trace_grounding.py 引用（同一份断言口径）。
"""
from __future__ import annotations

import hashlib
from functools import cache
from io import BytesIO
import json
from pathlib import Path

ACTIONS_KEYED = ("read", "examine", "take", "write", "sign", "give", "consume",
                 "place", "use", "open", "close")
SEED_KEY = '"configured_seed_text"'
SEED_SHA_KEY = '"configured_seed_sha256"'


def find_string(fh, key: str):
    """在文件里找 `key` 后的一个 JSON 字符串；不载入整文件。

    位置按「文件绝对偏移」算：`base` 是本块在文件里的起点，`carry` 是上一块尾巴
    （可能包含跨块的关键字）。早期版本忘了减 `carry` 长度，导致同一个文件能否命中
    取决于关键字落在哪一块——那种 bug 会让证据忽有忽无。
    """
    dec = json.JSONDecoder()
    fh.seek(0)
    carry = b''
    base = 0
    keyb = key.encode('utf-8')
    while True:
        chunk = fh.read(1 << 20)
        if not chunk:
            return None
        buf = carry + chunk
        at = buf.find(keyb)
        while at >= 0:
            # `key` 只是引号包住的字段名；值前可能有也可能没有空格、
            # 也可能不是字符串（比如 null），所以从名字之后看一个字节再决定。
            #
            # 偏移：`base` 是 chunk[0] 的绝对偏移，而 `buf = carry + chunk`，
            # 命中位置算在 buf 里，必须减掉 carry 长度。旧版写成 `base + at`：
            # 键落在第一块时 carry 为空、恰好对；落在后面的块里就偏 23 字节，
            # 读到的是字段名中间几个字，于是被判成「没有种子」。
            # s7 的 14 条种子都在前 1MB 内（carry 为空）所以从没暴露；
            # s6 五条在 36–427MB 处 ⇒ 六条全判成「无种子」。
            # 「s6 既无种子正文也无 sha ⇒ 不可复核」那条结论就是这么来的。
            start = base - len(carry) + at + len(keyb)
            fh.seek(start)
            head = fh.read(4 << 20).decode('utf-8', 'replace')
            # 严格：值必须紧跟冒号（允许空白），且必须是字符串。
            # 不能「往后找第一个引号」——那会跳到下一个字段上去，把别的字符串
            # 当成这个字段的值（早期版本就这样报出过 sha16 为 "," 的假读数）。
            rest = head.lstrip()
            if rest.startswith(':'):
                rest = rest[1:].lstrip()
                if rest.startswith('"'):
                    quote = len(head) - len(rest)
                    try:
                        value, _ = dec.raw_decode(head[quote:])
                    except json.JSONDecodeError:
                        value = None
                    if isinstance(value, str):
                        return value
            # 这个命中不是真字段（值不是字符串），继续找下一个，不整条放弃。
            at = buf.find(keyb, at + 1)
        base += len(chunk)
        carry = buf[-(len(keyb) - 1):] if len(keyb) > 1 else b''


def archived_member(path: Path, role: str) -> bytes:
    from scripts.pack_trajectory import pack_path, selected_members
    story, unit = path.parents[2].name, path.parent.name
    meta, files = selected_members(pack_path(story, unit), {role})
    if (meta['story'], meta['unit']) != (story, unit):
        raise ValueError(f'归档身份不符 {story}/{unit}')
    return files[path.name]


@cache
def seed_fields(run_json: Path):
    # Cache only the two small fields and offset flag, never the entire trajectory.
    with BytesIO(archived_member(run_json, 'run')) as fh:
        early = SEED_KEY.encode() in fh.read(1 << 20)
        return find_string(fh, SEED_KEY), find_string(fh, SEED_SHA_KEY), early


def embedded_seed_text(run_json: Path):
    return seed_fields(run_json)[0]


def embedded_seed_sha16(run_json: Path):
    text = embedded_seed_text(run_json)
    return None if text is None else hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def load_events(events_path: Path):
    from engine.events import Event
    raw = archived_member(events_path, 'events').decode('utf-8')
    if not raw.strip():
        return []
    try:
        rows = json.loads(raw)
        if isinstance(rows, dict):
            rows = [rows]
    except json.JSONDecodeError:
        rows = [json.loads(l) for l in raw.splitlines() if l.strip()]
    return [Event.from_json(r) for r in rows]


def build_world(seed_text: str):
    import yaml
    from engine.seed import build
    seed = yaml.safe_load(seed_text)
    return lambda: build(seed)


def replay_chain(builder, events):
    """逐事件 apply_atom + 比对 digest_after。返回 (重合事件数, 首个不符事记)。"""
    from engine.core import apply_atom
    world = builder()
    matched = 0
    for ev in events:
        for atom in ev.atoms:
            apply_atom(world, atom)
        recorded = ev.note.get('digest_after')
        if recorded is None:
            continue
        if world.digest() != recorded:
            return matched, {'id': ev.id, 'at': ev.at, 'what': ev.what, 'kind': ev.kind}
        matched += 1
    return matched, None


def judge(world, ev):
    from engine.resolve import in_sight, hidden_by_container, private_access
    t, a = ev.note.get('target'), ev.actor
    if ev.kind != 'intent' or not isinstance(t, str) or ev.what not in ACTIONS_KEYED:
        return False, None, None
    if a not in world.entities or t not in world.entities:
        return True, False, {'why': 'actor/target 不在世界'}
    held = t in world.ancestors(a) or a == t
    seen = in_sight(world, a, t)
    return True, (held or seen), {
        'actor_place': world.place_of(a), 'target_place': world.place_of(t),
        'held': held, 'in_sight': seen,
        'private_blocked': not private_access(world, a, t),
        'closed_blocked': hidden_by_container(world, t), 'target_kind': world.kind_of(t)}


def measure(builder, events, perturb=None):
    """从头重放并逐条判。`perturb(world, ev)` 用于反向控制（判定那一刻施加）。"""
    from engine.core import apply_atom
    world = builder()
    judged, visible = 0, 0
    miss = []
    for ev in events:
        if perturb is not None:
            perturb(world, ev)
        ok, good, detail = judge(world, ev)
        if ok:
            judged += 1
            if good:
                visible += 1
            else:
                miss.append({'id': ev.id, 'at': ev.at, 'what': ev.what,
                             'actor': ev.actor, 'target': ev.note.get('target'),
                             **(detail or {})})
        for atom in ev.atoms:
            apply_atom(world, atom)
    return {'judged': judged, 'perceivable': visible, 'missing': len(miss),
            'missing_rows': miss}


def seal_targets(builder, events):
    """反向控制 M2：每次判定前把 target 的祖先容器全封。应该让可感知数下降。"""
    world0 = builder()
    targets = {ev.note['target'] for ev in events
               if ev.kind == 'intent' and isinstance(ev.note.get('target'), str)
               and ev.what in ACTIONS_KEYED and ev.note['target'] in world0.entities}
    applied = [0]

    def perturb(world, ev):
        t = ev.note.get('target') if ev.kind == 'intent' else None
        if t not in targets:
            return
        for anc in world.ancestors(t):
            if not world.get(anc, 'closed'):
                world.set_state(anc, 'closed', True)
                applied[0] += 1

    reading = measure(builder, events, perturb)
    reading['mutations'] = applied[0]
    return reading
