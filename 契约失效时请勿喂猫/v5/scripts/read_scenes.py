"""从四份封存记录校验并生成离线选读。对白直接取自行动回执。"""
from __future__ import annotations

import json
import hashlib
import subprocess
import sys
from html import escape
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import library  # register renderers
from engine.events import EventLog, replay
from engine.seed import build
from scripts import pack_trajectory as packs

NAMES = dict(chen_mo='陈默', chen_mother='母亲', tang_xiaolan='唐小岚',
             station_owner='陈站长', delivery_driver='何师傅', parcel_customer='周岚',
             senior_clerk='林早', new_clerk='沈晓', jia='甲', yi='乙', bing='丙')


class Scene:
    def __init__(self, key):
        self.path, = packs.RUNS.glob(f'*agent-*{key}*.jsonl.zst')
        problems = packs.pack_problems(self.path)
        if problems:
            raise ValueError(problems)
        meta, files = packs.unpacked(self.path)
        if len(meta['files']) != 4 or set(files) != {'run.json','events.jsonl','context.md','transcript.md'}:
            raise ValueError('归档清单不完整')
        saved = json.loads(files['run.json'])
        self.items = saved['items']
        if 'provenance' in saved:
            source = saved['provenance'][0]['metadata']
            seed = source['configured_seed_text']
            if hashlib.sha256(seed.encode()).hexdigest() != source['configured_seed_sha256']:
                raise ValueError('种子摘要不一致')
        else:
            seed = subprocess.check_output(['git', 'show',
                '2e84584:契约失效时请勿喂猫/v5/stories/s2_borrow_note/seed.yml'], cwd=ROOT)
        self.data = yaml.safe_load(seed)
        events = json.loads(files['events.jsonl'])
        if not events or any(not e['note'].get('digest_after') for e in events):
            raise ValueError('缺事件摘要')
        world = replay(lambda: build(self.data), EventLog.from_json(events))
        if world.digest() != saved['digest']:
            raise ValueError('终态不符')
        self.count = len(events)
        self.previous = 0
        self.source = f'<a download href="../契约失效时请勿喂猫/v5/runs/{self.path.name}">下载完整归档 · {self.count} 条事件</a>'

    def line(self, number, caption=None):
        item = self.items[number-1]
        if number <= self.previous or item['decided_by'] != 'agent' or (not item['ok'] and caption is None):
            raise ValueError((number, self.path))
        self.previous = number
        raw = item['texts'][0] if item['ok'] else '未执行 · ' + item['reason']
        name = NAMES[item['actor']]
        if caption is None:
            if item['verb'] not in ('speak','announce') or not raw.endswith('」'):
                raise ValueError(raw)
            body = escape(raw.split('：「',1)[1][:-1])
            if raw.startswith('你压低'):
                target = item.get('to')
                name += '<small>对' + escape({'陈默妈':'母亲','中年妇人':'母亲','那个人':'唐小岚'}.get(target,target)) + '低声</small>'
            visible = f'<b>{name}</b><span>{body}</span>'
        else:
            visible = f'<i>{escape(caption)}</i>'
        minute = item['at']
        # 旧《借条》context 是事后块，只从实际 prompt 取事前可见信息。
        before = item['context'] if item.get('request_messages') else item['prompt']['block']
        recent = before.get('recent', [])
        if item.get('request_messages'):
            sent = item['request_messages'][-1]['content']
            recent = [r for r in recent if r in sent]
        snippet = ' / '.join(recent[-2:]) or '未摘录更早的见闻'
        return (f'<details class="line"><summary>{visible}</summary><aside>'
                f'{minute//60:02}:{minute%60:02} · {NAMES[item["actor"]]} · 记录第 {number} 项'
                f'<br>此前见闻节选　{escape(snippet)}<br>原始回执　{escape(raw)}</aside></details>')

    def render(self, edits):
        return '\n'.join(self.line(x) if isinstance(x,int) else self.line(*x)
                         if isinstance(x,tuple) else f'<h3>{escape(x)}</h3>' for x in edits)


