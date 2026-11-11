"""Voluntary stage exit and return, with no home, sleep or relationship effects."""
from __future__ import annotations

import copy

from engine.render import refer, register_state_renderer
from engine.resolve import in_sight
from engine.rules import Ctx, Rule, register

ROUTES_FLAG = "scene_return_routes"
STORIES = ("s6_parcel_station", "s7_campus_12d")

register_state_renderer("scene_boundary", lambda v: "可自主离开当前场景的出口" if v is True else "")
register_state_renderer("offstage_place", None)
register_state_renderer("offstage_for", None)


def _outside(ctx: Ctx) -> str | None:
    w = ctx.world
    eid = w.get(ctx.actor, "offstage_place")
    if (not isinstance(eid, str) or w.kind_of(eid) != "place"
            or w.container(eid) is not None or w.get(eid, "private_to") != ctx.actor
            or w.get(eid, "offstage_for") != ctx.actor):
        return None
    return eid


def _blocked(w, place: str) -> bool:
    return any(w.get(p, "door") == "closed" or w.get(p, "closed")
               or w.get(p, "locked") or w.get(p, "egress_blocked")
               for p in [place, *w.ancestors(place)])


def _boundary(w, eid) -> bool:
    return (isinstance(eid, str) and w.kind_of(eid) == "place"
            and w.get(eid, "scene_boundary") is True
            and all("private_to" not in w.state.get(p, {}) for p in [eid, *w.ancestors(eid)]))


def _routes(ctx: Ctx) -> dict | None:
    value = ctx.world.flags.get(ROUTES_FLAG, {})
    return value if isinstance(value, dict) else None


def _leave_when(ctx: Ctx) -> str | None:
    if ctx.args:
        return "离场不接受目的地或其他参数；先正常走到已登记的公共出口"
    w = ctx.world
    source = w.container(ctx.actor)
    if not _boundary(w, source):
        return "你还没有站在已登记的公共出口；先按正常路线走到出口"
    if _blocked(w, source):
        return "出口通行受阻，不能绕过门锁离场"
    outside = _outside(ctx)
    if outside is None:
        return "尚未登记有效的本人场景外位置，不能离场"
    if _blocked(w, outside):
        return "本人登记的场景外位置通行受阻，不能离场"
    routes = _routes(ctx)
    if routes is None or ctx.actor in routes:
        return "已有未完成或无效的离场记录，不能另造返回路线"
    return None


def _leave_atoms(ctx: Ctx) -> list[dict]:
    routes = dict(_routes(ctx))
    outside = _outside(ctx)
    routes[ctx.actor] = {"origin": ctx.world.container(ctx.actor), "outside": outside}
    return [{"op": "flag", "k": ROUTES_FLAG, "v": routes},
            {"op": "move", "e": ctx.actor, "to": outside}]


def _return_when(ctx: Ctx) -> str | None:
    if ctx.args:
        return "返场不接受目的地或其他参数；只能回到实际退出的原出口"
    outside = _outside(ctx)
    if outside is None or ctx.world.container(ctx.actor) != outside:
        return "你不在本人登记的场景外位置，不能返场"
    routes = _routes(ctx)
    route = routes.get(ctx.actor) if routes is not None else None
    if (not isinstance(route, dict) or set(route) != {"origin", "outside"}
            or route["outside"] != outside or not _boundary(ctx.world, route["origin"])):
        return "没有有效的实际离场记录，不能猜测返场地点"
    if _blocked(ctx.world, route["origin"]) or _blocked(ctx.world, outside):
        return "原出口通行受阻，暂时不能返场"
    return None


def _return_atoms(ctx: Ctx) -> list[dict]:
    routes = dict(_routes(ctx))
    origin = routes.pop(ctx.actor)["origin"]
    return [{"op": "move", "e": ctx.actor, "to": origin},
            {"op": "flag", "k": ROUTES_FLAG, "v": routes}]


def _leave_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    out = [(ctx.actor, "你离开了当前场景；这不表示已经到家、睡着或休息。返场只回刚才的出口，需要时由你自己选择。")]
    for person in w.entities:
        if person != ctx.actor and w.kind_of(person) == "person" and in_sight(w, person, ctx.actor):
            out.append((person, f"{refer(w, person, ctx.actor)}离开了，走出了你的视野。"))
    return out


def _return_render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    origin = _routes(ctx)[ctx.actor]["origin"]
    after = copy.copy(w)
    after.parent = dict(w.parent)
    after.parent[ctx.actor] = origin
    out = [(ctx.actor, f"你回到了{w.entities[origin].name}；进入其他地方仍需正常走过去。")]
    for person in w.entities:
        if person != ctx.actor and w.kind_of(person) == "person" and in_sight(after, person, ctx.actor):
            out.append((person, f"{refer(after, person, ctx.actor)}来到{w.entities[origin].name}，进入你的视野。"))
    return out


register(Rule("leave_scene", STORIES, _leave_when, _leave_atoms, _leave_render,
              cost=2, entity_args=(), label="自主离场",
              doc="只有已经走到标明出口的公共地点才能离开当前舞台；不等于回家、睡觉或等待。不接受参数，携物保留，之后可自主返场。"))
register(Rule("reenter_scene", STORIES, _return_when, _return_atoms, _return_render,
              cost=2, entity_args=(), label="自主返场",
              doc="本人实际离场后可自主回到原出口，不能指定房间；随后按正常路线通行。不接受参数，不自动发生。"))
