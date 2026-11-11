"""有界私人咨询：只查种子给定的精确问答，不读取或推断任意世界真相。

状态契约：private_to与adviser_for绑定同一个人；consult_quota是剩余额度；
adviser_answers是至多32条question/answer/source。source是咨询者已知的实体。
仅剩余额度产生可见片段；绑定与答复表不产生可见片段。白名单内容必须由种子作者审核：本模块无法以语法
判断一段自然语言是否偷写了签字人的名字或恋爱结果，因此不宣称语义防泄漏。
"""

from __future__ import annotations

from engine.render import register_state_renderer
from engine.resolve import private_access
from engine.rules import Ctx, Rule, register


for _key in ("private_to", "adviser_for", "adviser_answers"):
    register_state_renderer(_key, None)


# describe/visible enforce private_access before rendering this private object.
register_state_renderer("consult_quota",
                        lambda value: f"剩余咨询额度：{value}次"
                        if type(value) is int and 0 <= value <= 100 else "")


def _valid_contract(ctx: Ctx) -> bool:
    w = ctx.world
    state = w.state.get(ctx.target, {})
    owner = state.get("private_to")
    bound = state.get("adviser_for")
    quota = state.get("consult_quota")
    rows = state.get("adviser_answers")
    if (w.kind_of(ctx.target) != "object" or not isinstance(owner, str)
            or owner != bound or w.kind_of(owner) != "person"
            or type(quota) is not int or not 0 <= quota <= 100
            or not isinstance(rows, list) or len(rows) > 32):
        return False
    questions = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"question", "answer", "source"}:
            return False
        if not all(isinstance(v, str) and v.strip() for v in row.values()):
            return False
        if (len(row["question"]) > 200 or len(row["answer"]) > 800
                or row["source"] not in w.entities or row["question"] in questions):
            return False
        questions.add(row["question"])
    return True


def _answer(ctx: Ctx) -> dict[str, str] | None:
    return next((row for row in ctx.world.get(ctx.target, "adviser_answers")
                 if row["question"] == ctx.args["question"]), None)


def _when(ctx: Ctx) -> str | None:
    if set(ctx.args) != {"target", "question"}:
        return "咨询只接受对象与问题，不接受临时提供的答案或效果"
    question = ctx.args.get("question")
    if (not isinstance(question, str) or not question.strip() or len(question) > 200
            or any(ord(c) < 32 for c in question)):
        return "请提出一个不含换行的简短问题"
    if not _valid_contract(ctx):
        return "这个对象没有可用的有限咨询约定"
    w = ctx.world
    if (w.get(ctx.target, "adviser_for") != ctx.actor
            or w.get(ctx.target, "private_to") != ctx.actor):
        return "这不是与你约定的私人咨询"
    if ctx.target not in w.knowledge.get(ctx.actor, []):
        return "你还不知道这个咨询对象，不能靠猜测请求答复"
    row = _answer(ctx)
    if row is None:
        return "这个问题不在约定的答复范围内；不知道，不补充解释，本次不扣额度"
    if (row["source"] not in w.knowledge.get(ctx.actor, [])
            or not private_access(w, ctx.actor, row["source"])):
        return "你尚无这条答复所需的已知依据，本次不扣额度"
    if w.get(ctx.target, "consult_quota") <= 0:
        return "约定的咨询额度已经用完"
    return None


def _atoms(ctx: Ctx) -> list[dict]:
    return [{"op": "set", "e": ctx.target, "k": "consult_quota",
             "v": ctx.world.get(ctx.target, "consult_quota") - 1}]


def _render(ctx: Ctx) -> list[tuple[str, str]]:
    row = _answer(ctx)
    return [(ctx.actor, "私人咨询答复：「" + row["answer"] + "」。这只回答约定的问题。")]


register(Rule(
    "consult", ("s7_campus_12d", "s6_parcel_station"), _when, _atoms, _render,
    cost=0, entity_args=("target",), label="有限咨询",
    doc="向已知且只与你绑定的咨询对象提出一个问题；只答约定范围内的精确问题，"
        "需要已知依据并消耗有限额度，答复只给你；未知问题不扣额度，不判断人的内心",
    params=(("question", "按约定提出一个精确问题；不接受临时答案、解释或世界效果", True),),
))