def generate():
    porch, parcel, left, right = [Scene(k) for k in ('00984364','9cdd49d2','2669938-baseline','2684263-baseline2')]
    if left.items[0]['prompt'] != right.items[0]['prompt']:
        raise ValueError('第一人开局输入不同')
    for a,b in zip(left.items[:3],right.items[:3], strict=True):
        if (a['actor'],a['prompt']['system'],a['prompt']['block']['beliefs']) != (
                b['actor'],b['prompt']['system'],b['prompt']['block']['beliefs']):
            raise ValueError('人物设定不同')
    p = porch.render([2,(3,'唐小岚从院门口走到门廊。'),4,5,7,8,11,12,16,17,22,
        (23,'母亲把留给自己回程吃的那包饼干递给陈默。'),25,26,
        '一杯茶喝完了，唐小岚还在。',27,28,29,30,33,(34,'陈默吃完了饼干。'),
        35,36,37,(39,'陈默走到院门口。'),(40,'他离开了。'),42,43,44,45,48,49])
    q = parcel.render([15,22,29,(52,'退件柜开了。里面有一只长包。'),64,(67,'周岚拿起长包。'),68,69,
        (73,'周岚打开长包。'),75,(85,'灰蓝色的毛线。断线的地方补了一小截不同的颜色。'),
        (86,'沈晓去读核对通知。上面有一句，「未核实的说法不代替签收」。'),
        (92,'她又看了查询期限。没结的查件，营业时间还能接着查。'),
        '柜台上有两份记录。入站回执由机器打出，查件登记由人填写。',
        (95,'陈站长在查件登记上写下「已当面拆封验货交周岚」。'),105,110,114,
        (156,'陈站长又添了一笔。他在纸上写明，先前那句话作废。'),
        '夜里九点多。封口查过了，条码还是核不清。',
        348,350,(354,'陈站长照她的意思写了。'),(360,'他把笔交给周岚。'),
        (362,'周岚签了名。她在「旧围巾」三个字后面加了个括号，写的是「灰蓝色毛线，断处补一截异色」。'),
        (368,'她把笔还给陈站长。')])
    a = left.render([1,(2,'乙拿起了钥匙。'),3,(4,'甲想开锁，手里却没有钥匙。'),
        (5,'乙没能把钥匙放在桌上。这里的桌子只写在布景里。'),7,(8,'乙放下钥匙。'),(9,'丙拿起钥匙。'),10,11,(12,'丙又把钥匙放下。')])
    b = right.render([(1,'甲开了锁。'),(2,'乙拉开抽屉。'),(4,'甲读借条。「今借到现金一千元，三个月内归还。甲」'),
        (5,'乙读了一遍。'),(6,'丙也读了一遍。'),7,8,(9,'丙盯着纸上的两笔字。'),10,12])
    vague, leak = (Scene(k) for k in ('ae4c5dcc', 'b0fa58c6'))
    mistaken = vague.render([
        2, (3, '唐小岚从院门口走过来。'), 4, 5, 6, 8, 9,
        (12, '母亲把饼干交给陈默。'), 13, 17, 18, 19, 21, 22, 23, 24,
        (26, '陈默吃完了饼干。'), 28])
    tomorrow = leak.render([
        1, 2, 3, 4, 5, (6, '唐小岚走进门廊。'), 7, 8, (9, '陈默拿了饼干。'),
        10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
        (21, '唐小岚向陈默许诺明早同行。'), 22, (23, '陈默把饼干交给唐小岚。'),
        24, (25, '母亲想进屋，没有走成。'), 29])
    room = Scene('3c6a35ca')
    visit = room.render([
        1, 2, (3, '唐小岚走进门廊。'), 4, 5, 6, 7, 8, 9,
        (10, '唐小岚先进了屋。'), 11, (12, '陈默走到院门口。'),
        (13, '陈默离开了她们的视野。'), (15, '母亲也走进了屋。'), 16,
        (17, '唐小岚低声告诉母亲自己的名字。'), (18, '陈默回到院门口。'),
        (19, '他走过门廊。'), (20, '他进了屋。'), 21, 22])
    template = Path(__file__).with_name('scenes.html').read_text(encoding='utf-8')
    for name, text in {'visit':visit, 'room_pack':room.source,
                       'mistaken':mistaken, 'tomorrow':tomorrow,
                       'vague_pack':vague.source, 'leak_pack':leak.source, 'porch':p,'parcel':q,'left':a,'right':b,'porch_pack':porch.source,
                       'parcel_pack':parcel.source,'left_pack':left.source,'right_pack':right.source}.items():
        template = template.replace('{{'+name+'}}',text)
    return template


if __name__ == '__main__':
    (ROOT.parents[1]/'docs'/'stories.html').write_text(generate(),encoding='utf-8')
