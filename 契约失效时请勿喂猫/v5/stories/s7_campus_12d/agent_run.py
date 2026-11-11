"""校园模型入口：会话、失败保存与续跑交给共享回路。"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from stories.agent_loop import AgentRun, play, write_artifacts as write_run
from .scenario import DEFAULT_SEED, summary

ORDER = ("chen_mo", "lin_yao", "tang_xiaolan", "teacher_fang", "ji_feng",
         "old_zhou", "chen_mother", "wang_shouyi", "wang_licheng", "reporter_xu")
TITLE = "《契约失效时请勿喂猫》"


def play_agents(model, turns_each=8, seed_path=DEFAULT_SEED, order=ORDER,
                provider=None, spend=None, **kwargs):
    return play(model, seed_path=seed_path, order=order, summary=summary,
                title=TITLE, turns_each=turns_each, provider=provider, spend=spend, **kwargs)


def write_artifacts(run: AgentRun, tag: str) -> Path:
    out = Path(__file__).with_name("runs") / f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{time.time_ns()}-{tag}"
    return write_run(run, out, "校园长弧模型轨迹")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    model = argv[0] if argv else os.environ.get("V5_MODEL", "deepseek-flash")
    turns = int(argv[1]) if len(argv) > 1 else 8
    tag = model.replace("/", "_")
    out = Path(__file__).with_name("runs") / f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{time.time_ns()}-{tag}"
    run = play_agents(model, turns_each=turns, artifact_dir=out)
    print(f"{run.summary['结局']}；轨迹：{out}")
    return 0 if run.status not in ("provider_failed", "startup_failed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
