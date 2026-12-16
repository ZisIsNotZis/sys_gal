"""《渡船不载客》修订版。日期、递送与不可逆选择不由叙述者改写。"""
from datetime import date, timedelta
import re

from scripts.tide_calendar import LOCAL, MORE

NAMES = ('于夏', '陆川')
BANK = ('灯岛', '北岸')
START = date(2026, 7, 6)
# One scene a day, July 6 through August 30. Days here are zero based.
CHOICES = {
    2: ('巡演', '签下九月的外地巡演，合同署名道具师', '放弃这份巡演，九月自己找活'),
    4: ('毛衣', '在旧货摊买下八十元的藏青毛衣', '没有买毛衣，收摊时已经卖给别人'),
    7: ('父亲', '已亲口告诉父亲被裁的事', '今天没有告诉父亲被裁的事'),
    10: ('报名', '已报名影展个人单元', '放弃报名，今年只当观众'),
    13: ('报名', '已报名影展个人单元', '放弃报名，今年只当观众'),
    15: ('暗房', '自费租下暗房半年，店面其余部分仍须交还', '不续租，月底随店面一起交还暗房'),
    26: ('工钱', '拿已结的工资替母亲还了最后一笔债', '把这笔工资留给自己，母亲继续按月还债'),
    29: ('婚庆', '接了九月开始的三个月剪辑工作', '回绝九月的剪辑工作，不再等原公司叫回'),
    40: ('交件', '已交一份自己独立完成的新作品', '已撤回报名，没有交件'),
    41: ('交件', '已交一份自己独立完成的新作品', '已撤回报名，没有交件'),
    54: ('首班', '已订八月三十一日七点从灯岛去北岸的首班，八点到北岸候船厅长椅', '决定八月三十一日早上留在灯岛，不坐首班'),
    55: ('首班', '决定八月三十一日八点在北岸候船厅长椅等到九点', '决定八月三十一日早上不去候船厅'),
}
OVERRIDES = {
    4: '旧货摊有一件酷似小时候穿过的藏青毛衣，袖口的针脚很歪。摊主八十元才肯卖。',
    7: '失业登记要交离职证明原件。父亲正在整理家里所有的文件。',
    9: '店里临时开了一天的证件照摊，客人迟迟不肯摘下帽子。',
    12: '剧场招募临时乐手，候场的人占了整个道具间。',
    15: '旧店盘给快印的附加协议今天截止。留暗房要付半年租金，等于自己全部积蓄。',
    16: '船厂家属开放日。母亲的旧工衣里有一张六年前的双人电影票。',
    22: '剧场被借去办婚宴，桌数算错了一桌。新人只付了一半钱。',
    25: '旧底片保管到月底，今天有位认错底片的客人上门。',
    26: '小剧场结算这个暑期的制作费，恰好等于家里最后一笔欠款。',
    29: '原公司在找九月开始的短期剪辑师，工资比以前少，今天要答复。',
    32: '剧场后院堆了许多碎贝壳和旧布条，有人想在这里做一件可以走进去听的装置。',
    40: '个人影展交件的倒数第二天，岛上最后一班现场收件。',
    41: '个人影展今天停止收件。候船厅还在放六年前的本地风光片。',
    47: '快印公司的人来丈量旧店，招牌要拆了。旧影院开始预告复航后的通宵电影。',
    48: '影展公告贴在浴场入口。有人把遮阳伞支在公告正前方。',
    49: '旧店开始搬东西，街坊们排着队想拍最后一张门口的合照。',
    51: '旧影院开始预售八月三十一日晚的通宵电影票，恢复售票后第一次可以选座。',
    50: '剧场最后一次清点行李，有一只没写主人的箱子，里头全是破掉的戏鞋。',
    52: '孩子们给小剧场的每个大人做了一个奖，颁奖礼马上开始。',
    53: '最后一卷自用胶片还能拍两张，店里来了一个只要一张照片的人。',
    54: '小剧场散伙饭，明晚是两岸各自的影展。八月三十一日首班票今天开售。',
    55: '影展今晚在两岸分别放映。店面已交钥匙。今晚不通客船。站在北岸，今天能做的选择只到明早的安排为止。',
}


