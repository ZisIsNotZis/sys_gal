"""解析：把种子文件变成世界。

引擎只认这个形状，不认识任何故事名词；缺父、成环、状态键未登记都直接报错。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .core import Entity, World


#: 每个区段允许的字段。多写一个字段就是错误，不许静默丢弃。
ALLOWED = {
    "places": {"id", "name", "kind", "parent", "prose", "state", "aliases"},
    "people": {"id", "name", "kind", "parent", "prose", "identity", "knows",
               "believes", "reads_hands", "state", "aliases"},
    "objects": {"id", "name", "kind", "parent", "prose", "state", "aliases"},
}

TOP_LEVEL = {"story", "date", "start_clock", "places", "people", "objects", "schedule"}
SCHEDULE_FIELDS = {"at", "effect"}
EFFECT_FIELDS = {"kind", "place", "station", "who", "item", "about"}


def validate_shape(seed: dict[str, Any]) -> None:
    """Reject ignored data before a world or schedule can be partially built."""
    if not isinstance(seed, dict):
        raise ValueError("种子必须是一个映射")
    extra = set(seed) - TOP_LEVEL
    if extra:
        raise ValueError(f"种子顶层字段不认识：{sorted(extra)}")
    ids: set[str] = set()
    for section in ("places", "people", "objects"):
        for row in seed.get(section, []):
            _check_shape(section, row)
            if row["id"] in ids:
                raise ValueError(f"实体重复：{row['id']}")
            ids.add(row["id"])
    for item in seed.get("schedule", []):
        if not isinstance(item, dict) or set(item) != SCHEDULE_FIELDS:
            raise ValueError("排程只允许 at 与 effect，且两者都必须存在")
        effect = item["effect"]
        if not isinstance(effect, dict) or "kind" not in effect or set(effect) - EFFECT_FIELDS:
            raise ValueError("排程效果字段不认识或缺少 kind")
        if not isinstance(item["at"], int) or isinstance(item["at"], bool):
            raise ValueError("排程 at 必须是整数分钟")


def _check_shape(section: str, row: dict[str, Any]) -> None:
    extra = set(row) - ALLOWED[section]
    if extra:
        raise ValueError(
            f"种子字段不认识：{section}.{row.get('id', '?')} 多了 {sorted(extra)}；"
            f"允许的是 {sorted(ALLOWED[section])}"
        )


def build(seed: dict[str, Any]) -> World:
    validate_shape(seed)
    world = World(start=int(seed.get("start_clock", 0)), date=str(seed.get("date", "")))
    rows: list[dict[str, Any]] = []
    for section in ("places", "people", "objects"):
        for row in seed.get(section, []):
            _check_shape(section, row)
    for row in seed.get("places", []):
        rows.append({**row, "kind": row.get("kind", "place")})
    for row in seed.get("people", []):
        rows.append({**row, "kind": row.get("kind", "person")})
    for row in seed.get("objects", []):
        rows.append({**row, "kind": row.get("kind", "object")})

    pending = list(rows)
    while pending:
        progressed = False
        for row in list(pending):
            parent = row.get("parent")
            if parent is not None and parent not in world.entities:
                continue
            world.add(
                Entity(id=row["id"], kind=row["kind"], name=row["name"],
                       prose=row.get("prose", ""),
                       aliases=tuple(row.get("aliases", ())),
                       identity=row.get("identity", "")),
                parent=parent,
                state=row.get("state"),
            )
            world.knowledge.setdefault(row["id"], []).extend(row.get("knows", []))
            world.hand_readers.setdefault(row["id"], {}).update(row.get("reads_hands", {}))
            world.beliefs.setdefault(row["id"], []).extend(
                [[b["about"], b["says"]] for b in row.get("believes", [])])
            pending.remove(row)
            progressed = True
        if not progressed:
            raise ValueError(f"种子的父子关系成环或指向不存在的父：{[r['id'] for r in pending]}")

    world.validate_topology()
    for item in seed.get("schedule", []):
        world.schedule_effect(int(item["at"]), dict(item["effect"]))
    return world


def load(path: str | Path) -> World:
    with open(path, encoding="utf-8") as fh:
        return build(yaml.safe_load(fh))


def state_keys(seed: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for section in ("places", "people", "objects"):
        for row in seed.get(section, []):
            keys.update((row.get("state") or {}).keys())
    return keys


def entity_names(seed: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for section in ("places", "people", "objects"):
        for row in seed.get(section, []):
            names.add(row["id"])
            names.add(row["name"])
    return names
