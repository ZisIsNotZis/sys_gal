"""库：M1 的十个动词。

每个概念给出五件东西：物性前提（when）、原子效果（atoms）、渲染（render）、
失败回执（reason/hints）、以及用到它的故事（used_by）。引擎不认识这些动词。
"""

from __future__ import annotations

import re
import unicodedata
import copy
from dataclasses import replace
from typing import Any

from engine.core import World
from engine.render import describe, effective_prose, refer
from engine.resolve import (claimed_address_forms, heard_name_claims, hidden_by_container,
                            in_sight, inner_place, private_access, resolve, visible,
                            visible_person_candidates)
from engine.rules import Ctx, Rule, register
from engine.surface import clock_label, judgment_record
from library.stocktake import stocktake

STORY = ("s1_last_bus", "s2_borrow_note", "s7_campus_12d")


# ---------- 共用小工具

def _people(world: World) -> list[str]:
    return [e for e in world.entities if world.kind_of(e) == "person"]


def _onlookers(world: World, actor: str, target: str | None = None) -> list[str]:
    """看得见这一动作的人：看得见动作发起者，且（有目标时）看得见目标。"""
    out = []
    for p in _people(world):
        if p == actor:
            continue
        if not in_sight(world, p, actor):
            continue
        if target is not None and not in_sight(world, p, target):
            continue
        out.append(p)
    return out


def _holding(world: World, actor: str, eid: str) -> bool:
    return world.container(eid) == actor


def _room(world: World, eid: str) -> str | None:
    return world.place_of(eid)


def _contact_reason(ctx: Ctx, eid: str) -> str | None:
    """Visibility permits observation; physical operations require co-location."""
    w = ctx.world
    if not in_sight(w, ctx.actor, eid):
        return "你现在看不见操作目标，不能碰到它"
    here = _room(w, ctx.actor)
    if here is None or w.place_of(eid) != here:
        return "操作目标不与你同处；看得见不等于碰得到，请先按正常路线走近"
    return None


def _door_contact_reason(ctx: Ctx) -> str | None:
    """A doorway is reachable from its own room or its immediate outer place."""
    w = ctx.world
    here = _room(w, ctx.actor)
    if not private_access(w, ctx.actor, ctx.target):
        return "你不能接触这扇门"
    if here is None or (here != ctx.target and w.container(ctx.target) != here):
        return "你不在这扇门的内侧或直接相邻的外侧，请先按正常路线走到门口"
    return None


# ---------- 十个动词

def _examine_when(ctx: Ctx) -> str | None:
    return None


def _examine_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _examine_render(ctx: Ctx) -> list[tuple[str, str]]:
    """细看：把眼前的东西看到能看清字的程度（内容仍要 read 才算读过）。"""
    w = ctx.world
    seen = [ctx.args["target"]] if "target" in ctx.args else list(visible(w, ctx.actor))
    if not seen:
        return [(ctx.actor, "你什么也没看见。")]
    parts = [describe(w, e, ctx.actor, detail=True) for e in seen]
    return [(ctx.actor, "你细看：" + "；".join(parts) + "。")]


def _read_when(ctx: Ctx) -> str | None:
    if not ctx.world.get(ctx.target, "marks"):
        return f"{ctx.name(ctx.target)}上面没有字"
    return None


def _read_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _read_hints(ctx: Ctx) -> list[str]:
    w = ctx.world
    readable = [w.entities[e].name for e in visible(w, ctx.actor)
                if w.get(e, "marks")]
    return ["眼前能读的东西：" + ("、".join(readable) if readable else "没有")]


def _read_render(ctx: Ctx) -> list[tuple[str, str]]:
    text = "".join(m["text"] for m in ctx.world.get(ctx.target, "marks") or [])
    out = [(ctx.actor, f"你读着{ctx.name(ctx.target)}：「{text}」")]
    for p in _onlookers(ctx.world, ctx.actor, ctx.target):
        out.append((p, f"{refer(ctx.world, p, ctx.actor)}在看{ctx.name(ctx.target)}。"))
    return out


def _touch_when(ctx: Ctx) -> str | None:
    return _contact_reason(ctx, ctx.target)


def _touch_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _touch_render(ctx: Ctx) -> list[tuple[str, str]]:
    return [(ctx.actor, f"你碰了碰{ctx.name(ctx.target)}，它没有因此改变。")]


def _take_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if not w.get(ctx.target, "portable"):
        return f"{ctx.name(ctx.target)}拿不走"
    if _holding(w, ctx.actor, ctx.target):
        return f"{ctx.name(ctx.target)}已经在你手里"
    return None


def _take_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return [{"op": "move", "e": ctx.target, "to": ctx.actor}]


def _take_render(ctx: Ctx) -> list[tuple[str, str]]:
    out = [(ctx.actor, f"你拿起了{ctx.name(ctx.target)}。")]
    for p in _onlookers(ctx.world, ctx.actor, ctx.target):
        out.append((p, f"{refer(ctx.world, p, ctx.actor)}拿起了{ctx.name(ctx.target)}。"))
    return out


def _place_destination_reason(ctx: Ctx, dest: str) -> str | None:
    w = ctx.world
    if dest == ctx.target or ctx.target in w.ancestors(dest):
        return "不能把物件放进它自身或它的内部物件；请用眼前放置目的地的完整名称"
    if w.kind_of(dest) == "place":
        if _room(w, ctx.actor) != dest:
            return f"你不在{refer(w, ctx.actor, dest)}里"
        return None
    if not in_sight(w, ctx.actor, dest):
        return "你现在看不见放置目的地，不能把东西放进去"
    if w.place_of(dest) != _room(w, ctx.actor):
        return "放置目的地不与你同处；看得见不等于碰得到，请先按正常路线走近"
    if w.kind_of(dest) == "person":
        if not private_access(w, dest, ctx.target):
            return "这件东西只对指定的人可感知，不能放到未获准的人手里"
        return None
    if w.kind_of(dest) == "object":
        closed = w.state.get(dest, {}).get("closed")
        if closed is True:
            return f"{refer(w, ctx.actor, dest)}封着口，放不进去"
        if w.get(dest, "surface") is True or closed is False:
            return None
    return f"{refer(w, ctx.actor, dest)}不是可收纳物品的容器或可放置表面；请另选已登记的目的地"


def _place_when(ctx: Ctx) -> str | None:
    if not _holding(ctx.world, ctx.actor, ctx.target):
        return f"{ctx.name(ctx.target)}不在你手里"
    return _place_destination_reason(ctx, ctx.args["to"])


def _place_hints(ctx: Ctx) -> list[str]:
    w = ctx.world
    choices = [refer(w, ctx.actor, e) for e in visible(w, ctx.actor)
               if _place_destination_reason(ctx, e) is None]
    return ["此刻可放置的目的地（请用完整名称）：" + ("、".join(choices) if choices else "没有")]


def _place_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return [{"op": "move", "e": ctx.target, "to": ctx.args["to"]}]


def _place_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    dest = ctx.args["to"]
    after = copy.copy(w)
    after.parent = dict(w.parent)
    after.parent[ctx.target] = dest
    out = []
    for p in [ctx.actor, *_onlookers(w, ctx.actor, ctx.target)]:
        who = "你" if p == ctx.actor else refer(w, p, ctx.actor)
        if (in_sight(w, p, dest) and in_sight(after, p, dest)
                and in_sight(after, p, ctx.target)):
            where = refer(after, p, dest)
            item = refer(w, p, ctx.target)
            phrase = (f"放在了{where}" if w.kind_of(dest) == "place" else
                      f"放到了{where}手中" if w.kind_of(dest) == "person" else
                      f"放在了{where}上" if w.get(dest, "surface") is True else f"放进了{where}里")
            out.append((p, f"{who}把{item}{phrase}。"))
        else:
            out.append((p, f"{who}收起了手里的东西，放置处不在你的可见范围内。"))
    return out


