"""《快递站》的物理可达性夹具，不替模型写出关系结论。

脚本中的认错与赔付只是可行路线。关系有没有发展、口供为什么改变，
必须另读模型轨迹；结局只报告包裹、现金和书面记录这些可核对事实。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.core import World
from engine.events import EventLog
from engine.rules import Receipt, advance_to, drain, submit
from engine.seed import load
from engine.surface import block, clock_label
from library import EFFECTS

DEFAULT_SEED = Path(__file__).with_name("seed.yml")
UNTIL = "__until__"
SECOND_MORNING = 1922
THIRD_AFTERNOON = 3901
END = 3960

# 人的说法可以变；初始机器回执没有 accepts，普通书写动作不能改它。
FIRST_DAY = [
    ("parcel_customer", "move", {"target": "快递站"}),
    ("parcel_customer", "speak", {"text": "通知只写到站，谁能给我看取件签名？"}),
    ("new_clerk", "speak", {"text": "我刚才说已经取走，可我没有看见签收。我先查回执。"}),
    ("new_clerk", "read", {"target": "入站回执"}),
    ("delivery_driver", "speak", {"text": "末批有只破了口的长包，我只记得交到柜台，没有看清谁接的。"}),
    ("senior_clerk", "speak", {"to": "沈晓", "text": "昨天说是退件的是我。我没核条码，先别照我的印象替人签字。"}),
    ("parcel_customer", "take", {"target": "柜台签字笔"}),
    ("parcel_customer", "sign", {"target": "查件登记", "text": "周岚：本人未领取，申请核对取件签名。"}),
    ("parcel_customer", "place", {"target": "柜台签字笔", "to": "快递站"}),
    ("new_clerk", "promise", {"to": "周岚", "text": "明早把原始回执给你当面核对", "at": SECOND_MORNING}),
    ("parcel_customer", "move", {"target": "雨棚"}),
    ("parcel_customer", "speak", {"to": "赵姨", "text": "他们说已经取走，我没领过，也没有签收。"}),
    ("local_neighbor", "speak", {"to": "周岚", "text": "会不会是家里人替你领过？我只是猜，没见过卸货。"}),
    ("", UNTIL, {"at": SECOND_MORNING}),
]

SECOND_DAY = [
    ("new_clerk", "read", {"target": "核对通知"}),
    ("new_clerk", "read", {"target": "入站回执"}),
    ("parcel_customer", "move", {"target": "快递站"}),
    ("new_clerk", "speak", {"to": "周岚", "text": "回执只有到站，没有取件签名。昨天我把猜测说成了事实，对不起。"}),
    ("parcel_customer", "read", {"target": "入站回执"}),
    ("parcel_customer", "speak", {"text": "我昨天以为你们有签收才那样说。现在我知道，谁也没核实。"}),
    ("local_neighbor", "move", {"target": "快递站"}),
    ("local_neighbor", "read", {"target": "入站回执"}),
    ("local_neighbor", "speak", {"text": "我昨天猜家里人领过，纸上看不出这点。那句话不能拿来作证。"}),
    ("delivery_driver", "read", {"target": "入站回执"}),
    ("delivery_driver", "speak", {"text": "我说交到柜台，不是看见取走。缺的签名不能拿我的印象来补。"}),
    ("senior_clerk", "speak", {"text": "长包是我放进退件柜的，但条码我没核，不知道是不是这一件。"}),
]

FOUND = [
    ("station_owner", "give", {"target": "退件柜钥匙", "to": "林早"}),
    ("senior_clerk", "move", {"target": "后仓"}),
    ("senior_clerk", "unlock", {"target": "退件柜"}),
    ("senior_clerk", "open", {"target": "退件柜"}),
    ("senior_clerk", "read", {"target": "长包"}),
    ("senior_clerk", "take", {"target": "长包"}),
    ("senior_clerk", "move", {"target": "快递站"}),
    ("senior_clerk", "speak", {"to": "周岚", "text": "外面的标签是你的名字。我把它当成退件，耽误了。封口还在，你自己拆。"}),
    ("senior_clerk", "give", {"target": "长包", "to": "周岚"}),
    ("parcel_customer", "open", {"target": "长包"}),
    ("parcel_customer", "take", {"target": "柜台签字笔"}),
    ("parcel_customer", "sign", {"target": "查件登记", "text": "周岚：长包已收到，旧围巾在内。此前无取件签名。"}),
    ("parcel_customer", "place", {"target": "柜台签字笔", "to": "快递站"}),
    ("parcel_customer", "move", {"target": "雨棚"}),
    ("", UNTIL, {"at": THIRD_AFTERNOON}),
    ("parcel_customer", "move", {"target": "快递站"}),
    ("parcel_customer", "read", {"target": "查询期限"}),
    ("parcel_customer", "speak", {"text": "围巾拿到了，但我不想撤掉第一天那条申请。不能写成我忘了领。"}),
    ("new_clerk", "take", {"target": "柜台签字笔"}),
    ("new_clerk", "sign", {"target": "查件登记", "text": "沈晓：首次称已被取走是未经核实的推断；周岚此前未签收。"}),
    ("new_clerk", "place", {"target": "柜台签字笔", "to": "快递站"}),
    ("parcel_customer", "read", {"target": "查件登记"}),
    ("parcel_customer", "speak", {"to": "沈晓", "text": "谢谢你肯把那句话写下来。那几行我还是要留着。"}),
    ("", UNTIL, {"at": END}),
]

COMPENSATED = [
    ("station_owner", "speak", {"text": "我今天顾不上开柜核对。我能先赔三百，查件登记保留，不能写成新人弄丢了。"}),
    ("parcel_customer", "speak", {"text": "钱买不回这条围巾。明天我再来一趟，你们有结果就当面说。"}),
    ("parcel_customer", "move", {"target": "雨棚"}),
    ("", UNTIL, {"at": THIRD_AFTERNOON}),
    ("parcel_customer", "move", {"target": "快递站"}),
    ("parcel_customer", "read", {"target": "查询期限"}),
    ("station_owner", "count", {"target": "赔付现金"}),
    ("station_owner", "give", {"target": "赔付现金", "to": "周岚"}),
    ("station_owner", "take", {"target": "柜台签字笔"}),
    ("station_owner", "sign", {"target": "查件登记", "text": "陈站长：站内先付三百元，实物未找到，个人责任未核实，查件继续。"}),
    ("station_owner", "place", {"target": "柜台签字笔", "to": "快递站"}),
    ("parcel_customer", "speak", {"to": "沈晓", "text": "我收的是你们的赔付，不是说这事就是你弄丢的。我还想知道它在哪。"}),
    ("", UNTIL, {"at": END}),
]

SCRIPTS = {"a": FIRST_DAY + SECOND_DAY + FOUND,
           "b": FIRST_DAY + SECOND_DAY + COMPENSATED}


@dataclass
class Run:
    variant: str
    world: World
    log: EventLog
    items: list[dict[str, Any]] = field(default_factory=list)
    receipts: list[Receipt] = field(default_factory=list)
    title: str = "《快递站》"
    summary: dict[str, Any] = field(default_factory=dict)


def world_item(event):
    return {"kind": "world", "at": event.at, "what": event.what,
            "perceived": [(a["e"], a["v"]) for a in event.atoms
                          if a.get("op") == "remember"]}


def wait_until(world, log, when):
    """跳过无人行动的时段；每个制度事件仍按各自时刻发生、入账。"""
    fired = []
    while world.next_due() is not None and world.next_due() <= when:
        advance_to(world, log, world.next_due())
        fired.extend(drain(world, log, EFFECTS))
    advance_to(world, log, when)
    return fired


def walk(run, steps):
    for actor, verb, args in steps:
        run.items.extend(world_item(e) for e in drain(run.world, run.log, EFFECTS))
        if verb == UNTIL:
            run.items.extend(world_item(e) for e in wait_until(run.world, run.log, args["at"]))
            continue
        ctx = block(run.world, actor)
        event_start = len(run.log)
        receipt = submit(run.world, run.log, actor, verb, dict(args), effects=EFFECTS)
        run.items.extend(world_item(e) for e in run.log.events[event_start:] if e.kind == "world")
        run.receipts.append(receipt)
        run.items.append({"kind": "turn", "at": run.world.clock,
                          "started_at": receipt.event.note.get("started_at", receipt.event.at) if receipt.event else run.world.clock,
                          "finished_at": run.world.clock, "interrupted": receipt.interrupted,
                          "actor": actor, "verb": verb, "target": args.get("target", ""),
                          "to": args.get("to", ""), "ok": receipt.ok,
                          "texts": list(receipt.texts), "reason": receipt.reason,
                          "hints": list(receipt.hints), "note": receipt.note,
                          "context": ctx, "context_used": False,
                          "decided_by": "script", "step": len(run.receipts)})
    run.summary = summary(run)
    return run


def play(variant="a", seed_path=DEFAULT_SEED):
    return walk(Run(variant, load(seed_path), EventLog()), SCRIPTS[variant])


def _person_carrying(world, item):
    """Physical containment, including an item inside a carried package; not title."""
    return next((eid for eid in world.ancestors(item) if world.kind_of(eid) == "person"), None)


def _name(world, eid):
    return world.entities[eid].name if eid in world.entities else "无"


def _direct_customer_history(log):
    """Only successful intents with explicit item→customer move atoms count.

    Carrying the whole package never manufactures a direct scarf pickup. These
    are bounded run-history facts, not signed acceptance or recognition of blame.
    """
    arrived = {"missing_parcel": False, "old_scarf": False, "compensation_cash": False}
    scarf_taken = False
    for event in log:
        if event.kind != "intent":
            continue
        for atom in event.atoms:
            if (atom.get("op") == "move" and atom.get("to") == "parcel_customer"
                    and atom.get("e") in arrived):
                arrived[atom["e"]] = True
                if (atom["e"] == "old_scarf" and event.what == "take"
                        and event.actor == "parcel_customer"):
                    scarf_taken = True
    return arrived, scarf_taken


def summary(run):
    w = run.world
    parcel_parent = w.container("missing_parcel")
    scarf_parent = w.container("old_scarf")
    cash_parent = w.container("compensation_cash")
    parcel_carrier = _person_carrying(w, "missing_parcel")
    scarf_carrier = _person_carrying(w, "old_scarf")
    cash_carrier = _person_carrying(w, "compensation_cash")
    inside_parcel = "missing_parcel" in w.ancestors("old_scarf")
    arrived, scarf_taken = _direct_customer_history(run.log)
    customer = _name(w, "parcel_customer")

    if inside_parcel:
        scarf_now = "旧围巾仍在长包内，" + (f"当前随{_name(w, scarf_carrier)}"
                    if scarf_carrier else f"当前存于{_name(w, w.place_of('old_scarf'))}")
    elif scarf_carrier:
        scarf_now = (f"旧围巾当前在{_name(w, scarf_parent)}"
                     + ("手中" if scarf_parent == scarf_carrier else f"内，随{_name(w, scarf_carrier)}"))
    else:
        scarf_now = f"旧围巾当前所在：{_name(w, scarf_parent)}"
    parcel_now = (f"长包包装当前随{_name(w, parcel_carrier)}"
                  if parcel_carrier else f"长包包装当前在{_name(w, parcel_parent)}")
    parcel_past = (f"本局长包曾直接到{customer}手中" if arrived["missing_parcel"]
                   else f"本局没有长包直接到{customer}手中的动作记录")
    cash_now = (f"赔付现金当前随{_name(w, cash_carrier)}"
                if cash_carrier else f"赔付现金当前在{_name(w, cash_parent)}")
    cash_past = (f"本局现金曾直接到{customer}手中" if arrived["compensation_cash"]
                 else f"本局没有现金直接到{customer}手中的动作记录")
    details = [scarf_now, parcel_now, parcel_past]
    if arrived["old_scarf"]:
        details.append(f"本局围巾曾直接到{customer}手中")
    details += [cash_now, cash_past]
    ending = "；".join(details)
    return {
        "长包所在": _name(w, parcel_parent),
        "长包包装当前随谁": _name(w, parcel_carrier),
        "围巾当前所在": _name(w, scarf_parent),
        "围巾当前随谁": _name(w, scarf_carrier),
        "围巾当前在长包内": inside_parcel,
        "长包曾直接到顾客手中": arrived["missing_parcel"],
        "围巾曾直接到顾客手中": arrived["old_scarf"],
        "围巾曾由顾客拿取": scarf_taken,
        "赔付现金当前所在": _name(w, cash_parent),
        "赔付现金当前随谁": _name(w, cash_carrier),
        "赔付已交付": arrived["compensation_cash"],
        "入站回执原文": [r["text"] for r in w.get("arrival_slip", "marks") or []],
        "查件登记": [r["text"] for r in w.get("complaint_book", "marks") or []],
        "钟停在哪": clock_label(w.clock, w.date), "结局": ending,
    }
