(()=>{
'use strict'
const $=id=>document.getElementById(id)
const names={mum:'母亲',tang:'唐小岚',chen:'陈默',thought:'陈默 · 心声',narrator:'旁白',tape:'录音'}
const titles={dawn:'两份豆浆',walk:'多走一站',letter:'天气不限',sun:'多出来的窗光'}
const key='porch-rain-1'
let db={},book,pos,auto=false,timer,toastTimer,local=true
try {db=JSON.parse(localStorage.getItem(key)||'{}')||{}}catch{local=false}
const frame=()=>book?.frames[pos]
const btn=(op,t,cls='')=>'<button class="'+cls+'" data-op="'+op+'">'+t+'</button>'
const date=f=>f.when.includes('四月')?'尾声':'3月'+(17+f.day)+'日 周'+'三四五六日一二'[f.day-1]
function toast(t){
  $('toast').textContent=t
  $('toast').hidden=false
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>$('toast').hidden=true,3200)
}
function write(){
  try {localStorage.setItem(key,JSON.stringify(db))}
  catch {if(local)toast('浏览器限制存档，请用存档菜单导出文件。');local=false}
}
function audio(){
  $('sound').textContent=db.volume?'声音 · 开':'声音 · 关'
  score.set(frame()?.music||'title',db.volume||0)
}
function picture(f){
  $('stage').dataset.tone=f.tone
  $('back').style.backgroundImage='url("'+(window.art?.[f.bg]||'art/'+f.bg+'.svg')+'")'
  const people=$('people')
  f.cast.forEach((who,i)=>{
    const el=people.children[i]||people.appendChild(document.createElement('div'))
    el.className='figure'+(f.focus===who?' active':'')
    const mood=f.exp[who]||'calm'
    if(el.dataset.pose!==who+mood){
      el.innerHTML=portrait(who,mood)
      el.dataset.pose=who+mood
    }
  })
  while(people.children.length>f.cast.length)people.lastChild.remove()
}
function pace(on){
  clearTimeout(timer)
  const f=frame()
  auto=!!on&&!!f&&['line','chapter'].includes(f.type)
  document.querySelector('[data-op=auto]').setAttribute('aria-pressed',auto)
  if(auto)timer=setTimeout(()=>move(1,true),(1500+f.text.length*145)/(db.speed||1))
}
function render(){
  const f=frame()
  $('home').hidden=!!f
  $('play').hidden=!f
  $('stage').classList.toggle('cover',!f)
  $('resume').disabled=!db.current
  picture(f||{bg:'porch',tone:'evening',cast:['tang'],exp:{tang:'smile'}})
  audio()
  pace(auto)
  if(!f)return
  if(f.cue&&db.volume)score.cue(f.cue)
  $('location').textContent=date(f)+'　'+f.when+'　'+f.place
  let html=''
  if(f.type==='line')html='<div class="dialogue"><div class="speaker" data-who="'+f.who+'">'+names[f.who]+'</div><p class="line">'+f.text+'</p><span class="next">◆</span></div>'
  if(f.type==='choice')html='<div id="choices"><h2>'+f.text+'</h2>'+f.options.map((o,i)=>btn('pick-'+i,(i+1)+'　'+o.label)).join('')+'</div>'
  if(f.type==='chapter')html='<div class="chapter"><div class="stamp">'+date(f)+'</div><h2>'+f.text+'</h2>'+btn('next','进入故事　→')+'</div>'
  if(f.type==='end'){
    db[f.ending]=snapshot()
    html='<div class="ending"><div class="stamp">雨停之前　/　终</div><h2>'+f.text+'</h2><p>'+f.after+'</p><div class="actions">'+btn('echo','回声 · 她们记得什么')+btn('log','回到选择')+btn('home','标题')+'</div></div>'
  }
  $('canvas').innerHTML=html
  $('canvas').scrollTop=0
  db.current=snapshot()
  write()
}
function snapshot(){
  return {v:1,pos,answers:book.decisions.slice(0,frame().depth).map(d=>d.key)}
}
function restore(s){
  if(!s||s.v!==1||!Array.isArray(s.answers)||s.answers.length>16||!Number.isInteger(s.pos))throw Error()
  const b=novel(s.answers)
  if(b.decisions.length!==s.answers.length||b.frames[s.pos]?.depth!==s.answers.length)throw Error()
  return b
}
function open(s){
  book=restore(s)
  pos=s.pos
  render()
}
function move(delta,timed=false){
  if(!timed)pace(false)
  if(!book||!book.frames[pos+delta]||delta>0&&['choice','end'].includes(frame().type))return
  pos+=delta
  render()
}
function panel(title,html){
  pace(false)
  $('heading').textContent=title
  $('body').innerHTML=html
  $('panel').showModal()
  $('panel').scrollTop=0
  $('body').scrollTop=0
}
function slots(save){
  let html=local?'':'<p>浏览器未开放持久存储。关闭前请导出进度。</p>'
  for(const id of ['current',1,2,3,4]){
    if(save&&id==='current')continue
    const s=db[id], f=s&&restore(s).frames[s.pos]
    html+=btn((save?'store-':'read-')+id,'<strong>'+(id==='current'?'自动':id)+'</strong> '+(f?date(f)+' · '+f.chapter+'<br><small>'+f.text.slice(0,38)+'</small>':'空白'),'slot')
  }
  panel(save?'保存进度':'读取进度',html+'<div class="actions">'+(db.current?btn('export','导出当前进度'):'')+btn('import','导入文件')+'</div>')
}
function log(){
  let jumps='',lines=''
  book.frames.slice(0,pos+1).forEach((f,i)=>{
    const label=f.type==='choice'&&i<pos?book.decisions[f.depth].label:f.text
    if(['choice','chapter'].includes(f.type))jumps+=btn('jump-'+i,'<b>'+date(f)+'</b> '+label,'log choice')
    if(f.type==='line')lines=btn('jump-'+i,'<b>'+names[f.who]+(f.origin?' · 原话':'')+'</b> '+f.text,'log')+lines
  })
  panel('回看 · 点击返回当时','<p>返回会更新自动进度。想保留原路线，可先手动存档。</p>'+jumps+'<h3>刚才的对话</h3>'+lines)
}
function echo(){
  panel('回声 · 她们记得什么','<p>以下是离线规则的决策记录。展开可比较当时的其他行动，分值只用于这一次选择。</p>'+book.trace.map(t=>
    '<h3>第'+t.day+'天 · '+names[t.who]+' · '+t.scene+'</h3>'+t.chosen.name+'　'+t.chosen.motive+
    '<details><summary>比较行动与记忆</summary>'+t.offers.map(a=>'<p>'+a.name+'　'+(a.possible?a.value:'条件未满足')+'<br><small>起点 '+a.base+'　'+a.motive+a.causes.map(c=>'<br>第'+c.event.day+'天　'+c.event.text+'　'+(c.weight>0?'+':'')+c.weight).join('')+'</small></p>').join('')+'</details>').join('')+btn('log','回到选择','slot'))
}
function action(op){
  const [cmd,id]=op.split('-')
  $('panel').close()
  if(cmd!=='auto')pace(false)
  switch(cmd){
    case 'start':
      if(db.current&&!confirm('重新开始将替换自动进度。手动存档与结局会保留。继续吗？'))return
      open({v:1,answers:[],pos:0});break
    case 'resume':open(db.current);break
    case 'home':book=null;render();break
    case 'pick':{
      const f=frame(),o=f.options?.[id]
      if(!o)return
      book=novel(snapshot().answers.concat(o.key));pos++;render();break
    }
    case 'next':move(1);break
    case 'prev':move(-1);break
    case 'auto':pace(!auto);break
    case 'sound':db.volume=db.volume?0:.45;audio();write();break
    case 'prefs':panel('阅读设置',[['size','字号',.85,1.35,1],['speed','自动速度',.5,2,1],['volume','音量',0,1,0]].map(([k,label,min,max,v])=>'<label>'+label+'<input type="range" data-pref="'+k+'" min="'+min+'" max="'+max+'" step=".05" value="'+(db[k]??v)+'"></label>').join('')+'<p>点击画面、空格或 → 继续，← 回退，数字键选择。自动阅读会在选项处暂停。</p>'+btn('about','创作手记','slot'));break
    case 'log':log();break
    case 'echo':echo();break
    case 'endings':panel('结局回廊','<p>重访已读的结局，查看角色记忆或回到分岔处。</p>'+Object.keys(titles).map(k=>db[k]?btn('read-'+k,titles[k],'slot'):'<p>◇　尚未遇见</p>').join(''));break
    case 'about':panel('创作手记','<p>你扮演陈默。七天里，母亲和唐小岚各自记住亲历的事情，决定哪些声音可以留下，以及散场以后怎么走。</p><p>序幕取自多角色模型实验《站会儿》。回看中标有「原话」的句子来自归档。其余对白、场景和行动规则由编者创作。两位角色在本机按各自记忆选择行动，结局后可查阅「回声」。全程离线，无实时模型推理。</p><p>原创矢量插画与合成配乐。进度保存在当前浏览器，换设备或移动文件前请导出。</p>');break
    case 'load':case 'save':slots(cmd==='save');break
    case 'store':
      if(db[id]&&!confirm('覆盖这个存档吗？'))return
      db[id]=snapshot();write();toast(local?'已保存':'仅保留至关闭页面，请导出');break
    case 'read':if(db[id])open(db[id]);else slots(false);break
    case 'jump':pos=Number(id);render();break
    case 'export':{
      const link=document.createElement('a')
      link.download='雨停之前.json'
      link.href=URL.createObjectURL(new Blob([JSON.stringify(db.current)],{type:'application/json'}))
      link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);break
    }
    case 'import':$('import').click();break
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button')
  if(b){b.blur();action(b.dataset.op)}
  else if($('canvas').contains(e.target))move(1)
})
document.addEventListener('keydown',e=>{
  if(!book||$('panel').open||e.ctrlKey||e.metaKey||e.altKey||e.target.matches('button,input'))return
  if([' ','Enter','ArrowRight','ArrowLeft'].includes(e.key)){
    e.preventDefault();move(e.key==='ArrowLeft'?-1:1)
  }else if(/^[1-3]$/.test(e.key)&&!e.repeat)action('pick-'+(Number(e.key)-1))
})
$('body').oninput=e=>{
  const k=e.target.dataset.pref
  if(!k)return
  db[k]=Number(e.target.value)
  document.documentElement.style.setProperty('--size',db.size||1)
  audio();write()
}
$('import').onchange=async e=>{
  try{
    const file=e.target.files[0]
    if(file.size>4096)throw Error()
    open(JSON.parse(await file.text()))
  }catch{toast('文件无效或版本不符，未导入。')}
  e.target.value=''
}
for(const slot of ['current',1,2,3,4,...Object.keys(titles)]){
  if(db[slot])try{restore(db[slot])}catch{delete db[slot];toast('发现不兼容的旧存档，已跳过。')}
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)pace(false)})
document.documentElement.style.setProperty('--size',db.size||1)
render()
})()
