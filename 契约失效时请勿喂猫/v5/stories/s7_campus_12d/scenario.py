"""校园的离线可达性证明：作者脚本，不是十二日模型故事的证据。

接受或拒绝询问都可达。机构只提供办理时间，原件、说明、方案与草稿的
交付由实际意图完成。摘要依完整账本与物品归属，不依赖进程内回执。
"""
from __future__ import annotations

import copy

import yaml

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
    ("chen_mo", "write", {"target": "档案经手说明纸", "text": "我今天接上午班时借阅登记本不在原位；此前缺角、谁取走都未亲见。我承担今天保管与后续核对，不代认历史缺页。"}),
    ("chen_mo", "give", {"target": "档案经手说明纸", "to": "方老师"}),
    ("teacher_fang", "read", {"target": "档案经手说明纸"}),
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
    _initial_documents: dict[str, Any] | None = field(default=None, repr=False)

    def __post_init__(self):
        if not len(self.log):
            self._initial_documents = _document_snapshot(self.world)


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


# Only material custody and pre-handoff writing are tracked here. This says
# nothing about reading, approval, truth, formal acceptance or relationship.
_DOCUMENT_RECIPIENTS = {
    "archive_statement": "teacher_fang", "borrowing_register": "teacher_fang",
    "handover_stub": "teacher_fang", "witness_memo": "teacher_fang",
    "project_plan": "teacher_fang", "revision_sheet": "teacher_fang",
    "draft_article": "reporter_xu", "formal_reply": "chen_mo",
}


def _document_snapshot(world):
    return {"parent": dict(world.parent),
            "written": {eid: bool(world.get(eid, "marks")) for eid in _DOCUMENT_RECIPIENTS}}


def _initial_documents(run):
    captured = getattr(run, "_initial_documents", None)
    if captured is not None:
        return copy.deepcopy(captured)
    # A resumed run must use the original recorded seed, never current marks.
    metadata = [segment.get("metadata", {}) for segment in getattr(run, "provenance", [])]
    metadata.append(getattr(run, "spend", {}).get("provenance", {}))
    seed = next((yaml.safe_load(m["configured_seed_text"]) for m in metadata
                 if isinstance(m.get("configured_seed_text"), str)), None)
    if seed is None:
        seed = yaml.safe_load(Path(getattr(run, "seed_path", None) or DEFAULT_SEED)
                              .read_text(encoding="utf-8"))
    rows = [row for key in ("places", "people", "objects") for row in seed.get(key, [])]
    return {"parent": {row["id"]: row["parent"] for row in rows if row.get("parent")},
            "written": {row["id"]: bool(row.get("state", {}).get("marks")) for row in rows
                        if row["id"] in _DOCUMENT_RECIPIENTS}}


def _within(parent, entity, ancestor):
    seen = set()
    while entity is not None and entity not in seen:
        if entity == ancestor:
            return True
        seen.add(entity)
        entity = parent.get(entity)
    return False


def _document_handoffs(run):
    """Incremental atom scan, including a document inside a handed-over envelope.

    Initial possession is not delivery. Writing after delivery cannot backdate a
    blank handoff. The cache is derived and not checkpoint/session state.
    """
    events = run.log.events
    cache = getattr(run, "_document_summary_cache", None)
    if (cache is None or cache["log"] is not run.log or cache["count"] > len(events)
            or (cache["count"] and events[cache["count"] - 1] is not cache["last"])):
        cache = {**_initial_documents(run), "log": run.log, "count": 0, "last": None,
                 "delivered": {eid: False for eid in _DOCUMENT_RECIPIENTS}}
        run._document_summary_cache = cache
    for event in events[cache["count"]:]:
        for atom in event.atoms:
            entity = atom.get("e")
            if atom.get("op") == "set" and atom.get("k") == "marks":
                cache["written"][entity] = bool(atom.get("v"))
            elif atom.get("op") == "add" and isinstance(entity, dict):
                eid = entity["id"]
                cache["parent"][eid] = atom.get("parent")
                cache["written"][eid] = bool(atom.get("state", {}).get("marks"))
            elif atom.get("op") == "move":
                if (event.kind == "intent" and event.what == "give"
                        and not event.note.get("interrupted")):
                    for doc, recipient in _DOCUMENT_RECIPIENTS.items():
                        if (atom.get("to") == recipient and cache["written"].get(doc, False)
                                and _within(cache["parent"], doc, entity)):
                            cache["delivered"][doc] = True
                cache["parent"][entity] = atom.get("to")
        cache["count"] += 1
        cache["last"] = event
    return cache["delivered"]


def _current_custody(world, entity):
    parent = world.container(entity)
    carrier = next((e for e in world.ancestors(entity) if world.kind_of(e) == "person"), None)
    name = lambda eid: world.entities[eid].name if eid in world.entities else "无"
    return {"直接所在": name(parent), "当前随谁": name(carrier),
            "所在地点": name(world.place_of(entity))}


def heard_speech(log, speaker, listener):
    """只读实际投递给听者的具名发言；没有receipt也可审计。"""
    return [{"at": e.at, "text": a["v"]} for e in log
            if e.actor == speaker and e.kind == "intent" and e.what in ("speak", "announce")
            for a in e.atoms if a.get("op") == "remember" and a.get("e") == listener
            and "「" in a["v"]]


def summary(run):
    w = run.world
    history = _document_handoffs(run)
    delivered = {
        "本人情况说明已交": history["archive_statement"],
        "登记本及移交存根已交": (history["borrowing_register"]
                              and history["handover_stub"]),
        "代签核实记录已交": history["witness_memo"],
        "方案及修订记录已交": (history["project_plan"]
                             and history["revision_sheet"]),
        "草稿已还记者": history["draft_article"],
        "缺页办理意见已收到": history["formal_reply"],
    }
    # 发言原文是证据，不自动裁定它为历史真相或给予关系结论。
    witness_words = heard_speech(run.log, "wang_licheng", "chen_mo")
    if all(delivered.values()):
        ending = "材料本局曾实际交到各自收件人手里；当前保管另列，文书交付不替代历史核实，也不替林瑶作选择"
    else:
        ending = "仍有材料未交或草稿未还；未完成的事项不等于事实查清或关系修复"
    return {**delivered,
            "交付字段口径": "本局已有文字的文书曾经成功交到指定收件人手中（含随容器交付）；不代表阅读、签收或批准",
            "材料当前保管": {w.entities[e].name: _current_custody(w, e)
                         for e in _DOCUMENT_RECIPIENTS if e in w.entities},
            "王立成向陈默实际说过": witness_words,
            "陈默向林瑶实际说过": heard_speech(run.log, "chen_mo", "lin_yao"),
            "林瑶向陈默实际说过": heard_speech(run.log, "lin_yao", "chen_mo"),
            "材料收件簿": [m["text"] for m in w.get("formal_receipt", "marks") or []],
            "钟停在哪": clock_label(w.clock, w.date), "结局": ending}
