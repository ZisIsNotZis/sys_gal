"""Reproduce the scale check without billing or generating any text."""
from collections import Counter
import json
import re
from read_tide import packs, stats, verify, delivery_check


def inspect(path):
    state = verify(path)
    events = state['events']
    contaminated = {}
    letters = []
    scenes = []
    similar = []
    for i, event in enumerate(events):
        try:
            delivery_check(event, legacy=True)
        except ValueError:
            contaminated[i+1] = [j+1 for j,t in enumerate(state['turns']) if j>i and (j-i)%2
                                 and event['letter'] in t['request_messages'][1]['content']]
        else:
            if event['letter']:
                letters.append(event['letter'])
        text = ''.join(re.findall('[一-鿿]',event['scene']))
        grams = {text[j:j+8] for j in range(len(text)-7)}
        for j, earlier in enumerate(scenes):
            score = len(grams & earlier) / max(1,len(grams | earlier))
            if score >= 0.5:
                similar.append((j+1,i+1,round(score,3)))
        scenes.append(grams)
    narrative = [dict(e,letter='') for e in events]
    safe = [dict(e,letter='') if i+1 in contaminated else e for i,e in enumerate(events)]
    valid = stats(safe)
    return dict(scenes=len(events), scene_han=stats(narrative)['han'],
                letter_han=valid['han']-stats(narrative)['han'],
                distinct_lines_han=valid['unique_line_han'], damaged_inboxes=contaminated,
                intact_letters=len(letters),over_240=sum(len(s)>240 for s in letters),
                near_duplicates=similar,
                duplicate_letters=sum(n-1 for n in Counter(letters).values()))


if __name__ == '__main__':
    for path in sorted(packs.RUNS.glob('_tide-*.jsonl.zst')):
        state = json.loads(packs.unpacked(path,strict=True)[1]['run.json'])
        if state['status']=='boundary':
            print(path.name,inspect(path))
        else:
            print(path.name,state['status'],len(state['events']))
