"""v5 的结构检查：机械可判的那部分。

用法（在 `v5/` 目录下）：

    python3 scripts/v5_lint.py            # 报告；孤儿概念记为"待补"
    python3 scripts/v5_lint.py --strict    # 孤儿概念也算失败（M2 起使用）
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

import library  # noqa: E402,F401
from engine.render import STATE_RENDERERS, pairing_report  # noqa: E402
from engine.rules import REGISTRY  # noqa: E402
from engine.seed import entity_names, state_keys, validate_shape  # noqa: E402

IMPERATIVE = ("让", "应当", "应该", "必须", "记得", "务必", "该", "得", "甭")

#: 词表里的词只有落在祈使语境里才算「作者在推角色」。纯子串匹配会把叙述性的
#: 「记得住的脸不多」「不能让别人替我掩盖」「没有让任何人知道」判成祈使。
#: 收紧三处，不动词表里的能愿动词（「要让」「得让他去」本身就是祈使）：
#: 1) 命中词前面两个字内出现否定/无定疑问 → 叙述。否定的作用域是整个谓语，
#:    所以得跨过「能 / 有 / 都」这类中间字：「不能让别人」「没有让」「谁都记得」。
#: 2) 「记得」后面跟补语（记得住 / 记得起 / 记得清）→ 叙述，不是命令。
#: 3) 「得 / 该」是多音多义字：`得` 在「磨得发亮」里是补语标记，只有前面紧挨
#:    主语（你 / 我 / 他 …）时才是 déi「必须」；单字 `该` 在「应该」里已由
#:    「应该」命中，其余只有不指代（「该地」「该人」）时才算祈使。
#: `别` **不算否定词**：它是禁止副词，「别让雨打湿了那页纸」整句是祈使，
#: 把它塞进否定词表才会误判成叙述。`别` 作动词（「胸前别着胸花」）不在词表里，
#: 不会被报。
#: 已知修不掉的：无否定的「你记得交到了柜台」在不做句法分析时与祈使同形，仍会报；
#: 这一条钉在 tests/test_m2_lint.py 的 KNOWN_AMBIGUOUS 里，不假装已经消除。
_IMPERATIVE_NEGATORS = ("不", "没", "谁", "否", "未")
_IMPERATIVE_RESULTATIVE = ("住", "起", "清", "得", "错", "牢")
#: 「得」前面紧挨这些字才按 déi「必须」算，其余一律当补语标记。
_DEI_SUBJECTS = ("你", "我", "他", "她", "它", "咱", "您", "谁", "人", "们", "家")
#: 单字「该」指代的时候是限定词（该地 / 该人），不是祈使。
_GAI_DETERMINED = ("人", "地", "事", "项", "处", "公", "条", "款")
#: 否定的作用域宽度（字）。1 太窄（「不能让别人」里的「让」前是「能」），
#: 3 开始把上一句的主语也吃进来。
_IMPERATIVE_WINDOW = 2


def imperative_hits(text: str) -> list[str]:
    """返回 `text` 里真正像祈使的命中词（去重保序）。

    只收紧判定，不删词表：旧判据抓到的真阳性（「让乙把借条交出来」「你必须去」
    「务必到场」）在这里仍然命中，见 tests/test_m2_lint.py::ImperativePrecisionTests。
    """
    hits: list[str] = []
    for word in IMPERATIVE:
        start = 0
        while True:
            at = text.find(word, start)
            if at < 0:
                break
            start = at + 1
            before = text[max(0, at - _IMPERATIVE_WINDOW):at]
            after = text[at + len(word):at + len(word) + 1]
            if any(ch in _IMPERATIVE_NEGATORS for ch in before):
                continue
            if word == "记得" and after and after in _IMPERATIVE_RESULTATIVE:
                continue
            if word == "该":
                if at > 0 and text[at - 1] == "应":
                    continue          # 「应该」自己会命中，不报两遍
                if after and after in _GAI_DETERMINED:
                    continue          # 「该地」「该人」是指代
            if word == "得" and not (at > 0 and text[at - 1] in _DEI_SUBJECTS):
                continue              # 「磨得发亮」「削得很短」是补语
            if word not in hits:
                hits.append(word)
    return hits


#: 引擎词汇：种子里的 id 撞上它们，会让"引擎不认识故事名词"这条检查失效。
RESERVED = {"note", "event", "state", "memory", "flag", "clock", "schedule", "parent",
            "marks", "identity", "beliefs", "knowledge", "world", "actor", "target"}


def story_dirs() -> list[Path]:
    return sorted(p for p in (ROOT / "stories").iterdir() if p.is_dir() and not p.name.startswith("_"))


def seed_files() -> list[Path]:
    return [p / "seed.yml" for p in story_dirs() if (p / "seed.yml").exists()]


def check_seed_shape(fails: list[str], warns: list[str]) -> None:
    for path in seed_files():
        seed = yaml.safe_load(path.read_text(encoding="utf-8"))
        story = path.parent.name
        try:
            validate_shape(seed)
        except (ValueError, KeyError, TypeError) as exc:
            fails.append(f"{story}: {exc}")
            continue
        for section in ("places", "people", "objects"):
            for row in seed.get(section, []):
                if row["id"] in RESERVED:
                    fails.append(f"{story}: 实体 id「{row['id']}」与引擎词汇同名")
        for problem in pairing_report(state_keys(seed)):
            fails.append(f"{story}: {problem}")
        for section in ("places", "people", "objects"):
            for row in seed.get(section, []):
                for field in ("prose",):
                    text = row.get(field, "")
                    for word in imperative_hits(text):
                        warns.append(f"{story}: {row['id']} 的散文里出现祈使词「{word}」：{text}")
                for value in (row.get("state") or {}).values():
                    if isinstance(value, str):
                        for word in imperative_hits(value):
                            warns.append(f"{story}: {row['id']} 的状态文本里出现祈使词「{word}」：{value}")


def check_engine_is_story_blind(fails: list[str]) -> None:
    """引擎里不许出现故事名词。

    ASCII 的 id 只查"被当成字面量写进去"（`"note"`），因为 `event.note` 这类
    普通属性名与故事无关；中文名足够独特，按子串查。
    """
    names: set[str] = set()
    for path in seed_files():
        names |= entity_names(yaml.safe_load(path.read_text(encoding="utf-8")))
    names = {n for n in names if len(n) >= 2}
    for path in sorted((ROOT / "engine").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for name in sorted(names):
            if re.fullmatch(r"[a-z_]+", name):
                hit = re.search(rf"[\"']{name}[\"']", source)
            else:
                hit = name in source
            if hit:
                fails.append(f"engine/{path.name} 把故事名词「{name}」写成了字面量")


def check_concepts(fails: list[str], warns: list[str], strict: bool) -> None:
    """孤儿检查：一个概念至少要"被两支故事用到"。

    已建(present)与已规划(declared)分开报：设计上短故事阶梯就是为长弧预备概念，
    所以声明到 ≥2 即可；但只有一支故事真用过时仍然要报出来，免得声明变成空话。
    """
    stories = {p.name for p in story_dirs()}
    for verb, rule in sorted(REGISTRY.items()):
        if not callable(rule.when) or not callable(rule.atoms) or not callable(rule.render):
            fails.append(f"概念 {verb} 缺少 when/atoms/render 之一")
        present = set(rule.used_by) & stories
        declared = set(rule.used_by)
        if len(declared) < 2:
            fails.append(f"概念 {verb} 只声明了 {sorted(declared) or '零'} 支故事（孤儿禁令要求 ≥2）")
        elif len(present) < 2:
            warns.append(f"概念 {verb} 目前只有 {sorted(present)} 的故事目录已实现；已声明 {len(declared)} 支（目录存在不等于运行使用）")


def successful_verbs(raw: bytes) -> set[str]:
    """Accepted actions, rather than declarations, refusals or invented labels."""
    text = raw.decode("utf-8")
    try:
        rows = json.loads(text)
        if isinstance(rows, dict):
            rows = [rows]
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    return {row["what"] for row in rows
            if row.get("kind") == "intent" and row.get("what") in REGISTRY}


def evidence_usage() -> dict[str, set[str]]:
    """Historical packed evidence only; not proof that today's implementation ran."""
    import pack_trajectory
    used = {verb: set() for verb in REGISTRY}
    for path in sorted((ROOT / "runs").glob("*.jsonl.zst")):
        meta, members = pack_trajectory.event_members(path)
        for name, raw in members.items():
            if name == "events.jsonl" or name.endswith(".events.json"):
                for verb in successful_verbs(raw):
                    used[verb].add(meta["story"])
    return used


