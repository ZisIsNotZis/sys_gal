"""双岸修订稿：先选择和结算，后写场景。保留每份被退回的稿件。"""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.run_tide import SEED, dump, yaml, pilot_seed_gate, gates
from scripts.tide_world import day, view, options, resolve, last_frame, NAMES
from engine.agent import MODEL, ChatProvider, Decision, ProviderReadinessError

HOME=ROOT/'stories/_crossing/runs'
FIELDS={
    'choose':{'action':'从本场选项中抄一个键，只有甲、乙或本地。','letter':'今天实际寄出的纸笺，不署名，0至150个字。不寄填空字符串。'},
    'write':{'title':'短小、抓人的本场标题','scene':'本场小说，约2100至2500汉字，有真实换行。','record':'60字以内，本岸确实发生了什么。第三人称。不要抄信或揣测别人。'},
    'review':{'result':'通过或退修','note':'通过时填空。退修只给可核对的事实错误和改法，最多120字。'}
}
ROLE='''这是原创成人恋爱视觉小说《渡船不载客》。情绪可以具体、狼狈、轻快、有欲望。不要按正确答案扮演好人。双方六年前很亲近但没有确定关系。别发明重大共同经历，别代替对方开口。两人的关联只通过真实来信和对信的反应显现。'''
CHOOSE=ROLE+'''此刻只代表当天的我作决定。你有独立的职业、面子和想要的东西。你只能为自己作本场许可的选择，不能翻案。新信是难得的私下机会，想说话就说，允许示弱、试探、难听的真话或故意不回。来信中的直接问题值得认真对待。纸笺写给对岸的那一个人，不是今日流水账，不用礼貌寒暄和金句，不要天天约见，不要重复赌约。不要声称已经和对方见过面、打过电话、收过物品。'''
WRITE=ROLE+'''你只写此岸的本地戏。第一人称“我”是当前视角人物。先有一个此时此地很想要的东西，遇上一个也有私心的人，从两人的纠缠中写出新的后果。把决定写成过程，允许一次误读和意料之外的反应。来信引起的反应要落在动作里，尤其注意对方第一次说的秘密。对岸人物不在现场，不能出现、给我打电话或由别人带来消息。只用本地配角，以职务或亲属称呼，不发明专名。不新造重大病故、第三者和阴谋。
中文口语，台词用「」，一段一两句，长短有别。现场对话要够多，人物不必说完整句。写够一场有起落的戏，约2100至2500汉字，别堆景物和回忆。开头不写日期、天气、海风或抽象感想。不要重复写信、拆信、等船或操作器材的步骤。正文不复写今天寄出的文字，纸笺随后由系统投递。不要提章节、系统或写作。少用比喻，禁止人生总结和“不是……而是……”式金句。停在一个值得多看两秒的动作或一句话上。'''
REVIEW='''你负责连续性校对。核对本地视角、地点、因果、已确认选择和信件。大错才退修：停航时两位主角见面或用其他途径传话、知道对岸秘密却无信件来源、互寄实物、同日收到刚寄出的信、明明已完成的核心选择又翻案、明确与回执或本场信件矛盾、把视角写反、正文退化为重复或输出格式损坏。未寄信、梦境、想象、角色撒谎、没提到无关事项、称谓和行文喜好均不算错。要有直接证据。只检查这份新场景和便签，不修改既有史实。'''

FIELDS['polish']=FIELDS['write']

def tool(verb):
    props={k:dict(type='string',description=v) for k,v in FIELDS[verb].items()}
    return [dict(type='function',function=dict(name=verb,description='提交本轮结果',parameters=dict(
        type='object',properties=props,required=list(props),additionalProperties=False)))]

