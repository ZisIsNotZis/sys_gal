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
import copy
import uuid
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from engine.agent import ChatProvider, DecisionParseError, ProviderError, ProviderPaused, agent_turn
from engine.checkpoint import snapshot, restore
from engine.core import World
from engine.events import EventLog, dump_log
from engine.rules import drain, advance_to
from engine.seed import load
from engine.surface import block
from library import EFFECTS
from library.waiting import is_perception_wait, parse_until, scheduler_enabled, wait_wake_on

from .common import context_view, transcript
from .artifact_io import read_ownership_text, replace_with_retry


class ArtifactWriteError(RuntimeError):
    """Terminal evidence-write failure; a complete recovery bundle may exist."""

    def __init__(self, message, *, recovery_dir, retained_tmp, retained_sha256):
        super().__init__(message)
        self.recovery_dir = recovery_dir
        self.retained_tmp = retained_tmp
        self.retained_sha256 = retained_sha256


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
    perception_cursors: dict[str, int] = field(default_factory=dict)
    cursor: int = 0
    status: str = "running"
    failure: dict[str, Any] = field(default_factory=dict)
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    model: str = ""
    order: tuple[str, ...] = ()
    turns_each: int = 0
    seed_path: str = ""
    until_clock: int | None = None
    provenance: list[dict[str, Any]] = field(default_factory=list)
    scheduler: dict[str, Any] = field(default_factory=dict)
    scheduler_log: list[dict[str, Any]] = field(default_factory=list)
    # Only a redundant copy of the last successfully committed JSON. Always
    # reread disk; exact text equality avoids reparsing our own full history.
    _artifact_owner: tuple[Path, str, str] | None = field(default=None, repr=False, compare=False)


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
    # 缓存命中/未命中只在 provider 真的报了才累计。缺席不等于零命中：
    # 把缺席记成 0 会让命中率看上去像量过，而实际是没报。
    for key in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
        if key in usage:
            account[key] = account.get(key, 0) + int(usage[key] or 0)
    price_in = account.get("input_cost_per_token")
    price_out = account.get("output_cost_per_token")
    if price_in is None or price_out is None:
        return False
    spent = (account["prompt_tokens"] * price_in
             + account["completion_tokens"] * price_out)
    account["spent_usd"] = round(spent, 6)
    ceiling = account.get("ceiling_usd")
    return ceiling is not None and spent > ceiling


def _deadline_setup(run, order, enabled):
    saved = run.scheduler.get('deadline')
    if saved is not None:
        if not enabled:
            raise ValueError('checkpoint uses deadline priority; resume with deadline_priority=True')
        if (not isinstance(saved, dict) or set(saved) != {'enabled', 'pending', 'next_seq', 'boost_used'}
                or saved['enabled'] is not True or not isinstance(saved['pending'], list)
                or type(saved['next_seq']) is not int or saved['next_seq'] < 0
                or not isinstance(saved['boost_used'], dict) or set(saved['boost_used']) != set(order)
                or any(type(v) is not bool for v in saved['boost_used'].values())):
            raise ValueError('invalid saved deadline-priority state')
        actors, sequences = set(), set()
        events = {e.id: e for e in run.log}
        for row in saved['pending']:
            if (not isinstance(row, dict) or set(row) != {'actor', 'until', 'seq', 'wait_event_id'}
                    or not isinstance(row['actor'], str) or row['actor'] not in order
                    or row['actor'] in actors or type(row['until']) is not int or row['until'] < 0
                    or type(row['seq']) is not int or not 0 <= row['seq'] < saved['next_seq']
                    or row['seq'] in sequences or type(row['wait_event_id']) is not int):
                raise ValueError('invalid saved deadline appointment')
            event = events.get(row['wait_event_id'])
            if (event is None or event.kind != 'intent' or event.actor != row['actor']
                    or event.what != 'wait' or event.note.get('interrupted')):
                raise ValueError('deadline appointment requires its actual successful wait event')
            waiting = run.scheduler['blocked'].get(row['actor'])
            if waiting is not None and (waiting.get('mode') != 'timed' or waiting.get('until') != row['until']):
                raise ValueError('deadline appointment disagrees with active wait')
            actors.add(row['actor'])
            sequences.add(row['seq'])
        return
    if not enabled:
        return
    state = {'enabled': True, 'pending': [], 'next_seq': 0, 'boost_used': {a: False for a in order}}
    # An old checkpoint retains authoritative appointments only while blocked.
    # Never infer one from dialogue or an old wake whose actor may have acted.
    for actor, waiting in run.scheduler['blocked'].items():
        if waiting.get('mode') != 'timed':
            continue
        until = waiting.get('until')
        event = next((e for e in reversed(list(run.log)) if e.actor == actor and e.kind == 'intent'
                      and e.what == 'wait' and not e.note.get('interrupted')), None)
        if actor not in order or type(until) is not int or until < 0 or event is None:
            raise ValueError('cannot backfill malformed timed wait')
        state['pending'].append({'actor': actor, 'until': until, 'seq': state['next_seq'],
                                 'wait_event_id': event.id})
        state['next_seq'] += 1
    state['pending'].sort(key=lambda row: row['wait_event_id'])
    for seq, row in enumerate(state['pending']):
        row['seq'] = seq
    run.scheduler['deadline'] = state
    run.scheduler_log.append({'at': run.world.clock, 'kind': 'runtime_upgrade',
                              'from': 'interaction_priority', 'to': 'deadline_priority',
                              'backfilled': copy.deepcopy(state['pending'])})
    run.provenance.append({'run_id': run.run_id, 'at': run.world.clock,
                           'metadata': {'deadline_priority': True}})


