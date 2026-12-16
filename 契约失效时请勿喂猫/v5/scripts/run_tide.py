"""《渡船不载客》双视角长篇试验。角色独立写本地戏，只有寄出的纸笺跨岸。"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
import uuid

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import library
from engine.agent import ChatProvider, MODEL
from scripts.run_experiment import gates
from scripts.run_courtyard_pilot import pilot_seed_gate

SEED = ROOT / 'experiments/tide.yml'
NAME = '渡船不载客'
HOME = ROOT / 'stories/_tide/runs'
SPEC = {
    'scene': '大陆简体中文视觉小说正文，约1100至1400字。用真实换行分段。',
    'letter': '寄出的原文，至多240字。不寄就填空字符串。不得在这里写旁白。',
    'record': '仅自己可见的事实便签，80字内写下本场实际行动及未兑现约定，不要分析或解释。'
}
TOOLS = [dict(type='function', function=dict(name='finish_scene', description='落幕，决定是否寄出纸笺',
         parameters=dict(type='object', additionalProperties=False, required=list(SPEC),
                         properties={k:dict(type='string',description=v) for k,v in SPEC.items()})))]
STYLE = """你在合写一部长篇日式恋爱视觉小说，你只掌握自己这一岸。每次完成一个有现场感的完整场景。用自己第一人称写，没有标题、日期、章节号、选项和创作说明。对话用「」，分段短一些。
你的生活不围着信箱转。写一个今天非做不可的具体事情，和在场的人有来有往，允许好笑、尴尬、做错或付代价。配角按职务或亲属称谓，不新增专名。不能替另一岸写动作、回信、想法或新共同历史。对方没寄出的事你不可能知道。不要发明跨岸消息来源。
注意已说过和已完成的事。珍惜未决问题，但不要反复复述。今天的冲突、地点、收尾尽量和前场不同。别套用每天起床、收信、写信、等船的流程。少比喻，别用总结和金句收尾。感情的快慢由你决定。没有指定结局。
你在今天出船前收到列出的来信，可以选择是否回应。纸笺只在letter里写一次，正文不要再抄，也不要写寄出后的场景。记录只供自己日后核对。"""

def dump(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':'))

def stamp(seed, i):
    return (dt.date.fromisoformat(seed['date'])+dt.timedelta(days=i//2)).isoformat()

def delivery_check(event, *, legacy=False):
    """Reject damaged envelopes before any part enters another actor's inbox."""
    text = event['letter']
    if (re.search(r'<\s*/?\s*(?:parameter|function|tool_call)\b', text, re.I)
            or (len(event['record'])>=12 and event['record'].strip() in text)):
        raise ValueError('私人记录疑似混入纸笺，禁止投递')
    if not legacy and len(text)>240:
        raise ValueError('纸笺超过240字符，未投递')


