"""Explicit voluntary address label, using the existing speech/name-claim path."""
import re
import unicodedata

from engine.rules import Ctx, Rule, register
from .concepts import _speak_when, _self_report_atoms, _speak_render, _speak_hints


def _speech(ctx: Ctx) -> Ctx:
    args = {"text": f"我叫{ctx.args['name']}。"}
    if "to" in ctx.args:
        args["to"] = ctx.args["to"]
    return Ctx(ctx.world, ctx.actor, "speak", args)


def _when(ctx: Ctx) -> str | None:
    name = ctx.args.get("name")
    if (set(ctx.args) - {"name", "to"} or not isinstance(name, str)
            or re.fullmatch(r"[^\s「」“”\"'。，！？；：,.!?;:]{1,32}", name) is None
            or any(unicodedata.category(ch).startswith("C") for ch in name)):
        return "请选择1至32字的一个自报称呼，不含空白、控制符、引号或句子标点；不能附加整段话或身份认证"
    return _speak_when(_speech(ctx))


register(Rule("introduce", ("s2_borrow_note", "s7_campus_12d"), _when,
              lambda ctx: _self_report_atoms(_speech(ctx), dict(_speak_render(_speech(ctx))),
                                              declaration=("name", ctx.args["name"])),
              lambda ctx: _speak_render(_speech(ctx)),
              cost=1, entity_args=("to",), direct_dialogue=True, label="自报称呼",
              hints=_speak_hints,
              doc="自愿报一个自己选择的称呼，实际只说‘我叫{name}。’；不核对真名、不认证身份。"
                  "只有真正听见的人记作自称此名；同名仍可能歧义。可对同处可见的人私下说，省略to则普通音量说。",
              params=(("name", "明确自选的一个称呼，1至32字，不含空白、引号、控制符或句子标点；不是整段话", True),
                      ("to", "可选：向哪个同处且可见的另一个人私下自报；省略则普通音量", False))))