def requests(seed, events, phase, pending):
    facts=view(seed,events)
    if pending.get('edition',1)>=2:
        facts+='\n【时间线】来信都是本人今晨已读。纸笺由世界在今晚投递箱收取，明天送达。正文不描写去寄信或写信过程。两岸均无共同传话人。除今日可选项，不能重新决定合同、报名、买毛衣、暗房、交件等核心事项。'
        if phase=='choose':
            facts+='回信若写，像对一个很熟的人说话。宁可短而有细节，别给对方写勉励与工作总结。可以承认以前没说的事。'
        if phase=='write':
            facts+='正文约两千五百汉字。人物有自己的欲望、窘迫和幽默感，不要写成工作日报。第一段从一句惹麻烦的台词或意外开场，不要总用海风、票根、合上抽屉等意象。配角只用职务或亲属称谓。'
    if pending.get('edition')==3:
        facts+='\n【本地现场】现场只有本岸居民。对岸主角始终无法来现场，连匿名客人、戴帽子的客人、门口的人也不可能是对方。严禁替对方写当下的动作和台词。每场从新的具体困难开始，不再重演今天之前的事。'
        facts+='\n【格式修订】'+pending.get('rejection','只调用一次工具，所有栏位各写一次。')
        if phase=='choose':
            facts+='请只用可选键，只有本地时抄写本地。纸笺不要复述今天的事，把话说给对方一个人听。允许不寄。'
    if phase=='choose':
        return CHOOSE,facts+'\n【可选】'+dump(options(events))+('\n前一份无效。严格抄写可选键。纸笺缩到80字以内，不能复用过去寄出的原文。' if pending.get('bad_choices') else '')
    decision=pending['decision']
    facts+='\n【唯一批准的结果】'+decision['receipt']+'\n【本场结束后才寄出】'+(decision['letter'] or '没有寄信')
    if phase=='polish':
        return ('你是小说校对编辑。保持视角、语言节奏和全部有效场面。仅修正事实出错的语句及相邻衔接，保留其余原句。'
                '核对校对意见是否真的成立，不能为修错而把角色关系写成另一个故事。只提交修订后的标题、整场小说和本岸便签。不要解释。'
                '不能增加新的两岸联系、共同历史和旁白总结。'), facts+'\n【原稿】'+dump(pending['draft'])+'\n【待核对】'+pending['fix']
    if phase=='review':
        return REVIEW,facts+'\n【新场景】'+dump(pending['draft'])
    voice=('我叫于夏。我跟人打赌的时候嘴比脑子快，手上会留着没洗干净的颜色。不要每场都打赌。',
           '我叫陆川。我比较在意具体的价格、距离和误差，讲冷笑话有时没人笑。不要每场都算账。')[len(events)%2]
    history='\n'.join(e['title']+'：'+e['scene'][-60:] for e in events[-6::2]) if len(events)>=6 else ''
    return WRITE+'\n'+voice,facts+'\n【避免重复以下旧收尾】'+history+'\n【上次退修意见】'+pending.get('fix','无')

def write_state(out,state,seal=False):
    if seal:
        sections=[]
        for e in state['events']:
            sections.append(f"## {e['date']} · {e['place']} · {e['actor']}\n\n[角色] {e['title']}\n\n{e['scene']}\n\n"+
                            ('[角色] 寄出 '+e['letter'] if e['letter'] else '[世界] 未寄'))
        files={'events.jsonl':''.join(dump(e)+'\n' for e in state['events']),
               'context.md':'# 每次请求、工具定义与原始回执\n\n'+'\n\n'.join(map(dump,state['turns'])),
               'transcript.md':'# 渡船不载客 · 两岸修订稿\n\n'+'\n\n'.join(sections)+'\n\n[世界] '+dump(state.get('ending'))}
        for name,text in files.items():
            (out/name).write_text(text,encoding='utf8')
    tmp=out/'.state'
    tmp.write_text(dump(state),encoding='utf8')
    tmp.replace(out/'run.json')

def phase_of(p):
    if p.get('edition',1)>=2 and 'draft' in p and p.get('fix'):
        return 'polish'
    return 'choose' if 'decision' not in p else 'write' if 'draft' not in p else 'review'


