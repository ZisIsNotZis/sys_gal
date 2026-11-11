"""Explicit, replayable correction of a faulty environment description.

Never rewrites past prompts, sessions, memories or entity definitions. The
maintenance event is separate from actor decisions and scheduled story events.
"""
import json
from pathlib import Path
from engine.core import apply_atom
from engine.events import Event
from engine.resolve import private_access
from engine.render import refer


def apply_repairs(run, path):
    payload = json.loads(Path(path).read_text(encoding='utf-8'))
    if (set(payload) != {'reason', 'changes'} or not isinstance(payload['reason'], str)
            or not payload['reason'] or not isinstance(payload['changes'], list)
            or not payload['changes']):
        raise ValueError('presentation repair requires reason and nonempty changes')
    world = run.world
    atoms, delivered, seen = [], [], set()
    for change in payload['changes']:
        if (set(change) != {'entity', 'before', 'after'}
                or not all(isinstance(v, str) and v for v in change.values())):
            raise ValueError('only entity/before/after prose changes are allowed')
        eid = change['entity']
        if eid in seen or eid not in world.entities:
            raise ValueError('unknown or duplicate repair entity')
        if world.kind_of(eid) not in ('place', 'object'):
            raise ValueError('presentation repair is limited to places and objects')
        seen.add(eid)
        before = world.get(eid, 'presentation_prose', world.entities[eid].prose)
        if before != change['before'] or before == change['after']:
            raise ValueError('repair before text does not match current presentation')
        atoms.append({'op': 'set', 'e': eid, 'k': 'presentation_prose', 'v': change['after']})
        # Notify only actors actually given the old description; no omniscient
        # correction to people who never perceived this object or room.
        needle = f'{world.entities[eid].name}（{before}'
        recipients = {item['actor'] for item in run.items if item.get('kind') == 'turn'
                      and any(needle in text for text in
                              [str(item.get('prompt', {}).get('turn', '')),
                               *item.get('texts', [])])}
        for actor in sorted(recipients):
            if not private_access(world, actor, eid):
                continue
            text = (f'【环境呈现更正，非人物发言】此前关于{refer(world, actor, eid)}的描述有误：'
                    f'「{before}」。正确描述是「{change["after"]}」。'
                    '此前收到的旧描述及你已做的事仍保留；这次更正不证明任何人的意图。')
            atoms.append({'op': 'remember', 'e': actor, 'at': world.clock, 'v': text})
            delivered.append([actor, text])
    before_digest = world.digest()
    for atom in atoms:
        apply_atom(world, atom)
    event = Event(run.log.next_id(), world.clock, 'maintenance', None, 'presentation_repair',
                  tuple(atoms), {'reason': payload['reason'], 'changes': payload['changes'],
                                 'digest_before': before_digest, 'digest_after': world.digest()})
    run.log.append(event)
    run.items.append({'kind': 'maintenance', 'at': world.clock, 'event_id': event.id,
                      'reason': payload['reason'], 'changes': payload['changes'],
                      'perceived': delivered})
    return event