def _deadline_exposed(run, actor):
    state = run.scheduler['deadline']
    row = next((r for r in state['pending'] if r['actor'] == actor), None)
    if row is not None:
        state['pending'].remove(row)
        run.scheduler_log.append({'at': run.world.clock, 'kind': 'deadline_exposed', **row})


def play(model: str, *, seed_path: Path, order: tuple[str, ...],
         summary: Callable[[Any], dict[str, Any]], title: str,
         turns_each: int = 4, provider: Any | None = None,
         spend: dict[str, Any] | None = None, artifact_dir: Path | None = None,
         resume_from: Path | None = None, time_aware: bool = False,
         until_clock: int | None = None, presentation_repair: Path | None = None,
         affordance_repair: Path | None = None,
         presence_repair: Path | None = None,
         interaction_priority: bool = False, deadline_priority: bool = False,
         request_gate: Callable[[], None] | None = None) -> AgentRun:
    """Run bounded model turns; a failed request preserves the last causal state.

    artifact_dir is a new, exclusive run directory. With it, every completed turn
    is checkpointed inside run.json. resume_from creates a NEW run that retains
    the original world, event prefix, complete session transactions and cursor.
    """
    if until_clock is not None and (type(until_clock) is not int or until_clock < 0):
        raise ValueError("until_clock must be a nonnegative world minute")
    if not order or turns_each < 0:
        raise ValueError("nonempty actor order and nonnegative turns_each required")
    if interaction_priority and not time_aware:
        raise ValueError("interaction priority requires time-aware scheduling")
    if deadline_priority and not (time_aware and interaction_priority):
        raise ValueError('deadline priority requires time-aware and interaction-priority scheduling')
    if resume_from is not None:
        saved = json.loads(Path(resume_from).read_text(encoding="utf-8"))
        cp = saved["checkpoint"]
        if tuple(cp["order"]) != order or cp["model"] != model:
            raise ValueError("resume model/order differ from checkpoint")
        world, log = restore(cp["state"])
        run = AgentRun(variant=f"agent-{model}", world=world, log=log, title=title,
                       items=saved["items"], spend=dict(saved.get("spend", {})),
                       history=cp["history"], cursor=cp["cursor"],
                       perception_cursors=copy.deepcopy(cp.get("perception_cursors", {})),
                       messages=saved.get("sessions", []),
                       scheduler=saved.get("checkpoint", {}).get("scheduler", {}),
                       scheduler_log=saved.get("scheduler_log", []),
                       provenance=copy.deepcopy(saved.get("provenance", [])))
        run.spend.pop("stopped_by", None)
        run.failure = {"resumed_from": str(resume_from)}
    else:
        world = load(seed_path)
        log = EventLog()
        run = AgentRun(variant=f"agent-{model}", world=world, log=log, title=title,
                       spend=dict(spend or {}))
    missing_cursors = [actor for actor in order if actor not in run.perception_cursors]
    for actor in missing_cursors:
        run.perception_cursors[actor] = 0
    if resume_from is not None and missing_cursors:
        run.scheduler_log.append({"at": world.clock, "kind": "legacy_perception_backfill",
                                  "actors": missing_cursors, "from_memory_index": 0})
    for actor, cursor in run.perception_cursors.items():
        if type(cursor) is not int or not 0 <= cursor <= len(world.memory.get(actor, [])):
            raise ValueError("invalid saved perception cursor")
    for actor, waiting in run.scheduler.get("blocked", {}).items():
        if "wake_on" not in waiting or "seen_event_count" not in waiting:
            waiting.setdefault("wake_on", "any")
            waiting.setdefault("seen_event_count", len(log))
            run.scheduler_log.append({"at": world.clock, "kind": "legacy_wait_contract_backfill",
                                      "actor": actor, "wake_on": waiting["wake_on"]})
        if (waiting["wake_on"] not in ("any", "direct")
                or type(waiting["seen_event_count"]) is not int
                or not 0 <= waiting["seen_event_count"] <= len(log)):
            raise ValueError("invalid saved wait attention contract")
    if presentation_repair is not None:
        if resume_from is None:
            raise ValueError("presentation repair requires an existing causal checkpoint")
        from .presentation_repair import apply_repairs
        apply_repairs(run, presentation_repair)
    if resume_from and not run.provenance and isinstance(run.spend.get("provenance"), dict):
        run.provenance.append({"run_id": saved.get("run_id"), "at": cp["state"]["clock"],
                               "metadata": copy.deepcopy(run.spend["provenance"])})
    if spend and isinstance(spend.get("provenance"), dict):
        run.provenance.append({"run_id": run.run_id, "at": world.clock,
                               "metadata": copy.deepcopy(spend["provenance"])})
    if affordance_repair is not None:
        if resume_from is None:
            raise ValueError('affordance repair requires an existing causal checkpoint')
        from .affordance_repair import apply_repairs
        apply_repairs(run, affordance_repair, seed_path)
    if presence_repair is not None:
        if resume_from is None:
            raise ValueError('presence repair requires an existing causal checkpoint')
        from .presence_repair import apply_repairs
        apply_repairs(run, presence_repair, seed_path)
    if run.scheduler.get("enabled") and not time_aware:
        raise ValueError("cannot resume a time-aware checkpoint in fixed polling mode")
    if time_aware and not run.scheduler.get("enabled"):
        run.scheduler = {
            "enabled": True, "rotation": run.cursor % len(order), "blocked": {},
            "next_available": {a: world.clock for a in order},
            "turns_by_actor": {a: (run.cursor + len(order) - 1 - i) // len(order)
                               for i, a in enumerate(order)},
            "min_decision_interval": 1,
        }
        run.scheduler_log.append({"at": world.clock,
            "kind": "runtime_upgrade" if resume_from else "scheduler_started",
            "from": "fixed_polling", "to": "interruptible_waiting", "cursor": run.cursor})
    focused = run.scheduler.get("interaction", {}).get("enabled", False)
    if focused and not interaction_priority:
        raise ValueError("checkpoint uses interaction priority; resume with interaction_priority=True")
    if interaction_priority and not focused:
        run.scheduler["interaction"] = {"enabled": True, "focus": None, "priority_streak": 0,
                                        "episode_seen": []}
        run.scheduler_log.append({"at": world.clock, "kind": "interaction_priority_enabled",
                                  "max_priority_streak": 3, "cursor": run.cursor})
    _deadline_setup(run, order, deadline_priority)
    run.model, run.order, run.turns_each = model, order, turns_each
    run.seed_path = str(seed_path)
    run.until_clock = until_clock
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
    if isinstance(llm, ChatProvider) and request_gate is not None:
        llm.request_gate = request_gate
    history = run.history
    run.summary = summary(run)
    if artifact_dir is not None:
        write_artifacts(run, artifact_dir, title)
    total = turns_each * len(order)
    while run.cursor < total:
        for event in drain(world, log, EFFECTS):
            run.items.append({"kind": "world", "at": event.at, "what": event.what,
                              "perceived": [(a["e"], a["v"]) for a in event.atoms
                                            if a.get("op") == "remember"]})
        if world.flags.get("stopped"):
            run.status = "world_endpoint"
            break
        if until_clock is not None and world.clock >= until_clock:
            run.status = "observation_boundary"
            break
        if time_aware:
            sched = run.scheduler
            # Exhaustion is an experiment boundary, never a reason to skip a person.
            if any(n >= turns_each for n in sched["turns_by_actor"].values()):
                run.status = "turn_limit"
                break
            for waiting_actor, waiting in list(sched["blocked"].items()):
                perceived = len(world.memory.get(waiting_actor, [])) > waiting["seen_memory_count"]
                if perceived and waiting.get("wake_on", "any") == "direct":
                    perceived = any(
                        any(a.get("op") == "remember" and a.get("e") == waiting_actor for a in event.atoms)
                        and (event.kind == "world" or waiting_actor in event.note.get("attention", [])
                             or waiting_actor in event.note.get("wake_attention", []))
                        for event in list(log)[waiting["seen_event_count"]:])
                waiting["seen_event_count"] = len(log)
                until = waiting.get("until")
                deadline = until is not None and world.clock >= until
                if perceived or deadline:
                    del sched["blocked"][waiting_actor]
                    run.scheduler_log.append({"at": world.clock, "kind": "wake",
                        "actor": waiting_actor, "reason": "new_perception" if perceived else "deadline",
                        "until": waiting["until"]})
            actor = None
            chosen_priority = False
            chosen_deadline = False
            interaction = sched.get("interaction", {})
            focus = interaction.get("focus")
            if deadline_priority and interaction['priority_streak'] < 3:
                pending = sorted(sched['deadline']['pending'], key=lambda r: (r['until'], r['seq']))
                row = next((r for r in pending if r['until'] <= world.clock
                            and r['actor'] not in sched['blocked']
                            and not sched['deadline']['boost_used'][r['actor']]
                            and sched['next_available'].get(r['actor'], world.clock) <= world.clock), None)
                if row is not None:
                    actor, chosen_priority, chosen_deadline = row['actor'], True, True
            if (interaction_priority and interaction["priority_streak"] < 3
                    and actor is None
                    and focus in order and focus not in sched["blocked"]
                    and sched["next_available"].get(focus, world.clock) <= world.clock):
                actor, chosen_priority = focus, True
            for offset in range(len(order)) if actor is None else ():
                candidate = order[(sched["rotation"] + offset) % len(order)]
                if (candidate not in sched["blocked"]
                        and sched["next_available"].get(candidate, world.clock) <= world.clock):
                    actor = candidate
                    break
            if actor is None:
                boundaries = [w["until"] for w in sched["blocked"].values()
                              if w.get("until") is not None and w["until"] > world.clock]
                boundaries += [at for a, at in sched["next_available"].items()
                               if a not in sched["blocked"] and at > world.clock]
                due = world.next_due()
                if due is not None and due > world.clock:
                    boundaries.append(due)
                if not boundaries:
                    # Voluntary indefinite waiting is a valid quiet state, not
                    # a story ending or a failure to schedule an available actor.
                    run.status = ("quiescent" if all(
                        a in sched["blocked"] and sched["blocked"][a].get("mode") == "perception"
                        for a in order) else "scheduler_deadlock")
                    break
                if until_clock is not None and until_clock > world.clock:
                    boundaries.append(until_clock)
                before = world.clock
                advance_to(world, log, min(boundaries))
                run.scheduler_log.append({"at": world.clock, "kind": "idle_advance",
                                          "from": before, "to": world.clock})
                run.summary = summary(run)
                if artifact_dir is not None:
                    write_artifacts(run, artifact_dir, title, refresh=True)
                continue
        else:
            actor = order[run.cursor % len(order)]
            chosen_priority = False
            chosen_deadline = False
        started_at = world.clock
        step = run.cursor + 1
        memory_count_before = len(world.memory.get(actor, []))
        n_recent = max(6, memory_count_before - run.perception_cursors[actor])
        next_focus = None
        decision_signature = None
        try:
            event_start = len(log)
            capability = scheduler_enabled.set(time_aware)
            try:
                turn = agent_turn(world, log, actor, llm, history, effects=EFFECTS, n_recent=n_recent)
            finally:
                scheduler_enabled.reset(capability)
        except ProviderPaused as exc:
            run.status = 'off_peak_pause'
            run.failure = {'reason': str(exc), 'resume_after': exc.resume_after,
                           'actor': actor, 'step': step,
                           'attempts_made': exc.attempts_made,
                           'usage_unknown': exc.attempts_made > 0,
                           'unsubmitted_request_context': exc.context}
            run.spend['stopped_by'] = 'off_peak_window'
            run.scheduler_log.append({'kind': 'paid_window_pause', 'at': world.clock,
                                      'resume_after': exc.resume_after,
                                      'attempts_made': exc.attempts_made})
            break
        except (DecisionParseError, ProviderError) as exc:
            context = getattr(exc, "context", {})
            terminal = isinstance(exc, ProviderError)
            metadata = copy.deepcopy(getattr(exc, 'metadata', {})) if terminal else {}
            reason = ({'required_tool_missing': 'provider 已回复，但缺少必需工具；本轮未执行',
                       'http_rejected': 'provider 拒绝请求（HTTP非重试拒绝）',
                       'transport_exhausted': 'provider 调用失败，重试预算耗尽'}.get(
                           metadata.get('kind'), 'provider 调用失败（重试状态未知）')
                      if terminal else "模型的工具调用无法解析")
            run.items.append({
                "kind": "turn", "at": world.clock, "actor": actor, "verb": "-",
                "target": "", "to": "", "ok": False, "texts": [], "reason": reason,
                "hints": [], "note": {"provider_failure": metadata} if terminal else {},
                "context": context.get("block", block(world, actor)),
                "context_used": True, "decided_by": "agent", "step": step,
                "raw": getattr(exc, "raw", ""), "latency": getattr(exc, 'latency', 0.0),
                "prompt": context, "usage": getattr(exc, "usage", {}),
                "request_messages": context.get("request_messages", []),
                "request_tools": context.get("request_tools", []),
            })
            _charge(run, getattr(exc, "usage", {}))
            if terminal:
                run.status = "provider_failed"
                run.failure = {"actor": actor, "step": step, "reason": str(exc),
                               "provider_failure": metadata}
                run.spend["stopped_by"] = "provider_failure"
                break
            # A parse rejection still contains a model response to this request;
            # Terminal failures above retain the scheduling opportunity; their
            # metadata separately records whether a response was received.
            run.perception_cursors[actor] = memory_count_before
            if deadline_priority:
                _deadline_exposed(run, actor)
            run.cursor += 1
        else:
            if deadline_priority:
                _deadline_exposed(run, actor)
            # Mark only the pre-request prefix. The action's own new receipt and
            # any in-flight world deliveries remain unread for the next request.
            run.perception_cursors[actor] = memory_count_before
            if interaction_priority and turn.receipt.ok:
                decision_signature = json.dumps([actor, turn.decision.verb, turn.decision.args],
                                                ensure_ascii=False, sort_keys=True)
                candidates = turn.receipt.event.note.get("attention", []) if turn.receipt.event else []
                next_focus = next((a for a in candidates if a in order), None)
                event = turn.receipt.event
                target = event.note.get("target") if event else None
                concrete = target in world.entities and world.kind_of(target) != "person"
                changed = event and any(a["op"] not in ("remember", "clock") for a in event.atoms)
                # A concrete short activity may continue. Unaddressed chatter
                # does not grant every background actor its own speech episode.
                if next_focus is None and (concrete or changed):
                    next_focus = actor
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
            if time_aware and turn.receipt.ok and turn.decision.verb == "wait" and "until" in turn.decision.args:
                perception = is_perception_wait(turn.decision.args["until"])
                until = None if perception else parse_until(turn.decision.args["until"], turn.at, world.date)
                if perception or until > world.clock:
                    run.scheduler["blocked"][actor] = {
                        "mode": "perception" if perception else "timed", "until": until,
                        "wake_on": wait_wake_on(turn.decision.args), "seen_event_count": len(log),
                        "seen_memory_count": len(world.memory.get(actor, []))}
                    run.scheduler_log.append({"at": world.clock, "kind": "voluntary_wait",
                                              "actor": actor, "until": until})
                    if deadline_priority and not perception:
                        state = run.scheduler['deadline']
                        state['pending'].append({'actor': actor, 'until': until,
                                                  'seq': state['next_seq'],
                                                  'wait_event_id': turn.receipt.event.id})
                        state['next_seq'] += 1
            if _charge(run, turn.decision.usage):
                run.status = "spend_ceiling"
                run.spend["stopped_by"] = "spend_ceiling"
        if time_aware:
            if deadline_priority:
                if not chosen_priority:
                    run.scheduler['deadline']['boost_used'][actor] = False
                elif chosen_deadline:
                    run.scheduler['deadline']['boost_used'][actor] = True
            if not interaction_priority or not chosen_priority:
                run.scheduler["rotation"] = (order.index(actor) + 1) % len(order)
            run.scheduler["turns_by_actor"][actor] += 1
            run.scheduler["next_available"][actor] = max(
                world.clock, started_at + run.scheduler["min_decision_interval"])
            if interaction_priority:
                interaction = run.scheduler["interaction"]
                interaction["priority_streak"] = interaction["priority_streak"] + 1 if chosen_priority else 0
                seen = interaction.get("episode_seen", []) if chosen_priority and not chosen_deadline else []
                if decision_signature is not None:
                    repeated = decision_signature in seen
                    seen = [*seen, decision_signature]
                    if repeated:
                        next_focus = None
                interaction["episode_seen"] = seen[-4:]
                # A recipient may still carry its old wait block until the next
                # loop processes the just-delivered perception. Retain that
                # pending focus; normal wake/ready/cadence checks remain decisive.
                interaction["focus"] = (None if next_focus == actor and actor in run.scheduler["blocked"]
                                        else next_focus)
                run.scheduler_log.append({"at": world.clock, "kind": "interaction_decision",
                                          "actor": actor, "selection": ("deadline" if chosen_deadline else
                                                                          "priority" if chosen_priority else "round_robin"),
                                          "priority_streak": interaction["priority_streak"],
                                          "next_focus": interaction["focus"]})
        run.summary = summary(run)
        if artifact_dir is not None:
            write_artifacts(run, artifact_dir, title, refresh=True)
        if run.spend.get("stopped_by"):
            break
    if run.status == "running" and until_clock is not None and world.clock >= until_clock:
        # A final-budget action can land exactly on the observation boundary:
        # process effects due at its legal settlement before taking evidence.
        for event in drain(world, log, EFFECTS):
            run.items.append({"kind": "world", "at": event.at, "what": event.what,
                              "perceived": [(a["e"], a["v"]) for a in event.atoms
                                            if a.get("op") == "remember"]})
        if world.flags.get("stopped"):
            run.status = "world_endpoint"
    if run.status == "running":
        run.status = ("observation_boundary" if until_clock is not None and world.clock >= until_clock
                      else "turn_limit")
    run.summary = summary(run)
    if artifact_dir is not None:
        write_artifacts(run, artifact_dir, title, refresh=True)
    return run