def _give_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if not _holding(w, ctx.actor, ctx.target):
        return f"{ctx.name(ctx.target)}不在你手里"
    to = ctx.args["to"]
    if reason := _contact_reason(ctx, to):
        return reason
    if w.kind_of(to) != "person":
        return f"{ctx.name(to)}不能接东西"
    if not private_access(w, to, ctx.target):
        return "这件东西只对指定的人可感知，不能把它交给未获准的人"
    if not in_sight(w, ctx.actor, to):
        return f"你看不见{ctx.name(to)}"
    return None


def _give_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return [{"op": "move", "e": ctx.target, "to": ctx.args["to"]}]


def _give_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    you = refer(w, ctx.actor, ctx.args["to"])
    return [
        (ctx.actor, f"你把{ctx.name(ctx.target)}交给了{you}。"),
        (ctx.args["to"], f"{refer(w, ctx.args['to'], ctx.actor)}把{ctx.name(ctx.target)}递给了你。"),
    ] + [(p, f"{refer(w, p, ctx.actor)}把手里的东西递给了{refer(w, p, ctx.args['to'])}。")
         for p in _onlookers(w, ctx.actor, ctx.target) if p != ctx.args["to"]]


def _open_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if w.kind_of(ctx.target) == "place":
        if reason := _door_contact_reason(ctx):
            return reason
        if w.get(ctx.target, "door") != "closed":
            return f"{ctx.name(ctx.target)}的门本来就开着"
        inside = _room(w, ctx.actor) == ctx.target
        if inside and w.get(ctx.target, "egress_blocked"):
            return f"{ctx.name(ctx.target)}内侧也被封住，不能推开"
        if not inside and w.get(ctx.target, "locked"):
            return f"{ctx.name(ctx.target)}锁着"
        return None
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if w.get(ctx.target, "locked"):
        return f"{ctx.name(ctx.target)}锁着"
    if not w.get(ctx.target, "closed"):
        return f"{ctx.name(ctx.target)}本来就开着"
    return None


def _open_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    if w.kind_of(ctx.target) == "place":
        atoms = [{"op": "set", "e": ctx.target, "k": "door", "v": "open"}]
        if _room(w, ctx.actor) == ctx.target:
            atoms.append({"op": "set", "e": ctx.target, "k": "locked", "v": False})
        return atoms
    return [{"op": "set", "e": ctx.target, "k": "closed", "v": False}]


def _open_hints(ctx: Ctx) -> list[str]:
    w = ctx.world
    from engine.render import visible_contents
    contents = visible_contents(w, ctx.target, ctx.actor)
    if contents:
        return [contents]
    if w.kind_of(ctx.target) == "place" and _room(w, ctx.actor) == ctx.target:
        if w.get(ctx.target, "egress_blocked"):
            return ["门内侧也被封住；可以用 knock 敲门让外面的人听见，不会自动让任何人来开门"]
        return ["普通门可从内侧用 open 推开，不需要从外侧开锁的钥匙"]
    keys = [w.entities[c].name for c in w.children(ctx.actor) if w.get(c, "opens")]
    return ["手上能开的钥匙：" + ("、".join(keys) if keys else "没有")]


def _open_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    if w.kind_of(ctx.target) == "place":
        inside = w.place_of(ctx.actor) == ctx.target
        side = "里面" if inside else "外面"
        out = [(ctx.actor, f"你从{side}推开了{ctx.name(ctx.target)}的门。")]
        adjacent = {ctx.target, w.container(ctx.target)}
        for p in _people(w):
            if p != ctx.actor and w.place_of(p) in adjacent and private_access(w, p, ctx.target):
                out.append((p, f"{ctx.name(ctx.target)}的门从{side}打开了。"))
        return out
    from engine.render import visible_contents
    after = copy.copy(w)
    after.state = dict(w.state)
    after.state[ctx.target] = {**w.state.get(ctx.target, {}), "closed": False}
    body = visible_contents(after, ctx.target, ctx.actor)
    out = [(ctx.actor, f"你打开{ctx.name(ctx.target)}，{body}。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}打开了{ctx.name(ctx.target)}。"))
    return out


def _knock_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if w.kind_of(ctx.target) != "place":
        return f"{ctx.name(ctx.target)}没有门可敲"
    if w.get(ctx.target, "door") != "closed":
        return f"{ctx.name(ctx.target)}的门开着"
    if reason := _door_contact_reason(ctx):
        return reason
    return None


def _knock_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _knock_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    name = ctx.name(ctx.target)
    inside = _room(w, ctx.actor) == ctx.target
    direction = "内侧" if inside else "外侧"
    out = [(ctx.actor, f"你从{direction}敲了敲{name}的门。")]
    parent = w.container(ctx.target)
    for p in _people(w):
        if p == ctx.actor or not private_access(w, p, ctx.target):
            continue
        if _room(w, p) in (ctx.target, parent):
            origin = "里面" if inside else "外面"
            out.append((p, f"{name}的门被人从{origin}敲了几下。"))
    return out


def _move_when(ctx: Ctx) -> str | None:
    return None


def _move_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return [{"op": "move", "e": ctx.actor, "to": ctx.target}]


def _move_render(ctx: Ctx) -> list[tuple[str, str]]:
    """Describe the actual boundary crossed, using each witness's own sightline.

    Rule rendering precedes atom application. The prospective view changes only
    a copied containment map, so determining witnesses cannot move the real actor.
    """
    w = ctx.world
    source = w.place_of(ctx.actor)
    destination = ctx.target
    after = copy.copy(w)
    after.parent = dict(w.parent)
    after.parent[ctx.actor] = destination
    out = [(ctx.actor, f"你到了{ctx.name(destination)}。")]
    for p in _people(w):
        if p == ctx.actor:
            continue
        before_visible = in_sight(w, p, ctx.actor)
        after_visible = in_sight(after, p, ctx.actor)
        if not before_visible and not after_visible:
            continue
        label = refer(after if after_visible else w, p, ctx.actor)
        source_visible = source is not None and in_sight(w, p, source)
        destination_visible = in_sight(after, p, destination)
        if before_visible and after_visible and source_visible and destination_visible:
            text = f"{label}从{w.entities[source].name}走到{w.entities[destination].name}。"
        elif after_visible and destination_visible:
            text = f"{label}走到{w.entities[destination].name}，进入你的视野。"
        elif before_visible and source_visible:
            text = f"{label}离开{w.entities[source].name}，走出了你的视野。"
        else:
            text = f"{label}经过了你的视野。"
        out.append((p, text))
    return out


def _wait_when(ctx: Ctx) -> str | None:
    from .waiting import wait_wake_on
    try:
        wait_wake_on(ctx.args)
    except ValueError as exc:
        return str(exc)
    if "until" not in ctx.args:
        if "wake_on" in ctx.args:
            return "wake_on只用于带until的等候；短等不改变唤醒条件"
        return None
    from .waiting import is_perception_wait, parse_until, scheduler_enabled
    if not scheduler_enabled.get():
        return "本轮运行未启用可打断的长等候；可以不带 until 短等，不能假装已经安排长等候"
    if is_perception_wait(ctx.args["until"]):
        return None
    try:
        parse_until(ctx.args["until"], ctx.world.clock, ctx.world.date)
    except ValueError as exc:
        return str(exc)
    return None


