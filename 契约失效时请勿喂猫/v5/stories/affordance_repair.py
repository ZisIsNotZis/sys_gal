"""Explicit, prospective affordance migration; never repairs past outcomes."""
import copy
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from engine.core import apply_atom
from engine.events import Event
from engine.render import refer
from engine.resolve import in_sight, private_access
from engine.seed import load


def apply_repairs(run, path, seed_path):
    raw = Path(path).read_bytes()
    spec = json.loads(raw)
    if (not isinstance(spec, dict) or set(spec) != {'reason', 'changes'}
            or not isinstance(spec['reason'], str) or not spec['reason'].strip()
            or not isinstance(spec['changes'], list) or not spec['changes']):
        raise ValueError('affordance repair requires reason and nonempty changes')
    configured = load(seed_path)
    world = run.world
    trial = copy.deepcopy(world)
    atoms, seen, capabilities = [], set(), []
    for change in spec['changes']:
        if not isinstance(change, dict):
            raise ValueError('affordance change must be an object')
        eid = change.get('entity')
        if not isinstance(eid, str) or eid in seen or eid not in configured.entities:
            raise ValueError('unknown or duplicate configured repair entity')
        seen.add(eid)
        if change.get('op') in ('add', 'add_blank_paper', 'add_copy_pad') and set(change) == {'op', 'entity'}:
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
                                 'digest_before': before_digest, 'digest_after': world.digest()})
    run.log.append(event)
    run.items.append({'kind': 'maintenance', 'at': world.clock, 'event_id': event.id,
                      'maintenance_type': 'affordance_repair',
                      'reason': spec['reason'], 'changes': spec['changes'], 'perceived': delivered})
    run.provenance.append({'run_id': run.run_id, 'at': world.clock,
                           'metadata': {'affordance_repair': str(path),
                                        'affordance_repair_sha256': hashlib.sha256(raw).hexdigest(),
                                        'affordance_repair_spec': spec}})
    return event