def write_artifacts(run: AgentRun, out: Path, transcript_title: str, *,
                    refresh: bool = False) -> Path:
    """Four audit artifacts; only their owning run may refresh a live directory."""
    ownership_error = None
    if not refresh:
        out.mkdir(parents=True, exist_ok=False)
    else:
        try:
            prior_text = read_ownership_text(out / "run.json")
        except PermissionError as exc:
            ownership_error = exc
        else:
            cached = run._artifact_owner
            if (cached is None or cached[0] != out.resolve() or cached[1] != run.run_id
                    or cached[2] != prior_text):
                prior = json.loads(prior_text)
                if prior.get("run_id") != run.run_id:
                    raise FileExistsError("artifact directory belongs to another run")
    payload = {
        "run_id": run.run_id, "status": run.status, "failure": run.failure,
        "observation": {"until_clock": run.until_clock, "actual_clock": run.world.clock,
                        "crossed_by_action": run.until_clock is not None and run.world.clock > run.until_clock},
        "summary": run.summary, "spend": run.spend, "items": run.items,
        "digest": run.world.digest(), "sessions": run.messages,
        "scheduler_log": run.scheduler_log, "provenance": run.provenance,
        "checkpoint": {"state": snapshot(run.world, run.log),
                       "history": run.history, "cursor": run.cursor,
                       "perception_cursors": run.perception_cursors,
                       "model": run.model, "order": list(run.order),
                       "turns_each": run.turns_each, "seed_path": run.seed_path,
                       "scheduler": run.scheduler, "until_clock": run.until_clock},
    }
    contents = {
        "transcript.md": transcript(run, transcript_title),
        "context.md": context_view(run),
        "events.jsonl": dump_log(run.log),
        # Compact JSON uses the stdlib C encoder; retain every checkpoint value.
        "run.json": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
    }
    if ownership_error is not None:
        _recover_artifacts(run, out, payload, contents, ownership_error, 'ownership_read')
    try:
        _write_bundle(out, contents)
    except PermissionError as exc:
        if not hasattr(exc, 'artifact_tmp'):
            raise
        _recover_artifacts(run, out, payload, contents, exc, 'replace', Path(exc.artifact_tmp).resolve())
    run._artifact_owner = (out.resolve(), run.run_id, contents['run.json'])
    return out