def defect(a,actor):
    for value in a.values():
        if not value.strip() or re.search(r'<\s*/?\s*(?:parameter|function|tool_call)\b',value,re.I):
            return '上稿缺字段或混入工具标签。缩至约1700汉字，工具参数内只写纯文本。'
    remote=NAMES[1-NAMES.index(actor)]
    if re.search(remote+r'(?:突然现身|亲自到|站在|走进|来到|出现在|现身|推门|当面|闯进)',a['record']):
        return '便签写出对岸主角亲临现场的嫌疑。仅写本地当前发生的事，严禁见面。'
    return ''


def read_verdict(raw):
    """Only recover an exact, complete review (the backend may echo it twice)."""
    text=json.loads(raw).get('content') or ''
    rows=text.strip().split('</tool_call>')
    if rows.pop() or len(rows) not in (1,2) or len(set(x.strip() for x in rows))!=1:
        raise ValueError('校对格式损坏')
    match=re.fullmatch(r'<tool_call>\s*<function=review>\s*<parameter=result>\s*(通过|退修)\s*</parameter>\s*<parameter=note>\s*([^<>]*)</parameter>\s*</function>',rows[0].strip())
    if not match:
        raise ValueError('非校对回执')
    return {'result':match[1],'note':match[2].strip()}


def decode_text(raw,phase):
    obj=json.loads(raw)
    if not isinstance(obj,dict) or obj.get('tool_calls') or not isinstance(obj.get('content'),str):
        raise ValueError('非独立文本回执')
    if phase=='review':
        return read_verdict(raw)
    pattern=r'\s*<tool_call>\s*<function='+phase+'>'
    for field in FIELDS[phase]:
        pattern+=r'\s*<parameter='+field+r'>([^<>]*)</parameter>'
    m=re.fullmatch(pattern+r'\s*</function>\s*</tool_call>\s*',obj['content'])
    if not m:
        raise ValueError('工具参数不完整或存在歧义')
    return dict(zip(FIELDS[phase],(v.strip() for v in m.groups())))


def recover_verdict(p,turn):
    verdict=read_verdict(turn['raw'])
    if verdict['result']!='退修' or not verdict['note']:
        raise ValueError('旧失败档仅接受明确退修意见')
    p['fix']=verdict['note']
    turn['recovered_review']=verdict


def advance(state,provider,out):
    events=state['events']
    p=state['pending']
    p['edition']=3
    phase=phase_of(p)
    system,user=requests(state['seed'],events,phase,p)
    messages=[dict(role='system',content=system),dict(role='user',content=user)]
    tools=tool(phase)
    t=dict(day=day(len(events)),edition=3,phase=phase,request_messages=messages,tools=tools)
    state['turns'].append(t)
    try:
        old=state['turns'][-2] if len(state['turns'])>1 else {}
        envelope=None
        if (old.get('error')=='ProviderReadinessError' and old['phase']==phase
                and old['request_messages']==messages and old['tools']==tools):
            try:
                args=decode_text(old['raw'],phase)
            except ValueError:
                pass
            else:
                envelope=old['raw']
                t['recovered_from']=len(state['turns'])-2
                latency,usage=0,{}
        if envelope is None:
            try:
                reply=provider.decide(messages,tools)
            except ProviderReadinessError as exc:
                if not exc.raw:
                    raise
                try:
                    args=decode_text(exc.raw,phase)
                except ValueError:
                    raise exc
                envelope,latency,usage=exc.raw,exc.latency,exc.usage
        if envelope:
            t['tool_envelope']=envelope
            reply=Decision(phase,args,dump({'function':{'name':phase,'arguments':dump(args)}}),latency,usage)
    except Exception as exc:
        t.update(error=type(exc).__name__,raw=getattr(exc,'raw',''),usage=getattr(exc,'usage',{}))
        state['status']='provider_failed'
        raise
    a=reply.args
    t.update(raw=reply.raw,usage=reply.usage,latency=reply.latency)
    if phase=='choose':
        try:
            p['decision']=resolve(events,a['action'].strip(),a['letter'])
        except ValueError as exc:
            t['rejected']=str(exc)
            p['bad_choices']=p.get('bad_choices',0)+1
            if p['bad_choices']>=3:
                raise
    elif phase in ('write','polish'):
        issue=defect(a,p['decision']['actor'])
        if issue:
            t['rejected']=issue
            p['rejection']=issue
            p['invalid']=p.get('invalid',0)+1
            if p['invalid']>=3:
                raise ValueError(issue)
            write_state(out,state)
            return
        p['draft']=a
        if phase=='polish':
            events.append({**p['decision'],**a})
            state['pending']={}
    elif a['result'].strip()=='通过':
        events.append({**p['decision'],**p['draft']})
        state['pending']={}
    elif a['result'].strip()=='退修' and a['note'].strip():
        p['revisions']=p.get('revisions',0)+1
        p['fix']=a['note']
    else:
        raise ValueError('校对未明确裁决')
    write_state(out,state)
    print(len(events),phase,t.get('rejected',a.get('result','')),flush=True)

