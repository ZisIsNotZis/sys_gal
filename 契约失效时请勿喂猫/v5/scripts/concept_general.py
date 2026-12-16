"""通用性检查：库里的每个动词，究竟被几支**世界**真的用到。

`v5_lint.check_concepts` 核的是 `library/concepts.py` 里手写的 `used_by` 元组：
它只要求点名两支故事目录存在，从不说那支故事真的用过这个动词。
本脚本补上后一半，面面分开报，不让声明冒充证据：

  A 声明  `Rule.used_by` 手写的故事名。
  B 实跑  脚本局（每支故事 SCRIPTS 的全部变体，`submit` 返回 ok）里出现的故事。
          这是「当前实现真的能走到」。
  C 轨迹  打包轨迹里 events 成功 intent 的故事，**模型局与脚本局分开两列**。
          这是「历史真跑过」。

B 与「脚本局 C」都是作者写进 `scenario.py` 的路；只有「模型局 C」是那个世界的
人物自己走到的。第 3 类要的是「两个不同的世界都成立」，和第 4 类的
「轨迹里的动作」必须是同一把尺子，所以模型局单独一列、单独判（`model_general`）。
校园恢复档纳入后：混算 29/35，只认模型局 22/35，差额 7 个动词的第二支世界全是脚本局。

判据（`docs/2_GOAL.md` 第 3 类）：同一套概念要在两个不同世界都成立。
⇒ **方言** = B 与 C 两面都 < 2 支故事。方言不是库概念，是那个世界的土话。
⇒ **声明高于证据** = 声明里的世界数 > 两面证据中较大者。旧门禁在 `len(declared)<2`
   时失败，所以在它眼里多写一个世界名总是安全的；这一面把那个便宜占掉。

解压路径：优先 `zstd` 二进制；本机没有时退回 `zstandard` 模块，并在输出里
明说走了哪条。**本机缺 zstd 二进制是环境缺陷**，这条退回路径不能用来声称
`v5_lint.py --strict` 在本机是绿的。

用法（在 `v5/` 下）：python3 scripts/concept_general.py [--strict] [--no-packs] [--json FILE]
"""
from __future__ import annotations

import argparse
import importlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import library  # noqa: E402,F401  导入即登记
import pack_trajectory  # noqa: E402
import v5_lint  # noqa: E402
from engine.rules import REGISTRY  # noqa: E402

#: 今天已量到的方言。这份表只能变短，不能变长：新冒出来的方言是回归，
#: tests/test_concept_general.py 会把它报红。
KNOWN_DIALECTS = (
    "consult",      # 只有校园真跑过；parcel_station 从未调用
    "consume",      # 只有校园真跑过；borrow_note 里没有可吃的东西
    "impound",      # 只有夜市真跑过；夜班的盘点不是收走
    "introduce",    # 只有校园真跑过；借条屋里三人早就认识
    "prepare",      # 只有校园真跑过；borrow_note 声明是回溯补的
    "shift",        # 只有夜班真跑过；快递站没有交接班
)

#: 今天「声明高于证据」的动词：`used_by` 点名的世界至少有一支在实跑与轨迹两面
#: 都没留过证据。这份表只能变短：新冒出来的是新的空话，测试会红。
#:
#: 以下是**只认模型局**的读数（含校园恢复档，`.scratch/general-model/VERDICT.md`）。
#: 它比上面两份表更严：脚本路是作者写进 `scenario.py` 的路，模型局才是
#: 「那个世界的人物自己走到哪」。三段合计 35 个动词，
#: `tests/test_concept_general_model.py` 钉住这个划分。
KNOWN_MODEL_GENERAL = (
    "announce", "count", "examine", "gesture", "give", "leave_scene",
    "move", "open", "place", "promise", "read", "recall", "recognize",
    "reenter_scene", "reflect", "sign", "speak", "take", "touch", "unlock", "wait",
    "write",
)

#: 模型局里只出现在一个世界（模型层面的方言）：不是错，是实话。
KNOWN_MODEL_SINGLE_WORLD = (
    "call", "consult", "consume", "copy", "hail", "introduce",
    "knock", "lock", "prepare", "retell",
)