def script_verbs(source: str) -> set[str]:
    """Read literal actions reachable from SCRIPTS, without executing a module.

    get('metadata', {}) is a call, not a two-element action tuple. Helpers and
    shared opening lists are followed so moving an unknown verb out of the main
    assignment does not evade the gate.
    """
    tree = ast.parse(source)
    definitions = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            definitions[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    definitions[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            definitions[node.target.id] = node.value
    if 'SCRIPTS' not in definitions:
        raise ValueError('未声明SCRIPTS，不能核验脚本动词')
    pending, seen, verbs = ['SCRIPTS'], set(), set()
    while pending:
        name = pending.pop()
        if name in seen or name not in definitions:
            continue
        seen.add(name)
        node = definitions[name]
        if node is None:
            raise ValueError('SCRIPTS依赖没有可检查的定义')
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                pending.append(child.id)
            if not isinstance(child, ast.Tuple):
                continue
            elements = child.elts
            value = (elements[1] if len(elements) == 3 else
                     elements[0] if len(elements) == 2 else None)
            if (isinstance(value, ast.Constant) and isinstance(value.value, str)
                    and isinstance(elements[-1], ast.Dict)):
                verbs.add(value.value)
    return verbs


def check_scripts(fails: list[str]) -> None:
    for path in seed_files():
        module = path.parent / "scenario.py"
        if not module.exists():
            fails.append(f"{path.parent.name}: 缺少 scenario.py（演员/脚本与验收入口）")
            continue
        source = module.read_text(encoding="utf-8")
        try:
            verbs = script_verbs(source)
        except (SyntaxError, ValueError) as exc:
            fails.append(f"{path.parent.name}: 脚本无法静态核验：{exc}")
            continue
        for verb in sorted(verbs):
            if verb not in REGISTRY:
                fails.append(f"{path.parent.name}: 脚本用到库里没有的动词「{verb}」")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true", help="孤儿概念也算失败")
    args = parser.parse_args(argv)

    fails: list[str] = []
    warns: list[str] = []
    check_seed_shape(fails, warns)
    check_engine_is_story_blind(fails)
    check_concepts(fails, warns, args.strict)
    check_scripts(fails)

    print(f"状态键渲染：{len(STATE_RENDERERS)} 个已登记")
    print(f"库动词：{len(REGISTRY)} 个 → {'、'.join(sorted(REGISTRY))}")
    print(f"故事：{'、'.join(p.name for p in story_dirs())}")
    try:
        used = evidence_usage()
        print("已打包的历史成功事件涉及故事数（不是当前代码验收）："
              + "、".join(f"{verb}={len(stories)}" for verb, stories in sorted(used.items())))
    except (OSError, ValueError, KeyError, SystemExit) as exc:
        fails.append(f"轨迹中的实际使用无法核验：{exc}")
    for warn in warns:
        print(f"待补：{warn}")
    for fail in fails:
        print(f"失败：{fail}")
    if fails:
        print(f"\n{fails.__len__()} 项失败")
        return 1
    print(f"\n通过（待补 {len(warns)} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
