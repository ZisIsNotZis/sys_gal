"""One finite portion, voluntarily used up; packaging leftovers are unmodelled."""
from __future__ import annotations

from engine.render import refer, register_state_renderer
from engine.resolve import in_sight, private_access
from engine.rules import Ctx, Rule, register


def portion_state(state: dict, *, enabled: bool = True) -> bool:
    """Exact resource schema: no documents, tools, batches or container contents."""
    expected = {"portable", "consumable"} if enabled else {"portable"}
    if "private_to" in state:
        if not isinstance(state["private_to"], str) or not state["private_to"]:
            return False
        expected.add("private_to")
    return (set(state) == expected and state.get("portable") is True
            and (not enabled or state.get("consumable") is True))


register_state_renderer("consumable", lambda v: "可直接食用，无需再准备；可一次用尽的单份食饮" if v is True else "")


def _when(ctx: Ctx) -> str | None:
    w = ctx.world
    if set(ctx.args) != {"target"}:
        return "只选择本人手中的一份食饮；不能指定份数、对象或结果"
    if w.kind_of(ctx.target) != "object" or not portion_state(w.state.get(ctx.target, {})):
        return "这不是已明确登记、可整份用尽的单份食饮资源"
    if w.container(ctx.target) != ctx.actor:
        return "这份食饮不在你本人手中，不能替别人食用或隔着容器使用"
    if (not private_access(w, ctx.actor, ctx.target) or not in_sight(w, ctx.actor, ctx.target)
            or w.children(ctx.target)):
        return "不能用尽不可见的私物或包含其他物品的资源"
    return None


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, f"你用尽了{refer(w, ctx.actor, ctx.target)}这一份食饮内容。")]
    for person in w.entities:
        if (person != ctx.actor and w.kind_of(person) == "person"
                and in_sight(w, person, ctx.actor) and in_sight(w, person, ctx.target)
                and private_access(w, person, ctx.target)):
            out.append((person, f"{refer(w, person, ctx.actor)}用尽了{refer(w, person, ctx.target)}这一份食饮内容。"))
    return out


register(Rule("consume", ("s2_borrow_note", "s7_campus_12d"), _when,
              lambda ctx: [{"op": "destroy", "e": ctx.target}], _render,
              cost=2, label="用尽单份食饮",
              doc="自愿吃喝完本人直接持有、明确标记可消费的一整份食饮；用尽后不能再交付或使用。"
                  "只抽象这一份内容，不模拟包装余物，不改变饥饿、情绪或关系，不支持分份或烹饪。"))
