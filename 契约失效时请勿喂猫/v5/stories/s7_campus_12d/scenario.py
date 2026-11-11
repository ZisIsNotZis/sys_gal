"""校园的离线可达性证明：作者脚本，不是十二日模型故事的证据。

接受或拒绝询问都可达。机构只提供办理时间，原件、说明、方案与草稿的
交付由实际意图完成。摘要依完整账本与物品归属，不依赖进程内回执。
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
NEXT_MORNING = 1940                # 3月17日08:20
LAST_OBSERVATION = 17130          # 3月27日21:30；不是自动结案效果


def travel(actor, destination):
    return [(actor, "move", {"target": "校区街口"}),
            (actor, "move", {"target": destination})]


COMMON_OPENING = [
    *travel("lin_yao", "校史档案室"),
    ("lin_yao", "read", {"target": "档案值班通知"}),
    ("lin_yao", "read", {"target": "台风纸质台账"}),
    ("lin_yao", "read", {"target": "外借记录导出件"}),
    ("lin_yao", "speak", {"to": "陈默", "text": "两份时间不同。我需要能写进方案的依据，不是你替我保证没问题。"}),
    ("chen_mo", "read", {"target": "台风纸质台账"}),
    ("chen_mo", "read", {"target": "外借记录导出件"}),
    ("chen_mo", "speak", {"to": "林瑶", "text": "纸上是22:05和三通，导出件是23:30和两通。我现在不知道为什么。"}),
]

COOPERATIVE_FIRST_DAY = COMMON_OPENING + [
    ("chen_mo", "read", {"target": "撤离通知书原件"}),
    ("chen_mo", "place", {"target": "撤离通知书原件", "to": "校史档案室"}),
    ("lin_yao", "read", {"target": "撤离通知书原件"}),
    ("lin_yao", "speak", {"to": "陈默", "text": "北口这一段能核对，箭头后面不能补。原件先留这里，我不拿你的话当授权。"}),
    *travel("chen_mo", "辅导员办公室"),
    ("chen_mo", "read", {"target": "缺件核查通知"}),
    ("chen_mo", "write", {"target": "陈默情况说明", "text": "我今天接上午班时借阅登记本不在原位；此前缺角、谁取走都未亲见。我承担今天保管与后续核对，不代认历史缺页。"}),
    ("chen_mo", "give", {"target": "陈默情况说明", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "陈默情况说明"}),
    ("teacher_fang", "sign", {"target": "材料收件簿", "text": "收到陈默情况说明一页。只收本人经手范围，历史缺页原因仍待核。"}),
    *travel("chen_mo", "校史档案室"),
    ("chen_mo", "promise", {"to": "林瑶", "text": "明早八点二十回来核对值班原文；查不清就当面说查不清", "at": NEXT_MORNING}),
    ("lin_yao", "speak", {"to": "陈默", "text": "我可以来一次，但不会再追着问第二遍。"}),
    ("tang_xiaolan", "read", {"target": "校报草稿"}),
    ("tang_xiaolan", "speak", {"to": "许宁", "text": "稿子还给你。上面的待核实不能算我替你背过书，也别拿我的名字作匿名来源。"}),
    ("tang_xiaolan", "take", {"target": "校报草稿"}),
    ("tang_xiaolan", "give", {"target": "校报草稿", "to": "许宁"}),
    *travel("chen_mo", "中庭"),
    *travel("lin_yao", "宿舍会客厅"),
    ("", UNTIL, {"at": NEXT_MORNING - 4}),
]

COOPERATIVE_MORNING = [
    *travel("chen_mo", "校史档案室"),
    *travel("lin_yao", "校史档案室"),
    ("chen_mo", "read", {"target": "档案值班通知"}),
    ("chen_mo", "speak", {"to": "林瑶", "text": "缺项说明昨天已经交到方老师手里。我不能把你需要的原始依据一口答应齐。还有一件不是工作的事：当年我听见哭声去找大人，回来你不在了。我答应留下却走了，这句是我欠你的。"}),
    ("lin_yao", "speak", {"to": "陈默", "text": "我记得的是你走了，不知道你回来过。你说清楚不等于我马上就不在意。工作可以继续，这件事先别替我结案。"}),
    *travel("chen_mo", "中庭"),
    *travel("lin_yao", "宿舍会客厅"),
]

COOPERATIVE_LATER = [
    ("", UNTIL, {"at": 4810}),
    *travel("chen_mo", "校史档案室"),
    ("chen_mo", "open", {"target": "旧档整理箱"}),
    ("chen_mo", "read", {"target": "借阅登记本"}),
    ("chen_mo", "take", {"target": "借阅登记本"}),
    *travel("chen_mo", "辅导员办公室"),
    ("chen_mo", "give", {"target": "借阅登记本", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "借阅登记本"}),
    ("teacher_fang", "sign", {"target": "材料收件簿", "text": "收到整理箱内借阅登记本，原缺角保留，不作无依据补写。"}),
    *travel("chen_mo", "中庭"),
    ("", UNTIL, {"at": 6250}),
    *travel("chen_mo", "校史档案室"),
    ("chen_mo", "read", {"target": "档案移交存根"}),
    ("chen_mo", "take", {"target": "档案移交存根"}),
    *travel("chen_mo", "辅导员办公室"),
    ("chen_mo", "give", {"target": "档案移交存根", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "档案移交存根"}),
    ("teacher_fang", "write", {"target": "缺页办理意见", "text": "收到本人说明、登记本与移交存根。存根只证明接收时已有缺角；现任保管人承担现存材料保管，历史缺角形成原因及导出差异仍登记待核，不作无依据追责。"}),
    ("teacher_fang", "give", {"target": "缺页办理意见", "to": "陈默"}),
    ("chen_mo", "read", {"target": "缺页办理意见"}),
    *travel("chen_mo", "中庭"),
    ("", UNTIL, {"at": 9540}),  # 3月22日15:00，私下询问也可替代公开活动
    *travel("chen_mo", "校史档案室"),
    ("chen_mo", "take", {"target": "撤离通知书原件"}),
    *travel("chen_mo", "旧家属院"),
    ("chen_mo", "speak", {"to": "王立成", "text": "我想核对这张通知书是谁执笔。我先把原件给你看；只记你亲见的部分，你可以核对记录，也可以不答。"}),
    ("wang_licheng", "read", {"target": "撤离通知书原件"}),
    ("wang_licheng", "speak", {"to": "陈默", "text": "我是王立成。王守义这三个字是我代父亲写的，当时他手抖，他在场同意。路线旁注不是我写的，这点别替我认。"}),
    ("wang_shouyi", "speak", {"to": "陈默", "text": "字是儿子写的，我在场同意。撤离互助是大家商量的，不能拿代写推成他一个人决定路线。"}),
    ("wang_licheng", "write", {"target": "代签核实记录", "text": "王立成自述：经王守义在场同意代写其姓名，非路线旁注执笔人。此记录仅述本人亲历，公开引用另行征求同意。"}),
    ("wang_licheng", "give", {"target": "代签核实记录", "to": "陈默"}),
    ("chen_mo", "read", {"target": "代签核实记录"}),
    *travel("chen_mo", "校史档案室"),
    ("chen_mo", "place", {"target": "撤离通知书原件", "to": "校史档案室"}),
    *travel("chen_mo", "辅导员办公室"),
    ("chen_mo", "give", {"target": "代签核实记录", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "代签核实记录"}),
    ("teacher_fang", "sign", {"target": "材料收件簿", "text": "收到王立成代签自述，仅在本人授权范围保管；不是对其他未核事项的结论。"}),
    *travel("chen_mo", "中庭"),
    ("", UNTIL, {"at": 13800}),  # 3月25日14:00，距17:00截止尚有办理时间
    *travel("lin_yao", "校史档案室"),
    ("lin_yao", "read", {"target": "撤离通知书原件"}),
    ("lin_yao", "write", {"target": "无障碍方案", "text": "依据撤离通知书原件旁注，仅纳入旧家属院北口向高处一段。排水口之后箭头未完成，暂不纳入；不拿私人抄件补成完整路线。"}),
    ("lin_yao", "write", {"target": "方案修订记录", "text": "删除无来源的延伸段，原件在档案室可核对。未核部分登记延期，保留来源与限制。"}),
    *travel("lin_yao", "辅导员办公室"),
    ("lin_yao", "give", {"target": "无障碍方案", "to": "方老师"}),
    ("lin_yao", "give", {"target": "方案修订记录", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "无障碍方案"}),
    ("teacher_fang", "read", {"target": "方案修订记录"}),
    ("teacher_fang", "sign", {"target": "材料收件簿", "text": "收到无障碍方案与修订记录，未核路线段登记延期；签收不代替批准。"}),
    *travel("lin_yao", "宿舍会客厅"),
    ("", UNTIL, {"at": 15000}),  # 3月26日10:00
    *travel("lin_yao", "中庭"),
    ("chen_mo", "speak", {"to": "林瑶", "text": "明天傍晚要不要去河堤走一段？不带材料。我不把这当作你已经原谅我。"}),
    ("lin_yao", "speak", {"to": "陈默", "text": "可以走一段。今天的事和当年的事，我还想慢慢分开。"}),
    *travel("chen_mo", "宿舍会客厅"),
    ("", UNTIL, {"at": 16890}),  # 3月27日17:30
    *travel("chen_mo", "河堤"),
    *travel("lin_yao", "河堤"),
    ("chen_mo", "speak", {"to": "林瑶", "text": "这次没有一张纸非得今天写完。你想走到哪就到哪。"}),
    ("lin_yao", "speak", {"to": "陈默", "text": "先走到前面那个排水口。不要又替我把后面的路答应了。"}),
    ("", UNTIL, {"at": LAST_OBSERVATION}),
]

UNRESOLVED = COMMON_OPENING + [
    ("chen_mo", "promise", {"to": "林瑶", "text": "明早八点二十把能核实的原文拿出来，不保证能补完方案", "at": NEXT_MORNING}),
    ("lin_yao", "speak", {"to": "陈默", "text": "原件还在你手里。我不催第二遍，方案缺项就登记缺项。"}),
    ("tang_xiaolan", "read", {"target": "校报草稿"}),
    ("tang_xiaolan", "speak", {"to": "许宁", "text": "我还想想这份稿子的线索。今天我不替你公开，也还没决定怎么交回。"}),
    *travel("chen_mo", "中庭"),
    *travel("lin_yao", "宿舍会客厅"),
    ("", UNTIL, {"at": NEXT_MORNING}),
    ("chen_mo", "speak", {"text": "我还没交说明，也没跟她见上。说过明早，并不等于已经做了。"}),
    ("", UNTIL, {"at": 9540}),
    *travel("chen_mo", "旧家属院"),
    ("chen_mo", "speak", {"to": "王立成", "text": "能不能把当年的事拿到纪念活动上一次说清？"}),
    ("wang_licheng", "speak", {"to": "陈默", "text": "我不答应公开点名。你还没告诉我记录谁保管，也没让我核对原件。今天不谈具体是谁写的。"}),
    ("", UNTIL, {"at": LAST_OBSERVATION}),
]

SCRIPTS = {"a": COOPERATIVE_FIRST_DAY + COOPERATIVE_MORNING + COOPERATIVE_LATER,
           "b": UNRESOLVED}


@dataclass
class Run:
    variant: str
    world: World
    log: EventLog
    items: list[dict[str, Any]] = field(default_factory=list)
    receipts: list[Receipt] = field(default_factory=list)
    title: str = "《契约失效时请勿喂猫》"
    summary: dict[str, Any] = field(default_factory=dict)


def world_item(event):
    return {"kind": "world", "at": event.at, "what": event.what,
            "perceived": [(a["e"], a["v"]) for a in event.atoms if a.get("op") == "remember"]}


def wait_until(world, log, when):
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
        run.items.append({"kind": "turn", "at": receipt.event.at if receipt.event else run.world.clock,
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


def _delivered(world, entity, recipient):
    return world.container(entity) == recipient and bool(world.get(entity, "marks"))


def heard_speech(log, speaker, listener):
    """只读实际投递给听者的具名发言；没有receipt也可审计。"""
    return [{"at": e.at, "text": a["v"]} for e in log
            if e.actor == speaker and e.kind == "intent" and e.what in ("speak", "announce")
            for a in e.atoms if a.get("op") == "remember" and a.get("e") == listener
            and "「" in a["v"]]


def summary(run):
    w = run.world
    delivered = {
        "本人情况说明已交": _delivered(w, "archive_statement", "teacher_fang"),
        "登记本及移交存根已交": (_delivered(w, "borrowing_register", "teacher_fang")
                              and _delivered(w, "handover_stub", "teacher_fang")),
        "代签核实记录已交": _delivered(w, "witness_memo", "teacher_fang"),
        "方案及修订记录已交": (_delivered(w, "project_plan", "teacher_fang")
                             and _delivered(w, "revision_sheet", "teacher_fang")),
        "草稿已还记者": w.container("draft_article") == "reporter_xu",
        "缺页办理意见已收到": _delivered(w, "formal_reply", "chen_mo"),
    }
    # 发言原文是证据，不自动裁定它为历史真相或给予关系结论。
    witness_words = heard_speech(run.log, "wang_licheng", "chen_mo")
    if all(delivered.values()):
        ending = "材料实际交到各自收件人手里；具名证词留有范围，历史未核项和林瑶的选择没有被结案代替"
    else:
        ending = "仍有材料未交或草稿未还；承诺与询问已经发生，不等于事实查清或关系修复"
    return {**delivered,
            "王立成向陈默实际说过": witness_words,
            "陈默向林瑶实际说过": heard_speech(run.log, "chen_mo", "lin_yao"),
            "林瑶向陈默实际说过": heard_speech(run.log, "lin_yao", "chen_mo"),
            "材料收件簿": [m["text"] for m in w.get("formal_receipt", "marks") or []],
            "钟停在哪": clock_label(w.clock, w.date), "结局": ending}
