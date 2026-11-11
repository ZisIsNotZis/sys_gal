"""感知渲染：把状态投影成角色能看见的文字。

规则：渲染里只有物理（字、墨、声音、动作），没有作者、时间戳、读者、因果。
每个状态键都必须在 `STATE_RENDERERS` 里登记；登记为 `None` 表示这个键不产生可见文字
（它是物性，改变的是"能做什么"，不是"看见什么"）。
"""

from __future__ import annotations

from typing import Any, Callable

from .core import World

#: 状态键 → （一眼看到的, 细看才看到的）。None = 不可见但改变可做的动作。
STATE_RENDERERS: dict[str, tuple[Callable[[Any], str] | None, Callable[[Any], str] | None]] = {}


def register_state_renderer(key: str, glance: Callable[[Any], str] | None,
                            detail: Callable[[Any], str] | None = None) -> None:
    """一眼与细看可以不同：字看得见"上面有字"，读进去才看见内容。"""
    if key in STATE_RENDERERS:
        raise ValueError(f"状态键重复登记：{key}")
    STATE_RENDERERS[key] = (glance, detail if detail is not None else glance)


# A replayable presentation overlay is optional and is not itself a visible fragment.
register_state_renderer("presentation_prose", None)


def effective_prose(world: World, eid: str) -> str:
    override = world.get(eid, "presentation_prose")
    return override if isinstance(override, str) else world.entities[eid].prose


def visible_fragments(world: World, eid: str, detail: bool = False) -> list[str]:
    out: list[str] = []
    for key in sorted(world.state.get(eid, {})):
        pair = STATE_RENDERERS.get(key)
        if pair is None:
            continue
        fn = pair[1] if detail else pair[0]
        if fn is None:
            continue
        text = fn(world.state[eid][key])
        if text:
            out.append(text)
    return out


def refer(world: World, viewer: str, eid: str) -> str:
    """说到某个人时能怎么称呼他：知道名字才用名字，否则只能说"那个人"。"""
    ent = world.entities[eid]
    from .resolve import private_access
    if not private_access(world, viewer, eid):
        return "某样东西"
    if eid == viewer or ent.kind != "person" or eid in world.knowledge.get(viewer, []):
        return ent.name
    from .resolve import claimed_name_label, heard_name_claims
    claims = heard_name_claims(world, viewer, eid)
    if claims:
        return claimed_name_label(claims[-1])
    return "那个人"


def observed_person_place(world: World, eid: str, viewer: str) -> str | None:
    from .resolve import in_sight
    place = world.place_of(eid)
    if (world.kind_of(eid) == "person" and in_sight(world, viewer, eid)
            and place is not None and in_sight(world, viewer, place)):
        return world.entities[place].name
    return None


def observed_person_hands(world: World, eid: str, viewer: str) -> list[str]:
    from .resolve import in_sight
    if world.kind_of(eid) != "person" or not in_sight(world, viewer, eid):
        return []
    return [refer(world, viewer, child) for child in world.children(eid)
            if world.kind_of(child) == "object" and in_sight(world, viewer, child)]


def visible_contents(world: World, eid: str, viewer: str | None) -> str:
    """One-level visible labels only; absence of visible items is not empty truth."""
    from .resolve import in_sight, private_access
    if (viewer is None or world.kind_of(eid) != "object"
            or not private_access(world, viewer, eid) or not in_sight(world, viewer, eid)
            or world.get(eid, "closed") is True):
        return ""
    surface = world.get(eid, "surface") is True
    if not surface and world.get(eid, "closed") is not False:
        return ""
    labels = [refer(world, viewer, child) for child in world.children(eid)
              if private_access(world, viewer, child) and in_sight(world, viewer, child)]
    prefix = "表面" if surface else "里面"
    return prefix + "此刻可见物品：" + ("、".join(labels) if labels else "未见物品")


def describe(world: World, eid: str, viewer: str | None = None,
             detail: bool = False) -> str:
    """一个东西被感知到的样子：作者写的散文 + 当前状态的可见片段。"""
    ent = world.entities[eid]
    if viewer is not None:
        from .resolve import private_access
        if not private_access(world, viewer, eid):
            return "某样东西"
    label = refer(world, viewer, eid) if viewer else ent.name
    if viewer is not None and ent.kind == "person":
        from .resolve import in_sight
        if not in_sight(world, viewer, eid):
            # A known name is not a current position report, nor permission to
            # inspect an unseen person's descriptive state.
            return label
    prose = effective_prose(world, eid)
    parts = [prose] if prose else []
    parts += visible_fragments(world, eid, detail)
    if detail:
        contents = visible_contents(world, eid, viewer)
        if contents:
            parts.append(contents)
    if (viewer is not None and ent.kind == "place" and world.place_of(viewer) == eid
            and world.get(eid, "door") == "closed"):
        parts.append("门内侧有开门机构，可用 open 尝试；是否另有封堵须实际试门确认")
    if viewer is not None and ent.kind == "person":
        place = observed_person_place(world, eid, viewer)
        if place is not None:
            parts.append(f"在{place}")
        held = observed_person_hands(world, eid, viewer)
        if held:
            parts.append("手里拿着" + "、".join(held))
    if viewer is not None and ent.kind == "object":
        # Containment is visible positioning, not a claim of legal ownership.
        from .resolve import in_sight
        holder = world.container(eid)
        if holder and in_sight(world, viewer, eid) and in_sight(world, viewer, holder):
            if world.kind_of(holder) == "person":
                who = "你" if holder == viewer else refer(world, viewer, holder)
                parts.append(f"在{who}手里")
            elif world.kind_of(holder) == "object":
                suffix = "上" if world.get(holder, "surface") is True else "里"
                parts.append(f"在{world.entities[holder].name}{suffix}")
            elif world.kind_of(holder) == "place":
                parts.append(f"在{world.entities[holder].name}")
        if world.get(eid, "portable") is False and in_sight(world, viewer, eid):
            parts.append("固定着，不能拿走")
    return f"{label}（{'；'.join(parts)}）" if parts else label


def pairing_report(seed_state_keys: set[str]) -> list[str]:
    """lint 用：种子用到的每个状态键都必须登记过渲染。"""
    missing = sorted(k for k in seed_state_keys if k not in STATE_RENDERERS)
    return [f"状态键没有渲染：{k}" for k in missing]