def _wait_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _wait_render(ctx: Ctx) -> list[tuple[str, str]]:
    if "until" not in ctx.args:
        return [(ctx.actor, "你等着。")]
    from .waiting import is_perception_wait, parse_until, wait_wake_on
    condition = ("自己实际看到或听到的所有新动静" if wait_wake_on(ctx.args) == "any"
                 else "针对本人的交谈、交付或财物变化、同处来人和本人实际收到的世界动静；旁观闲谈和看书不打断")
    if is_perception_wait(ctx.args["until"]):
        return [(ctx.actor, f"你决定留在这里，等到{condition}再行动；"
                           "没有定时唤醒，这不是自动睡眠或离场。")]
    until = parse_until(ctx.args["until"], ctx.world.clock, ctx.world.date)
    return [(ctx.actor, f"你决定等到{clock_label(until, ctx.world.date)}；"
                       f"只有{condition}才提前重新行动；到期正常醒来。这不是自动睡眠或离场。")]



# ---------- M2：书写、擦除、复写、开锁、认字、说话

def _implement_in_hand(w: World, actor: str) -> str | None:
    for c in w.children(actor):
        if w.get(c, "implement"):
            return c
    return None


def _write_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if not ctx.args.get("text"):
        return "你没想好要写什么"
    tool = ctx.args.get("with") or _implement_in_hand(w, ctx.actor)
    if tool is None:
        return "你手里没有能写字的东西"
    if not _holding(w, ctx.actor, tool):
        return "指定的书写工具不在你手里；请先实际拿到手，再用它写字"
    ink = w.get(tool, "implement")
    if ink not in (w.get(ctx.target, "accepts") or []):
        return f"{ctx.name(ctx.target)}留不下{ink}这种痕迹"
    if w.get(ctx.target, "closed"):
        return f"{ctx.name(ctx.target)}封着口"
    return None


def _write_hints(ctx: Ctx) -> list[str]:
    w = ctx.world
    tools = [w.entities[c].name for c in w.children(ctx.actor) if w.get(c, "implement")]
    writable = [w.entities[e].name for e in visible(w, ctx.actor) if w.get(e, "accepts")]
    return [f"手上能写的：{'、'.join(tools) if tools else '没有'}",
            f"眼前能写的：{'、'.join(writable) if writable else '没有'}"]


def _write_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    tool = ctx.args.get("with") or _implement_in_hand(w, ctx.actor)
    marks = list(w.get(ctx.target, "marks") or [])
    marks.append({"text": ctx.args["text"], "ink": w.get(tool, "implement"),
                  "style": w.get(ctx.actor, "hand") or "printed"})
    return [{"op": "set", "e": ctx.target, "k": "marks", "v": marks}]


def _write_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你在{ctx.name(ctx.target)}上添了一笔：「{ctx.args['text']}」")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}在{ctx.name(ctx.target)}上写字。"))
    return out


def _erase_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    marks = w.get(ctx.target, "marks") or []
    if not any(m.get("ink") == "graphite" for m in marks):
        return f"{ctx.name(ctx.target)}上没有能用橡皮擦掉的字"
    if not any(w.get(c, "erases") for c in w.children(ctx.actor)):
        return "你手里没有橡皮"
    return None


def _erase_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    marks = list(w.get(ctx.target, "marks") or [])
    for i in range(len(marks) - 1, -1, -1):
        if marks[i].get("ink") == "graphite":
            marks.pop(i)
            break
    return [{"op": "set", "e": ctx.target, "k": "marks", "v": marks},
            {"op": "set", "e": ctx.target, "k": "smudge", "v": True}]


def _erase_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你擦掉了{ctx.name(ctx.target)}上铅笔写的那一笔，纸面上留下一片灰。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}在擦{ctx.name(ctx.target)}。"))
    return out


def _copy_papers(ctx: Ctx) -> list[str]:
    """Loose blank writable sheets, never containers or registered books."""
    w = ctx.world
    return [e for e in w.children(ctx.actor)
            if w.kind_of(e) == "object" and private_access(w, ctx.actor, e)
            and w.get(e, "accepts") and not w.get(e, "marks")
            and not w.children(e) and "closed" not in w.state.get(e, {})
            and not w.get(e, "records") and w.get(e, "portable") is not False]


def _copy_paper(ctx: Ctx) -> str | None:
    papers = _copy_papers(ctx)
    if "paper" in ctx.args:
        return ctx.args["paper"] if ctx.args["paper"] in papers else None
    return papers[0] if len(papers) == 1 else None


def _copy_hints(ctx: Ctx) -> list[str]:
    names = [ctx.name(e) for e in _copy_papers(ctx)]
    return ["手持可用空白单页（多张时用paper明确选择）：" + ("、".join(names) if names else "没有")]


def _copy_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if not w.get(ctx.target, "marks"):
        return f"{ctx.name(ctx.target)}上没有能复写的东西"
    here = w.place_of(ctx.actor)
    if here is None or w.place_of(ctx.target) != here:
        return "复写原件不与你同处，请先走近原件；看得见不等于碰得到"
    if not any(w.get(e, "copies") and w.place_of(e) == here for e in visible(w, ctx.actor)):
        return "这里没有可在同处使用的复写纸；看得见不等于碰得到"
    papers = _copy_papers(ctx)
    if "paper" in ctx.args and ctx.args["paper"] not in papers:
        return "paper必须是你手持的可写空白单页，不能是容器、登记本、有内容、固定或别人的物品"
    if not papers:
        return "你手里没有可用的空白单页"
    if "paper" not in ctx.args and len(papers) > 1:
        return "你手里有多张可用空白单页，请用paper明确选择一张"
    return None


def _copy_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    blank = _copy_paper(ctx)
    n = int(w.flags.get("copy_seq", 0)) + 1
    marks = [dict(m) for m in w.get(ctx.target, "marks") or []]
    entity = {"id": f"copy_{n}", "kind": "object", "name": f"抄件{n}",
              "prose": "一张复写出来的抄件", "aliases": (), "identity": ""}
    state = {"marks": marks, "imprint": True, "accepts": w.get(blank, "accepts"),
             "portable": True}
    return [{"op": "flag", "k": "copy_seq", "v": n},
            {"op": "create", "e": entity, "to": ctx.actor, "state": state},
            {"op": "destroy", "e": blank}]


def _copy_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    n = int(w.flags.get("copy_seq", 0)) + 1
    blank = _copy_paper(ctx)
    out = [(ctx.actor, f"你用{ctx.name(blank)}隔着复写纸把{ctx.name(ctx.target)}抄了一份，成了{_copy_name(n)}。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}在复写{ctx.name(ctx.target)}。"))
    return out


def _copy_name(n: int) -> str:
    return f"抄件{n}"


def _unlock_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if w.kind_of(ctx.target) != "place":
        if reason := _contact_reason(ctx, ctx.target):
            return reason
    elif reason := _door_contact_reason(ctx):
        return reason
    if not w.get(ctx.target, "locked"):
        return f"{ctx.name(ctx.target)}没有锁着"
    if not any(w.get(c, "opens") == ctx.target for c in w.children(ctx.actor)):
        return "你手上没有能开它的钥匙"
    return None


def _unlock_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return [{"op": "set", "e": ctx.target, "k": "locked", "v": False}]


