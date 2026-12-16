"""智能体表面：把世界投影成一个角色"此刻知道什么"。

这一层不新增原始项——它只是 P6（感知投递）与 P7（心智）的一个视图：
- 一眼（glance）：不看也知道的——时间、所在、眼前、手里；
- 最近（recent）：他实际感知到的最近几条，逐字；
- 知识（beliefs）：他相信的事，可能错、可能旧；
- 检索（recall）与回想（flashback）：只在他的记忆里按字面找，找不到就是找不到。

硬规则：这里只许出现他自己感知过或相信的东西，不许出现世界真相。
"""

from __future__ import annotations

import datetime
import json
from typing import Any

from .core import World
from .events import EventLog
from .render import describe, refer
from .resolve import visible, private_access


# 心智记录的视图协议；它不是真相，也不会进入别人的感知。
JUDGMENT_PREFIX = "【主观判断】"


def judgment_record(text: str) -> dict[str, str] | None:
    if not text.startswith(JUDGMENT_PREFIX):
        return None
    try:
        row = json.loads(text[len(JUDGMENT_PREFIX):])
    except (ValueError, TypeError):
        return None
    if (not isinstance(row, dict) or set(row) != {"statement", "source"}
            or not all(isinstance(v, str) and v for v in row.values())):
        return None
    return row


def judgments(world: World, actor: str, n: int = 8) -> list[str]:
    """最近几条私人立场；完整历史仍留在本人的记忆中，可回想。"""
    rows = []
    for at, text in world.memory.get(actor, []):
        row = judgment_record(text)
        if row:
            rows.append(f"{clock_label(at, world.date)} {row['statement']}"
                        f"（当时依据：{row['source']}）")
    return rows[-n:]


def clock_label(minutes: int, date: str = "") -> str:
    """世界时钟的一段读法。给日期时，过了午夜就翻日——`1920` 是次日的 `08:00`，不是 `32:00`。

    没有日期时只能给出从开局算起的时:分（`1920` → `32:00`）：手里没有日子，就没有日可翻。
    这条分支不是备用的，它是负向对照——同一个数在两种读法下不一样，说明翻日是日期做的。
    """
    minutes = int(minutes)
    if not date:
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    day, clock = divmod(minutes, 1440)
    label = f"{clock // 60:02d}:{clock % 60:02d}"
    try:
        base = datetime.date.fromisoformat(date)
    except ValueError:
        return f"{date} {label}"
    return f"{(base + datetime.timedelta(days=day)).isoformat()} {label}"


def glance(world: World, actor: str) -> dict[str, Any]:
    ent = world.entities[actor]
    place = world.place_of(actor)
    return {
        "time": clock_label(world.clock, world.date),
        "self_name": ent.name,
        "background_date": world.date,
        "place": world.entities[place].name if place else "不知何处",
        "here": [describe(world, e, actor) for e in visible(world, actor)],
        "hands": [world.entities[c].name for c in world.children(actor)
                  if private_access(world, actor, c)],
        "self": ent.identity or ent.prose,
    }


def recent(world: World, actor: str, n: int = 6) -> list[str]:
    rows = [(at, text) for at, text in world.memory.get(actor, [])
            if not judgment_record(text)]
    return [f"{clock_label(at, world.date)} {text}" for at, text in rows[-n:]]


def beliefs(world: World, actor: str) -> list[str]:
    return [says for _about, says in world.beliefs.get(actor, [])]


def recall(world: World, actor: str, query: str) -> list[str]:
    """按字面在自己的记忆里找。没有语义检索：找不到就是找不到。"""
    if not query:
        return []
    rows = world.memory.get(actor, [])
    return [f"{clock_label(at, world.date)} {text}" for at, text in rows if query in text]


