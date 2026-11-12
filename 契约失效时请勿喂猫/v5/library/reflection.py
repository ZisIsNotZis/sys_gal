"""私人立场是有来源的主观记录，不是世界事实或他人的心智。"""

from __future__ import annotations

import json

from engine.rules import Ctx, Rule, register
from engine.surface import JUDGMENT_PREFIX, clock_label


def _sources(ctx: Ctx, source: str) -> list[str]:
    """Resolve exact quotes to full own evidence, never merge distinct originals.

    Whole originals/quotes keep the existing permissive lookup. New fragments
    must identify one full original; unidentified speakers cannot be merged.
    """
    originals: dict[tuple[str, int | None, str], tuple[str, str | None]] = {}
    for at, text in ctx.world.memory.get(ctx.actor, []):
        if text.startswith((JUDGMENT_PREFIX, "【回想记录】")):
            continue
        stamped = f"{clock_label(at, ctx.world.date)} {text}"
        start, end = text.find("「"), text.rfind("」")
        quote = text[start + 1:end] if 0 <= start < end else None
        originals.setdefault(("perception", at, text), (stamped, quote))
    for _about, text in ctx.world.beliefs.get(ctx.actor, []):
        if not text.startswith((JUDGMENT_PREFIX, "【回想记录】")):
            originals.setdefault(("belief", None, text), (text, None))
    # Identity is the actor's supplied opening background, not current truth.
    # It is immutable entity data preserved by checkpoints, never another body’s
    # identity or a retrospective scan of the configured seed.
    identity = ctx.world.entities[ctx.actor].identity
    if identity:
        date = f"（{ctx.world.date}）" if ctx.world.date else ""
        canonical = f"【开局背景{date}】{identity}"
        originals.setdefault(("opening", None, identity), (canonical, None))
    forms = [source]
    if source.startswith("「") and source.endswith("」"):
        forms.append(source[1:-1])
    for form in forms:
        # Whole-source paths were already legal, including repeated dialogue.
        exact = [canonical for (kind, _at, text), (canonical, _quote) in originals.items()
                 if kind == "perception" and form in (text, canonical)]
        if exact:
            return [exact[-1]]
        for (kind, _at, text), (canonical, _quote) in originals.items():
            if kind in ("belief", "opening") and form in (text, canonical):
                return [canonical]
        whole_quote = [canonical for canonical, quote in originals.values()
                       if quote is not None and form == quote]
        if whole_quote:
            return [whole_quote[-1]]
    matches = {}
    for (kind, at, text), (canonical, _quote) in originals.items():
        if any(len(form.strip()) >= 8 and form in text for form in forms):
            # Preserve time for anonymous voices: their identical labels do not
            # prove they are the same speaker. Never infer their hidden names.
            preamble = text.split("「", 1)[0]
            unverified = "那个人" in preamble or "自称" in preamble
            key = (kind, text, at if unverified else None)
            matches[key] = canonical
    return list(matches.values())


def _source(ctx: Ctx, source: str) -> str | None:
    matches = _sources(ctx, source)
    return matches[0] if len(matches) == 1 else None


def _when(ctx: Ctx) -> str | None:
    statement = ctx.args.get("statement")
    source = ctx.args.get("source")
    if (not isinstance(statement, str) or not statement.strip()
            or len(statement) > 160 or any(ord(c) < 32 for c in statement)):
        return "只记一句简短的私人立场，最多160字，不写思维过程"
    if not isinstance(source, str) or not source:
        return "请逐字引用你自己的一条感知、本来信念或开局背景作为依据"
    matches = _sources(ctx, source)
    if len(matches) > 1:
        return "这段引文对应多条本人已有原文，请引用一条完整原文以区分来源"
    if not matches:
        return "请逐字引用本人原文、完整引文，或至少8字且唯一对应原文的连续片段；不能改写或拼接"
    return None


def _hints(ctx: Ctx) -> list[str]:
    source = ctx.args.get("source")
    if not isinstance(source, str) or not source:
        return []
    matches = _sources(ctx, source)
    return ["可逐字引用本人已有原文：" + text for text in matches[:3]] if len(matches) > 1 else []


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    record = {"statement": ctx.args["statement"].strip(),
              "source": _source(ctx, ctx.args["source"])}
    return [(ctx.actor, JUDGMENT_PREFIX + json.dumps(record, ensure_ascii=False,
                                                   separators=(",", ":")))]


register(Rule(
    "reflect", ("s2_borrow_note", "s6_parcel_station"), _when,
    lambda ctx: [], _render, cost=0, entity_args=(), label="记下立场", hints=_hints,
    doc="可选：依据自己实际感知、本来信念或开局背景的逐字原文，记一句简短私人立场（可能错）；"
        "只留给自己，不改变事实或任何人的心情，不写思维过程，不必每回合使用",
    params=(("statement", "一句自己的当前立场或对关系的判断，最多160字；不是思维过程", True),
            ("source", "逐字引用本人感知原文、完整引文、原本信念或开局背景（不代表当前事实），或至少8字且唯一对应完整原文的连续片段；不可改写拼接，不用事件编号", True)),
))