def _unlock_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你打开了{ctx.name(ctx.target)}的锁。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}打开了{ctx.name(ctx.target)}的锁。"))
    return out


def _recognize_when(ctx: Ctx) -> str | None:
    if not ctx.world.get(ctx.target, "marks"):
        return f"{ctx.name(ctx.target)}上没有字可以认"
    return None


def _recognize_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _recognize_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    marks = w.get(ctx.target, "marks") or []
    readers = w.hand_readers.get(ctx.actor, {})
    lines: list[str] = []
    for mark in marks:
        style = mark.get("style")
        if not style or style == "printed":
            continue
        if style == w.get(ctx.actor, "hand"):
            lines.append("有一笔是你自己的字")
        elif style in readers and readers[style] in w.entities:
            lines.append(f"有一笔像是{refer(w, ctx.actor, readers[style])}的字")
        else:
            lines.append("有一笔的字，你说不出是谁写的")
    if len({m.get("ink") for m in marks}) > 1:
        lines.append("几笔的墨色不一样")
    body = "；".join(lines) if lines else "上面只有印上去的字"
    out = [(ctx.actor, f"你盯着{ctx.name(ctx.target)}上的字看：{body}。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}在仔细看{ctx.name(ctx.target)}上的字。"))
    return out


def _private_recipient_when(ctx: Ctx, to: str) -> str | None:
    w = ctx.world
    if w.kind_of(to) != "person":
        return "交谈对象必须是一个人"
    if to == ctx.actor:
        return "交谈需要另一个在场的人，不是你自己"
    if w.place_of(to) != w.place_of(ctx.actor):
        return "你们不在同一处，隔着空间低声说话不能传到对方耳边"
    if not in_sight(w, ctx.actor, to):
        return "你现在看不见对方，不能凑近低声说话"
    return None


def _speak_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你什么也没说"
    to = ctx.args.get("to")
    return _private_recipient_when(ctx, to) if to else None


def _speak_hints(ctx: Ctx) -> list[str]:
    return ["想私下说，请先走到对方所在的同一处并确认看得见对方；"
            "不能靠近时，只能使用当时可用的公开或远程通道，不能把私话隔空送达"]


def _immediate_self_retraction(label: str, tail: str) -> bool:
    """A few explicit immediate corrections, not general Chinese sarcasm/NLI.

    Do not reject unrelated later negation (e.g. not having written a page).
    Nor guess the replacement identity when a speaker retracts the first one.
    """
    if re.search(r"(?:才怪|才不是(?:呢|吧|的)?)$", label):
        return True
    tail = re.sub(r"^(?:不过|但是|但|其实)\s*", "", tail.lstrip(), count=1)
    end = r"(?:$|[，。！？；,.!?;])"
    return bool(
        re.match(r"(?:才怪|才不是(?:呢|吧|的)?)" + end, tail)
        or re.match(r"(?:不|不是|不对|说错了|更正)[，,；;]\s*(?:我?(?:叫|姓|是))", tail)
        or re.match(r"不是我[，,；;]\s*是?(?:他|她|别人|那个人)" + end, tail)
        or re.match(r"不是" + re.escape(label) + end, tail))


def _self_report(text: Any) -> tuple[str, str] | None:
    """One initial assertion, optionally after one narrowly shaped salutation.

    This is syntax, not a name/profession classifier. '我是X' is always a
    description claim; it never grants the powers of the description.
    """
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text.startswith(("我叫", "我姓", "我是")):
        prefix = re.match(r"([^，,\n]{1,8})[，,]\s*(.*)$", text, re.S)
        if prefix is None:
            return None
        greeting, text = prefix.groups()
        fixed = greeting in ("你好", "您好", "大家好", "各位好", "早上好", "下午好", "晚上好", "早安", "午安", "晚安")
        address = (re.fullmatch(r"[\u3400-\u9fff]{0,6}(?:老师|伯|叔|姨|哥|姐|先生|女士|师傅)", greeting)
                   and not any(word in greeting for word in ("说", "听", "叫", "问", "转述", "引用", "不", "没", "非", "是")))
        if not fixed and not address:
            return None
    match = re.match(r"我(叫|姓|是)([^\s「」“”\"'。，！？；：,.!?;:]{1,32})(?:$|[，。！；,.!;])", text)
    if match is None:
        return None
    kind = {"叫": "name", "姓": "surname", "是": "description"}[match.group(1)]
    label = match.group(2)
    if _immediate_self_retraction(label, text[match.end():]):
        return None
    if any(unicodedata.category(ch).startswith("C") for ch in label) or label.endswith(("吗", "么", "呢", "吧")):
        return None
    if re.match(r"(?:是吗|对吗|对吧|不是吗|真的吗|对不对|是不是)", text[match.end():].lstrip()):
        return None
    if kind == "description" and label.startswith(("说", "听说", "来", "想", "要", "准备", "打算", "为了", "因为", "如果", "觉得", "认为", "希望", "不", "没", "被", "在")):
        return None
    return kind, label


def _self_report_atoms(ctx: Ctx, delivered: dict[str, str],
                       declaration: tuple[str, str] | None = None) -> list[dict[str, Any]]:
    claim = declaration if declaration is not None else _self_report(ctx.args.get("text"))
    if claim is None:
        return []
    kind, label = claim
    w = ctx.world
    to = ctx.args.get("to")
    recipients = ([to] if to else [p for p in _people(w) if p != ctx.actor
                  and w.place_of(p) == w.place_of(ctx.actor) and in_sight(w, p, ctx.actor)])
    atoms = []
    for recipient in recipients:
        if (recipient not in delivered or w.place_of(recipient) != w.place_of(ctx.actor)
                or not in_sight(w, recipient, ctx.actor)):
            continue
        old = w.get(recipient, "address_book")
        book = copy.deepcopy(old) if isinstance(old, dict) else {}
        previous = book.get(ctx.actor)
        rows = list(previous) if isinstance(previous, list) else []
        rows.append({"speaker": ctx.actor, "label": label, "kind": kind,
                     "source": delivered[recipient], "started_at": w.clock,
                     "place": w.place_of(recipient)})
        book[ctx.actor] = rows
        atoms.append({"op": "set", "e": recipient, "k": "address_book", "v": book})
    return atoms


def _speak_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return _self_report_atoms(ctx, dict(_speak_render(ctx)))


def _speak_render(ctx: Ctx) -> list[tuple[str, str]]:
    """当众说，在场的人都听见内容；带 to 就是私下，旁人只看见"两人在低声说话"。"""
    w = ctx.world
    text = ctx.args["text"]
    to = ctx.args.get("to")
    if to:
        out = [(ctx.actor, f"你压低声音，对{refer(w, ctx.actor, to)}说：「{text}」"),
               (to, f"{refer(w, to, ctx.actor)}压低声音，对你说：「{text}」")]
        for p in _onlookers(w, ctx.actor, to):
            if p == to:
                continue
            out.append((p, f"{refer(w, p, ctx.actor)}和{refer(w, p, to)}凑在一起低声说话，"
                           "你听不清内容。"))
        return out
    out = [(ctx.actor, f"你说：「{text}」")]
    for p in _people(w):
        if p != ctx.actor and in_sight(w, p, ctx.actor):
            if w.place_of(p) == w.place_of(ctx.actor):
                out.append((p, f"{refer(w, p, ctx.actor)}说：「{text}」"))
            else:
                out.append((p, f"{refer(w, p, ctx.actor)}在说话，你听不清内容。"))
    return out


# ---------- M4：制度角色（收）

