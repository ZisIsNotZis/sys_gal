"""Explicit, prospective affordance migration; never repairs past outcomes."""
import copy
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
import yaml

from engine.checkpoint import snapshot_world
from engine.core import apply_atom
from engine.events import Event, replay
from engine.render import refer
from engine.resolve import in_sight, private_access
from engine.seed import build, load


QUIET_FIXED_OPS = {'add_empty_container', 'add_public_excerpt', 'add_public_fixture'}
RESOURCE_OP = 'add_preparation_supply'


def _verified_origin(run):
    """Use the earliest recorded initial seed, never the new template seed."""
    meta = next((row.get('metadata', {}) for row in run.provenance
                 if isinstance(row, dict) and isinstance(row.get('metadata'), dict)
                 and ('configured_seed_text' in row['metadata']
                      or 'configured_seed_sha256' in row['metadata'])), None)
    if meta is None or not isinstance(meta.get('configured_seed_text'), str):
        raise ValueError('fixed-object migration requires the earliest recorded origin seed text')
    text = meta['configured_seed_text']
    sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
    if sha != meta.get('configured_seed_sha256'):
        raise ValueError('origin seed hash differs from its recorded text')
    if [e.id for e in run.log] != list(range(1, len(run.log) + 1)):
        raise ValueError('origin event prefix is not contiguous')
    try:
        data = yaml.safe_load(text)
        origin = build(data)
        rebuilt = replay(lambda: build(data), run.log)
    except (ValueError, KeyError, TypeError, AssertionError, yaml.YAMLError) as exc:
        raise ValueError('recorded origin seed does not replay the existing event prefix') from exc
    if snapshot_world(rebuilt) != snapshot_world(run.world):
        raise ValueError('origin replay differs from the complete current checkpoint world')
    return origin, {'origin_seed_sha256': sha, 'verified_event_count': len(run.log),
                    'verified_world_digest': rebuilt.digest()}


def _public_printed_texts(world, eid):
    if (world.kind_of(eid) != 'object'
            or world.kind_of(world.container(eid)) != 'place'
            or any('private_to' in world.state[e] or world.get(e, 'closed')
                   or world.get(e, 'door') == 'closed'
                   for e in [eid, *world.ancestors(eid)])):
        return []
    return [m['text'] for m in world.get(eid, 'marks') or []
            if isinstance(m, dict) and isinstance(m.get('text'), str)
            and m.get('ink') == 'printed' and m.get('style') == 'printed']


