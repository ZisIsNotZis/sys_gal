"""少量外显手势：只记录看见的动作，不替任何人解释情感。"""

from __future__ import annotations

from engine.render import refer
from engine.resolve import in_sight
from engine.rules import Ctx, Rule, register

GESTURES = {
    "微笑": "笑了一下",
    "点头": "点了点头",
    "摇头": "摇了摇头",
    "移开目光": "移开了目光",
    "挥手": "挥了挥手",
    "低头沉默": "低下头，没有说话",
}


def _when(ctx: Ctx) -> str | None:
    if set(ctx.args) - {"kind", "to"}:
        return "只选择一个固定手势和可选的对象，不能添加动作结果或解释"
    kind = ctx.args.get("kind")
    if not isinstance(kind, str) or kind not in GESTURES:
        return "只能选择这些外显动作：" + "、".join(GESTURES)
    to = ctx.args.get("to")
    if to:
        w = ctx.world
        if w.kind_of(to) != "person" or to == ctx.actor:
            return "手势指向的对象必须是另一个人"
        if not in_sight(w, ctx.actor, to):
            return "你看不见对方，不能朝对方做这个手势"
    return None


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    to = ctx.args.get("to")
    action = GESTURES[ctx.args["kind"]]
    own_direction = f"朝{refer(w, ctx.actor, to)}" if to else ""
    own_text = (f"你从{refer(w, ctx.actor, to)}身上移开了目光。"
                if to and ctx.args["kind"] == "移开目光" else f"你{own_direction}{action}。")
    out = [(ctx.actor, own_text)]
    for person in w.entities:
        if person == ctx.actor or w.kind_of(person) != "person" or not in_sight(w, person, ctx.actor):
            continue
        if not to:
            direction = ""
        elif person == to:
            direction = "朝你"
        elif in_sight(w, person, to):
            direction = f"朝{refer(w, person, to)}"
        else:
            direction = "朝某个方向"
        if to and ctx.args["kind"] == "移开目光":
            target_label = "你" if person == to else refer(w, person, to)
            text = (f"{refer(w, person, ctx.actor)}从{target_label}身上移开了目光。"
                    if person == to or in_sight(w, person, to)
                    else f"{refer(w, person, ctx.actor)}移开了目光。")
        else:
            text = f"{refer(w, person, ctx.actor)}{direction}{action}。"
        out.append((person, text))
    return out


register(Rule(
    "gesture", ("s2_borrow_note", "s7_campus_12d", "s6_parcel_station"),
    _when, lambda ctx: [], _render, cost=0, entity_args=("to",), label="做个手势",
    doc="选择一个外显动作：微笑、点头、摇头、移开目光、挥手、低头沉默；"
        "可朝一个可见的人做，所有看见你的人都可能看见，不是私信；只做动作，不解释心理或改变关系",
    params=(("kind", "只填固定动作之一：微笑、点头、摇头、移开目光、挥手、低头沉默", True),
            ("to", "可选：朝哪个可见的另一个人做手势；不保密", False)),
))