def _records_in_reach(ctx: Ctx) -> str | None:
    w = ctx.world
    for e in visible(w, ctx.actor):
        if w.get(e, "records") and not w.get(e, "closed") and _contact_reason(ctx, e) is None:
            return e
    return None


def _impound_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if not w.get(ctx.actor, "institution"):
        return "你在制度里没有这个身份，收不了东西"
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if not w.get(ctx.target, "portable"):
        return f"{ctx.name(ctx.target)}收不走"
    if _holding(w, ctx.actor, ctx.target):
        return f"{ctx.name(ctx.target)}已经在你手里"
    if _records_in_reach(ctx) is None:
        return "这里没有能登记的本子（须与你同处、可接触且开着）"
    if _implement_in_hand(w, ctx.actor) is None:
        return "你手里没有能写字的笔"
    return None


def _impound_hints(ctx: Ctx) -> list[str]:
    w = ctx.world
    tools = [w.entities[c].name for c in w.children(ctx.actor) if w.get(c, "implement")]
    books = [w.entities[e].name for e in visible(w, ctx.actor)
             if w.get(e, "records") and not w.get(e, "closed") and _contact_reason(ctx, e) is None]
    return [f"手上能登记的笔：{'、'.join(tools) if tools else '没有'}",
            f"眼前的登记本：{'、'.join(books) if books else '没有'}"]


def _impound_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    """收走一件东西，并在登记本上留下恰好一行。"""
    w = ctx.world
    book = _records_in_reach(ctx)
    tool = _implement_in_hand(w, ctx.actor)
    src = w.container(ctx.target)
    where = w.entities[src].name if src in w.entities else "不明"
    rows = list(w.get(book, "marks") or [])
    rows.append({"text": f"{clock_label(w.clock, w.date)} 收：{ctx.name(ctx.target)}（自{where}）",
                 "ink": w.get(tool, "implement") or "ink", "style": "printed"})
    return [{"op": "move", "e": ctx.target, "to": ctx.actor},
            {"op": "set", "e": book, "k": "marks", "v": rows}]


def _impound_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    name = ctx.name(ctx.target)
    src = w.container(ctx.target)
    out = [(ctx.actor, f"你把{name}收走了，在本子上记了一行。")]
    if w.kind_of(src) == "person":
        out.append((src, f"{refer(w, src, ctx.actor)}把你的{name}收走了，在本子上记了一行。"))
    for p in _onlookers(w, ctx.actor, ctx.target):
        if p == src:
            continue
        out.append((p, f"{refer(w, p, ctx.actor)}把{name}收走了，在本子上记了一行。"))
    return out


# ---------- M5：记录权威、人群扇出、传闻扩散、无名指称

def _present(world: World, actor: str) -> list[str]:
    """同一处的人：声音传得到，看不看得见另说。"""
    place = world.place_of(actor)
    return [p for p in _people(world)
            if p != actor and world.place_of(p) == place]


def _sign_when(ctx: Ctx) -> str | None:
    """记录权威：只有能登记的本子上的字算数，嘴上说的不进本子。"""
    w = ctx.world
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if not ctx.args.get("text"):
        return "你没想好要记什么"
    if not w.get(ctx.target, "records"):
        reason = f"{ctx.name(ctx.target)}不是能登记的本子"
        if "ink" in (w.get(ctx.target, "accepts") or []):
            reason += "；若只想落款，可用 write，text 填要写的名字，并使用能留下 ink 痕迹的笔。这是普通书写，不构成登记"
        return reason
    tool = _implement_in_hand(w, ctx.actor)
    if tool is None:
        return "你手里没有能写字的东西"
    ink = w.get(tool, "implement")
    if ink not in (w.get(ctx.target, "accepts") or []):
        return f"{ctx.name(ctx.target)}留不下{ink}这种痕迹"
    if w.get(ctx.target, "closed"):
        return f"{ctx.name(ctx.target)}封着口"
    return None


def _sign_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    tool = _implement_in_hand(w, ctx.actor)
    rows = list(w.get(ctx.target, "marks") or [])
    rows.append({"text": f"{clock_label(w.clock, w.date)} {ctx.args['text']}",
                 "ink": w.get(tool, "implement") or "ink",
                 "style": w.get(ctx.actor, "hand") or "printed"})
    return [{"op": "set", "e": ctx.target, "k": "marks", "v": rows}]


def _sign_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    name = ctx.name(ctx.target)
    out = [(ctx.actor, f"你在{name}上记下一行：「{ctx.args['text']}」")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}在{name}上记了一行。"))
    return out


def _announce_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你什么也没说"
    return None


def _announce_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return _self_report_atoms(ctx, dict(_announce_render(ctx)))


def _announce_render(ctx: Ctx) -> list[tuple[str, str]]:
    """人群感知扇出：对着这一处的所有人说，看不看得见都听得见；不传到别的屋子。"""
    w = ctx.world
    text = ctx.args["text"]
    out = [(ctx.actor, f"你提高声音说：「{text}」")]
    for p in _present(w, ctx.actor):
        out.append((p, f"{refer(w, p, ctx.actor)}提高声音说：「{text}」"))
    return out


def _clauses(text: str) -> list[str]:
    return [c for c in re.split(r"[，。；！？]", text) if c.strip()]


def _degrade_once(text: str) -> str:
    """Lose at most one final clause, retaining one, from THIS received version."""
    body = re.sub(r"…+$", "", text)
    parts = _clauses(body)
    if not parts:
        return text
    if len(parts) > 1:
        parts = parts[:-1]
    return "，".join(parts) + "……"


def _quoted_versions(text: str) -> list[str]:
    """Only complete outer quotations; do not authorize a substring inside one."""
    versions: list[str] = []
    depth = 0
    start = 0
    for i, char in enumerate(text):
        if char == "「":
            if depth == 0:
                start = i + 1
            depth += 1
        elif char == "」" and depth:
            depth -= 1
            if depth == 0:
                versions.append(text[start:i])
    return versions


def _retell_source(ctx: Ctx) -> tuple[int, str, str] | None:
    text = ctx.args.get("text")
    if not isinstance(text, str) or not text:
        return None
    about = ctx.args.get("about")
    if "about" in ctx.args and (not isinstance(about, str) or not about.strip()):
        return None
    for at, received in reversed(ctx.world.memory.get(ctx.actor, [])):
        if judgment_record(received) or received.startswith("【回想记录】"):
            continue
        if about is not None and about not in received:
            continue
        quotes = _quoted_versions(received)
        if text in quotes:
            return at, received, text
        if text == received:
            # When quoting a complete sensory receipt, forward its single payload
            # rather than recursively repeating the receipt's actor/tool wrapper.
            version = quotes[0] if len(quotes) == 1 else text
            return at, received, version
    return None


def _retell_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你没什么可转述的"
    if _retell_source(ctx) is None:
        return ("你没听人说起过这段完整原文，也没有实际读到它；"
                "text必须逐字匹配本人一条感知中的完整引文或整条原文，about也须出自同一条来源")
    to = ctx.args.get("to")
    return _private_recipient_when(ctx, to) if to else None


def _retell_hints(ctx: Ctx) -> list[str]:
    return ["先回想自己实际收到的原文；不能只拿一个话题关键词编出新text。"
            "转述只在同处传达；表达新话或自己的判断可以使用 speak"]


def _retell_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    # The event's rendered perceptions are the only new records. No worldwide
    # topic counter, and no action on another person's memory or source version.
    return []


