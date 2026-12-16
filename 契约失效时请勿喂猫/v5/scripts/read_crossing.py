"""Replay model turns before pairing their output with a separately authored adaptation."""
import json
from pathlib import Path
from html import escape
import re
import sys
import shutil
import os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.run_crossing import decode_text, read_verdict, phase_of, ROOT, requests, tool, check_events, resolve, day, last_frame, dump
from scripts import pack_trajectory as packs


def verify(path):
    if not shutil.which('zstd') and sys.version_info>=(3,14):
        os.environ['PATH']=str(ROOT/'scripts/stdlib-bin')+os.pathsep+os.environ.get('PATH','')
    issues=packs.pack_problems(path)
    if issues:
        raise ValueError(issues)
    meta,files=packs.unpacked(path)
    if len(packs.read_records(path))!=1+len(files):
        raise ValueError('重复或非文件记录')
    if meta['story']!='_crossing' or set(files)!={'context.md','events.jsonl','run.json','transcript.md'}:
        raise ValueError('缺少完整四件')
    state=json.loads(files['run.json'])
    check_events(state)
    events=[]
    pending={}
    for n,t in enumerate(state['turns']):
        if str(n) in state.get('notes',{}):
            pending['draft']=json.loads(json.loads(state['turns'][n-2]['raw'])['function']['arguments'])
            pending['fix']+=' '+state['notes'][str(n)]
        if 'edition' in t:
            pending['edition']=t['edition']
        phase=phase_of(pending)
        sysmsg,usrmsg=requests(state['seed'],events,phase,pending)
        req=[dict(role='system',content=sysmsg),dict(role='user',content=usrmsg)]
        if (t['day']!=day(len(events)) or t['phase']!=phase or t['request_messages']!=req
                or t['tools']!=tool(phase)):
            raise ValueError(f'回合 {n+1} 的视角不符')
        if t.get('error'):
            if t.get('recovered_review'):
                verdict=read_verdict(t['raw'])
                if verdict!=t['recovered_review']:
                    raise ValueError('校对恢复不符')
                pending['fix']=verdict['note']
            continue
        call=json.loads(t['raw'])['function']
        if call['name']!=phase:
            raise ValueError('工具不符')
        a=json.loads(call['arguments'])
        if 'tool_envelope' in t and a!=decode_text(t['tool_envelope'],phase):
            raise ValueError('文本回执不符')
        if 'recovered_from' in t and (not n or t['recovered_from']!=n-1 or state['turns'][n-1].get('raw')!=t.get('tool_envelope') or not state['turns'][n-1].get('error')):
            raise ValueError('恢复来源不符')
        if 'review_envelope' in t and a!=read_verdict(t['review_envelope']):
            raise ValueError('校对解析不符')
        if phase in ('write','polish') and (t.get('rejected') or any('<parameter' in v or '</tool_call' in v or not v.strip() for v in a.values())):
            if t.get('rejected'):
                pending['rejection']=t['rejected']
            continue
        if phase=='choose':
            try:
                pending['decision']=resolve(events,a['action'].strip(),a['letter'])
            except ValueError as exc:
                if t.get('rejected')!=str(exc):
                    raise
                pending['bad_choices']=pending.get('bad_choices',0)+1
        elif phase=='write':
            pending['draft']=a
        elif phase=='polish':
            events.append({**pending['decision'],**a})
            pending={}
        elif a['result'].strip()=='通过':
            events.append({**pending['decision'],**pending['draft']})
            pending={}
        elif a['result'].strip()=='退修':
            pending['fix']=a['note']
            if t.get('edition',1)<2:
                del pending['draft']
        else:
            raise ValueError('无有效校对意见')
    if events!=state['events'] or events!=[json.loads(line) for line in files['events.jsonl'].splitlines()]:
        raise ValueError('发表文本与模型回执不符')
    return state


def stats(state):
    es=state['events']
    lines=[s.strip() for e in es for k in ('scene','letter') for s in e[k].splitlines() if s.strip()]
    han=lambda rows:sum(len(re.findall('[一-鿿]',s)) for s in rows)
    return dict(days=len(es),scene=han(e['scene'] for e in es),letters=han(e['letter'] for e in es),
                sent=sum(bool(e['letter']) for e in es),distinct=han(dict.fromkeys(lines)),
                usage=sum(t['usage'].get('total_tokens',0) for t in state['turns']),
                drafts=sum(t['phase']=='write' for t in state['turns']))