#: 模型局 0 次、全部证据来自脚本局：这三个今天不是库概念，是那几支脚本的方言。
KNOWN_SCRIPT_ONLY = ("erase", "impound", "shift")

KNOWN_OVERCLAIMS = (
    "call", "consult", "consume", "copy", "erase", "gesture", "give", "hail",
    "impound", "introduce", "knock", "prepare", "recall", "reflect", "retell",
    "shift", "touch", "unlock", "write",
)


def _zstandard_fallback(pack: Path) -> bytes:
    import zstandard
    raw = Path(pack).read_bytes()
    return zstandard.ZstdDecompressor().decompress(raw, max_output_size=1 << 30)


def decompressor() -> tuple[object, str]:
    """返回 (解压函数, 路径说明)。缺二进制时用模块，并如实标注。"""
    if shutil.which("zstd"):
        return pack_trajectory.decompress, "zstd 二进制"
    try:
        import zstandard  # noqa: F401
    except ImportError:
        raise SystemExit("需要 zstd 二进制或 zstandard 模块才能读打包轨迹")
    return _zstandard_fallback, "zstandard 模块（本机无 zstd 二进制的退回路径）"


def declared_usage() -> dict[str, set[str]]:
    return {verb: set(rule.used_by) for verb, rule in REGISTRY.items()}


def scripted_usage(loader=None) -> dict[str, set[str]]:
    """跑每支故事的全部脚本变体，只收 submit 返回 ok 的动词。

    `loader` 可替换（名字 → 模块），给反向控制用：注入一个假故事，
    看检查器会不会把它算成「用过」。
    """
    load = loader or (lambda name: importlib.import_module(f"stories.{name}.scenario"))
    used = {verb: set() for verb in REGISTRY}
    for story_dir in v5_lint.story_dirs():
        name = story_dir.name
        try:
            module = load(name)
        except Exception as exc:                     # noqa: BLE001 报出来，不吞
            print(f"跳过 {name}：无法加载 scenario（{exc!r}）")
            continue
        variants = getattr(module, "SCRIPTS", {}) or {}
        for variant in variants:
            run = module.play(variant)
            for item in run.items:
                if item.get("kind") == "turn" and item.get("ok"):
                    verb = item.get("verb")
                    if verb in used:
                        used[verb].add(name)
    return used


def pack_kind(meta: dict) -> str:
    """一个打包件是模型局还是脚本局。

    按 meta 的 `unit` 与件名判，不按文件路径或文件名猜：模型局的原始件是
    `transcript.md`/`context.md`/`events.jsonl`/`run.json`，`unit` 是 `agent-<时间戳>-…`；
    脚本局的原始件是 `<路>.md`/`<路>.events.json`，`unit` 就是一个字母。

    为什么必须分开：`docs/2_GOAL.md` 第 3 类要的是「两个不同的世界都成立」，
    第 4 类的口径却是「轨迹里的人物动作」。脚本局是**作者写进 `scenario.py` 的路**，
    它证明作者能把动词写到那个世界，不证明那个世界的人物自己会走到它。
    """
    unit = meta.get("unit") or ""
    names = {entry.get("name") for entry in meta.get("files") or []}
    if unit.startswith("agent-") or "events.jsonl" in names or "transcript.md" in names:
        return "model"
    return "scripted"


def _scan(reader) -> tuple[dict[str, dict[str, set[str]]], dict[str, int]]:
    """一次读完所有打包轨迹，按桶分开累计：`{kind: {verb: {story, …}}}`。

    一次读完而不是读写两遍：每包解压是 1–4MB 级别的活，两遍会慢一倍。
    """
    used = {"model": {verb: set() for verb in REGISTRY},
            "scripted": {verb: set() for verb in REGISTRY}}
    seen = {"model": 0, "scripted": 0}
    packs = sorted((ROOT / "runs").glob("*.jsonl.zst"))
    original = pack_trajectory.decompress
    pack_trajectory.decompress = reader
    try:
        for path in packs:
            try:
                meta, members = (pack_trajectory.event_members(path) if reader is original
                                 else pack_trajectory.unpacked(path))
            except Exception as exc:                 # noqa: BLE001
                print(f"轨迹读不出：{path.name}：{exc!r}")
                continue
            this_kind = pack_kind(meta)
            seen[this_kind] += 1
            story = meta.get("story", "")
            for member, raw in members.items():
                if member == "events.jsonl" or member.endswith(".events.json"):
                    for verb in v5_lint.successful_verbs(raw):
                        used[this_kind][verb].add(story)
    finally:
        pack_trajectory.decompress = original
    return used, seen