def _retell_render(ctx: Ctx) -> list[tuple[str, str]]:
    """本人和听者拿同一份、只缩短一次的实际收到版本，旧来源仍保留。"""
    w = ctx.world
    source = _retell_source(ctx)
    assert source is not None  # the same pure source check already passed when
    said = _degrade_once(source[2])
    to = ctx.args.get("to")
    if to:
        out = [(ctx.actor, f"你压低声音，把先前收到的原文对{refer(w, ctx.actor, to)}转述了一遍：「{said}」"),
               (to, f"{refer(w, to, ctx.actor)}低声对你说：「{said}」")]
        for p in _onlookers(w, ctx.actor, to):
            if p != to:
                out.append((p, f"{refer(w, p, ctx.actor)}和{refer(w, p, to)}凑在一起低声说话，你听不清内容。"))
        return out
    out = [(ctx.actor, f"你把先前收到的原文转述出去：「{said}」")]
    for p in _onlookers(w, ctx.actor):
        if w.place_of(p) == w.place_of(ctx.actor):
            out.append((p, f"{refer(w, p, ctx.actor)}把听来的事转述了一遍：「{said}」"))
        else:
            out.append((p, f"{refer(w, p, ctx.actor)}在说话，你听不清内容。"))
    return out


def _look_candidates(world: World, actor: str, ref: str) -> list[str]:
    return visible_person_candidates(world, actor, ref)


def resolve_looks(world: World, actor: str, ref: str) -> str | None:
    """An appearance identifies at most one currently visible body, not its name."""
    hits = _look_candidates(world, actor, ref)
    return hits[0] if len(hits) == 1 else None


def _hail_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你什么也没说"
    who = ctx.args.get("who") or ""
    if not who:
        return "你不知道该冲谁喊"
    hits = _look_candidates(ctx.world, ctx.actor, who)
    if len(hits) > 1:
        return f"「{who}」对应不止一个在场的人，不能确定你要喊谁"
    if not hits:
        return f"你看不出「{who}」指的是谁"
    return None


def _hail_hints(ctx: Ctx) -> list[str]:
    people = _look_candidates(ctx.world, ctx.actor, ctx.args.get("who") or "")
    return ["请用可见外貌或位置区分：" + "；".join(describe(ctx.world, e, ctx.actor) for e in people)]


def _hail_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    # Shouting at somebody does not reveal or certify their name.
    return []


def _hail_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    who = ctx.args.get("who") or ""
    text = ctx.args["text"]
    eid = resolve_looks(w, ctx.actor, who)
    if eid is None:
        return [(ctx.actor, f"你冲着「{who}」喊了一声，没人应。")]
    ent = w.entities[eid]
    out = [(ctx.actor, f"你冲着{effective_prose(w, eid)}喊了一声：「{text}」"),
           (eid, f"有人冲你喊了一声：「{text}」")]
    for p in _onlookers(w, ctx.actor, eid):
        if p != eid:
            out.append((p, f"{refer(w, p, ctx.actor)}冲一个生面孔喊了一声：「{text}」"))
    return out


# ---------- M5：数量与盘点、锁与钥匙、交接、远程通道、承诺

def _count_when(ctx: Ctx) -> str | None:
    return None


def _count_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _count_render(ctx: Ctx) -> list[tuple[str, str]]:
    reading = stocktake(ctx.world, ctx.target)
    if not reading.rows:
        return [(ctx.actor, f"你数了{ctx.name(ctx.target)}，里面没有可数的份数。")]
    parts = "、".join(f"{name} {n}" for name, n in reading.rows)
    return [(ctx.actor, f"你数了{ctx.name(ctx.target)}：共 {reading.total}（{parts}）。")]


def _lock_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if w.kind_of(ctx.target) != "place":
        if reason := _contact_reason(ctx, ctx.target):
            return reason
    elif reason := _door_contact_reason(ctx):
        return reason
    if w.get(ctx.target, "locked"):
        return f"{ctx.name(ctx.target)}已经锁着"
    if not any(w.get(c, "opens") == ctx.target for c in w.children(ctx.actor)):
        return "你手上没有能开它的钥匙"
    return None


def _lock_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    w = ctx.world
    if w.kind_of(ctx.target) == "place":
        return [{"op": "set", "e": ctx.target, "k": "door", "v": "closed"},
                {"op": "set", "e": ctx.target, "k": "locked", "v": True}]
    return [{"op": "set", "e": ctx.target, "k": "closed", "v": True},
            {"op": "set", "e": ctx.target, "k": "locked", "v": True}]


def _lock_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你用钥匙把{ctx.name(ctx.target)}锁上了。")]
    for p in _onlookers(w, ctx.actor, ctx.target):
        out.append((p, f"{refer(w, p, ctx.actor)}把{ctx.name(ctx.target)}锁上了。"))
    return out


def _handover_when(ctx: Ctx) -> str | None:
    w = ctx.world
    if reason := _contact_reason(ctx, ctx.target):
        return reason
    if not w.get(ctx.target, "records"):
        return f"{ctx.name(ctx.target)}不是能落笔的记录"
    to = ctx.args["to"]
    if w.kind_of(to) != "person":
        return f"{ctx.name(to)}不能接班"
    if reason := _contact_reason(ctx, to):
        return reason
    if not in_sight(w, ctx.actor, to):
        return f"你看不见{ctx.name(to)}"
    if not w.get(ctx.target, "accepts"):
        return f"{ctx.name(ctx.target)}留不下字"
    if w.get(ctx.target, "closed"):
        return f"{ctx.name(ctx.target)}封着口"
    if _implement_in_hand(w, ctx.actor) is None:
        return "你手里没有能写字的笔"
    key = ctx.args.get("key")
    if key is not None and not _holding(w, ctx.actor, key):
        return f"{ctx.name(key)}不在你手里"
    if key is not None and not private_access(w, to, key):
        return "这件钥匙只对指定的人可感知，不能交给未获准的接班人"
    return None


def _handover_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    """在交接记录上落一行，并把钥匙交出去（钥匙是包含关系，不是一个状态键）。"""
    w = ctx.world
    to = ctx.args["to"]
    key = ctx.args.get("key")
    tool = _implement_in_hand(w, ctx.actor)
    rows = list(w.get(ctx.target, "marks") or [])
    line = f"{clock_label(w.clock, w.date)} 交班：{ctx.name(ctx.actor)}→{ctx.name(to)}"
    if key is not None:
        line += f"；钥匙：{ctx.name(key)}"
    rows.append({"text": line, "ink": w.get(tool, "implement") or "ink",
                 "style": w.get(ctx.actor, "hand") or "printed"})
    atoms: list[dict[str, Any]] = [{"op": "set", "e": ctx.target, "k": "marks", "v": rows}]
    if key is not None:
        atoms.append({"op": "move", "e": key, "to": to})
    return atoms


def _handover_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    to = ctx.args["to"]
    key = ctx.args.get("key")
    tail = f"，把{ctx.name(key)}交给了{refer(w, ctx.actor, to)}" if key is not None else ""
    out = [(ctx.actor, f"你在{ctx.name(ctx.target)}上记下一班{tail}。")]
    out.append((to, f"{refer(w, to, ctx.actor)}在{ctx.name(ctx.target)}上记下一班"
                    + (f"，把{ctx.name(key)}递给了你" if key is not None else "") + "。"))
    for p in _onlookers(w, ctx.actor, to):
        if p == to:
            continue
        out.append((p, f"{refer(w, p, ctx.actor)}和{refer(w, p, to)}交接了一班。"))
    return out


