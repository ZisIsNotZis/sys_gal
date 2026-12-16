"""Build the reader only from a sealed run and verify the two inboxes."""
from collections import Counter
from html import escape
import json
from pathlib import Path
import re
import sys

from run_tide import ROOT, messages, stamp, delivery_check
from scripts import pack_trajectory as packs


def verify(path):
    meta, files = packs.unpacked(path, strict=True)
    if meta['story'] != '_tide' or set(files) != {'context.md','run.json','events.jsonl','transcript.md'}:
        raise ValueError('不是完整的双岸实验')
    state=json.loads(files['run.json'])
    events=state['events']
    if events != [json.loads(row) for row in files['events.jsonl'].splitlines()]:
        raise ValueError('事件副本不同')
    if state['status'] != 'boundary' or len(events)%2 or len(events)!=len(state['turns']):
        raise ValueError('未到正常分段点')
    for i,(e,t) in enumerate(zip(events,state['turns'])):
        seed=state['seed']
        if e['id']!=i+1 or e['date']!=stamp(seed,i) or e['actor']!=seed['people'][i%2]['name']:
            raise ValueError(i)
        raw=json.loads(json.loads(t['raw'])['function']['arguments'])
        if any(e[k]!=raw[k] for k in ('scene','record','letter')):
            raise ValueError('回执不符')
        expected=messages(seed,events[:i],state.get('version',1))
        if expected!=t['request_messages']:
            raise ValueError(f'第{i+1}场上下文不符')
    return state


def stats(events):
    lines=[s.strip() for e in events for k in ('scene','letter') for s in e[k].splitlines() if s.strip()]
    unique=list(dict.fromkeys(lines))
    count=lambda rows:sum(len(re.findall('[一-鿿]',s)) for s in rows)
    return {'scenes':len(events),'han':count(lines),'unique_line_han':count(unique),
            'letters':sum(bool(e['letter']) for e in events),'repeat':Counter(s for s in lines if len(s)>=12).most_common(3)}


def layout(text):
    return [s.strip() for s in text.replace(r'\n','\n').splitlines() if s.strip()]


def build(path):
    state=verify(path)
    events=state['events']
    invalid=set()
    for e in events:
        try:
            delivery_check(e,legacy=True)
        except ValueError:
            invalid.add(e['id'])
    info=stats([dict(e,letter='') if e['id'] in invalid else e for e in events])
    print(info)
    pages=[]
    links=[]
    for i,e in enumerate(events):
        if i%2==0:
            links.append(f'<option value="{i//2}">{e["date"][5:]}　两岸</option>')
            pages.append('<article>')
        place=('灯岛 · 去程','北岸 · 回程')[i%2]
        pages.append(f'<section><small>{e["date"]}　/　{place}</small><h2>{escape(e["actor"])}</h2>')
        pages += ['<p>'+escape(s)+'</p>' for s in layout(e['scene'])]
        if e['id'] in invalid:
            pages.append('<aside>编者注　此处信件混入私人便签。原运行投递了损坏的内容，阅读版不把它当作台词。</aside></section>')
            if i%2:
                pages.append('</article>')
            continue
        pages.append('<aside><b>'+('寄出的纸笺' if e['letter'] else '本班未寄')+'</b><br>'+escape('\n'.join(layout(e['letter'])))+'</aside></section>')
        if i%2:
            pages.append('</article>')
    html=Path(__file__).with_name('tide.html').read_text()
    for k,v in {'links':''.join(links),'days':str(len(links)),'count':f'{info["unique_line_han"]:,}',
                'pack':path.name,'pages':'\n'.join(pages)}.items():
        html=html.replace('{{'+k+'}}',v)
    (ROOT.parents[1]/'docs/tide.html').write_text(html,encoding='utf8')

if __name__=='__main__':
    build(Path(sys.argv[1]))
