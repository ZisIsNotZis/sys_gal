"""Prepare one existing portion with a declared local utility; no new food."""
from __future__ import annotations

from engine.render import refer, register_state_renderer
from engine.resolve import in_sight, private_access
from engine.rules import Ctx, Rule, register


METHODS = {"hot_water": "热水冲调"}


def raw_portion_state(state: dict) -> bool:
    expected = {"portable", "preparation"}
    if "private_to" in state:
        if not isinstance(state["private_to"], str) or not state["private_to"]:
            return False
        expected.add("private_to")
    return (set(state) == expected and state.get("portable") is True
            and isinstance(state.get("preparation"), str)
            and state["preparation"] in METHODS)


def utility_state(state: dict) -> bool:
    expected = {"portable", "prepares"}
    if "private_to" in state:
        if not isinstance(state["private_to"], str) or not state["private_to"]:
            return False
        expected.add("private_to")
    return (set(state) == expected and state.get("portable") is False
            and isinstance(state.get("prepares"), str)
            and state["prepares"] in METHODS)


register_state_renderer("preparation", lambda value: (
    f"单份食材，须用{METHODS[value]}设备准备后才能食用" if isinstance(value, str) and value in METHODS else ""))
register_state_renderer("prepares", lambda value: (
    f"可供{METHODS[value]}的固定设备，供水供电可用" if isinstance(value, str) and value in METHODS else ""))


def _when(ctx: Ctx) -> str | None:
    w = ctx.world
    if set(ctx.args) != {"target", "with"}:
        return "选择一份本人手持食材与一台同处可用设备；不能指定份数、收受者或完成结果"
    equipment = ctx.args["with"]
    if w.kind_of(ctx.target) != "object" or not raw_portion_state(w.state[ctx.target]):
        return "这不是明确登记、尚待准备的单份食材；已准备的一份不能重复准备"
    if (w.container(ctx.target) != ctx.actor or w.children(ctx.target)
            or not private_access(w, ctx.actor, ctx.target) or not in_sight(w, ctx.actor, ctx.target)):
        return "食材须由你直接持有且可见，不能使用别人手中或容器里的食材"
    if (w.kind_of(equipment) != "object" or not utility_state(w.state[equipment])
            or w.children(equipment) or w.kind_of(w.container(equipment)) != "place"):
        return "这不是明确登记、供水供电可用的固定准备设备"
    if (not private_access(w, ctx.actor, equipment) or not in_sight(w, ctx.actor, equipment)
            or w.place_of(equipment) != w.place_of(ctx.actor)):
        return "设备须可见且与你同处；先实际走近再使用"
    if w.get(equipment, "prepares") != w.get(ctx.target, "preparation"):
        return "设备的准备方式与这份食材不匹配"
    return None


def _atoms(ctx: Ctx) -> list[dict]:
    return [{"op": "unset", "e": ctx.target, "k": "preparation"},
            {"op": "set", "e": ctx.target, "k": "consumable", "v": True}]


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你用{refer(w, ctx.actor, ctx.args['with'])}准备好了{refer(w, ctx.actor, ctx.target)}这一份食饮，仍在你手中。")]
    for person in w.entities:
        if (person != ctx.actor and w.kind_of(person) == "person"
                and w.place_of(person) == w.place_of(ctx.actor)
                and in_sight(w, person, ctx.actor) and in_sight(w, person, ctx.target)
                and in_sight(w, person, ctx.args['with'])):
            out.append((person, f"{refer(w, person, ctx.actor)}用{refer(w, person, ctx.args['with'])}准备好了{refer(w, person, ctx.target)}这一份食饮。"))
    return out


register(Rule(
    "prepare", ("s2_borrow_note", "s7_campus_12d"), _when, _atoms, _render,
    cost=5, entity_args=("target", "with"), label="准备单份食饮",
    doc="花五分钟，以同处已登记、供水供电可用的固定设备准备本人直接手持的一份匹配食材；"
        "完成后该份才可consume，仍由本人持有，交付须另用give。食材数量不增加，不模拟持续保温、包装余物、饱腹或感情变化。",
    params=(("with", "选择与你同处、准备方式匹配的固定设备", True),),
))