def _phone_candidates(world: World, actor: str) -> list[str]:
    """可达的本地设备，或种子明确授予本人的虚拟远端；不扫描任意隐蔽设备。"""
    out = []
    for eid in world.entities:
        remote = world.get(eid, "line_to")
        if (world.kind_of(eid) != "object" or not isinstance(remote, str) or world.kind_of(remote) != "person"
                or not private_access(world, actor, eid) or hidden_by_container(world, eid)):
            continue
        local = (in_sight(world, actor, eid)
                 and world.place_of(actor) is not None
                 and world.place_of(actor) == world.place_of(eid))
        if local or actor == remote:
            out.append(eid)
    return out


def _phone_end(world: World, actor: str, ref: Any = None) -> str | None:
    """唯一合法端可省略；多个端必须显式选择，不靠全局id兜底。"""
    candidates = _phone_candidates(world, actor)
    if ref is None:
        return candidates[0] if len(candidates) == 1 else None
    if not isinstance(ref, str) or not ref.strip():
        return None
    matched = [eid for eid in candidates if ref in
               (world.entities[eid].name, eid, *world.entities[eid].aliases)]
    if matched:
        return matched[0] if len(matched) == 1 else None
    res = resolve(world, actor, ref)
    return res.eid if res and not res.note and res.eid in candidates else None


def _call_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你什么也没说"
    phone = _phone_end(ctx.world, ctx.actor, ctx.args.get("target"))
    if phone is None:
        if "target" not in ctx.args and len(_phone_candidates(ctx.world, ctx.actor)) > 1:
            return "有多部可以通话的电话，请用target明确选择一部"
        return "你没有选中可达的通话端；请从当前可选电话选择，或先走近设备"
    return None


def _call_hints(ctx: Ctx) -> list[str]:
    names = [ctx.name(eid) for eid in _phone_candidates(ctx.world, ctx.actor)]
    return ["当前可选电话：" + ("、".join(names) if names else "没有；请先靠近可见的电话")]


def _call_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    return []


def _call_render(ctx: Ctx) -> list[tuple[str, str]]:
    """远程通道：回执区分实际投递与空端，不认证接听者身份或回应。"""
    w = ctx.world
    phone = _phone_end(w, ctx.actor, ctx.args.get("target"))
    text = ctx.args["text"]
    remote = w.get(phone, "line_to")
    name = ctx.name(phone)
    listeners = _call_attention(ctx)
    delivery = ("本次声音已送达通话另一端；这不表示对方回应。" if listeners else
                "本次通话对端无人接收，不能保证有人听见。")
    if ctx.actor == remote:
        out = [(ctx.actor, f"你对着{name}的听筒说：「{text}」。{delivery}")]
        for p in listeners:
            out.append((p, f"{name}里传出声音：「{text}」"))
        return out
    out = [(ctx.actor, f"你对着{name}说：「{text}」。{delivery}")]
    if remote in w.entities:
        out.append((remote, f"{refer(w, remote, ctx.actor)}的声音从听筒里传来：「{text}」"))
    for p in _onlookers(w, ctx.actor, phone):
        out.append((p, f"{refer(w, p, ctx.actor)}在打电话，听不清那头的声音。"))
    return out


def _call_attention(ctx: Ctx) -> list[str]:
    w = ctx.world
    phone = _phone_end(w, ctx.actor, ctx.args.get("target"))
    remote = w.get(phone, "line_to")
    if ctx.actor != remote:
        return [remote]
    return [p for p in _people(w) if p != ctx.actor and w.place_of(p) is not None
            and w.place_of(p) == w.place_of(phone) and in_sight(w, p, phone)]


def _promise_time(ctx: Ctx) -> int:
    from .waiting import parse_until
    return parse_until(ctx.args.get("at"), ctx.world.clock, ctx.world.date, allow_absolute=True)


def _promise_when(ctx: Ctx) -> str | None:
    if not ctx.args.get("text"):
        return "你什么也没答应"
    reason = _private_recipient_when(ctx, ctx.args["to"])
    if reason:
        return reason
    try:
        _promise_time(ctx)
    except (TypeError, ValueError) as exc:
        return (f"你没说定是哪一刻：{exc}；请用世界日期时间 YYYY-MM-DD HH:MM、"
                "+分钟数，或从开局日期零点起的绝对分钟数")
    return None


def _promise_atoms(ctx: Ctx) -> list[dict[str, Any]]:
    """口头承诺进入时间表：到点时，答应的人会被世界提一句。"""
    w = ctx.world
    return [{"op": "schedule", "at": _promise_time(ctx),
             "effect": {"kind": "remind", "who": ctx.actor, "to": ctx.args["to"],
                        "place": w.place_of(ctx.actor), "about": ctx.args["text"]}}]


def _promise_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    to = ctx.args["to"]
    text = ctx.args["text"]
    at = _promise_time(ctx)
    out = [(ctx.actor, f"你答应{refer(w, ctx.actor, to)}：「{text}」；到 "
                       f"{clock_label(at, w.date)} 这件事会回到你面前。"),
           (to, f"{refer(w, to, ctx.actor)}答应你：「{text}」。")]
    for p in _onlookers(w, ctx.actor, to):
        if p == to:
            continue
        out.append((p, f"{refer(w, p, ctx.actor)}对{refer(w, p, to)}说定了一件事。"))
    return out


_CONCEPTS = [
    Rule("examine", STORY, _examine_when, _examine_atoms, _examine_render, cost=1),
    Rule("read", STORY, _read_when, _read_atoms, _read_render, cost=1, hints=_read_hints),
    Rule("touch", STORY, _touch_when, _touch_atoms, _touch_render, cost=0),
    Rule("take", STORY, _take_when, _take_atoms, _take_render, cost=1),
    Rule("place", STORY, _place_when, _place_atoms, _place_render, cost=1, hints=_place_hints,
         entity_args=("target", "to")),
    Rule("give", STORY, _give_when, _give_atoms, _give_render, cost=1,
         entity_args=("target", "to")),
    Rule("open", STORY, _open_when, _open_atoms, _open_render, cost=1, hints=_open_hints),
    Rule("knock", STORY, _knock_when, _knock_atoms, _knock_render, cost=1),
    Rule("move", STORY, _move_when, _move_atoms, _move_render, cost=2),
    Rule("wait", STORY, _wait_when, _wait_atoms, _wait_render, cost=1, entity_args=()),
    Rule("write", ("s2_borrow_note", "s3_night_market", "s4_night_shop",
                   "s5_wedding", "s7_campus_12d"),
         _write_when, _write_atoms, _write_render, cost=2, hints=_write_hints,
         entity_args=("target", "with")),
    Rule("erase", ("s2_borrow_note", "s7_campus_12d"),
         _erase_when, _erase_atoms, _erase_render, cost=2),
    Rule("copy", ("s2_borrow_note", "s4_night_shop", "s7_campus_12d"),
         _copy_when, _copy_atoms, _copy_render, cost=3, hints=_copy_hints,
         entity_args=("target", "paper")),
    Rule("unlock", ("s2_borrow_note", "s4_night_shop", "s6_parcel_station",
                    "s7_campus_12d"),
         _unlock_when, _unlock_atoms, _unlock_render, cost=1),
    Rule("recognize", ("s2_borrow_note", "s7_campus_12d"),
         _recognize_when, _recognize_atoms, _recognize_render, cost=2),
    Rule("speak", ("s1_last_bus", "s2_borrow_note", "s3_night_market",
                   "s5_wedding", "s7_campus_12d"),
         _speak_when, _speak_atoms, _speak_render, cost=1, entity_args=("to",),
         hints=_speak_hints, direct_dialogue=True),
    Rule("impound", ("s3_night_market", "s4_night_shop"),
         _impound_when, _impound_atoms, _impound_render, cost=1, hints=_impound_hints),
    Rule("sign", ("s5_wedding", "s6_parcel_station"),
         _sign_when, _sign_atoms, _sign_render, cost=2),
    Rule("announce", ("s5_wedding", "s6_parcel_station"),
         _announce_when, _announce_atoms, _announce_render, cost=1, entity_args=(),
         attention=lambda ctx: _present(ctx.world, ctx.actor)),
    Rule("retell", ("s5_wedding", "s6_parcel_station"),
         _retell_when, _retell_atoms, _retell_render, cost=1, hints=_retell_hints,
         entity_args=("to",), direct_dialogue=True),
    Rule("hail", ("s5_wedding", "s6_parcel_station"),
         _hail_when, _hail_atoms, _hail_render, cost=1, entity_args=(),
         attention=lambda ctx: [resolve_looks(ctx.world, ctx.actor, ctx.args.get("who") or "")], direct_dialogue=True),
    Rule("count", ("s4_night_shop", "s5_wedding", "s6_parcel_station"),
         _count_when, _count_atoms, _count_render, cost=1),
    Rule("lock", ("s4_night_shop", "s6_parcel_station"),
         _lock_when, _lock_atoms, _lock_render, cost=1),
    Rule("shift", ("s4_night_shop", "s6_parcel_station"),
         _handover_when, _handover_atoms, _handover_render, cost=2,
         entity_args=("target", "to", "key")),
    Rule("call", ("s4_night_shop", "s5_wedding", "s6_parcel_station"),
         _call_when, _call_atoms, _call_render, cost=1, entity_args=(), hints=_call_hints,
         attention=_call_attention, direct_dialogue=True),
    Rule("promise", ("s4_night_shop", "s6_parcel_station"),
         _promise_when, _promise_atoms, _promise_render, cost=1, entity_args=("to",), direct_dialogue=True),
]