def _recover_artifacts(run, out, payload, contents, exc, stage, retained=None):
    recovery = out.resolve().with_name(out.name + '-recovery-' + uuid.uuid4().hex)
    failure = {'kind': 'artifact_write', 'stage': stage, 'ownership_verified': stage != 'ownership_read',
               'source_dir': str(out.resolve()), 'recovery_dir': str(recovery),
               'error': str(exc), 'previous_failure': copy.deepcopy(run.failure)}
    run.status, run.failure = 'artifact_failed', failure
    payload['status'], payload['failure'] = run.status, failure
    sha = hashlib.sha256(retained.read_bytes()).hexdigest() if retained is not None else None
    message = f'Artifact {stage} failed; recovery directory {recovery}'
    if retained is not None:
        failure.update({'retained_tmp': str(retained), 'retained_tmp_sha256': sha})
        message += f'; retained complete temporary file {retained} (sha256={sha})'
    try:
        recovery.mkdir(parents=False, exist_ok=False)
        if retained is None:
            # Ownership was never established. Do not touch the source directory,
            # even to put a temporary checkpoint there. Preserve it in recovery.
            retained = recovery / ('.run.json.unverified-' + uuid.uuid4().hex + '.tmp')
            retained.write_text(contents['run.json'], encoding='utf-8')
            sha = hashlib.sha256(retained.read_bytes()).hexdigest()
            failure.update({'retained_tmp': str(retained), 'retained_tmp_sha256': sha})
            message += f'; retained complete temporary file {retained} (sha256={sha})'
        contents['run.json'] = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
        _write_bundle(recovery, contents)
    except Exception as recovery_error:
        # No cleanup: completed files and temporary payloads remain evidence.
        remnants = []
        if recovery.is_dir():
            for path in sorted(recovery.iterdir()):
                if path.is_file():
                    try:
                        digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    except OSError as read_error:
                        digest = f'unreadable ({read_error})'
                    remnants.append(f'{path.resolve()} sha256={digest}')
        message += f'; recovery write also failed: {recovery_error}; retained: ' + '; '.join(remnants)
    raise ArtifactWriteError(message, recovery_dir=recovery,
                             retained_tmp=retained, retained_sha256=sha) from exc


def _write_bundle(out, contents):
    # run.json commits first: it is the resumable, authoritative checkpoint, and
    # the human-readable views are pure functions of it. Committing the record
    # before any view means an interrupted bundle can only ever be missing
    # views -- never carry a view newer than the record it renders. This is
    # enforced here, not by caller dict order, so both write_artifacts and
    # diagnose_evidence.save inherit it without duplicating the rule.
    ordered = {}
    if 'run.json' in contents:
        ordered['run.json'] = contents['run.json']
    ordered.update((name, text) for name, text in contents.items() if name != 'run.json')
    for name, text in ordered.items():
        tmp = out / ("." + name + "." + uuid.uuid4().hex + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        try:
            replace_with_retry(tmp, out / name)
        except PermissionError as exc:
            exc.artifact_tmp = tmp
            raise
