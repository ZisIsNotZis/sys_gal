"""《快递站》的模型入口；模型回合预算不等于三日故事验收。"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from stories.agent_loop import AgentRun, play, write_artifacts as write_run
from .scenario import DEFAULT_SEED, summary

ORDER = ("parcel_customer", "new_clerk", "senior_clerk", "delivery_driver",
         "station_owner", "local_neighbor")
TITLE = "《快递站》"


def play_agents(model, turns_each=8, seed_path=DEFAULT_SEED, order=ORDER,
                provider=None, spend=None, **kwargs):
    return play(model, seed_path=seed_path, order=order, summary=summary,
                title=TITLE, turns_each=turns_each, provider=provider, spend=spend, **kwargs)


def write_artifacts(run: AgentRun, tag: str) -> Path:
    out = Path(__file__).with_name("runs") / f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{time.time_ns()}-{tag}"
    return write_run(run, out, "《快递站》模型轨迹")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    model = argv[0] if argv else os.environ.get("V5_MODEL", "deepseek-flash")
    turns = int(argv[1]) if len(argv) > 1 else 8
    run = play_agents(model, turns_each=turns)
    out = write_artifacts(run, model.replace("/", "_"))
    print(f"{run.summary['结局']}；轨迹：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
