"""智能体接口：系统提示与工具表。

两样东西都**从库和种子生成**，不许每支故事手写一份：
- 系统提示 = 种子里那句第一人称身份 + 这个世界的常识（只知道自己感知到的）+ 行动方式；
- 工具表 = 库里的动词与它们的参数，一个字也不多。
"""

from __future__ import annotations

import os
from typing import Any

from .core import World
from .rules import REGISTRY
from .surface import block, render_block


def _describe_args(verb: str) -> list[tuple[str, str, bool]]:
    """实体参数 + 额外参数，同名以额外参数为准（它可以声明为可选）。"""
    rule = REGISTRY[verb]
    merged: dict[str, tuple[str, bool]] = {
        name: ("要指称的东西：用你此刻看见或知道的名字", True)
        for name in rule.entity_args
    }
    for name, desc, required in rule.params:
        merged[name] = (desc, required)
    return [(name, desc, required) for name, (desc, required) in merged.items()]


def tool_specs() -> list[dict[str, Any]]:
    """OpenAI function-calling 形状的工具表，全部来自库里登记的动词。"""
    tools: list[dict[str, Any]] = []
    for verb in sorted(REGISTRY):
        rule = REGISTRY[verb]
        props: dict[str, Any] = {}
        required: list[str] = []
        for name, desc, is_required in _describe_args(verb):
            props[name] = {"type": "string", "description": desc}
            if is_required:
                required.append(name)
        tools.append({
            "type": "function",
            "function": {
                "name": verb,
                "description": rule.doc or verb,
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        })
    return tools


EVERYDAY_SPEECH_GUIDANCE = (
    "日常交谈可以用短句、停顿，也可以暂不接话。说眼前想说的事，"
    "不必反复整段交代职责、背景、资料来源和没做的事。"
    "重要事情需要说清时可以展开，按自己的处境决定说什么。"
)


def system_prompt(world: World, actor: str) -> str:
    ent = world.entities[actor]
    here = world.place_of(actor)
    place = world.entities[here].name if here else "某处"
    verbs = "、".join(f"{REGISTRY[v].label or v}（{v}）" for v in sorted(REGISTRY))
    baseline = (
        f"【开局经历与当时处境】{ent.identity or ent.prose}\n"
        "这段背景不是当前持有、已完成动作或后来获知情况的更新；此刻状态以动态感知为准。\n\n"
        f"你现在在{place}。你只知道你看见过、听见过、或者本来就相信的事："
        "纸上的字要读才知道写了什么，别人的东西要拿才知道是什么，"
        "不知道的就是不知道，世界不会替你补。\n\n"
        "身份里的经历和原本信念是开局时的背景，后来亲历的事情可以改变你的看法。"
        "此刻看见的物品位置和动作结果，比别人说打算做什么更能说明事情有没有做成；"
        "刚才已经做成的事不需要当成还没做。过去有疑问时可以回想或重新核对。"
        "按自己的需要行动，不必替所有人安排工作，也不必每次开口；停下、等待或离开都可以。\n\n"
        f"你能做的事只有这些：{verbs}。每次都用一个工具调用，一次一件。"
        "被拒绝时会告诉你为什么、眼前还有什么可用，你可以换个做法。"
        "不要叙述，不要替别人说话，不要长篇写心里的想法。\n\n"
        "工具参数里的名字必须是你能看见或知道的东西（比如「桌上那张纸」）。"
    )

    style = os.environ.get("V5_SPEECH_STYLE", "baseline")
    if style not in ("baseline", "everyday"):
        raise ValueError("V5_SPEECH_STYLE must be baseline or everyday")
    return baseline + ("\n\n" + EVERYDAY_SPEECH_GUIDANCE if style == "everyday" else "")


def turn_message(world: World, actor: str, n_recent: int = 6) -> str:
    return render_block(block(world, actor, n_recent))