def flashback(world: World, actor: str, about: str | None = None,
              since: int | None = None) -> list[str]:
    """回想某个人/物/地方：只能想起自己当时感知到的，想起来的是当时的说法。"""
    rows = world.memory.get(actor, [])
    keys: tuple[str, ...] = ()
    if about:
        eid = next((e for e in world.entities
                    if about in (world.entities[e].name, e)), None)
        if eid is not None:
            keys = (refer(world, actor, eid), world.entities[eid].name)
        else:
            keys = (about,)
    out = []
    for at, text in rows:
        if since is not None and at < since:
            continue
        if keys and not any(k in text for k in keys):
            continue
        out.append(f"{clock_label(at, world.date)} {text}")
    return out


def action_receipts(world: World, log: EventLog, actor: str, limit: int = 32) -> list[str]:
    """本人状态动作的历史回执；不查当前状态，也不推断事项是否完成。

    按变动实体分别保留内容、搬运、其他状态的最近事件；分类只看历史
    原子效果，不看动作名称、回执措辞或当前真相。复合动作只出现一次。
    没有实体的排程等
    按动作种类收敛。键与事件元数据只用于选择，绝不作为知识显示。
    """
    candidates = {}
    latest = {}
    for index, event in enumerate(log):
        if event.kind != "intent" or event.actor != actor or event.note.get("interrupted"):
            continue
        changes = [a for a in event.atoms if a.get("op") not in ("remember", "clock")]
        receipts = [a for a in event.atoms if a.get("op") == "remember"
                    and a.get("e") == actor and isinstance(a.get("v"), str)
                    and isinstance(a.get("at"), (int, float))]
        if not changes or not receipts:
            continue
        keys = set()
        for atom in changes:
            entity = atom.get("e")
            if isinstance(entity, dict):
                entity = entity.get("id")
            if isinstance(entity, str):
                content = (atom.get('op') in ('set', 'unset') and atom.get('k') == 'marks') or (
                    atom.get('op') == 'create' and isinstance(atom.get('state'), dict)
                    and 'marks' in atom['state'])
                category = 'content' if content else 'movement' if atom.get('op') == 'move' else 'state'
                keys.add((category, entity))
        if not keys:
            keys.add(("action", event.what))
        candidates[index] = receipts
        for key in keys:
            latest[key] = index
    selected = sorted(set(latest.values()))[-max(0, limit):] if limit > 0 else []
    return [f"{clock_label(atom['at'], world.date)} {atom['v']}"
            for index in selected for atom in candidates[index]]


def observed_removals(world: World, log: EventLog, actor: str, limit: int = 16) -> list[str]:
    """Bounded literal receipts of another actor's removal, actually delivered.

    Never infer visibility or names from the removed entity or present world.
    The original receipt is a past perception, not a fresh state assertion.
    """
    rows = []
    for event in log:
        if (event.kind != 'intent' or event.actor in (None, actor)
                or event.note.get('interrupted')
                or not any(a.get('op') == 'destroy' for a in event.atoms)):
            continue
        own = [f"{clock_label(a['at'], world.date)} {a['v']}" for a in event.atoms
               if a.get('op') == 'remember' and a.get('e') == actor
               and isinstance(a.get('v'), str) and type(a.get('at')) is int]
        if own:
            rows.append(own)
    return [text for event_rows in (rows[-limit:] if limit > 0 else []) for text in event_rows]


def direct_dialogues(world: World, log: EventLog, actor: str, limit: int = 48) -> list[str]:
    """Last bounded personally participated directed exchanges, literally received.

    Old logs may use an existing attention declaration plus the current rule
    trait, never infer a recipient from names or utterance text.
    """
    from .rules import REGISTRY
    rows = []
    for event in log:
        if event.kind != "intent" or event.actor is None:
            continue
        marked = event.note.get("dialogue")
        if "dialogue" not in event.note:
            rule = REGISTRY.get(event.what)
            marked = rule is not None and rule.direct_dialogue
        if marked is not True:
            continue
        attention = event.note.get("attention", [])
        if not isinstance(attention, list):
            continue
        remembered = {a.get("e") for a in event.atoms if a.get("op") == "remember"
                      and isinstance(a.get("e"), str)}
        recipients = {p for p in attention if isinstance(p, str) and p != event.actor and p in remembered}
        if not recipients or actor not in {event.actor, *recipients}:
            continue
        own = [f"{clock_label(a['at'], world.date)} {a['v']}" for a in event.atoms
               if a.get("op") == "remember" and a.get("e") == actor
               and isinstance(a.get("v"), str) and type(a.get("at")) is int]
        if own:
            rows.append(own)
    return [text for event_rows in (rows[-limit:] if limit > 0 else []) for text in event_rows]