def union(left: dict[str, set[str]], right: dict[str, set[str]]) -> dict[str, set[str]]:
    """两面合并（就是本脚本一直在用的「轨迹」那一列，口径不变）。"""
    return {verb: set(left.get(verb, ())) | set(right.get(verb, ())) for verb in REGISTRY}


def packed_usage(reader=None) -> tuple[dict[str, set[str]], int, str]:
    read = reader or decompressor()[0]
    note = "由调用方指定" if reader else decompressor()[1]
    by_kind, seen = _scan(read)
    return (union(by_kind["model"], by_kind["scripted"]),
            seen["model"] + seen["scripted"], note)


def model_usage(reader=None) -> tuple[dict[str, set[str]], int, int, str]:
    """只认模型局的打包轨迹。返回 (每动词的模型世界, 模型包数, 脚本包数, 解压路径)。

    第 3 类的严口径：一个动词「通用」⇔ 至少在 2 个不同 `story` 的**模型局**里成功出现。
    脚本局是作者写进 `scenario.py` 的路；它证明作者能写到那个世界，不证明
    那个世界的人物自己会走到它。两把尺子不可混算。
    """
    read = reader or decompressor()[0]
    note = "由调用方指定" if reader else decompressor()[1]
    by_kind, seen = _scan(read)
    return by_kind["model"], seen["model"], seen["scripted"], note


def model_general(model: dict[str, set[str]]) -> list[str]:
    """只在模型局里数：≥2 支世界的动词。与 `dialects` 不同，它不看脚本路。"""
    return sorted(verb for verb in REGISTRY if len(model.get(verb, ())) >= 2)


def dialects(scripted: dict[str, set[str]], packed: dict[str, set[str]]) -> list[str]:
    """两面都不足两支故事 ⇒ 方言。不把声明算进来（声明不是证据）。"""
    return sorted(verb for verb in REGISTRY
                  if len(scripted.get(verb, ())) < 2 and len(packed.get(verb, ())) < 2)


