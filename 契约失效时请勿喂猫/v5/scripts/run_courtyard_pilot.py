"""校园门廊的独立初始条件诊断；不是新世界或十二日故事验收。"""
from __future__ import annotations

import argparse
from collections import Counter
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
from engine.agent import MODEL
from engine.checkpoint import restore
from engine.events import replay
from engine.seed import load
from scripts import pack_trajectory
from engine.render import pairing_report
from engine.seed import build, state_keys, validate_shape
from scripts.anti_cheat import check_destiny, check_imperatives
from scripts.run_experiment import gates
from stories.agent_loop import play

DEFAULT_SEED = ROOT / 'experiments' / 'courtyard_pilot.yml'
DETAILED_SEED = DEFAULT_SEED.with_name('courtyard_leak.yml')
ROOM_SEED = DEFAULT_SEED.with_name('courtyard_room.yml')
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


def resume_gate(path, turns, until, seed_path=DEFAULT_SEED):
    """Only a sealed pilot with the same seed and complete causal state may continue."""
    path = Path(path).resolve()
    if path.name != 'run.json':
        raise ValueError('resume requires a sealed pilot run.json')
    saved = json.loads(path.read_text(encoding='utf-8'))
    pack = pack_trajectory.pack_path('s7_campus_12d', path.parent.name)
    if not pack.is_file() or pack_trajectory.pack_problems(pack):
        raise ValueError('resume source is not completely sealed')
    meta, files = pack_trajectory.unpacked(pack)
    required = {'run.json', 'context.md', 'transcript.md', 'events.jsonl'}
    if (meta.get('story') != 's7_campus_12d' or meta.get('unit') != path.parent.name
            or set(files) != required) or any(not (path.parent / n).is_file() or
            (path.parent / n).read_bytes() != files[n] for n in required):
        raise ValueError('resume source differs from sealed evidence')
    cp = saved.get('checkpoint')
    if not isinstance(cp, dict):
        raise ValueError('pilot has no checkpoint')
    metadata = next((row.get('metadata', {}) for row in reversed(saved.get('provenance', []))
                     if row.get('metadata', {}).get('experiment')), {})
    if not metadata:
        metadata = saved.get('spend', {}).get('provenance', {})
    seed = seed_path.read_bytes()
    if (metadata.get('experiment') != 'campus-courtyard-local-pilot'
            or metadata.get('configured_seed_sha256') != hashlib.sha256(seed).hexdigest()
            or metadata.get('configured_seed_text') != seed.decode('utf-8')
            or metadata.get('order') != list(ORDER)
            or cp.get('order') != list(ORDER) or cp.get('model') != MODEL):
        raise ValueError('resume source must use the same pilot seed and actor order')
    world, log = restore(cp['state'])
    if replay(lambda: load(seed_path), log).digest() != world.digest():
        raise ValueError('pilot world does not replay from the configured seed')
    scheduler = cp.get('scheduler', {})
    counts = scheduler.get('turns_by_actor', {})
    if (saved.get('status') not in ('turn_limit', 'observation_boundary', 'quiescent')
            or world.flags.get('stopped') or not world.clock < until <= 1140
            or not scheduler.get('enabled')
            or not scheduler.get('interaction', {}).get('enabled')
            or not scheduler.get('deadline', {}).get('enabled')
            or set(counts) != set(ORDER)
            or any(type(n) is not int or not 0 <= n < turns for n in counts.values())
            or cp.get('cursor') != sum(counts.values())
            or set(cp.get('history', {})) != {a for a, n in counts.items() if n > 0}
            or any(not isinstance(h, list) or not h for h in cp.get('history', {}).values())
            or not isinstance(saved.get('sessions'), list)
            or Counter(row.get('actor') for row in saved.get('sessions', [])) != Counter(i.get('actor') for i in saved.get('items', [])
                if i.get('kind') == 'turn' and i.get('verb') != '-')
            or sum(i.get('kind') == 'turn' for i in saved.get('items', [])) != cp.get('cursor')
            or set(cp.get('perception_cursors', {})) != set(ORDER)):
        raise ValueError('invalid pilot checkpoint or continuation window')
    for actor in ORDER:
        cursor = cp['perception_cursors'][actor]
        if type(cursor) is not int or not 0 <= cursor <= len(world.memory.get(actor, [])):
            raise ValueError('invalid perception cursor')
    return {'source_run_id': saved['run_id'], 'source_run_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'source_turns_by_actor': counts, 'source_clock': world.clock}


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
    parser.add_argument('--thinking', choices=('none',), default='none')
    parser.add_argument('--detail', action='store_true', help='only Chen knows which repair failed')
    parser.add_argument('--room', action='store_true', help='use detailed condition with an accessible room')
    parser.add_argument('--turns', type=int, default=None, help='cumulative per-actor ceiling: initial <=12, resume <=24')
    parser.add_argument('--resume', type=Path, help='sealed pilot run.json; restore full shared-loop checkpoint')
    parser.add_argument('--until', type=int, default=None, help='world minute, resume window ends no later than 1140 (19:00)')
    args = parser.parse_args(argv)
    args.turns = args.turns if args.turns is not None else (24 if args.resume else 12)
    until = args.until if args.until is not None else (1140 if args.resume else UNTIL)
    if not 1 <= args.turns <= (24 if args.resume else 12):
        parser.error('initial ceiling is 12; resumed cumulative ceiling is 24')
    if not args.resume and until != UNTIL:
        parser.error('initial window must end at 18:30')
    # No provider construction occurs until BOTH the original four gates and
    # the additional experimental-seed checks have completed.
    gates()
    seed_path = ROOM_SEED if args.room else DETAILED_SEED if args.detail else DEFAULT_SEED
    pilot_seed_gate(seed_path)
    source = resume_gate(args.resume, args.turns, until, seed_path) if args.resume else None
    if args.check_only:
        print(json.dumps({'试点': TITLE, '离线门禁': '已完成', '模型调用': False}, ensure_ascii=False))
        return 0
    seed_bytes = seed_path.read_bytes()
    source_hash = hashlib.sha256()
    for folder in ('engine', 'library', 'scripts', 'stories', 'experiments'):
        for path in sorted((ROOT / folder).rglob('*')):
            if path.suffix not in ('.py', '.yml') or 'runs' in path.relative_to(ROOT).parts:
                continue
            source_hash.update(path.relative_to(ROOT).as_posix().encode('utf-8') + b'\0')
            source_hash.update(path.read_bytes())
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout.strip()
    provenance = {'background_detail': args.detail or args.room, 'room': args.room, 'experiment': 'campus-courtyard-local-pilot', 'condition': 'causal_continuation' if args.resume else 'independent_initial_state',
                  'not_a_new_world': True, 'not_a_continuation_or_twelve_day_acceptance': not bool(args.resume),
                  'not_twelve_day_acceptance': True,
                  'code_commit': commit, 'code_sha256': source_hash.hexdigest(),
                  'configured_seed_sha256': hashlib.sha256(seed_bytes).hexdigest(),
                  'configured_seed_text': seed_bytes.decode('utf-8'), 'thinking': args.thinking,
                  'max_tokens': 4096, 'speech_style': 'everyday', 'round_limit': args.turns,
                  'order': list(ORDER), 'time_aware': True, 'until_clock': until,
                  'interaction_priority': True, 'deadline_priority': True, 'resume_from': str(args.resume.resolve()) if args.resume else None,
                  'cumulative_round_limit': args.turns, 'resume_source': source}
    spend = {'model': MODEL, 'reasoning_effort': args.thinking,
             'granted_by': 'project owner, local short fiction experiment',
             'round_limit': args.turns, 'pricing': 'not estimated', 'provenance': provenance}
    out = ROOT / 'stories' / 's7_campus_12d' / 'runs' / (
        f'agent-{time.strftime("%Y%m%dT%H%M%S")}-{os.getpid()}-{uuid.uuid4().hex[:8]}-courtyard-pilot')
    with provider_configuration(args.thinking):
        run = play(MODEL, seed_path=seed_path, order=ORDER, summary=summary,
                   title=TITLE, turns_each=args.turns, spend=spend, artifact_dir=out,
                   time_aware=True, until_clock=until, interaction_priority=True, deadline_priority=True,
                   **({'resume_from': args.resume.resolve()} if args.resume else {}))
    for command in ('pack', 'check'):
        subprocess.run([sys.executable, 'scripts/pack_trajectory.py', command], cwd=ROOT, check=True)
    print(json.dumps({'artifact_dir': str(out), 'status': run.status, 'summary': run.summary,
                      'usage': {k: run.spend.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}},
                     ensure_ascii=False), flush=True)
    return 2 if run.status in ('provider_failed', 'scheduler_deadlock', 'spend_ceiling', 'artifact_failed') else 0


if __name__ == '__main__':
    raise SystemExit(main())
