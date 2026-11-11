"""A bounded, gated story experiment with live checkpoints and complete evidence.

The console reports where evidence was saved, never that a story was successful.
Read the trajectory before deciding whether to continue or run a new comparison.
"""
from __future__ import annotations

import argparse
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


def gates():
    commands = [
        ["-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
        ["scripts/v5_lint.py", "--strict"],
        ["scripts/anti_cheat.py", "--verbose"],
        ["scripts/pack_trajectory.py", "check"],
    ]
    for command in commands:
        subprocess.run([sys.executable, *command], cwd=ROOT, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", choices=[p.parent.name for p in (ROOT / "stories").glob("*/agent_run.py")])
    parser.add_argument("--turns", type=int, default=12, help="total rounds per actor, including resumed prefix")
    parser.add_argument("--thinking", choices=("none", "low"), default="none")
    parser.add_argument("--tag", default="observed")
    parser.add_argument("--resume", type=Path)
    args = parser.parse_args(argv)
    if args.turns < 1 or args.turns > 1000:
        parser.error("round budget must be between 1 and 1000")
    if not all(c.isalnum() or c in "-_" for c in args.tag):
        parser.error("tag must contain only letters, digits, hyphen or underscore")
    gates()
    module = importlib.import_module(f"stories.{args.story}.agent_run")
    os.environ["V5_REASONING_EFFORT"] = args.thinking
    out = ROOT / "stories" / args.story / "runs" / (
        f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{uuid.uuid4().hex[:8]}-{args.tag}")
    spend = {"granted_by": "user, autonomous project takeover 2026-11-11",
             "grant": "DeepSeek story experiments with full trajectory inspection between runs",
             "model": "deepseek-flash", "reasoning_effort": args.thinking,
             "round_limit": args.turns, "pricing": "not estimated"}
    run = module.play_agents("deepseek-flash", turns_each=args.turns, spend=spend,
                             artifact_dir=out, resume_from=args.resume)
    for command in ("pack", "check"):
        subprocess.run([sys.executable, "scripts/pack_trajectory.py", command], cwd=ROOT, check=True)
    print(json.dumps({"artifact_dir": str(out), "status": run.status,
                      "summary": run.summary, "spend": run.spend}, ensure_ascii=False), flush=True)
    return 2 if run.status == "provider_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