def day(i):
    return (START + timedelta(days=i)).isoformat()


def options(events):
    i = len(events)
    if i not in CHOICES:
        return {'本地': '只处理今天眼前的事，没有新增制度性决定'}
    key, yes, no = CHOICES[i]
    if key == '交件' and not any(e['slot']=='报名' and e['choice']=='甲' and e['actor']==NAMES[i%2] for e in events):
        return {'本地': '本人此前未报名，无权交件'}
    return {'甲':yes, '乙':no}


def resolve(events, choice, letter):
    i = len(events)
    if i>=56 or choice not in options(events):
        raise ValueError('当前没有这项选择')
    if not isinstance(letter,str) or len(letter)>240 or re.search(r'[<>]|(?:parameter|tool_call|record)\s*[:=]',letter,re.I):
        raise ValueError('信封损坏或超长，不投递')
    if letter.strip() and any(e['letter']==letter.strip() for e in events):
        raise ValueError('重复的纸笺，不投递')
    return dict(kind='scene',id=i+1,date=day(i),actor=NAMES[i%2],place=BANK[i%2],
                slot=CHOICES[i][0] if choice!='本地' else '', choice=choice,
                receipt=options(events)[choice],letter=letter.strip(),
                delivery=day(i+1) if letter.strip() else None)


def last_frame(events):
    if len(events)!=56:
        raise ValueError('没有到复航日')
    boarded = events[54]['choice']=='甲'
    waiting = events[55]['choice']=='甲'
    return dict(date=day(56),island_passenger=boarded,at_bench=waiting,meet=boarded and waiting)


def view(seed, events):
    i=len(events)
    person=seed['people'][i%2]
    me=person['name']
    peer=NAMES[1-i%2]
    facts=[]
    letters=[]
    mine=[]
    for e in events:
        if e['actor']==me:
            if e['slot']:
                facts.append(e['date']+' '+e['receipt'])
            mine.append(e['date']+' '+e['record'])
        if e['delivery'] and e['delivery']<=day(i):
            letters.append(e['date']+' '+e['actor']+'写：'+e['letter'])
    if i>=48:
        submitted=any(e['actor']==me and e['slot']=='交件' and e['choice']=='甲' for e in events)
        facts.append('8月23日本人独立参展的作品进入本岸展映。' if submitted else '自己没有参展作品。')
    local=OVERRIDES.get(i,(LOCAL+MORE)[i][i%2])
    if i in (10,13):
        local+=' 今天是本人唯一能去报名的日子。'
    received=events[-1]['letter'] if events and events[-1]['delivery']==day(i) else ''
    return '\n'.join([
        '【7月6日以前】'+person['identity'],
        '【两人共同知道】'+' '.join(x['prose'] for x in seed['objects']),
        '样片只有于夏手上这套。第十二张是过曝的一片白，背面没有地点。两人都不知道对方对这张的答案。旧赌约尚未裁定。影展只可使用新作，双方独立报名，互不知名单。',
        '【本人已落定的事，优先于开局与便签，不可撤销】'+' / '.join(facts),
        '【本人过去的日子，便签不是给对方的信】'+' / '.join(mine),
        '【双方实际通信，日期为寄出日，信里第一人称属于署名者】'+'\n'.join(letters),
        f'【此刻】{day(i)} 傍晚。今天的视角是{me}，只在{BANK[i%2]}。{peer}只在{BANK[1-i%2]}，绝无当面戏。今日外部处境：{local}',
        '【今晨收到】'+(received or '没有新信'),
        '今天傍晚的信统一次晨收到。禁止其他渠道、第三者、跨岸转述、捎物及当日回信。直到8月31日才复航。首班七点从灯岛出发，八点到北岸候船厅，长椅在出口。',
    ])