def overclaims(declared=None, scripted=None, packed=None) -> list[str]:
    """声明点名的世界里，至少有一支在两面都没有证据 ⇒ 那句话是空的。

    用子集而不是比数量：声明两支、实跑一支 A、轨迹一支 B，那句声明有靠山；
    比 `max` 会把这种情况误判成空话（已用真库对过：两种口径下假阳性 0，
    但子集口径多抓 6 个 —— erase/give/hail/recall/reflect/retell）。
    这不是「方言」的同义词：方言是「一支世界都没跑够」，空话是「声明里混了没跑过的」。
    三面都缺省时才读真库；其余用传进来的读数——反向控制要能注入假世界。
    """
    d = declared_usage() if declared is None else declared
    s = {} if scripted is None else scripted
    p = {} if packed is None else packed
    return sorted(verb for verb in REGISTRY
                  if d.get(verb, set()) - (s.get(verb, set()) | p.get(verb, set())))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="每个库动词被几支世界真的用到")
    parser.add_argument("--strict", action="store_true",
                        help="出现 KNOWN_DIALECTS 之外的方言即失败")
    parser.add_argument("--no-packs", action="store_true", help="只看实跑，不读打包轨迹")
    parser.add_argument("--json", type=Path, help="把读数落成 JSON")
    args = parser.parse_args(argv)

    declared = declared_usage()
    scripted = scripted_usage()
    if args.no_packs:
        packed, pack_count, path = {verb: set() for verb in REGISTRY}, 0, "未读取"
        model, model_packs, script_packs = {verb: set() for verb in REGISTRY}, 0, 0
    else:
        packed, pack_count, path = packed_usage()
        model, model_packs, script_packs, _ = model_usage()

    print(f"库动词 {len(REGISTRY)} 个｜故事目录 {len(v5_lint.story_dirs())} 个"
          f"｜打包轨迹 {pack_count} 件｜解压走 {path}")
    print()
    print(f"{'动词':<16}{'声明':>4}{'实跑':>6}{'轨迹':>6}{'模型':>4}")
    print("-" * 50)
    found = dialects(scripted, packed)
    over = overclaims(declared, scripted, packed)
    for verb in sorted(REGISTRY):
        d = len(declared[verb]); s = len(scripted[verb])
        p = len(packed[verb]); m = len(model[verb])
        mark = "  ← 方言" if verb in found else ""
        extra = "  ← 声明高于证据" if verb in over else ""
        print(f"{verb:<16}{d:>4}{s:>6}{p:>6}{m:>4}{mark}{extra}")

    new = [v for v in found if v not in KNOWN_DIALECTS]
    gone = [v for v in KNOWN_DIALECTS if v not in found]
    print()
    print(f"方言（两面都 <2 支故事）：{len(found)} 个 → {'、'.join(found) or '无'}")
    if new:
        print(f"新冒出的方言（回归）：{'、'.join(new)}")
    if gone:
        print(f"已经不再是方言（可以把 KNOWN_DIALECTS 改短）：{'、'.join(gone)}")

    new_over = [v for v in over if v not in KNOWN_OVERCLAIMS]
    fixed = [v for v in KNOWN_OVERCLAIMS if v not in over]
    print(f"声明高于证据的动词：{len(over)} 个 → {'、'.join(over) or '无'}")
    if new_over:
        print(f"新冒出的空话（回归）：{'、'.join(new_over)}")
    if fixed:
        print(f"声明已经有靠山（可以把 KNOWN_OVERCLAIMS 改短）：{'、'.join(fixed)}")

    # 模型局那一列：第 3 类的严口径。脚本路是作者写的，模型局才是人物自己走的。
    general_m = model_general(model)
    new_m = [v for v in general_m if v not in KNOWN_MODEL_GENERAL]
    lost_m = [v for v in KNOWN_MODEL_GENERAL if v not in general_m]
    single_m = sorted(v for v in REGISTRY if len(model[v]) == 1)
    zero_m = sorted(v for v in REGISTRY if not model[v])
    print()
    print(f"只认模型局（{model_packs} 模型包 / {script_packs} 脚本包）："
          f"通用 {len(general_m)}/{len(REGISTRY)}")
    if new_m:
        print(f"  模型局新通用的动词（棘轮要变长）：{'、'.join(new_m)}")
    if lost_m:
        print(f"  模型证据丢了的动词（回归）：{'、'.join(lost_m)}")
    print(f"  模型局只在 1 个世界：{len(single_m)} 个 → {'、'.join(single_m) or '无'}")
    print(f"  模型局 0 次：{len(zero_m)} 个 → {'、'.join(zero_m) or '无'}")

    if args.json:
        rows = [{"verb": v, "declared": sorted(declared[v]),
                 "scripted": sorted(scripted[v]), "packed": sorted(packed[v]),
                 "model": sorted(model[v])}
                for v in sorted(REGISTRY)]
        args.json.write_text(json.dumps({"decompress": path, "packs": pack_count,
                                         "model_packs": model_packs,
                                         "scripted_packs": script_packs,
                                         "dialects": found, "overclaims": over,
                                         "model_general": general_m,
                                         "model_single_world": single_m,
                                         "model_zero": zero_m,
                                         "rows": rows},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"明细落盘：{args.json} {args.json.stat().st_size}B")

    if new or new_over or new_m or lost_m:
        return 1
    if args.strict and found:
        print("（--strict：方言未清零，但这不算失败——KNOWN_DIALECTS 是已知项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