def apply_repairs(run, path, seed_path):
    raw = Path(path).read_bytes()
    spec = json.loads(raw)
    if (not isinstance(spec, dict) or set(spec) != {'reason', 'changes'}
            or not isinstance(spec['reason'], str) or not spec['reason'].strip()
            or not isinstance(spec['changes'], list) or not spec['changes']):
        raise ValueError('affordance repair requires reason and nonempty changes')
    configured = load(seed_path)
    world = run.world
    origin, verification = (None, None)
    if any(isinstance(c, dict) and c.get('op') in QUIET_FIXED_OPS | {RESOURCE_OP} for c in spec['changes']):
        origin, verification = _verified_origin(run)
    trial = copy.deepcopy(world)
    atoms, seen, capabilities, excerpt_sources = [], set(), [], []
    for change in spec['changes']:
        if not isinstance(change, dict):
            raise ValueError('affordance change must be an object')
        eid = change.get('entity')
        if not isinstance(eid, str) or eid in seen or eid not in configured.entities:
            raise ValueError('unknown or duplicate configured repair entity')
        seen.add(eid)
        if change.get('op') == RESOURCE_OP:
            from library.preparation import raw_portion_state, utility_state
            entity = configured.entities[eid]
            parent, state = configured.parent.get(eid), configured.state[eid]
            if (set(change) != {'op', 'entity'} or eid in world.entities or eid in origin.entities
                    or any(a.get('op') == 'create' and isinstance(a.get('e'), dict)
                           and a['e'].get('id') == eid for e in run.log for a in e.atoms)
                    or configured.kind_of(eid) != 'object' or entity.identity
                    or configured.children(eid) or 'private_to' in state
                    or not (raw_portion_state(state) or utility_state(state))
                    or world.kind_of(parent) != 'place' or origin.kind_of(parent) != 'place'
                    or configured.kind_of(parent) != 'place'
                    or any('private_to' in configured.state[a] for a in [parent, *configured.ancestors(parent)])
                    or any('private_to' in world.state[a] for a in [parent, *world.ancestors(parent)])
                    or any('private_to' in origin.state[a] for a in [parent, *origin.ancestors(parent)])):
                raise ValueError('resource extension permits only new configured single raw portions or fixed utilities in existing public origin places')
            atom = {'op': 'create', 'e': asdict(entity), 'to': parent, 'state': copy.deepcopy(state)}
            # This is explicitly a new experimental resource condition, not a
            # claim that the old scene promised it or that any actor supplied it.
            capability = None
        elif change.get('op') in QUIET_FIXED_OPS:
            op = change['op']
            expected = {'op', 'entity', 'source'} if op == 'add_public_excerpt' else {'op', 'entity'}
            parent, state = configured.parent.get(eid), configured.state[eid]
            entity = configured.entities[eid]
            created_before = any(a.get('op') == 'create' and isinstance(a.get('e'), dict)
                                 and a['e'].get('id') == eid for e in run.log for a in e.atoms)
            if (set(change) != expected or eid in world.entities or eid in origin.entities or created_before
                    or configured.kind_of(eid) != 'object' or state.get('portable') is not False
                    or configured.children(eid) or entity.identity
                    or world.kind_of(parent) != 'place' or origin.kind_of(parent) != 'place'
                    or configured.kind_of(parent) != 'place'
                    or any('private_to' in configured.state[e] for e in [eid, *configured.ancestors(eid)])
                    or any('private_to' in world.state[e] for e in [parent, *world.ancestors(parent)])
                    or any('private_to' in origin.state[e] for e in [parent, *origin.ancestors(parent)])
                    or entity.name not in origin.entities[parent].prose):
                raise ValueError('fixed-object migration requires an absent declared object promised in an existing public origin place')
            if op == 'add_empty_container':
                if state != {'portable': False, 'closed': True} or state.get('closed') is not True:
                    raise ValueError('empty fixed container must have only portable false and closed true, without contents')
            elif op == 'add_public_fixture':
                if not (state == {'portable': False}
                        or state == {'portable': False, 'surface': True} and state.get('surface') is True):
                    raise ValueError('public fixture may only be fixed scenery or a fixed supporting surface')
            else:
                marks = state.get('marks')
                if (set(state) != {'portable', 'marks'} or not isinstance(marks, list) or len(marks) != 1
                        or not isinstance(marks[0], dict) or set(marks[0]) != {'text', 'ink', 'style'}
                        or marks[0].get('ink') != 'printed' or marks[0].get('style') != 'printed'
                        or not isinstance(marks[0].get('text'), str) or not marks[0]['text'].strip()):
                    raise ValueError('public excerpt must be one fixed printed mark without other capabilities')
                source = change.get('source')
                if not isinstance(source, str):
                    raise ValueError('public excerpt requires an existing public source entity')
                shared = (set(_public_printed_texts(world, source))
                          & set(_public_printed_texts(configured, source))
                          & set(_public_printed_texts(origin, source)))
                supporting = next((s for s in sorted(shared) if marks[0]['text'] in s), None)
                if supporting is None:
                    raise ValueError('excerpt must occur verbatim in the same existing public printed source')
                excerpt_sources.append({'entity': eid, 'source': source, 'original': supporting})
            atom = {'op': 'create', 'e': asdict(entity), 'to': parent, 'state': copy.deepcopy(state)}
            capability = None  # No meta speech, memory injection, or forced wake.
        elif change.get('op') in ('add', 'add_blank_paper', 'add_copy_pad') and set(change) == {'op', 'entity'}:
            parent = configured.parent.get(eid)
            state = configured.state[eid]
            op = change['op']
            template_ok = (
                op == 'add' and state.get('portable') is False
                and (state == {'portable': False} or
                     (state == {'portable': False, 'surface': True} and state.get('surface') is True))
                or op == 'add_blank_paper' and state.get('portable') is True
                and state == {'portable': True, 'accepts': ['ink', 'graphite']}
                or op == 'add_copy_pad' and state.get('portable') is False
                and state.get('copies') is True and state == {'portable': False, 'copies': True})
            if (eid in world.entities or configured.kind_of(eid) != 'object'
                    or not template_ok or configured.children(eid)
                    or configured.entities[eid].identity
                    or world.kind_of(parent) != 'place'
                    or configured.kind_of(parent) != 'place'
                    or any('private_to' in configured.state[a]
                           for a in [eid, *configured.ancestors(eid)])
                    or any('private_to' in world.state[a]
                           for a in [parent, *world.ancestors(parent)])):
                raise ValueError('only absent exact configured material/fixed-object templates in existing public places may be added')
            atom = {'op': 'create', 'e': asdict(configured.entities[eid]),
                    'to': parent, 'state': copy.deepcopy(state)}
            capability = {'add': '这件固定公共物件现在可用于放置物品。',
                          'add_blank_paper': '这是一张尚无字迹的独立单页，可自愿取用书写或复写；数量有限，不自动补充。',
                          'add_copy_pad': '这是固定复写垫，可配合本人持有的无字迹纸页复写；不是复印机。'}[op]
        elif change.get('op') == 'consumable' and set(change) == {'op', 'entity', 'before', 'after'}:
            from library.consumption import portion_state
            current = world.state.get(eid, {})
            state = configured.state.get(eid, {})
            if (world.kind_of(eid) != 'object' or configured.kind_of(eid) != 'object'
                    or change['before'] is not None or change['after'] is not True
                    or not portion_state(current, enabled=False) or not portion_state(state)
                    or state != {**current, 'consumable': True}
                    or world.children(eid) or configured.children(eid)
                    or configured.entities[eid].identity):
                raise ValueError('consumable only enables an existing exact configured single portion without other state or contents')
            atom = {'op': 'set', 'e': eid, 'k': 'consumable', 'v': True}
            capability = '这份食饮现在可由实际直接持有者自愿一次用尽；只建模一份内容，不模拟包装余物，不补货，不追认过去曾吃喝。'
        elif change.get('op') == 'surface' and set(change) == {'op', 'entity', 'before', 'after'}:
            if (world.kind_of(eid) != 'object' or configured.kind_of(eid) != 'object'
                    or world.get(eid, 'portable') is not False or configured.get(eid, 'portable') is not False
                    or world.kind_of(world.container(eid)) != 'place'
                    or configured.kind_of(configured.container(eid)) != 'place'
                    or change['before'] is not None or 'surface' in world.state[eid]
                    or change['after'] is not True or configured.get(eid, 'surface') is not True
                    or any('private_to' in configured.state[a] for a in [eid, *configured.ancestors(eid)])
                    or any('private_to' in world.state[a] for a in [eid, *world.ancestors(eid)])):
                raise ValueError('surface only extends absent support to configured true on fixed public objects')
            atom = {'op': 'set', 'e': eid, 'k': 'surface', 'v': True}
            capability = '这是承放物品的表面，物品放在其上；包含关系及通行限制没有改变。'
        elif change.get('op') == 'accepts' and set(change) == {'op', 'entity', 'before', 'after'}:
            before, after = change['before'], change['after']
            if (world.kind_of(eid) != 'object' or configured.kind_of(eid) != 'object'
                    or before != world.get(eid, 'accepts')
                    or (before is not None and not isinstance(before, list))
                    or any(not isinstance(x, str) for x in (before or []))
                    or not isinstance(after, list) or not after
                    or any(not isinstance(x, str) or x not in ('ink', 'graphite') for x in after)
                    or len(set(after)) != len(after)
                    or not set(before or []).issubset(after)
                    or set(after) == set(before or [])
                    or after != configured.get(eid, 'accepts')):
                raise ValueError('accepts must exactly extend current value to configured ink/graphite support')
            atom = {'op': 'set', 'e': eid, 'k': 'accepts', 'v': copy.deepcopy(after)}
            capability = '这件物品现在可用' + '、'.join(
                {'ink': '墨水笔', 'graphite': '铅笔'}[x] for x in after) + '书写。'
        else:
            raise ValueError('unsupported affordance change')
        apply_atom(trial, atom)
        atoms.append(atom)
        if capability is not None:
            capabilities.append((eid, capability))

    delivered = []
    for eid, capability in capabilities:
        for actor in sorted(a for a in world.entities if world.kind_of(a) == 'person'):
            if not in_sight(trial, actor, eid) or not private_access(trial, actor, eid):
                continue
            text = (f'【物件可供性更正，非人物发言】{refer(trial, actor, eid)}：{capability}'
                    '自此生效，旧失败不追认；此前的行动、原话与记忆仍保留。')
            atom = {'op': 'remember', 'e': actor, 'at': world.clock, 'v': text}
            apply_atom(trial, atom)
            atoms.append(atom)
            delivered.append([actor, text])
    # All validation and atom execution finish on an isolated world first.
    before_digest = world.digest()
    for atom in atoms:
        apply_atom(world, atom)
    event = Event(run.log.next_id(), world.clock, 'maintenance', None, 'affordance_repair',
                  tuple(atoms), {'reason': spec['reason'], 'changes': spec['changes'],
                                 **({'origin_verification': verification, 'excerpt_sources': excerpt_sources}
                                    if verification is not None else {}),
                                 'digest_before': before_digest, 'digest_after': world.digest()})
    run.log.append(event)
    run.items.append({'kind': 'maintenance', 'at': world.clock, 'event_id': event.id,
                      'maintenance_type': 'affordance_repair',
                      **({'origin_verification': verification} if verification is not None else {}),
                      'reason': spec['reason'], 'changes': spec['changes'], 'perceived': delivered})
    run.provenance.append({'run_id': run.run_id, 'at': world.clock,
                           'metadata': {'affordance_repair': str(path),
                                        'affordance_repair_sha256': hashlib.sha256(raw).hexdigest(),
                                        **({'origin_verification': verification,
                                            'fixed_template_seed_sha256': hashlib.sha256(Path(seed_path).read_bytes()).hexdigest()}
                                           if verification is not None else {}),
                                        'affordance_repair_spec': spec}})
    return event
