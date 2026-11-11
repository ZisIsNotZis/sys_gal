"""校园门廊的独立初始条件诊断；不是新世界或十二日故事验收。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml
import library  # register the same shared rules and renderers as story runners
from engine.render import pairing_report
from engine.seed import build, state_keys, validate_shape
from scripts.anti_cheat import check_destiny, check_imperatives
from scripts.run_experiment import gates
from stories.agent_loop import play

DEFAULT_SEED = ROOT / 'experiments' / 'courtyard_pilot.yml'
ORDER = ('chen_mo', 'chen_mother', 'tang_xiaolan')
TITLE = '校园门廊：半小时私人选择试点（独立初始条件）'
UNTIL = 1110


def pilot_seed_gate(path=DEFAULT_SEED):
    data = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    validate_shape(data)
    world = build(data)
    problems = [*pairing_report(state_keys(data)),
                *check_imperatives(data, '校园门廊局部试点'),
                *check_destiny(data, '校园门廊局部试点')]
    for person in data.get('people', []):
        if any(e not in world.entities for e in person.get('knows', [])):
            problems.append('试点的已知实体引用未登记')
    if problems:
        raise ValueError('\n'.join(problems))
    return world


def summary(run):
    world = run.world
    positions = {world.entities[a].name: world.entities[world.place_of(a)].name for a in ORDER}
    portions = {}
    for eid, name in (('wrapped_biscuits', '封装饼干'), ('personal_tea', '一份茶')):
        if eid in world.entities:
            holder = world.container(eid)
            portions[name] = world.entities[holder].name if holder in world.entities else '无持有人'
        else:
            consumed = any(e.kind == 'intent' and e.what == 'consume'
                           and any(a.get('op') == 'destroy' and a.get('e') == eid for a in e.atoms)
                           for e in run.log)
            portions[name] = '本段实际用尽' if consumed else '当前不存在，需核事件'
    spoken = [{'角色': world.entities[i['actor']].name, '本人当时回执': list(i.get('texts', []))}
              for i in run.items if i.get('kind') == 'turn' and i.get('ok') is True
              and i.get('verb') in ('speak', 'announce')]
    return {'当前位置': positions, '有限食饮': portions, '实际说话': spoken,
            '结局': '这里只记录本段可见行动；是否接住私人选择，留待逐回合人工审读'}


@contextmanager
def provider_configuration(thinking):
    configured = {'V5_REASONING_EFFORT': thinking, 'V5_MAX_TOKENS': '4096',
                  'V5_SPEECH_STYLE': 'everyday'}
    previous = {key: os.environ.get(key) for key in configured}
    os.environ.update(configured)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-only', action='store_true', help='run every offline gate without calling a provider')
    parser.add_argument('--thinking', choices=('none', 'low'), default='low')
    parser.add_argument('--turns', type=int, default=12, help='per-actor ceiling, at most 12; quiet endings are retained')
    args = parser.parse_args(argv)
    if not 1 <= args.turns <= 12:
        parser.error('试点每人请求预算为1至12次')
    # No provider construction occurs until BOTH the original four gates and
    # the additional experimental-seed checks have completed.
    gates()
    pilot_seed_gate()
    if args.check_only:
        print(json.dumps({'试点': TITLE, '离线门禁': '已完成', '模型调用': False}, ensure_ascii=False))
        return 0
    seed_bytes = DEFAULT_SEED.read_bytes()
    source_hash = hashlib.sha256()
    for folder in ('engine', 'library', 'scripts', 'stories', 'experiments'):
        for path in sorted((ROOT / folder).rglob('*')):
            if path.suffix not in ('.py', '.yml') or 'runs' in path.relative_to(ROOT).parts:
                continue
            source_hash.update(path.relative_to(ROOT).as_posix().encode('utf-8') + b'\0')
            source_hash.update(path.read_bytes())
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.strip()
    provenance = {'experiment': 'campus-courtyard-local-pilot', 'condition': 'independent_initial_state',
                  'not_a_new_world': True, 'not_a_continuation_or_twelve_day_acceptance': True,
                  'code_commit': commit, 'code_sha256': source_hash.hexdigest(),
                  'configured_seed_sha256': hashlib.sha256(seed_bytes).hexdigest(),
                  'configured_seed_text': seed_bytes.decode('utf-8'), 'thinking': args.thinking,
                  'max_tokens': 4096, 'speech_style': 'everyday', 'round_limit': args.turns,
                  'order': list(ORDER), 'time_aware': True, 'until_clock': UNTIL,
                  'interaction_priority': True, 'deadline_priority': True, 'resume_from': None}
    spend = {'model': 'deepseek-flash', 'reasoning_effort': args.thinking,
             'granted_by': 'root approval required before the diagnostic provider run',
             'round_limit': args.turns, 'pricing': 'not estimated', 'provenance': provenance}
    out = ROOT / 'stories' / 's7_campus_12d' / 'runs' / (
        f'agent-{time.strftime("%Y%m%dT%H%M%S")}-{os.getpid()}-{uuid.uuid4().hex[:8]}-courtyard-pilot')
    with provider_configuration(args.thinking):
        run = play('deepseek-flash', seed_path=DEFAULT_SEED, order=ORDER, summary=summary,
                   title=TITLE, turns_each=args.turns, spend=spend, artifact_dir=out,
                   time_aware=True, until_clock=UNTIL, interaction_priority=True, deadline_priority=True)
    for command in ('pack', 'check'):
        subprocess.run([sys.executable, 'scripts/pack_trajectory.py', command], cwd=ROOT, check=True)
    print(json.dumps({'artifact_dir': str(out), 'status': run.status, 'summary': run.summary,
                      'usage': {k: run.spend.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}},
                     ensure_ascii=False), flush=True)
    return 2 if run.status in ('provider_failed', 'scheduler_deadlock', 'spend_ceiling', 'artifact_failed') else 0


if __name__ == '__main__':
    raise SystemExit(main())
