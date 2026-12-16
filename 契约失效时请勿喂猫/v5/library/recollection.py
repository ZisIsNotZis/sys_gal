"""有界的私人回想：返回旧经历，不能制造现在的事实或新见证。"""

from __future__ import annotations

from engine.rules import Ctx, Rule, register
from engine.surface import clock_label, judgment_record

RECOLLECTION_PREFIX = "【回想记录】"
MAX_MATCHES = 8


def _when(ctx: Ctx) -> str | None:
    query = ctx.args.get("query")
    if (not isinstance(query, str) or not query.strip() or len(query) > 80
            or any(ord(c) < 32 for c in query)):
        return "用一个非空的短词回想，最多80字，不含换行"
    return None


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    w = ctx.world
    query = ctx.args["query"].strip()
    matches = []
    # Mirror the actor's own opening in surface.glance, never a bystander's.
    person = w.entities[ctx.actor]
    opening = person.identity or person.prose
    if opening and query in opening:
        date = f"（{w.date}，相对日期按该日理解）" if w.date else ""
        matches.append(f"开局经历与当时处境{date}：{opening}")
    for _about, text in w.beliefs.get(ctx.actor, []):
        if query in text:
            matches.append(f"开局原本相信（未记录形成时间）：{text}")
    for at, text in w.memory.get(ctx.actor, []):
        # A recollection is a view of an old experience, not a fresh experience.
        # Subjective judgments have their own view and are not factual sources.
        if text.startswith(RECOLLECTION_PREFIX) or judgment_record(text):
            continue
        if query in text:
            matches.append(f"{clock_label(at, w.date)} 当时感知：{text}")
    header = (RECOLLECTION_PREFIX + "以下只是你的开局背景、当时感知或原本信念，可能不准确，"
              "不代表现在的事实；这里只返回原文，不补全缺失。")
    if not matches:
        text = header + "\n没有匹配的开局背景、既有感知或原本信念。"
    else:
        text = header + f"\n最新至多{MAX_MATCHES}条：\n" + "\n".join(matches[-MAX_MATCHES:])
    return [(ctx.actor, text)]


register(Rule(
    "recall", ("s2_borrow_note", "s6_parcel_station"), _when,
    lambda ctx: [], _render, cost=0, entity_args=(), label="回想旧事",
    doc="按字面短词回想自己的开局背景、过去感知或原本信念的原文，最多8条；"
        "只自己知道，旧记忆可能错，不代表现在事实；不检索别人、旧回想回执或私人判断",
    params=(("query", "记忆中要找的短词，按原文匹配；不知道的不会补全", True),),
))
