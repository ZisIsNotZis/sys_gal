#!/usr/bin/env python3
"""最小回放入口（#1619 建议补进 `v5/scripts/`）。

用法（在 `契约失效时请勿喂猫/v5` 下）：

    python3 scripts/replay_run.py <unpack 出来的目录> [--seed run.json|stories/<story>/seed.yml]

判据：在初始世界上逐事件重演原子效果，每条事件的 `note.digest_after` 必须等于
重演后的 `world.digest()`；任何一条不符即以非零退出，并打出首个不符的事件。

种子默认取 `run.json` 里的 `configured_seed_text`（模型局记下的当时那份）；
没有内嵌种子时退到仓里的 `stories/<story>/seed.yml`——**那条通常回放不出来**，
脚本会明确说「用的是仓里的种子，可能不是当时那份」，不假装成功。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import yaml  # noqa: E402
from engine.core import apply_atom  # noqa: E402
from engine.seed import build  # noqa: E402


def find_string(fh, key):
    """在文件里流式找 `key` 后的一个 JSON 字符串（run.json 可到 GB 级）。"""
    dec = json.JSONDecoder()
    fh.seek(0)
    carry, base, keyb = b"", 0, key.encode("utf-8")
    while True:
        chunk = fh.read(1 << 20)
        if not chunk:
            return None
        buf = carry + chunk
        at = buf.find(keyb)
        while at >= 0:
            start = base - len(carry) + at + len(keyb)
            fh.seek(start)
            head = fh.read(4 << 20).decode("utf-8", "replace")
            rest = head.lstrip()
            if rest.startswith(":"):
                rest = rest[1:].lstrip()
                if rest.startswith('"'):
                    quote = len(head) - len(rest)
                    try:
                        value, _ = dec.raw_decode(head[quote:])
                    except json.JSONDecodeError:
                        value = None
                    if isinstance(value, str):
                        return value
            at = buf.find(keyb, at + 1)
        base += len(chunk)
        carry = buf[-(len(keyb) - 1):] if len(keyb) > 1 else b""


def load_events(path: Path):
    """events.jsonl 实际是「一行一个 JSON 数组」或「一行一个对象」，两种都吃。"""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        rows = [parsed] if isinstance(parsed, dict) else parsed
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", help="pack_trajectory.py unpack 出来的目录")
    ap.add_argument("--seed", default=None,
                    help="run.json（内嵌种子，默认）或 stories/<story>/seed.yml")
    args = ap.parse_args(argv)

    run_dir = Path(args.run_dir)
    run_json = run_dir / "run.json"
    events_path = run_dir / "events.jsonl"
    if not events_path.is_file():
        cand = sorted(run_dir.glob("*.events.json"))
        if not cand:
            print(f"{run_dir} 里没有事件账（events.jsonl 或 *.events.json）", file=sys.stderr)
            return 2
        events_path = cand[0]

    rows = load_events(events_path)
    if not rows:
        print("事件账为空：这是一条零事件的 run，不构成回放证据（不是通过）")
        return 2

    story = None
    seed_text = None
    if args.seed and args.seed.endswith(".yml"):
        seed_text = Path(args.seed).read_text(encoding="utf-8")
        print(f"种子：{args.seed}（仓里那一份，可能不是当时那份）")
    else:
        if run_json.is_file():
            with run_json.open("rb") as fh:
                seed_text = find_string(fh, '"configured_seed_text"')
        if seed_text:
            print("种子：run.json 内的 configured_seed_text（当时那份）")
        else:
            # 退路：从包名推故事名
            story = run_dir.name.split("-")[0]
            fallback = HERE / "stories" / story / "seed.yml"
            if not fallback.is_file():
                print("没有内嵌种子，也找不到 stories/<story>/seed.yml", file=sys.stderr)
                return 2
            seed_text = fallback.read_text(encoding="utf-8")
            print(f"种子：{fallback}（**仓里那一份，可能不是当时那份**）")

    world = build(yaml.safe_load(seed_text))
    matched = 0
    for row in rows:
        try:
            for atom in row.get("atoms", ()):
                apply_atom(world, atom)
        except Exception as exc:  # 引擎在这个世界上拒绝了这个原子
            # 这不是「重放不一致」，是引擎在重演中途报错（例如 s6 的
            # parcel-morning-continuity：那条 run 是在畸形世界上跑的）。
            # 读得到一句判词，不是一段 traceback。
            print(f"引擎报错：事件 #{row.get('id')} at={row.get('at')} "
                  f"{row.get('what')}（{row.get('kind')}）")
            print(f"{type(exc).__name__}: {exc}")
            print(f"闭合 {matched}/{len(rows)}（这一局不能判为通过，也不能算作种子不对）")
            return 2
        recorded = row.get("note", {}).get("digest_after")
        if recorded is None:
            continue
        if world.digest() != recorded:
            print(f"重放不一致：事件 #{row.get('id')} at={row.get('at')} "
                  f"{row.get('what')}（{row.get('kind')}）")
            print(f"闭合 {matched}/{len(rows)}")
            return 1
        matched += 1
    print(f"闭合 {matched}/{len(rows)}")
    return 0 if matched == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