def own_public_speech(world: World, log: EventLog, actor: str) -> list[str]:
    """Last four undirected utterances, without assuming anyone heard them."""
    rows = []
    for event in reversed(log.events):
        if (event.kind != "intent" or event.actor != actor or event.what != "speak"
                or event.note.get("dialogue") or event.note.get("attention")):
            continue
        for atom in event.atoms:
            if (atom.get("op") == "remember" and atom.get("e") == actor
                    and isinstance(atom.get("v"), str) and type(atom.get("at")) is int):
                rows.append(f"{clock_label(atom['at'], world.date)} {atom['v']}")
                break
        if len(rows) == 4:
            break
    return rows[::-1]


def block(world: World, actor: str, n_recent: int = 6,
          log: EventLog | None = None) -> dict[str, Any]:
    """一次回合开始时的完整上下文，用于记录与审计。"""
    ctx = {
        "glance": glance(world, actor),
        "recent": recent(world, actor, n_recent),
        "beliefs": beliefs(world, actor),
    }
    own_judgments = judgments(world, actor)
    if own_judgments:
        ctx["judgments"] = own_judgments
    if log is not None:
        receipts = action_receipts(world, log, actor)
        if receipts:
            ctx["action_receipts"] = receipts
        removed = observed_removals(world, log, actor)
        if removed:
            ctx['observed_removals'] = removed
        spoken = [row for row in own_public_speech(world, log, actor) if row not in ctx["recent"]]
        if spoken:
            ctx["own_speech"] = spoken
        dialogue = direct_dialogues(world, log, actor)
        if dialogue:
            ctx["direct_dialogue"] = dialogue
    return ctx


def render_block(ctx: dict[str, Any]) -> str:
    g = ctx["glance"]
    lines = [f"【此刻】{g['time']} · {g['place']}"]
    if g.get("self_name"):
        lines.append(f"【你本人】{g['self_name']}")
    if g["self"]:
        opening = "【开局经历与当时处境】"
        if g.get("background_date"):
            opening += f"（{g['background_date']}，其中相对日期按该日理解）"
        lines.append(opening + g["self"])
    if g["here"]:
        lines.append("【眼前】" + "；".join(g["here"]))
    # Empty is an observation too. Omitting it leaves opening possessions as
    # the only inventory cue after a gift or consumption. Keep the wording
    # scoped to perception: private/hidden objects are not certified absent.
    lines.append("【手里】" + ("、".join(g["hands"]) if g["hands"] else "没有可见持有物"))
    if ctx["beliefs"]:
        lines.append("【你原本相信的（可能错）】" + "；".join(ctx["beliefs"]))
    if ctx.get("judgments"):
        lines.append("【你自己的判断（可能错）】" + " / ".join(ctx["judgments"]))
    if ctx.get("action_receipts"):
        lines.append("【本人做过的动作回执（当时结果，不代表当前状态或事项结清）】"
                     + " / ".join(ctx["action_receipts"]))
    if ctx.get("own_speech"):
        lines.append("【你之前说过的话（不代表别人听见了，也不代表事情已经办好）】"
                     + " / ".join(ctx["own_speech"]))
    if ctx.get("direct_dialogue"):
        lines.append("【本人实际参与的定向对话（当时发言，不等于事实或如今立场）】"
                     + " / ".join(ctx["direct_dialogue"]))
    if ctx.get('observed_removals'):
        lines.append('【你曾收到的用尽或移除回执（当时感知，不代表现在状态）】'
                     + ' / '.join(ctx['observed_removals']))
    if ctx["recent"]:
        lines.append("【最近】" + " / ".join(ctx["recent"]))
    return "\n".join(lines)
