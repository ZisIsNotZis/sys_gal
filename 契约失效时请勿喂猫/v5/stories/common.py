"""故事共用的轨迹视图：一个故事视图，一个上下文审计视图。

两支故事（以及后面的）都从这里出，避免每支故事重写一遍排版。
"""

from __future__ import annotations

import json
from typing import Any

from engine.events import Event, EventLog
from engine.rules import advance_to, drain
from engine.surface import clock_label, render_block

DECIDERS = {"world": "世界", "script": "脚本", "agent": "角色"}


def _audit_messages(messages):
    """Show observable session content; private reasoning stays in checkpoints."""
    return [{k: ("[保留于会话检查点，审计视图不展示私有推理]" if k == "reasoning_content" else v)
             for k, v in message.items()} for message in messages]

VERBS = {"examine": "细看", "read": "读", "touch": "碰了碰", "take": "拿起",
         "place": "放下", "give": "交给", "open": "打开", "knock": "敲了敲",
         "move": "走向", "wait": "等着", "write": "写", "erase": "擦", "prepare": "准备食饮",
         "copy": "复写", "unlock": "开锁", "recognize": "认字", "speak": "说"}




def _turns(run: Any) -> list[dict[str, Any]]:
    return [i for i in run.items if i["kind"] == "turn"]


def transcript(run: Any, title: str) -> str:
    turns = _turns(run)
    by_who = {key: sum(1 for i in turns if i["decided_by"] == key) for key in DECIDERS}
    n_world = sum(1 for i in run.items if i["kind"] == "world")
    names = {e: run.world.entities[e].name for e in run.world.entities}
    lines = [
        f"# {title}",
        "",
        f"- 路径：{run.variant}",
        f"- 事件数：{len(run.log)}，动作数：{len(turns)}",
        "",
        "> **标记**：`[世界]` 排程与制度产生的；`[脚本]` 由剧本指定的动作；"
        "`[角色]` 由模型自己决定的动作。",
        f"> **这里**：{by_who['script']} 个动作为 `[脚本]`，"
        f"{by_who['agent']} 个为 `[角色]`，另有 {n_world} 个 `[世界]` 事件。"
        "脚本动作不代表角色的意愿，只证明这件事物理上做得到。",
        "",
    ]
    for item in run.items:
        stamp = clock_label(item["at"], run.world.date)
        if item["kind"] == "maintenance":
            if item.get('maintenance_type') == 'presence_repair':
                lines.append(f"`[场景能力接入]` **{stamp}** · {item['reason']}")
                lines.append('自主离场与返场能力自此接入；人物位置、持物与旧言行不变，未发生离场、回家、睡眠或等待。\n')
                continue
            if item.get('maintenance_type') == 'affordance_repair':
                resource_extension = any(c['op'] == 'add_preparation_supply' for c in item['changes'])
                label = '生活资源条件扩展' if resource_extension else '物件可供性更正'
                lines.append(f"`[{label}]` **{stamp}** · {item['reason']}")
                for change in item['changes']:
                    name = names.get(change['entity'], change['entity'])
                    detail = ({'add': '新增已登记的固定公共物件',
                               'add_blank_paper': '新增一张有限独立空白单页',
                               'add_copy_pad': '新增固定复写垫（不是复印机）',
                               'add_empty_container': '补全原场景已提名的固定空闭柜，未新增柜中内容',
                               'add_public_excerpt': '补全既有公开印刷原文的固定摘录，人物仍须自行读字',
                               'add_public_fixture': '登记原场景已提名的固定物件，承放能力以配置为准，未新增物品或设备用途',
                               'add_preparation_supply': '新增一份有限待准备食材或可用固定设备；不追认此前的做饭或交付',
                               'surface': '显式标明承放表面，未移动物品',
                               'consumable': '现有单份食饮可自愿用尽；未移动、补货或追认旧消费'}.get(change['op'])
                              or f"书写支持由 {change['before']} 变为 {change['after']}")
                    lines.append(f'> {name}：{detail}。')
                lines.append(('资源条件自此扩展，旧食物承诺不追认，人物仍须自行取用、准备和交付；此处不是角色行动或故事排程。\n'
                              if resource_extension else '自此生效，旧失败不追认；此处不是角色行动或故事排程。\n'))
                continue
            lines.append(f"`[呈现更正]` **{stamp}** · {item['reason']}")
            for change in item["changes"]:
                lines.append(f"> {names.get(change['entity'], change['entity'])}："
                             f"原描述「{change['before']}」更正为「{change['after']}」。")
            lines.append("旧动作、感知和会话原样保留；此处不是角色行动或故事排程。\n")
            continue
        if item["kind"] == "world":
            if not item["perceived"]:
                lines.append(f"`[世界]` **{stamp}** · *（没有人感知到）*")
            else:
                who = "、".join(names.get(w, w) for w, _ in item["perceived"])
                lines.append(f"`[世界]` **{stamp}** · *{item['perceived'][0][1]}*（{who}感到）")
            lines.append("")
            continue
        actor = names.get(item["actor"], item["actor"])
        verb = VERBS.get(item["verb"], item["verb"])
        target = item["target"]
        if item.get("to"):
            target = f"{target} → {item['to']}"
        head = f"`[{DECIDERS[item['decided_by']]}]` **{stamp}** {actor} {verb}"
        if target:
            head += f" {target}"
        if not item["ok"]:
            lines.append(f"{head} —— 没成：{item['reason']}")
            for hint in item["hints"]:
                lines.append(f"  - {hint}")
            lines.append("")
            continue
        lines.append(head)
        for text in item["texts"]:
            lines.append(f"> {text}")
        if item["note"]:
            lines.append(f"（{item['note']}）")
        lines.append("")

    summary = run.summary
    lines += ["## 结局", ""]

    def show(value: Any) -> Any:
        return "是" if value is True else "否" if value is False else value

    lines += [f"- {k}：{show(v)}" for k, v in summary.items() if k != "结局"]
    lines += ["", f"{summary['结局']}。", ""]
    return "\n".join(lines)