def messages(seed, events, version=4):
    if version>=4 and len(events)>=28:
        from scripts.tide_calendar import isolated
        return isolated(seed,events,stamp)
    if version>=3 and len(events)>=28:
        from scripts.tide_calendar import later
        return later(seed,events,stamp)
    if version>=2 and len(events)>=2:
        from scripts.tide_calendar import prompt
        return prompt(seed,events,stamp)
    i=len(events)
    me=seed['people'][i%2]
    here=seed['places'][i%2]
    system=STYLE+'\n'+here['name']+'：'+here['prose']+'\n'+me['identity']+'\n'+ '\n'.join(x['prose'] for x in seed['objects'])
    rows=[]
    for j,e in enumerate(events):
        if j%2==i%2:
            rows.append(e['date']+' 自己的经历：'+(e['scene'] if j>=i-6 else e['record'])+'\n自己寄出：'+(e['letter'] or '未寄'))
        elif e['letter']:
            rows.append(e['date']+' 对方寄来：'+e['letter'])
        elif j==i-1:
            rows.append('最近一班无来信。')
    today=stamp(seed,i)
    rows.append(today+(' 上午，去程船发前。' if i%2==0 else ' 下午，回程船发前。')+
                ' 这是八周故事的第'+str(i//14+1)+'周。')
    if i>=108:
        rows.append('故事即将收束。这是你最后两场之一。最后一班纸笺在8月30日，不续写通航后的事。')
    if i>=2:
        rows.append('时段限制：只写今天'+('清早至上午十点' if i%2==0 else '中午十二点至下午三点')+
                    '的本地现场，结束在寄信截止之前。不是每天都得去码头。不要连续用相同道具、动作、金额、跑腿或者纸张的特写做戏。'
                    '场景里不要复印纸笺原文。样片可能有不同冲印副本，不能据此断言另一岸有什么。'
                    '身份资料写的是7月6日以前的状况，若和后来的经历冲突，以后来的为准。'
                    '若收过信，回应可以体现在实际行动里。别把人写成只顾忙工作的机器。')
    return [dict(role='system',content=system),dict(role='user',content='\n'.join(rows))]

def save(out, state):
    events=state['events']
    seed=state['seed']
    title='# 《'+NAME+'》\n\n'
    script=title
    for e in events:
        script+='## '+e['date']+' · '+e['actor']+'\n\n[角色] '+e['scene']+'\n\n'
        script+=('[角色] 寄出　'+e['letter'] if e['letter'] else '[世界] 本班无信')+'\n\n'
    context=title+'工具定义\n'+dump(TOOLS)+'\n\n'
    for t in state['turns']:
        context+='## '+t['date']+' · '+t['actor']+'\n\n'+dump(t)+'\n\n'
    files={'transcript.md':script,'context.md':context,'events.jsonl':''.join(dump(e)+'\n' for e in events),
           'run.json':dump(state)}
    for name,text in files.items():
        tmp=out/('.'+name)
        tmp.write_text(text,encoding='utf8')
        tmp.replace(out/name)

def run(seed, provider, out, limit, previous=None):
    state={'version':4,'seed':seed,'status':'running','model':MODEL,'events':[],'turns':[],
           'source':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
           'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()}
    if previous:
        prior=json.loads(previous.read_text(encoding='utf8'))
        if prior['seed']!=seed or prior['model']!=MODEL or len(prior['events'])>=limit:
            raise ValueError('恢复条件不符')
        state.update(events=prior['events'],turns=prior['turns'][:len(prior['events'])],parent=previous.parent.name)
        if len(state['turns'])!=len(state['events']):
            raise ValueError('缺少已执行的回合')
        for i,(event,turn) in enumerate(zip(state['events'],state['turns'])):
            delivery_check(event,legacy=prior.get('version',1)<4)
            if turn['request_messages']!=messages(seed,state['events'][:i]):
                raise ValueError('已完成回合的历史发生变化')
    out.mkdir(parents=True,exist_ok=False)
    events=state['events']
    save(out,state)
    for i in range(len(events),limit):
        req=messages(seed,events)
        t=dict(options=provider.request_options() if isinstance(provider,ChatProvider) else {},date=stamp(seed,i),actor=seed['people'][i%2]['name'],request_messages=req)
        state['turns'].append(t)
        try:
            decision=provider.decide(req,TOOLS)
            t.update(raw=decision.raw,usage=decision.usage,latency=decision.latency)
            a=decision.args
            delivery_check(a)
            if not a['scene'].strip() or not a['record'].strip():
                raise ValueError('空场景或空记录')
        except Exception as exc:
            t.update(error=type(exc).__name__,raw=t.get('raw',getattr(exc,'raw','')),
                     reason=str(exc) if type(exc) is ValueError else '',
                     usage=t.get('usage',getattr(exc,'usage',{})),metadata=getattr(exc,'metadata',{}))
            state['status']='validation_failed' if type(exc) is ValueError else 'provider_failed'
            save(out,state)
            raise
        events.append(dict(kind='scene',id=i+1,date=t['date'],actor=t['actor'],**a))
        state['status']='boundary' if i+1==limit else 'running'
        save(out,state)
        print(i+1,len(a['scene']),len(a['letter']),flush=True)
    return state

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--days',type=int,required=True,choices=range(1,57))
    parser.add_argument('--resume',type=Path)
    args=parser.parse_args()
    gates()
    pilot_seed_gate(SEED)
    seed=yaml.safe_load(SEED.read_text())
    provider=ChatProvider.from_env(MODEL)
    provider.max_tokens=12288
    provider.reasoning_effort="none"
    out=HOME/f'agent-{time.strftime("%Y%m%dT%H%M%S")}-{os.getpid()}-{uuid.uuid4().hex[:8]}-tide'
    print(out,flush=True)
    try:
        run(seed,provider,out,args.days*2,args.resume)
    finally:
        for action in ('pack','check'):
            subprocess.run([sys.executable,'scripts/pack_trajectory.py',action],cwd=ROOT,check=True)

if __name__=='__main__':
    main()
