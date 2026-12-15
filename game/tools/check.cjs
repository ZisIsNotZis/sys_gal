const assert=require('node:assert/strict')
global.window=global
for(const f of ['actors','source','story'])require('../'+f+'.js')
const totals={},actions=new Set(),max={}
let count=0,chars=0,min=Infinity,high=0
function visit(keys){
  const b=novel(keys),end=b.frames.at(-1)
  assert.equal(b.decisions.length,keys.length)
  if(end.type==='choice'){
    assert.equal(end.depth,keys.length)
    assert.equal(new Set(end.options.map(o=>o.key)).size,end.options.length)
    for(const opt of end.options)visit(keys.concat(opt.key))
    return
  }
  assert.equal(end.type,'end')
  assert.deepEqual(b.frames.filter(f=>f.type==='chapter').map(f=>f.day),[1,2,3,4,5,6,7])
  assert.equal(b.trace.length,6)
  for(const t of b.trace){
    actions.add(t.chosen.name)
    for(const a of t.offers)for(const {event:e} of a.causes){
      assert(e.day<=t.day&&(e.by===t.who||e.to.includes(t.who)))
    }
  }
  let size=0
  for(const f of b.frames){
    if(f.type!=='line')continue
    if(f.text.length>(max[f.day]?.length||0))max[f.day]=f.text
    if(f.text.includes('二十六分钟'))assert.equal(b.flags.repair,'own')
    if(f.text.includes('倒过鞋里的石头'))assert.equal(b.flags.first,'stay')
    if(f.text.includes('只有车棚下老旧的自行车铃'))assert.equal(b.trace[3].chosen.name,'撤回')
    if(f.text.includes('一片湿透的梧桐叶')&&f.day===7)assert.notEqual(b.trace[3].chosen.name,'撤回')
    size+=f.text.length
  }
  totals[b.ending]=(totals[b.ending]||0)+1
  min=Math.min(size,min);high=Math.max(size,high);count++;chars+=size
}
const route='truth stay loop yes listen go direct mum pair time together'.split(' ')
const story=novel(route)
assert.equal(story.ending,'dawn')
assert.equal(story.frames.filter(f=>f.origin).length,Object.keys(prologue).length)
for(const [id,who,i,before,after] of [['walk','tang',0,'念给你听','只录脚步'],['hide','mum',1,'自己收','给钥匙']]){
  const path=route.with(0,i?'hide':'truth'),base=novel(path)
  const other=novel(path,who+'/'+id)
  assert.equal(base.trace[i].chosen.name,before)
  assert.equal(other.trace[i].chosen.name,after)
  assert.deepEqual(other.trace[1-i],base.trace[1-i])
}
visit([])
assert.deepEqual(Object.keys(totals).sort(),['dawn','letter','sun','walk'])
assert.equal(actions.size,15)
console.log({totals,count,min,high,mean:Math.round(chars/count),max})