#: 给模型看的一句话说明。工具表由这里生成，所以每个动词都必须有一句。
DOCS = {
    "examine": "把眼前的东西看到能看清细节的程度（不读内容）",
    "read": "读出纸上的字；只有你自己知道内容",
    "touch": "碰一下，什么也不会改变",
    "take": "把东西拿到手里",
    "place": "把手里的东西放下（放到某处或某个容器里）",
    "give": "把手里的东西递给眼前的某个人",
    "open": "尝试打开容器或门；普通门从内侧可尝试推开，不必先找外侧钥匙；额外封堵须实际试门才能确认",
    "knock": "敲某间屋子的门；里面的人会听见",
    "move": "走到另一个地方",
    "wait": "等一会儿；可选until自主定时等候默认只被针对本人的实际动静打断，有新动静默认被所有本人动静打断；可用wake_on显式选择direct或any，不自动睡眠或离场",
    "write": "在某张纸上添一笔字（用你手里的笔）",
    "erase": "用橡皮擦掉铅笔写的字，会留下擦痕",
    "copy": "与原件和复写纸同处，复写纸上文字并消耗手持空白单页；多张时用paper明确选择",
    "unlock": "用钥匙打开某把锁",
    "recognize": "盯着纸上的字迹看：你能认出是谁的字吗",
    "speak": "说一句话：不带to则同处可见者听见；带to只对同处可见的另一个人低声说，旁人听不清。句首我叫X/我姓X可留自报称呼，我是X只留自述称谓，不认证姓名、职业或权限；可有一个逗号分隔的固定问候或短呼语前缀（如你好、老师），不从引用/转述/否定/疑问猜名；也可用introduce明确自报",
    "impound": "以制度身份把一件东西收走，并在登记本上记下一行",
    "sign": "在签到本这类登记簿上记下一行；只有写下的才算数",
    "announce": "对同一处的所有人高声说一句，传不到别的屋子；只有同处看见发声者且听全的人，才可按speak同一高精语法保留自报/自述称谓；不是身份或权限认证",
    "retell": "原样引用自己实际听到或读到的一条完整原文来转述；本次最多从该版本丢一个末尾分句，至少保留一句，不能编新内容；说新话可用speak",
    "hail": "冲一个你说不出名字的人喊话，只能靠他穿什么、长什么样来指他",
    "count": "数一数眼前的东西有几份；封着口的地方数不到",
    "lock": "用钥匙把门或容器锁上",
    "shift": "在交接记录上落一行，并把钥匙交给接班的人",
    "call": "对着接通的电话说话：唯一可达通话端可省略target，多部时须选target；另一头只听到声音，看不到这边",
    "promise": "答应别人一件事，并说定到哪一刻；到点你会被提醒",
}

LABELS = {"examine": "细看", "read": "读", "touch": "碰", "take": "拿起", "place": "放下",
          "give": "交给", "open": "打开", "knock": "敲门", "move": "走过去", "wait": "等",
          "write": "写", "erase": "擦掉", "copy": "复写", "unlock": "开锁",
          "recognize": "认字", "speak": "说话", "impound": "收",
          "sign": "记上", "announce": "高声说", "retell": "转述", "hail": "喊住",
          "count": "数", "lock": "锁上", "shift": "交接", "call": "打电话",
          "promise": "答应"}

#: 除目标之外还需要的参数。指称类参数由引擎解析成世界里的东西。
PARAMS = {
    "wait": (("until", "可选：有新动静（默认any，不定时），或世界本地日期时间 YYYY-MM-DD HH:MM，或 +分钟数（定时默认direct）；不是睡眠或离场", False),
             ("wake_on", "可选any：所有本人实际感知；direct：针对本人的交谈、交物/财物变化、同处来人、本人实际收到的世界事件或到期；旁观闲谈与看书不打断。需带until", False)),
    "write": (("text", "要写上去的字", True), ("with", "用哪支笔", False)),
    "copy": (("paper", "可选：用哪张手持空白单页；多张时必须用完整名称选择", False),),
    "speak": (("text", "你要说的话", True), ("to", "只对谁私下说；不说就是当众", False)),
    "place": (("to", "放到哪里", True),),
    "give": (("to", "交给谁", True),),
    "sign": (("text", "记下什么", True),),
    "announce": (("text", "你要高声说的话", True),),
    "retell": (("text", "本人单条已有感知中的完整引文或整条原文；须逐字匹配，不能改写或拼接", True),
               ("about", "可选来源关键词，必须出自text匹配到的同一条本人感知", False),
               ("to", "只对谁私下转述；不说就是这一处的人都听见", False)),
    "hail": (("who", "你怎么指他：穿什么、长什么样", True),
             ("text", "你要喊的话", True)),
    "shift": (("to", "接这一班的人", True), ("key", "交出去的钥匙", False)),
    "call": (("text", "你要说给那头听的话", True),
             ("target", "可选：用哪部可达电话；只有一部可省，多部时必须明确选择", False)),
    "promise": (("to", "要指称的东西：用你此刻看见或知道的名字", True),
                ("text", "你答应的事", True),
                ("at", "世界本地日期时间 YYYY-MM-DD HH:MM、+分钟数，或从开局日期零点起的绝对分钟数", True)),
}

for _rule in _CONCEPTS:
    register(replace(_rule, doc=DOCS[_rule.verb], params=PARAMS.get(_rule.verb, ()),
                     label=LABELS[_rule.verb]))
