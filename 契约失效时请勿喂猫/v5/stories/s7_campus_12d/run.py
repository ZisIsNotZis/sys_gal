"""离线可达性，不代表模型已活过十二天：python -m stories.s7_campus_12d.run。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from engine.events import dump_log
from stories.common import context_view, transcript
from .scenario import play


def main(argv=None):
    variants = (argv if argv is not None else sys.argv[1:]) or ["a", "b"]
    out = Path(__file__).with_name("runs")
    out.mkdir(exist_ok=True)
    for variant in variants:
        run = play(variant)
        (out / f"{variant}.md").write_text(transcript(run, "校园长弧：离线物理可达性"), encoding="utf-8")
        (out / f"{variant}.context.md").write_text(context_view(run), encoding="utf-8")
        (out / f"{variant}.json").write_text(json.dumps({"events": run.log.to_json(), "summary": run.summary}, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / f"{variant}.events.json").write_text(dump_log(run.log), encoding="utf-8")
        print(f"{variant}: {run.summary['结局']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
