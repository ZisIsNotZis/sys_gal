"""A bounded, gated story experiment with live checkpoints and complete evidence.

The console reports where evidence was saved, never that a story was successful.
Read the trajectory before deciding whether to continue or run a new comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


from engine.agent import MODEL


def gates():
    commands = [
        ["-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
        ["scripts/v5_lint.py", "--strict"],
        ["scripts/anti_cheat.py", "--verbose"],
        ["scripts/pack_trajectory.py", "check"],
    ]
    for command in commands:
        subprocess.run([sys.executable, *command], cwd=ROOT, check=True)


def minimum_resume_turns(path: Path) -> int:
    """Mirror both cumulative budget stops before gates or condition migration."""
    try:
        cp = json.loads(path.read_text(encoding='utf-8'))['checkpoint']
        cursor, order = cp['cursor'], cp['order']
        scheduler = cp.get('scheduler', {})
        if not isinstance(scheduler, dict):
            raise ValueError('invalid checkpoint scheduler')
        counts = scheduler.get('turns_by_actor', {})
        if (type(cursor) is not int or cursor < 0 or not isinstance(order, (list, tuple))
                or not order or not isinstance(counts, dict)
                or any(type(n) is not int or n < 0 for n in counts.values())):
            raise ValueError('invalid checkpoint budget fields')
        return max(cursor // len(order) + 1, max(counts.values(), default=0) + 1)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError('无法读取检查点累计回合预算；请核对原检查点') from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", choices=[p.parent.name for p in (ROOT / "stories").glob("*/agent_run.py")])
    parser.add_argument("--turns", type=int, default=12,
                        help="每位演员的累计行动上限，含续跑前缀；任一演员达到即全局停止，不是新增回合数")
    parser.add_argument("--thinking", choices=("none",), default="none")
    parser.add_argument("--speech-style", choices=("baseline", "everyday"), default="baseline",
                        help="optional speech-form condition; does not alter identity or world facts")
    parser.add_argument("--tag", default="observed")
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--presentation-repair", type=Path,
                        help="explicit recorded prose-only correction, requires --resume")
    parser.add_argument("--affordance-repair", type=Path,
                        help="explicit recorded fixed-object/pen-support migration, requires --resume")
    parser.add_argument("--presence-repair", type=Path,
                        help="explicit recorded scene-exit capability migration, requires --resume")
    parser.add_argument("--until-clock", type=int, help="observation boundary in seed-relative minutes")
    parser.add_argument("--interaction-priority", action="store_true",
                        help="opt into at most three focused decisions between fair round-robin decisions")
    parser.add_argument('--deadline-priority', action='store_true',
                        help='opt into bounded decision opportunities for self-chosen timed waits; requires --interaction-priority')
    args = parser.parse_args(argv)
    if args.presentation_repair and not args.resume:
        parser.error("--presentation-repair requires --resume")
    if args.affordance_repair and not args.resume:
        parser.error("--affordance-repair requires --resume")
    if args.deadline_priority and not args.interaction_priority:
        parser.error('--deadline-priority requires --interaction-priority')
    if args.presence_repair and not args.resume:
        parser.error("--presence-repair requires --resume")
    if args.turns < 1 or args.turns > 1000:
        parser.error("round budget must be between 1 and 1000")
    if not all(c.isalnum() or c in "-_" for c in args.tag):
        parser.error("tag must contain only letters, digits, hyphen or underscore")
    if args.resume:
        try:
            floor = minimum_resume_turns(args.resume)
        except ValueError as exc:
            parser.error(str(exc))
        if args.turns < floor:
            parser.error(f'--turns 是每位演员累计上限，续跑至少需要 {floor}；'
                         '本次未运行门禁、调用模型或接入资源')
    gates()
    module = importlib.import_module(f"stories.{args.story}.agent_run")
    os.environ["V5_REASONING_EFFORT"] = args.thinking
    os.environ["V5_SPEECH_STYLE"] = args.speech_style
    out = ROOT / "stories" / args.story / "runs" / (
        f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{uuid.uuid4().hex[:8]}-{args.tag}")
    source_hash = hashlib.sha256()
    for home in (ROOT / "engine", ROOT / "library", ROOT / "scripts", ROOT / "stories"):
        for path in sorted(home.rglob("*")):
            if path.suffix not in (".py", ".yml") or "runs" in path.relative_to(ROOT).parts:
                continue
            source_hash.update(path.relative_to(ROOT).as_posix().encode("utf-8") + b"\0")
            source_hash.update(path.read_bytes())
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.strip()
    seed_bytes = Path(module.DEFAULT_SEED).read_bytes()
    spend = {"granted_by": "user, autonomous project takeover 2026-12-15",
             "grant": "Local story experiments with full trajectory inspection between runs",
             "model": MODEL, "reasoning_effort": args.thinking,
             "round_limit": args.turns, "pricing": "not estimated",
             "provenance": {"code_commit": commit, "code_sha256": source_hash.hexdigest(),
                            "configured_seed_sha256": hashlib.sha256(seed_bytes).hexdigest(),
                            "configured_seed_text": seed_bytes.decode("utf-8"),
                            "thinking": args.thinking, "speech_style": args.speech_style, "round_limit": args.turns,
                            "time_aware": True, "until_clock": args.until_clock,
                            "interaction_priority": args.interaction_priority,
                            "deadline_priority": args.deadline_priority,
                            "resume_from": str(args.resume) if args.resume else None}}
    if args.affordance_repair:
        repair_bytes = args.affordance_repair.read_bytes()
        spend['provenance'].update({
            'affordance_repair': str(args.affordance_repair),
            'affordance_repair_sha256': hashlib.sha256(repair_bytes).hexdigest(),
            'affordance_repair_spec': json.loads(repair_bytes)})
    if args.presence_repair:
        repair_bytes = args.presence_repair.read_bytes()
        spend['provenance'].update({
            'presence_repair': str(args.presence_repair),
            'presence_repair_sha256': hashlib.sha256(repair_bytes).hexdigest(),
            'presence_repair_spec': json.loads(repair_bytes)})
    from stories.paid_window import require_off_peak
    spend['provenance']['paid_window'] = 'Beijing weekday 09:00-12:00,14:00-18:00 excluded; weekends and verified 2026 holidays exempt; 120-second safety margin'
    run = module.play_agents(MODEL, turns_each=args.turns, spend=spend,
                             request_gate=require_off_peak,
                             artifact_dir=out, resume_from=args.resume,
                             time_aware=True, until_clock=args.until_clock,
                             interaction_priority=args.interaction_priority,
                             **({'deadline_priority': True} if args.deadline_priority else {}),
                             **({"presentation_repair": args.presentation_repair}
                                if args.presentation_repair else {}),
                             **({"affordance_repair": args.affordance_repair}
                                if args.affordance_repair else {}),
                             **({"presence_repair": args.presence_repair}
                                if args.presence_repair else {}))
    for command in ("pack", "check"):
        subprocess.run([sys.executable, "scripts/pack_trajectory.py", command], cwd=ROOT, check=True)
    print(json.dumps({"artifact_dir": str(out), "status": run.status, "speech_style": args.speech_style,
                      "summary": {k: v for k, v in run.summary.items() if not isinstance(v, list)},
                      "usage_cumulative": {k: run.spend.get(k) for k in
                      ("prompt_tokens", "completion_tokens", "total_tokens",
                       "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")}},
                     ensure_ascii=False), flush=True)
    return 2 if run.status in ("provider_failed", "scheduler_deadlock", "spend_ceiling") else 0


if __name__ == "__main__":
    raise SystemExit(main())