def edited():
    base=ROOT/'experiments/crossing'
    chapters={}
    for i,title in enumerate(('半米','两把椅子','空着的名字'),1):
        chapters[i]=(title,(base/(title+'.txt')).read_text())
    for path in sorted(base.glob('第*周.txt')):
        parts=re.split(r'^# (\d+) (.+)$',path.read_text(),flags=re.M)
        if parts[0].strip() or len(parts)==1:
            raise ValueError(path)
        for i in range(1,len(parts),3):
            n=int(parts[i])
            if n in chapters:
                raise ValueError(n)
            chapters[n]=(parts[i+1],parts[i+2])
    return chapters


def paragraphs(s):
    return ''.join('<p>'+escape(row.strip())+'</p>' for row in s.splitlines() if row.strip())


def render(date,actor,title,scene,letter,raw=False):
    label='模型原稿' if raw else '编者修订'
    html=f'<div class="time"><b>{date}　{actor}</b>　{label}</div><h2>{escape(title)}</h2>'
    if actor!='尾声':
        html+='<button class="switch">'+('读修订稿' if raw else '读模型原稿')+' ⇄</button>'
    html+=paragraphs(scene)
    if letter:
        html+='<section class="letter"><div class="row">傍晚寄出　/　次晨送达 · '+('原信' if raw else '改写')+'</div>'+paragraphs(letter)+'</section>'
    return html


def make_book(events,chapters):
    book=[]
    if set(chapters)!=set(range(1,len(events)+2)):
        raise ValueError('缺章')
    for i in range(len(chapters)):
        title,text=chapters[i+1]
        scene, *parts=re.split(r'^> ',text,flags=re.M)
        e=events[i] if i<len(events) else None
        if bool(parts)!=bool(e and e['letter']) or not scene.strip():
            raise ValueError(f'第{i+1}日发信状态或正文不符')
        _,m,d=day(i).split('-')
        date=f'{int(m)}月{int(d)}日'
        actor=e['actor'] if e else '尾声'
        week='第'+'一二三四五六七八'[i//7]+'周' if e else '复航日'
        html=render(date,actor,title,scene,'\n'.join(parts))
        raw=render(date,actor,e['title'],e['scene'],e['letter'],True) if e else html
        if e and e['slot']:
            raw+='<details><summary>当天的世界记录</summary>'+escape(e['receipt'])+'</details>'
        book.append(dict(date=date,actor=actor,title=escape(title),original=escape(e['title']) if e else escape(title),week=week,html=html,raw=raw))
    return book


def publish(state):
    events=state['events']
    frame=last_frame(events)
    if not frame['meet'] or state['status']!='boundary':
        raise ValueError('尾声需要双方都赴约的完稿')
    chapters=edited()
    book=make_book(events,chapters)
    data=json.dumps(book,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    notes="""<p>停航八周，一天写一岸。于夏和陆川由同一模型分开扮演，各自只收到本人的经历、公开处境与已送达的信。日历、选项和后果由程序预先规定。模型先决定寄不寄信，再写当天，另一次调用负责挑错。退修后仍有疏漏。</p>
<p>修订稿是编者根据这条时间线重新写的小说。对白、动机、支线和信件均有改写。标题下可切换到模型定稿和寄出的原信，后续各章沿用所选版本。两版共有同一个复航条件，尾声由编者执笔。切换后请留意两版细节不同。</p>
<p>用左右键翻页。阅读位置尽量保存在本机。另有更早的<a href="tide.html">双视角八周实验稿</a>与<a href="../index.html">项目看板</a>。</p>"""
    template=Path(__file__).with_name('crossing.html').read_text()
    target=ROOT.parents[1]/'docs/crossing.html'
    target.write_text(template.replace('{{notes}}',notes.replace('\n','')).replace('{{book}}',data))
    print(frame,stats(state),'编者正文含信',sum(len(re.findall('[一-鿿]',s)) for _,s in chapters.values()))


SOURCE='_crossing-agent-20261216T150627-1466744-a40e5fd5-crossing.jsonl.zst'


if __name__=='__main__':
    publish(verify(packs.RUNS/SOURCE))