def play(out,provider,days,previous=None,editor_note=''):
    seed=yaml.safe_load(SEED.read_text())
    state=dict(seed=seed,model=MODEL,turns=[],events=[],pending={})
    if previous:
        state=json.loads(previous.read_text())
        if state['seed']!=seed or state['model']!=MODEL or len(state['events'])>=days:
            raise ValueError('存档不适用')
        check_events(state)
        state['parent']=previous.parent.name
        last=state['turns'][-1]
        if last.get('error')=='ProviderReadinessError' and last['phase']=='review':
            recover_verdict(state['pending'],last)
        if editor_note:
            if not state['pending'].get('fix') or state['turns'][-2]['phase']!='write':
                raise ValueError('没有可修的旧稿')
            state.setdefault('notes',{})[str(len(state['turns']))]=editor_note
            draft=json.loads(json.loads(state['turns'][-2]['raw'])['function']['arguments'])
            state['pending']['draft']=draft
            state['pending']['fix']+=' '+editor_note
    out.mkdir(parents=True,exist_ok=False)
    state.update(status='running',options=provider.request_options(),commit=subprocess.check_output(
        ['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip())
    try:
        while len(state['events'])<days:
            advance(state,provider,out)
        if days==56:
            state['ending']=last_frame(state['events'])
        state['status']='boundary'
    finally:
        if state['status']=='running':
            state['status']='interrupted'
        write_state(out,state,True)
    return state

def check_events(state):
    events=[]
    for e in state['events']:
        expected=resolve(events,e['choice'],e['letter'])
        if any(e[k]!=v for k,v in expected.items()):
            raise ValueError('回执不符')
        events.append(e)
    if len(events)==56 and last_frame(events)!=state['ending']:
        raise ValueError('结尾不符')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--days',type=int,required=True,choices=range(1,57))
    parser.add_argument('--resume',type=Path)
    parser.add_argument('--editor-note',default='')
    args=parser.parse_args()
    gates()
    pilot_seed_gate(SEED)
    provider=ChatProvider.from_env(MODEL)
    provider.max_tokens=12288
    provider.reasoning_effort='none'
    out=HOME/f'agent-{time.strftime("%Y%m%dT%H%M%S")}-{os.getpid()}-{uuid.uuid4().hex[:8]}-crossing'
    print(out,flush=True)
    try:
        play(out,provider,args.days,args.resume,args.editor_note)
    finally:
        for action in ('pack','check'):
            subprocess.run([sys.executable,'scripts/pack_trajectory.py',action],cwd=ROOT,check=True)

if __name__=='__main__':
    main()
