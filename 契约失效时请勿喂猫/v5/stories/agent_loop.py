"""模型演员的回路：一支故事只提供自己的种子、登场顺序、摘要与标题，其余都在这里。

为什么抽出来：M3 的试点只有《借条》一份报告，而"这套机制能让模型自己走出它的路"
要在第二支故事上再成立一次，才算这支阶梯上的一条结论（人的答案，2026-10-23：
`docs/V5-ROADMAP.md` §3）。回路若每支故事各写一遍，第二支故事过的就是另一套检查；
写在一处，第二支故事过的是同一套。

回路做的三件事：每一回合把这一角色**当时的全部上下文**交给模型；世界裁它的意图；
被拒绝的意图连同"为什么、眼前有什么"回灌给它。每个动作记下 `decided_by` 与
`context_used`，因为一份回答不了"他当时知道什么"的轨迹不算证据。
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from engine.agent import ChatProvider, DecisionParseError, ProviderError, agent_turn
from engine.checkpoint import snapshot, restore
from engine.core import World
from engine.events import EventLog, dump_log
from engine.rules import drain
from engine.seed import load
from engine.surface import block
from library import EFFECTS

from .common import context_view, transcript


@dataclass
class AgentRun:
    variant: str
    world: World
    log: EventLog
    items: list[dict[str, Any]] = field(default_factory=list)
    receipts: list[Any] = field(default_factory=list)
    title: str = ""
    summary: dict[str, Any] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)
    # 这一次运行的授权与账：谁批的、哪个模型、上限多少、最后花了多少 tokens、折多少钱。
    # 空着就是没有授权，也就是脚本局或 MockProvider 局——那种局面不该有钱的账。
    spend: dict[str, Any] = field(default_factory=dict)
    history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    cursor: int = 0
    status: str = "running"
    failure: dict[str, Any] = field(default_factory=dict)
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    model: str = ""
    order: tuple[str, ...] = ()
    turns_each: int = 0
    seed_path: str = ""


def _charge(run: AgentRun, usage: dict[str, int]) -> bool:
    """把这一回合的用量记进运行账；返回是否已经越过授权上限。"""
    account = run.spend
    if not usage:
        return False
    account.setdefault("turns_billed", 0)
    account.setdefault("prompt_tokens", 0)
    account.setdefault("completion_tokens", 0)
    account.setdefault("total_tokens", 0)
    account["turns_billed"] += 1
    account["prompt_tokens"] += usage.get("prompt_tokens", 0)
    account["completion_tokens"] += usage.get("completion_tokens", 0)
    account["total_tokens"] += usage.get("total_tokens", 0)
    price_in = account.get("input_cost_per_token")
    price_out = account.get("output_cost_per_token")
    if price_in is None or price_out is None:
        return False
    spent = (account["prompt_tokens"] * price_in
             + account["completion_tokens"] * price_out)
    account["spent_usd"] = round(spent, 6)
    ceiling = account.get("ceiling_usd")
    return ceiling is not None and spent > ceiling


def play(model: str, *, seed_path: Path, order: tuple[str, ...],
         summary: Callable[[Any], dict[str, Any]], title: str,
         turns_each: int = 4, provider: Any | None = None,
         spend: dict[str, Any] | None = None, artifact_dir: Path | None = None,
         resume_from: Path | None = None) -> AgentRun:
    """Run bounded model turns; a failed request preserves the last causal state.

    artifact_dir is a new, exclusive run directory. With it, every completed turn
    is checkpointed inside run.json. resume_from creates a NEW run that retains
    the original world, event prefix, complete session transactions and cursor.
    """
    if not order or turns_each < 0:
        raise ValueError("nonempty actor order and nonnegative turns_each required")
    if resume_from is not None:
        saved = json.loads(Path(resume_from).read_text(encoding="utf-8"))
        cp = saved["checkpoint"]
        if tuple(cp["order"]) != order or cp["model"] != model:
            raise ValueError("resume model/order differ from checkpoint")
        world, log = restore(cp["state"])
        run = AgentRun(variant=f"agent-{model}", world=world, log=log, title=title,
                       items=saved["items"], spend=dict(saved.get("spend", {})),
                       history=cp["history"], cursor=cp["cursor"],
                       messages=saved.get("sessions", []))
        run.spend.pop("stopped_by", None)
        run.failure = {"resumed_from": str(resume_from)}
    else:
        world = load(seed_path)
        log = EventLog()
        run = AgentRun(variant=f"agent-{model}", world=world, log=log, title=title,
                       spend=dict(spend or {}))
    run.model, run.order, run.turns_each = model, order, turns_each
    run.seed_path = str(seed_path)
    llm = provider
    startup_error = None
    if llm is None:
        try:
            llm = ChatProvider.from_env(model)
        except ProviderError as exc:
            startup_error = exc
            class Unavailable:
                def decide(self, messages, tools):
                    raise startup_error
            llm = Unavailable()
    history = run.history
    run.summary = summary(run)
    if artifact_dir is not None:
        write_artifacts(run, artifact_dir, title)
    total = turns_each * len(order)
    while run.cursor < total:
        actor = order[run.cursor % len(order)]
        for event in drain(world, log, EFFECTS):
            run.items.append({"kind": "world", "at": event.at, "what": event.what,
                              "perceived": [(a["e"], a["v"]) for a in event.atoms
                                            if a.get("op") == "remember"]})
        if world.flags.get("stopped"):
            run.status = "world_endpoint"
            break
        step = run.cursor + 1
        try:
            event_start = len(log)
            turn = agent_turn(world, log, actor, llm, history, effects=EFFECTS)
        except (DecisionParseError, ProviderError) as exc:
            context = getattr(exc, "context", {})
            terminal = isinstance(exc, ProviderError)
            reason = "provider 调用失败，重试预算耗尽" if terminal else "模型的工具调用无法解析"
            run.items.append({
                "kind": "turn", "at": world.clock, "actor": actor, "verb": "-",
                "target": "", "to": "", "ok": False, "texts": [], "reason": reason,
                "hints": [], "note": {}, "context": context.get("block", block(world, actor)),
                "context_used": True, "decided_by": "agent", "step": step,
                "raw": getattr(exc, "raw", ""), "latency": 0.0,
                "prompt": context, "usage": getattr(exc, "usage", {}),
                "request_messages": context.get("request_messages", []),
                "request_tools": context.get("request_tools", []),
            })
            _charge(run, getattr(exc, "usage", {}))
            if terminal:
                run.status = "provider_failed"
                run.failure = {"actor": actor, "step": step, "reason": str(exc)}
                run.spend["stopped_by"] = "provider_failure"
                break
            run.cursor += 1
        else:
            # submit may have advanced through scheduled effects while the action
            # was in flight. Preserve their event order before recording settlement.
            for event in list(log)[event_start:]:
                if event.kind == "world":
                    run.items.append({"kind": "world", "at": event.at, "what": event.what,
                                      "event_id": event.id,
                                      "perceived": [(a["e"], a["v"]) for a in event.atoms
                                                    if a.get("op") == "remember"]})
            run.receipts.append(turn.receipt)
            target = turn.receipt.event.note.get("target") if turn.receipt.event else None
            run.items.append({
                "kind": "turn", "at": world.clock, "started_at": turn.at,
                "finished_at": world.clock, "interrupted": turn.receipt.interrupted,
                "actor": actor, "verb": turn.decision.verb,
                "target": world.entities[target].name if target in world.entities
                          else str(turn.decision.args.get("target", "")),
                "to": str(turn.decision.args.get("to", "")),
                "ok": turn.receipt.ok, "texts": list(turn.receipt.texts),
                "reason": turn.receipt.reason, "hints": list(turn.receipt.hints),
                "note": turn.receipt.note, "context": turn.context["block"],
                "context_used": True, "decided_by": "agent", "step": step,
                "raw": turn.decision.raw, "latency": turn.decision.latency,
                "usage": dict(turn.decision.usage), "prompt": turn.context,
                "request_messages": turn.context["request_messages"],
                "request_tools": turn.context["request_tools"],
            })
            run.messages.append({"actor": actor, "at": turn.at,
                                 "request_messages": turn.context["request_messages"],
                                 "request_tools": turn.context["request_tools"]})
            run.cursor += 1
            if _charge(run, turn.decision.usage):
                run.status = "spend_ceiling"
                run.spend["stopped_by"] = "spend_ceiling"
        run.summary = summary(run)
        if artifact_dir is not None:
            write_artifacts(run, artifact_dir, title, refresh=True)
        if run.spend.get("stopped_by"):
            break
    if run.status == "running":
        run.status = "turn_limit"
    run.summary = summary(run)
    if artifact_dir is not None:
        write_artifacts(run, artifact_dir, title, refresh=True)
    return run


def write_artifacts(run: AgentRun, out: Path, transcript_title: str, *,
                    refresh: bool = False) -> Path:
    """Four audit artifacts; only their owning run may refresh a live directory."""
    if not refresh:
        out.mkdir(parents=True, exist_ok=False)
    else:
        prior = json.loads((out / "run.json").read_text(encoding="utf-8"))
        if prior.get("run_id") != run.run_id:
            raise FileExistsError("artifact directory belongs to another run")
    payload = {
        "run_id": run.run_id, "status": run.status, "failure": run.failure,
        "summary": run.summary, "spend": run.spend, "items": run.items,
        "digest": run.world.digest(), "sessions": run.messages,
        "checkpoint": {"state": snapshot(run.world, run.log),
                       "history": run.history, "cursor": run.cursor,
                       "model": run.model, "order": list(run.order),
                       "turns_each": run.turns_each, "seed_path": run.seed_path},
    }
    contents = {
        "transcript.md": transcript(run, transcript_title),
        "context.md": context_view(run),
        "events.jsonl": dump_log(run.log),
        "run.json": json.dumps(payload, ensure_ascii=False, indent=1),
    }
    # run.json commits last: it is the resumable, authoritative checkpoint.
    for name, text in contents.items():
        tmp = out / ("." + name + "." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, out / name)
        finally:
            tmp.unlink(missing_ok=True)
    return out
