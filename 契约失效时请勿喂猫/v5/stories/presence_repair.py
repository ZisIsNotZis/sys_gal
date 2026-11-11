"""Explicit prospective stage-presence migration; never retroactive movement."""
import copy
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from engine.core import apply_atom
from engine.events import Event
from engine.resolve import in_sight, private_access
from engine.seed import load
from library.scene_presence import ROUTES_FLAG


def _public(world, eid):
    return (world.kind_of(eid) == 'place' and all(
        'private_to' not in world.state.get(p, {}) for p in [eid, *world.ancestors(eid)]))


def apply_repairs(run, path, seed_path):
    raw = Path(path).read_bytes()
    spec = json.loads(raw)
    if (not isinstance(spec, dict) or set(spec) != {'reason', 'boundaries', 'actors'}
            or not isinstance(spec['reason'], str) or not spec['reason'].strip()
            or any(not isinstance(spec[k], list) or not spec[k] for k in ('boundaries', 'actors'))):
        raise ValueError('presence repair requires reason, nonempty boundaries and actors')
    configured = load(seed_path)
    world = run.world
    trial = copy.deepcopy(world)
    atoms, seen, roots = [], set(), set()
    for category, key in (('boundaries', 'scene_boundary'), ('actors', 'offstage_place')):
        for change in spec[category]:
            if (not isinstance(change, dict) or set(change) != {'entity', 'before'}
                    or not isinstance(change['entity'], str) or change['before'] is not None):
                raise ValueError('presence entries only allow entity and before:null')
            eid = change['entity']
            if eid in seen or eid not in world.entities or eid not in configured.entities:
                raise ValueError('unknown or duplicate presence entity')
            seen.add(eid)
            if key in world.state.get(eid, {}):
                raise ValueError('presence before does not match an absent capability')
            if category == 'boundaries':
                if (not _public(world, eid) or not _public(configured, eid)
                        or configured.get(eid, key) is not True):
                    raise ValueError('only configured public scene boundaries may be enabled')
                atom = {'op': 'set', 'e': eid, 'k': key, 'v': True}
                apply_atom(trial, atom)
                atoms.append(atom)
                continue
            outside = configured.get(eid, key)
            routes = world.flags.get(ROUTES_FLAG, {})
            if (world.kind_of(eid) != 'person' or configured.kind_of(eid) != 'person'
                    or not isinstance(routes, dict) or eid in routes
                    or not isinstance(outside, str) or outside in world.entities or outside in roots
                    or configured.kind_of(outside) != 'place' or configured.container(outside) is not None
                    or configured.children(outside)
                    or configured.state.get(outside) != {'private_to': eid, 'offstage_for': eid}
                    or configured.entities[outside].prose or configured.entities[outside].identity
                    or configured.entities[outside].aliases
                    or configured.entities[outside].name != '场景外'):
                raise ValueError('only an absent empty private root bound to this actor may be added')
            roots.add(outside)
            for atom in ({'op': 'create', 'e': asdict(configured.entities[outside]),
                          'state': {'private_to': eid, 'offstage_for': eid}},
                         {'op': 'set', 'e': eid, 'k': key, 'v': outside}):
                apply_atom(trial, atom)
                atoms.append(atom)
    trial.validate_topology()
    delivered = []
    for change in spec['actors']:
        actor = change['entity']
        names = [trial.entities[row['entity']].name for row in spec['boundaries']
                 if private_access(world, actor, row['entity']) and
                 (row['entity'] in world.knowledge.get(actor, []) or in_sight(world, actor, row['entity']))]
        exits = ('你已知或眼前的出口：' + '、'.join(names) + '。') if names else ''
        text = ('【场景能力接入，非人物发言】现在具备自主离场和返场能力。' + exits
                + '必须先按正常路线到已登记的公共出口，再自愿leave_scene；'
                '以后可自愿reenter_scene回到实际退出的原出口。'
                '此刻你的位置、持物和此前言行均未改变；不表示已离开、到家、睡着或等待，旧道别不追认为离场。')
        atom = {'op': 'remember', 'e': actor, 'at': world.clock, 'v': text}
        apply_atom(trial, atom)
        atoms.append(atom)
        delivered.append([actor, text])
    before_digest = world.digest()
    for atom in atoms:
        apply_atom(world, atom)
    event = Event(run.log.next_id(), world.clock, 'maintenance', None, 'presence_repair', tuple(atoms),
                  {'reason': spec['reason'], 'presence_spec': spec,
                   'digest_before': before_digest, 'digest_after': world.digest()})
    run.log.append(event)
    run.items.append({'kind': 'maintenance', 'maintenance_type': 'presence_repair',
                      'at': world.clock, 'event_id': event.id, 'reason': spec['reason'],
                      'boundaries': spec['boundaries'], 'actors': spec['actors'], 'perceived': delivered})
    run.provenance.append({'run_id': run.run_id, 'at': world.clock, 'metadata': {
        'presence_repair': str(path), 'presence_repair_sha256': hashlib.sha256(raw).hexdigest(),
        'presence_repair_spec': spec}})
    return event
