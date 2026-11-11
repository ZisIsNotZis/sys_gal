"""私人立场是有来源的主观记录，不是世界事实或他人的心智。"""

from __future__ import annotations

import json

from engine.rules import Ctx, Rule, register
from engine.surface import JUDGMENT_PREFIX, judgment_record, clock_label


def _source(ctx: Ctx, source: str) -> str | None:
    """Accept exact received text or its entire quoted body, never a paraphrase."""
    for at, text in ctx.world.memory.get(ctx.actor, []):
        if judgment_record(text) or text.startswith("【回想记录】"):
            continue
        stamped = f"{clock_label(at, ctx.world.date)} {text}"
        start, end = text.find("「"), text.rfind("」")
        quote = text[start + 1:end] if 0 <= start < end else None
        if source in (text, stamped) or (quote is not None and source == quote):
            return stamped
    for _about, text in ctx.world.beliefs.get(ctx.actor, []):
        if source == text:
            return text
    return None


def _when(ctx: Ctx) -> str | None:
    statement = ctx.args.get("statement")
    source = ctx.args.get("source")
    if (not isinstance(statement, str) or not statement.strip()
            or len(statement) > 160 or any(ord(c) < 32 for c in statement)):
        return "只记一句简短的私人立场，最多160字，不写思维过程"
    if not isinstance(source, str) or not source:
        return "请逐字引用你自己的一条感知或本来信念作为依据"
    if _source(ctx, source) is None:
        return "请逐字引用自己收到的一整条原文，或该条「引号内的完整内容」；不能改写或拼接"
    return None


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    record = {"statement": ctx.args["statement"].strip(),
              "source": _source(ctx, ctx.args["source"])}
    return [(ctx.actor, JUDGMENT_PREFIX + json.dumps(record, ensure_ascii=False,
                                                   separators=(",", ":")))]


register(Rule(
    "reflect", ("s2_borrow_note", "s6_parcel_station"), _when,
    lambda ctx: [], _render, cost=0, entity_args=(), label="记下立场",
    doc="可选：依据自己实际感知或本来信念的逐字原文，记一句简短私人立场（可能错）；"
        "只留给自己，不改变事实或任何人的心情，不写思维过程，不必每回合使用",
    params=(("statement", "一句自己的当前立场或对关系的判断，最多160字；不是思维过程", True),
            ("source", "逐字引用本人一条感知原文、其中「引号内完整内容」或原本信念；不可改写拼接，不用事件编号", True)),
))
