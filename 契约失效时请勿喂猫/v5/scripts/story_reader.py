"""Generate an offline reading companion from one sealed checkpoint, without changing evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import hashlib
import html
import json
from pathlib import Path
import re

LABELS = {'speak': '说话', 'announce': '高声说', 'retell': '转述', 'call': '通话',
          'move': '移动', 'give': '交付', 'take': '拿取', 'place': '放下',
          'write': '书写', 'sign': '签记', 'read': '阅读', 'examine': '查看',
          'wait': '等待', 'open': '打开', 'unlock': '开锁', 'knock': '敲门',
          'copy': '复写', 'erase': '擦除', 'touch': '触碰', 'reflect': '私人反思',
          'recall': '个人回忆', 'consult': '私人咨询', 'stocktake': '查看持物',
          'hail': '招呼', 'recognize': '认字', 'promise': '作出承诺',
          'introduce': '自报称呼', 'consume': '用尽单份食饮', 'prepare': '准备单份食饮',
          'leave_scene': '离开场景', 'reenter_scene': '自主返场', 'count': '盘点'}
STATUSES = {'observation_boundary': '到达本段观测边界', 'operator_checkpoint': '人工保存的检查点',
            'off_peak_pause': '按费用时段保存并暂停（不代表人物停下或故事结束）',
            'provider_failed': '调用中断', 'artifact_failed': '写入失败后的恢复检查点',
            'turn_limit': '本段回合预算用尽', 'spend_ceiling': '用量预算边界',
            'world_endpoint': '世界排程停止（不代表故事完成）', 'quiescent': '当前无人选择继续行动'}


def text(value):
    return value if isinstance(value, str) else ''


def strings(value):
    return [s for s in value if isinstance(s, str)] if isinstance(value, list) else []


PACK_MAGIC = ((b'\x28\xb5\x2f\xfd', 'zstd'), (b'\x1f\x8b', 'gzip'),
              (b'\xfd7zXZ\x00', 'xz'), (b'BZh', 'bzip2'), (b'PK\x03\x04', 'zip'))
PROSE_SUFFIXES = ('.md', '.txt')


# Reader input is an *unpacked* checkpoint. A sealed pack or a prose page must be
# refused by a check that names the problem, not by whichever layer trips first:
# `UnicodeDecodeError` is a `ValueError` subclass, so a bare
# `assertRaises(ValueError)` stays green while the only thing failing is UTF-8
# decoding. Magic numbers first, then the prose suffix, then decoding.
def refuse_foreign_source(raw, name):
    """Refuse anything that is not an unpacked UTF-8 JSON checkpoint, with a readable reason."""
    for magic, label in PACK_MAGIC:
        if raw.startswith(magic):
            raise ValueError(
                f'reader source must be an unpacked UTF-8 JSON checkpoint, not a {label} pack'
                f' ({name}); run `pack_trajectory.py unpack <pack>.jsonl.zst` first,'
                ' then read the run.json it writes')
    if name.casefold().endswith(PROSE_SUFFIXES):
        raise ValueError(
            f'reader source must be an unpacked UTF-8 JSON checkpoint, not prose ({name});'
            ' read the prose page directly, or unpack the sealed pack to run.json')


ROLE_LINE = re.compile(r'^`\[角色\]`\s*\*\*(\d{2}):(\d{2})\*\*\s+(\S+)')


def names_from_transcript(saved, prose):
    """Recover actor names from the prose page's `[角色]` lines.

    Only used for packs whose checkpoint names nobody. Every `[角色]` line must line
    up with a `turn` item by position *and* by the minute it stamps, and one actor may
    carry only one name: a reordered, padded or truncated page yields no names at all
    rather than the wrong name attached to a real body.
    """
    turns = [i for i in saved.get('items', []) if isinstance(i, dict) and i.get('kind') == 'turn']
    if not prose or not turns:
        return {}
    stamped = []
    for line in prose.splitlines():
        match = ROLE_LINE.match(line)
        if match:
            stamped.append((int(match.group(1)) * 60 + int(match.group(2)), match.group(3)))
    if len(stamped) != len(turns):
        return {}
    # A prose page is chronological. Two lines out of order would pair a real body
    # with the next body's name, which no later check could see, so a decrease in
    # the stamped minutes voids the page instead.
    if any(later < earlier for (earlier, _), (later, _) in zip(stamped, stamped[1:])):
        return {}
    recovered = {}
    for (minute, name), item in zip(stamped, turns):
        at = item.get('at')
        actor = item.get('actor')
        if type(at) not in (int, float) or not isinstance(actor, str):
            return {}
        if minute != int(at) % 1440:
            return {}
        if recovered.setdefault(actor, name) != name:
            return {}
    if len(set(recovered.values())) != len(recovered):
        return {}
    return recovered


def stamp(at, date):
    if type(at) not in (int, float):
        return '时刻未记录', '日期未记录'
    try:
        moment = datetime.fromisoformat(date) + timedelta(minutes=at)
        return moment.strftime('%Y-%m-%d %H:%M'), moment.strftime('%Y-%m-%d')
    except (ValueError, TypeError, OverflowError):
        day, minute = divmod(int(at), 1440)
        return f'第{day+1}日 {minute//60:02d}:{minute%60:02d}', f'第{day+1}日'


def tool_args(item):
    """Never expose raw responses, batches, session messages or private reasoning."""
    try:
        raw = json.loads(text(item.get('raw')))
        if not isinstance(raw, dict):
            return {}
        call = raw.get('function', raw)
        if not isinstance(call, dict) or call.get('name') != item.get('verb'):
            return {}
        args = call.get('arguments')
        args = json.loads(args) if isinstance(args, str) else args
        if not isinstance(args, dict):
            return {}
        allowed = ('text', 'to', 'target', 'source', 'statement', 'until', 'wake_on', 'with')
        if item.get('verb') == 'introduce':
            allowed += ('name',)
        return {k: v for k in allowed
                if isinstance((v := args.get(k)), str)}
    except (ValueError, TypeError):
        return {}


def dynamic_context(item):
    prompt = item.get('prompt')
    if isinstance(prompt, dict) and isinstance(prompt.get('turn'), str):
        return prompt['turn']
    context = prompt.get('block') if isinstance(prompt, dict) else None
    if not isinstance(context, dict):
        context = item.get('context')
    if not isinstance(context, dict):
        return '本文件没有保存可展示的本轮动态上下文。'
    glance = context.get('glance')
    if not isinstance(glance, dict):
        return '本文件没有保存可展示的本轮动态上下文。'
    lines = []
    for key, label in (('time', '此刻'), ('place', '所在'), ('self_name', '本人'),
                       ('self', '开局经历与当时处境'), ('background_date', '开局日期')):
        if text(glance.get(key)):
            lines.append(f'【{label}】{glance[key]}')
    for key, label in (('here', '眼前'), ('hands', '手里')):
        if strings(glance.get(key)):
            lines.append(f'【{label}】' + '；'.join(strings(glance[key])))
    for key, label in (('beliefs', '原本相信的（可能错）'), ('judgments', '个人判断（可能错）'),
                       ('action_receipts', '本人动作回执（当时结果）'),
                       ('direct_dialogue', '本人参与的定向对话（不是事实认证）'), ('recent', '最近感知')):
        if strings(context.get(key)):
            lines.append(f'【{label}】' + '\n'.join(strings(context[key])))
    return '\n'.join(lines) or '没有可展示的本轮动态上下文。'


def extract(saved, title, prose=None):
    cp = saved.get('checkpoint', {})
    world = cp.get('state', {}).get('world', {})
    names = {e['id']: text(e.get('name')) or '未具名角色'
             for e in world.get('entities', []) if isinstance(e, dict) and isinstance(e.get('id'), str)}
    if not names:
        names = names_from_transcript(saved, prose)
    date = text(world.get('date'))
    observed, _ = stamp(world.get('clock'), date)
    rows, repeated = [], set()
    for position, item in enumerate(saved.get('items', [])):
        if not isinstance(item, dict):
            continue
        kind = item.get('kind')
        if kind not in ('turn', 'world', 'maintenance'):
            continue
        at = item.get('finished_at', item.get('at'))
        when, day = stamp(at, date)
        row = {'when': when, 'day': day, 'actors': [], 'kind': '', 'label': '',
               'body': '', 'context': '', 'results': [], 'tool': {}, 'secondary': False,
               'position': position, 'clock': at if type(at) in (int, float) else 0}
        if kind in ('world', 'maintenance'):
            row['kind'] = '世界感知' if kind == 'world' else '运行更正'
            row['label'] = row['kind']
            perceived = item.get('perceived', [])
            lines = []
            if isinstance(perceived, list):
                for delivery in perceived:
                    if (isinstance(delivery, (list, tuple)) and len(delivery) == 2
                            and isinstance(delivery[0], str) and isinstance(delivery[1], str)):
                        name = names.get(delivery[0], '未具名角色')
                        row['actors'].append(name)
                        lines.append(name + '收到：' + delivery[1])
            row['body'] = '\n'.join(lines) if lines else '没有角色收到感知；此页不补写未感知的细节。'
            if (kind == 'maintenance' and item.get('maintenance_type') == 'affordance_repair'
                    and isinstance(item.get('changes'), list)
                    and any(isinstance(change, dict) and change.get('op') == 'add_preparation_supply'
                            for change in item['changes'])):
                row['kind'] = '实验条件扩展'
                row['label'] = '有限生活资源接入'
                row['body'] = ('【实验条件，非人物知识】' + text(item.get('reason'))
                               + '\n资源从此刻加入；旧做饭、买饭或交付承诺不追认，人物仍须自行取用、准备和交付。'
                               + '\n' + row['body'])
        else:
            actor = names.get(item.get('actor'), '未具名角色')
            row['actors'] = [actor]
            verb = text(item.get('verb'))
            label = LABELS.get(verb, '其他动作')
            ok = item.get('ok') is True
            args = tool_args(item)
            row['context'] = dynamic_context(item)
            row['results'] = strings(item.get('texts'))
            row['tool'] = {'动作': label}
            if ok:
                row['tool'].update(args)
            else:
                # A failed text/batch is an unexecuted attempt, never dialogue.
                row['tool']['执行'] = '未执行或被拒绝'
                row['results'] = [text(item.get('reason')) or '未记录拒绝原因', *row['results']]
            target = text(item.get('target'))
            row['label'] = actor + ' · ' + label
            if not ok:
                row['kind'] = '拒绝或失败'
                row['body'] = '尝试未完成：' + (text(item.get('reason')) or '请查看本轮结果。')
            elif verb in ('speak', 'announce') and args.get('text'):
                private = verb == 'speak' and bool(args.get('to'))
                row['kind'] = '私话' if private else '公开对白'
                recipient = text(item.get('to')) or args.get('to', '')
                row['label'] = actor + (' → ' + names.get(recipient, recipient) if private else '')
                row['body'] = args['text']
            elif verb == 'reflect':
                row['kind'] = '私人反思'
                row['body'] = args.get('statement', '记下了私人判断；见本轮结果。')
            elif verb in ('call', 'retell', 'consult', 'recall'):
                row['kind'] = '个人或定向记录'
                row['body'] = label + ('：' + args['text'] if verb == 'call' and args.get('text') else '')
            else:
                row['kind'] = '实际动作'
                row['body'] = label + (' · ' + target if target else '')
                if verb == 'introduce' and args.get('name'):
                    row['body'] += ' · ' + args['name'] + '（自选称呼，非身份认证；原始发声见工具结果）'
                if verb in ('give', 'place') and (text(item.get('to')) or args.get('to')):
                    recipient = text(item.get('to')) or args['to']
                    row['body'] += ' → ' + names.get(recipient, recipient)
                if verb == 'wait':
                    row['body'] += '（本人选择等待，不等于睡眠或自动赴约）'
                if verb == 'speak' or verb == 'announce':
                    row['body'] += '（原工具文本不可解析，不补写对白）'
            if ok and verb in ('read', 'examine', 'stocktake', 'recall', 'wait'):
                signature = (actor, verb, target, json.dumps(args, sort_keys=True), tuple(row['results']))
                row['secondary'] = signature in repeated
                repeated.add(signature)
        rows.append(row)
    rows.sort(key=lambda r: (r['clock'], r['position']))
    for row in rows:
        row.pop('clock')
        row.pop('position')
    return {'title': title, 'observed': observed,
            'status': STATUSES.get(text(saved.get('status')), '本段运行状态未登记'),
            'boundary': ('此页只读本文件最后完整检查点。失败、人工停止或记录故障是诊断边界；'
                         '不拼接未提交的后续片段，不代表故事完成。'), 'rows': rows}


def add_bookmarks(data, specifications):
    """Manual labels resolve only to existing records, never invented scenes."""
    if not specifications:
        return
    dated = []
    for index, row in enumerate(data['rows']):
        try:
            moment = datetime.strptime(row['when'], '%Y-%m-%d %H:%M')
        except ValueError:
            continue
        dated.append((moment, index))
    bookmarks = []
    for specification in specifications:
        label, separator, value = specification.rpartition('=')
        label, value = label.strip(), value.strip()
        if not separator or not label:
            raise ValueError('bookmark requires a human label=YYYY-MM-DD HH:MM')
        try:
            moment = datetime.strptime(value, '%Y-%m-%d %H:%M')
        except ValueError as exc:
            raise ValueError('bookmark time must be YYYY-MM-DD HH:MM') from exc
        if moment.strftime('%Y-%m-%d %H:%M') != value:
            raise ValueError('bookmark time must be YYYY-MM-DD HH:MM')
        if not dated or not dated[0][0] <= moment <= dated[-1][0]:
            raise ValueError('bookmark time is outside the actual saved record range')
        _, index = next((at, i) for at, i in dated if at >= moment)
        bookmarks.append({'label': label, 'record': index, 'when': data['rows'][index]['when']})
    for index, row in enumerate(data['rows']):
        row['anchor'] = 'record-' + str(index)
    data['bookmarks'] = bookmarks


PAGE = r'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'none'">
<title>__TITLE__</title><style>
:root{color-scheme:light}*{box-sizing:border-box}body{margin:0;background:#f5f3ed;color:#27312f;font:16px/1.75 system-ui,"Microsoft YaHei",sans-serif}header,main{max-width:980px;margin:auto;padding:28px}h1{font-size:30px;margin:0 0 10px}.muted{color:#616b66;font-size:14px}.boundary{border-left:4px solid #b78645;background:#faf0db;padding:14px 18px;margin:20px 0}nav{display:flex;gap:12px;flex-wrap:wrap;position:sticky;top:0;background:#f5f3edf5;padding:14px 0;z-index:1}label{font-size:14px}select,input{font:inherit;padding:8px;border:1px solid #c9cec5;border-radius:6px;background:white}input[type=search]{min-width:230px}.card{background:#fffefa;border:1px solid #d9ddd3;border-radius:10px;padding:20px 24px;margin:16px 0}.meta{display:flex;gap:12px;flex-wrap:wrap;font-size:13px;color:#68756c}.badge{background:#e9eee7;color:#3c584b;border-radius:4px;padding:0 8px}.card h2{font-size:18px;margin:10px 0}.body,pre{white-space:pre-wrap;overflow-wrap:anywhere}.body{margin:8px 0 16px}details{border-top:1px solid #e7e8e1;padding-top:10px;font-size:14px}summary{cursor:pointer;color:#34594b}pre{font:14px/1.7 system-ui,sans-serif;background:#f2f3ee;padding:14px;border-radius:6px}footer{padding:30px 0}.empty{padding:32px;color:#657066}@media(max-width:650px){header,main{padding:18px}.card{padding:16px}nav{position:static}h1{font-size:25px}}
.bookmarks{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}.bookmarks button{font:inherit;border:1px solid #a8b7a4;border-radius:6px;background:#fffefa;color:#34594b;padding:8px 12px;cursor:pointer}.card{scroll-margin-top:90px}.card.bookmarked{border-color:#a87832;box-shadow:0 0 0 2px #e3c99d}
</style><header><h1 id="title"></h1><div id="observed" class="muted"></div><div id="boundary" class="boundary"></div>
<p class="muted">阅读与定位器，不替代原始四件证据。对白与自述是人物说法；私话、个人反思和展开的上下文不向全场公开。</p>
<section id="bookmarks" hidden><p class="muted">从实际片段开始读；点击会清除筛选并定位到保存的记录。</p><div id="bookmark-buttons" class="bookmarks"></div></section><nav><label>角色 <select id="actor"><option value="">所有角色</option></select></label><label>日期 <select id="day"><option value="">所有日期</option></select></label><label>类型 <select id="kind"><option value="">所有类型</option></select></label><label>搜索 <input id="search" type="search" placeholder="原话、动作或本轮上下文"></label><label><input id="all" type="checkbox"> 全部记录（含重复查看）</label></nav><div id="count" class="muted"></div></header>
<main id="timeline"></main><script id="reader-data" type="application/json">__DATA__</script><script>
"use strict";const data=JSON.parse(document.getElementById('reader-data').textContent);const el=id=>document.getElementById(id);const make=(tag,value,cls)=>{const n=document.createElement(tag);if(value!==undefined)n.textContent=value;if(cls)n.className=cls;return n};el('title').textContent=data.title;el('observed').textContent='观测到 '+data.observed+' · '+data.status;el('boundary').textContent=data.boundary;
for(const [id,values] of [['actor',data.rows.flatMap(r=>r.actors)],['day',data.rows.map(r=>r.day)],['kind',data.rows.map(r=>r.kind)]])for(const value of [...new Set(values)].sort()){const option=make('option',value);option.value=value;el(id).append(option)}
function render(){const query=el('search').value.trim().toLocaleLowerCase();const rows=data.rows.filter(r=>(el('all').checked||!r.secondary)&&(!el('actor').value||r.actors.includes(el('actor').value))&&(!el('day').value||r.day===el('day').value)&&(!el('kind').value||r.kind===el('kind').value)&&(!query||[r.label,r.body,r.context,...r.results].join('\n').toLocaleLowerCase().includes(query)));el('count').textContent='当前显示 '+rows.length+' 条已保存记录';el('timeline').replaceChildren();const fragment=document.createDocumentFragment();for(const r of rows){const card=make('article',undefined,'card');if(r.anchor)card.id=r.anchor;const meta=make('div',undefined,'meta');meta.append(make('time',r.when),make('span',r.kind,'badge'));card.append(meta,make('h2',r.label),make('div',r.body,'body'));if(r.context||r.results.length){const details=make('details');details.append(make('summary','本轮看到什么 / 工具结果'));details.append(make('p','以下是该角色本轮动态上下文与结果，属于角色个人视角；不是全场共有知识，也不等于完整会话。完整保留会话与工具表见原始 context.md。','muted'));if(r.context)details.append(make('h3','本轮动态上下文'),make('pre',r.context));details.append(make('h3','工具结果或拒绝'),make('pre',r.results.join('\n')||'没有保存可展示的本人结果。'));details.append(make('h3','本轮工具摘录（未执行尝试不冒充对白）'),make('pre',JSON.stringify(r.tool,null,2)));card.append(details)}fragment.append(card)}if(!rows.length)fragment.append(make('div','没有匹配的已保存记录。','empty'));el('timeline').append(fragment)}for(const id of ['actor','day','kind','search','all'])el(id).addEventListener('input',render);render();
function jumpToBookmark(bookmark){for(const id of ['actor','day','kind','search'])el(id).value='';if(data.rows[bookmark.record].secondary)el('all').checked=true;render();const card=el('record-'+bookmark.record);card.classList.add('bookmarked');card.tabIndex=-1;card.scrollIntoView({block:'start'});card.focus({preventScroll:true})}
if(data.bookmarks&&data.bookmarks.length){el('bookmarks').hidden=false;for(const bookmark of data.bookmarks){const button=make('button',bookmark.label);button.type='button';button.title='定位到实际记录 '+bookmark.when;button.addEventListener('click',()=>jumpToBookmark(bookmark));el('bookmark-buttons').append(button)}}
</script></html>'''


def generate(source, output, title='故事轨迹阅读', bookmarks=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    if any(part.casefold() == 'runs' for part in output.parts) or output == source.parent:
        raise ValueError('reader output must be a separate directory outside every runs directory')
    raw = source.read_bytes()
    refuse_foreign_source(raw, source.name)
    saved = json.loads(raw.decode('utf-8'))
    if saved.get('status') == 'running':
        raise ValueError('reader requires a sealed run, not a running checkpoint')
    # The prose page travels with the sealed checkpoint; it is the only place the
    # actors are named when the checkpoint itself carries no entity table.
    prose = source.parent/'transcript.md'
    prose = prose.read_text(encoding='utf-8', errors='replace') if prose.is_file() else None
    data = extract(saved, title, prose)
    add_bookmarks(data, bookmarks)
    # Only the allowlisted projection enters HTML. Escaping '<' also prevents a
    # source string from closing the inert JSON script element.
    encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', chr(92) + 'u003c')
    encoded = encoded.replace(chr(0x2028), chr(92) + 'u2028').replace(chr(0x2029), chr(92) + 'u2029')
    prefix, _, suffix = PAGE.partition('__DATA__')
    page = prefix.replace('__TITLE__', html.escape(title, quote=True)) + encoded + suffix
    output.mkdir(parents=True, exist_ok=True)
    destination = output/'index.html'
    with destination.open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(page)
    if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(raw).digest():
        raise RuntimeError('source changed while building reader; output is not a sealed reading')
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_json', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--title', default='故事轨迹阅读')
    parser.add_argument('--bookmark', action='append', default=[], metavar='片段名=YYYY-MM-DD HH:MM',
                        help='manually label and locate an existing saved record; may repeat')
    args = parser.parse_args(argv)
    print(generate(args.run_json, args.output, args.title, args.bookmark))


if __name__ == '__main__':
    main()
