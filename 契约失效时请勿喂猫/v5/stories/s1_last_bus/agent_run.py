"""《末班车》的模型API；命令行统一经过门禁、逐回合存档和打包检查。

历史模型运行及授权保留在原始工件和git历史，不作为新模型的价格或授权。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from stories.agent_loop import AgentRun, play, write_artifacts as write_run

from .scenario import DEFAULT_SEED, summary

HERE = Path(__file__).with_name("runs")
TITLE = "《末班车》"
ORDER = ("jia", "yi", "driver")

def authorized_spend(model: str) -> dict:
    """Historical one-shot grants are archived, never current model pricing."""
    raise ValueError("历史一次性模型授权已经归档；请经 main 使用统一门禁、当前授权与实际用量记录")


def play_agents(model: str, turns_each: int = 3, seed_path: Path = DEFAULT_SEED,
                order: tuple[str, ...] = ORDER,
                provider=None, spend: dict | None = None, **kwargs) -> AgentRun:
    return play(model, seed_path=seed_path, order=order, summary=summary,
                title=TITLE, turns_each=turns_each, provider=provider, spend=spend, **kwargs)


def write_artifacts(run: AgentRun, tag: str) -> Path:
    out = HERE / f"agent-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}-{tag}"
    return write_run(run, out, "《末班车》模型试点轨迹")


def main(argv: list[str] | None = None) -> int:
    from stories.cli import main_for
    return main_for("s1_last_bus", argv)


if __name__ == "__main__":
    raise SystemExit(main())
