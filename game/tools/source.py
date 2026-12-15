"""Reproduce the prologue dialogue from the sealed courtyard experiment."""
import json, sys
from pathlib import Path
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base.parent/'契约失效时请勿喂猫'/'v5'/'scripts'))
from read_scenes import Scene

s=Scene('00984364')
cast={'chen_mo':'chen','chen_mother':'mum','tang_xiaolan':'tang'}
lines={}
for n in [2,4,5,7,8,11,12,16,17,22,25,26,27,28,29,30,33,35,36,37,42,43,44,45,48,49]:
    i=s.items[n-1]
    if i['verb']!='speak' or not i['ok'] or i['decided_by']!='agent':
        raise ValueError(n)
    lines[n]=[cast[i['actor']],i['texts'][0].split('：「',1)[1][:-1]]
out='// 由 tools/source.py 核验生成。原始门廊记录的条目序号。\nwindow.prologue = '+json.dumps(lines,ensure_ascii=False,indent=2)+';\n'
if '--check' in sys.argv:
    if (base/'source.js').read_text(encoding='utf-8') != out:
        sys.exit('序幕台词与归档不同')
else:
    (base/'source.js').write_text(out,encoding='utf-8')
