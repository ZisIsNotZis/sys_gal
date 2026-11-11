"""P10：命名解析与可见性。

一个人能怎么称呼一样东西，取决于他此刻能感知到什么、以及他知道什么。
解析失败时返回可行动的清单，而不是一句"找不到"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .core import World


def inner_place(world: World, a: str | None, b: str | None) -> str | None:
    """两个地点若相邻（一个是另一个的祖先），返回带门的那一间（内间）。"""
    if a is None or b is None:
        return None
    if b in world.ancestors(a):
        return a
    if a in world.ancestors(b):
        return b
    return None


def hidden_by_container(world: World, eid: str) -> bool:
    """被封闭的容器装着的，看不见也拿不到。"""
    return any(world.get(anc, "closed") for anc in world.ancestors(eid))


def private_access(world: World, viewer: str, eid: str) -> bool:
    """私有实体及其内部只对数据中声明的那个人可感知；失效声明默认不公开。"""
    for candidate in [eid, *world.ancestors(eid)]:
        state = world.state.get(candidate, {})
        if "private_to" in state:
            owner = state["private_to"]
            if not isinstance(owner, str) or owner != viewer:
                return False
    return True


def in_sight(world: World, viewer: str, eid: str) -> bool:
    """能不能看见：同一处看得见；相邻的里间要门开着才看得进去。"""
    if not private_access(world, viewer, eid):
        return False
    vp, ep = world.place_of(viewer), world.place_of(eid)
    if vp is None or ep is None or hidden_by_container(world, eid):
        return False
    if ep == vp:
        return True
    inner = inner_place(world, vp, ep)
    return inner is not None and world.get(inner, "door") != "closed"


def nameable(world: World, viewer: str, eid: str) -> bool:
    """能不能指着它说话：看得见的东西，加上相邻那间的门（门关着也看得见门）。"""
    if not private_access(world, viewer, eid):
        return False
    if in_sight(world, viewer, eid):
        return True
    if world.kind_of(eid) == "place":
        return inner_place(world, world.place_of(viewer), eid) is not None
    return False


def visible(world: World, viewer: str) -> list[str]:
    return [e for e in world.entities if e != viewer and nameable(world, viewer, e)]


def heard_name_claims(world: World, viewer: str, eid: str) -> list[dict]:
    """Perceiver-local reported labels; this table never certifies an identity."""
    if world.kind_of(eid) != "person":
        return []
    book = world.get(viewer, "address_book")
    if not isinstance(book, dict):
        return []
    rows = book.get(eid)
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)
            and row.get("speaker") == eid and row.get("kind") in ("name", "surname", "description")
            and isinstance(row.get("label"), str) and row["label"].strip()
            and isinstance(row.get("source"), str) and row["source"]]


def claimed_name_label(claim: dict) -> str:
    label = {"surname": "姓", "description": "是"}.get(claim["kind"], "") + claim["label"]
    return f"自称{label}的人"


def claimed_address_forms(claim: dict) -> tuple[str, str]:
    return claim["label"], claimed_name_label(claim)


def known_but_unseen(world: World, viewer: str, ref: str) -> list[str]:
    from .render import refer
    out = []
    book = world.get(viewer, "address_book")
    learned = list(book) if isinstance(book, dict) else []
    prior = world.knowledge.get(viewer, [])
    for eid in dict.fromkeys([*prior, *learned]):
        if (eid in world.entities and private_access(world, viewer, eid)
                and not nameable(world, viewer, eid)):
            claimed = any(normalize(ref) in claimed_address_forms(row) for row in heard_name_claims(world, viewer, eid))
            if (eid in prior and _name_score(world.entities[eid], normalize(ref))) or claimed:
                out.append(refer(world, viewer, eid))
    return out


@dataclass
class Resolution:
    ok: bool
    eid: str | None = None
    reason: str = ""
    hints: list[str] = field(default_factory=list)
    note: str = ""

    def __bool__(self) -> bool:
        return self.ok


_NOISE = ("我的", "你的", "他的", "她的", "手里的", "手上", "桌上的", "桌上", "眼前的", "地上的",
          "那本", "这本", "那页", "这页",
          "那个", "这个", "那张", "这张", "那只", "这只", "那份", "这份", "的")


def normalize(ref: str) -> str:
    """人用描述性说法指东西：去掉限定词，再拿来匹配。"""
    text = ref.strip()
    changed = True
    while changed:
        changed = False
        for noise in _NOISE:
            if text.startswith(noise) and len(text) > len(noise):
                text = text[len(noise):]
                changed = True
    return text.strip()


def _name_score(ent, ref: str) -> int:
    names = (ent.name, ent.id, *ent.aliases)
    if ref in names:
        return 3
    if len(ref) >= 2 and any(len(name) >= 2 and (ref in name or name in ref) for name in names):
        return 2
    return 0


_PERSON_WORDS = ("那个人", "这个人", "有人", "人")
_HAND_MARK = r"(?:手里|手上|手中)(?:拿着|握着|攥着|持着|持有|拿|握|有)?"


def visible_person_score(world: World, viewer: str, eid: str, ref: str) -> int:
    """A finite composition of current displayed fields, never hidden aliases."""
    from .render import (describe, effective_prose, observed_person_hands,
                         observed_person_place, visible_fragments)
    if world.kind_of(eid) != "person" or not in_sight(world, viewer, eid):
        return 0
    text = ref.strip()
    if not text:
        return 0
    if text == describe(world, eid, viewer):
        return 5  # A full person display outranks place/object names inside it.
    known = eid == viewer or eid in world.knowledge.get(viewer, [])
    ent = world.entities[eid]
    names = list((ent.name, ent.id, *ent.aliases)) if known else []
    names += [label for row in heard_name_claims(world, viewer, eid)
              for label in claimed_address_forms(row)]
    if normalize(text) in names:
        return 3
    appearance = [effective_prose(world, eid), *visible_fragments(world, eid)]
    appearance += [part for body in list(appearance)
                   for part in re.split(r"[，,；;。！？!?：:（）()]+", body) if part]
    place = observed_person_place(world, eid, viewer)
    held = observed_person_hands(world, eid, viewer)
    places = sorted({world.entities[p].name for p in visible(world, viewer)
                     if world.kind_of(p) == "place"}, key=len, reverse=True)

    def appearance_term(term):
        return any(term == part or (len(term) >= 2 and term in part) for part in appearance if part)

    def body_term(term):
        term = term.strip()
        if term in names or term in _PERSON_WORDS:
            return True
        for prefix in ("那个", "这个", "那位", "这位", "一位", "一个", "那名", "这名"):
            if term.startswith(prefix):
                term = term[len(prefix):]
                break
        for suffix in ("的那个人", "的这个人", "那个人", "这个人"):
            if term.endswith(suffix):
                term = term[:-len(suffix)]
                break
        term = term.strip("的 ")
        if not term:
            return False
        if term in names or appearance_term(term):
            return True
        pieces = [p for p in term.split("的") if p]
        return bool(pieces) and all(p in _PERSON_WORDS or appearance_term(p) for p in pieces)

    def plain_clause(clause):
        clause = clause.strip()
        for location in places:
            for prefix in ("位于" + location, "在" + location, location):
                if clause.startswith(prefix):
                    if place != location:
                        return False, False, True
                    rest = clause[len(prefix):].lstrip("的 ")
                    return (body_term(rest), True, True) if rest else (True, False, True)
            suffix = "在" + location
            if clause.endswith(suffix):
                return (body_term(clause[:-len(suffix)]), True, True) if place == location else (False, False, True)
        return body_term(clause), True, False

    def held_clause(tail):
        tail = tail.strip().rstrip("。")
        if tail in held:
            return True
        for prefix in ("一支", "那支", "这支", "一个", "一件", "一张", "一本", "那本", "这本"):
            if tail.startswith(prefix):
                tail = tail[len(prefix):]
                break
        if tail in held:
            return True
        for suffix in ("的那个人", "的这个人", "那个人", "这个人"):
            if tail.endswith(suffix):
                return tail[:-len(suffix)].strip("的 ") in held
        items = [p.strip() for p in re.split(r"[、和]", tail)]
        return bool(items) and all(p and p in held for p in items)

    clauses = [part.strip() for part in re.split(r"[，,；;（）()]", text.rstrip("。")) if part.strip()]
    grounded = False
    structured = len(clauses) > 1
    for clause in clauses:
        marker = re.search(_HAND_MARK, clause)
        if marker:
            prefix = clause[:marker.start()].strip("的 ")
            if prefix:
                ok, person, _ = plain_clause(prefix)
                if not ok:
                    return 0
                grounded |= person
            if not held_clause(clause[marker.end():]):
                return 0
            grounded = structured = True
        else:
            ok, person, physical = plain_clause(clause)
            if not ok:
                # Keep established fuzzy known-name matching only for a plain reference.
                return _name_score(ent, normalize(text)) if known and len(clauses) == 1 and not physical else 0
            grounded |= person
            structured |= physical
    return (4 if structured else 1) if grounded else 0


def visible_person_candidates(world: World, viewer: str, ref: str) -> list[str]:
    scored = [(eid, visible_person_score(world, viewer, eid, ref))
              for eid in visible(world, viewer) if world.kind_of(eid) == "person"]
    best = max((score for _, score in scored), default=0)
    return sorted(eid for eid, score in scored if best and score == best)


def _score(world: World, viewer: str, eid: str, ref: str) -> int:
    ent = world.entities[eid]
    if ent.kind == "person":
        return visible_person_score(world, viewer, eid, ref)
    from .render import effective_prose
    normalized = normalize(ref)
    named = _name_score(ent, normalized)
    if named:
        return named
    prose = effective_prose(world, eid)
    if len(normalized) >= 2 and normalized in prose and (
            ent.kind != "place" or normalized == prose):
        return 1
    return 0


def resolve(world: World, actor: str, ref: str) -> Resolution:
    """把一个指称解析成实体，只允许用该角色此刻能看见或已知的东西。"""
    from .render import describe
    seen = visible(world, actor)
    object_display = any(world.kind_of(e) != "person" and ref.strip() == describe(world, e, actor)
                         for e in seen)
    pieces = [p.strip() for p in re.split(r"[，,；;（）()]", ref) if p.strip()]
    person_intent = not object_display and (
        any(word in ref for word in ("那个人", "这个人"))
        or re.search(r"(?:手里|手上|手中)(?:拿着|握着|攥着|持着|持有|拿|握|有)", ref)
        or (len(pieces) > 1 and any(visible_person_score(world, actor, e, pieces[0]) >= 4
                                   for e in seen if world.kind_of(e) == "person")))
    # An invalid person description must not silently turn into a place/object
    # merely because one of its words happens to name such an entity.
    scored = [(e, _score(world, actor, e, ref)) for e in seen
              if not person_intent or world.kind_of(e) == "person"]
    cands = [e for e, score in scored if score > 0]
    best = max((score for _e, score in scored), default=0)
    known = known_but_unseen(world, actor, ref)
    if best < 2 and known:
        return Resolution(False, reason=f"{ref}你现在看不见",
                          hints=[f"你知道它，但它不在眼前：{known[0]}"])
    if best:
        in_hand = "手里" in ref or "手上" in ref
        top = [e for e, score in scored if score == best]
        if in_hand:
            held = [e for e in top if world.container(e) == actor]
            top = held or top
        cands = sorted(top)
    if not cands:
        known = known_but_unseen(world, actor, ref)
        if known:
            return Resolution(False, reason=f"{ref}你现在看不见",
                              hints=[f"你知道它，但它不在眼前：{known[0]}"])
        from .render import describe
        here = [describe(world, e, actor) for e in visible(world, actor)]
        return Resolution(
            False,
            reason=f"这里没有一样东西叫「{ref}」",
            hints=["眼前能看见：" + ("、".join(here) if here else "什么都没有")],
        )
    if len(cands) > 1:
        from .render import describe, refer
        if any(world.kind_of(e) == "person" for e in cands):
            return Resolution(False, reason=f"「{ref}」对应不止一个在场的人，不能确定你指谁",
                              hints=["请用更明确的可见外貌或位置区分："
                                     + "；".join(describe(world, e, actor) for e in cands)])
        return Resolution(False, reason=f"「{ref}」对应不止一样东西，不能确定你指哪一样",
                          hints=["请用眼前物件或地点的完整名称区分："
                                 + "；".join(describe(world, e, actor) for e in cands)])
    return Resolution(True, eid=cands[0])


def resolve_place(world: World, actor: str, ref: str) -> Resolution:
    """Resolve a destination; a door reference is not a destination inside it."""
    here = world.place_of(actor)
    if here is None:
        return Resolution(False, reason="你现在没有可确定的所在地点")
    current = world.entities[here]
    parent = world.container(here)
    text = normalize(ref)
    outside = ("外", "外面", "外边", "门外", "的门外", "外侧")
    places = [p for p in visible(world, actor) if world.kind_of(p) == "place"]
    exact_place = any(text in (world.entities[p].name, p, *world.entities[p].aliases) for p in places)
    anchors = [p for p in places if any(
        text == name + suffix for name in (world.entities[p].name, p, *world.entities[p].aliases)
        for suffix in outside)] if not exact_place else []
    if not exact_place and text in ("外面", "外边", "门外", "出去"):
        anchors = [here]
    if len(anchors) > 1:
        return Resolution(False, reason="这个外侧指称对应不止一个地点",
                          hints=["请用可见地点的完整名字说明你想去哪一处"])
    if anchors:
        destination = world.container(anchors[0])
        if (destination is None or world.kind_of(destination) != "place"
                or not private_access(world, actor, destination)):
            return Resolution(False, reason="这里没有已登记且可到达的外侧地点",
                              hints=["请指明你眼前可见的地点名称，不把一扇门当成另一个地方"])
        res = Resolution(True, eid=destination)
    else:
        res = resolve(world, actor, ref)
    if not res:
        return res
    eid = res.eid
    if world.kind_of(eid) != "place":
        return Resolution(False, reason=f"{world.entities[eid].name}不是一个地方",
                          hints=["能去的地方：" + "、".join(
                              world.entities[p].name for p in visible(world, actor)
                              if world.kind_of(p) == "place")])
    if eid == here:
        door_ref = any(text == name + suffix
                       for name in (current.name, current.id, *current.aliases)
                       for suffix in ("门", "的门"))
        if door_ref:
            hint = (f"先用 open 打开{current.name}的门，再用 move 前往{world.entities[parent].name}"
                    if parent in world.entities and world.kind_of(parent) == "place"
                    else "门不是一个新地点；可以用 open 开门或 knock 敲门")
            return Resolution(False, reason=f"你指的是{current.name}的门，不是另一个地点", hints=[hint])
        return Resolution(False, reason=f"你已经在{current.name}里了")
    inner = inner_place(world, here, eid)
    if inner is None:
        return Resolution(False, reason=f"从{current.name}走不到{world.entities[eid].name}",
                          hints=["能去的地方：" + "、".join(
                              world.entities[p].name for p in visible(world, actor)
                              if world.kind_of(p) == "place")])
    if world.get(inner, "door") == "closed" or world.get(inner, "locked"):
        name = world.entities[inner].name
        if inner == here:
            if world.get(inner, "egress_blocked"):
                hint = f"{name}内侧也被封住；可以用 knock 敲门，让另一侧的人听见"
            else:
                hint = f"你在{name}内侧；先用 open 打开这扇门，再 move 到{world.entities[eid].name}"
        else:
            hint = (f"{name}从外侧锁着；需要先设法 unlock，或用 knock 敲门"
                    if world.get(inner, "locked") else f"先用 open 打开{name}的门，再 move 进去")
        return Resolution(False, reason=f"{name}的门是关着的" if world.get(inner, "door") == "closed"
                          else f"{name}从外侧锁着", hints=[hint])
    return res