def context_view(run: Any) -> str:
    turns = _turns(run)
    by_agent = any(i["decided_by"] == "agent" for i in turns)
    by_script = any(i["decided_by"] == "script" for i in turns)
    if by_agent and not by_script:
        how = ("这一局的动作全部由模型决定（`decided_by: agent`，`context_used: true`）；"
               "下面每个动作前，就是模型当时真正看到的东西，加上它给出的原始工具调用。")
    elif by_script and not by_agent:
        how = ("这一局的演员是脚本，不读这些上下文（`decided_by: script`）；"
               "这一份回答的是「他当时知道什么」。")
    else:
        how = "这一局里脚本与模型的动作都有：`[脚本]` 不读上下文，`[角色]` 读了下面这一份。"
    lines = [f"# {run.title}上下文审计", "",
             "每个动作前，这个角色实际拿到的全部上下文。",
             how, ""]
    for item in _turns(run):
        stamp = clock_label(item.get("started_at", item["at"]), run.world.date)
        actor = run.world.entities[item["actor"]].name
        mark = DECIDERS[item["decided_by"]]
        lines += [f"## `[{mark}]` {stamp} {actor}：{VERBS.get(item['verb'], item['verb'])} "
                  f"{item.get('target','')}", ""]
        if item["decided_by"] == "script":
            lines += [f"这一步由脚本指定（第 {item['step']} 步），不是他读了上文之后的决定。", ""]
        # Earlier artifacts contain an after-action snapshot in `context`.
        # The request's block is authoritative whenever the original is present.
        prompt = item.get("prompt") or {}
        before = prompt.get("block", item["context"])
        lines += ["```", render_block(before), "```", ""]
        request_messages = item.get("request_messages") or prompt.get("request_messages")
        request_tools = item.get("request_tools") or prompt.get("request_tools")
        if request_messages is not None:
            lines += ["### 实际模型请求（含该角色保留的会话）", "", "```json",
                      json.dumps({"messages": _audit_messages(request_messages), "tools": request_tools,
                                  "parameters": prompt.get("provider_parameters", {})},
                                 ensure_ascii=False, indent=2), "```", ""]
        if item.get("raw"):
            lines.append(f"- 模型的工具调用：`{item['raw']}`")
        if item["ok"]:
            for text in item["texts"]:
                lines.append(f"- 结果：{text}")
        else:
            lines.append(f"- 没成：{item['reason']}")
        lines.append("")
    return "\n".join(lines)


def advance_next(world: Any, log: EventLog, effects: dict[str, Any]) -> list[Event]:
    """时间只走到下一个排程点：夜里要按时段插入动作时用它，
    `advance_idle` 会一路走到排程空掉。"""
    when = world.next_due()
    if when is None:
        return []
    advance_to(world, log, when)
    return drain(world, log, effects)


def digest_row(run: Any) -> dict[str, Any]:
    turns = _turns(run)
    decided = "、".join(f"{DECIDERS[k]} {sum(1 for i in turns if i['decided_by'] == k)}"
                        for k in DECIDERS if any(i["decided_by"] == k for i in turns))
    return {
        "decided": decided,
        "turns": len(turns),
        "events": len(run.log),
        "ending": run.summary,
        "world": run.world.digest(),
    }
