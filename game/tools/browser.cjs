const {chromium}=require('playwright-core')
const assert=require('node:assert/strict')
;(async()=>{
const browser=await chromium.launch({executablePath:process.env.CHROME})
try{
const p=await browser.newPage({viewport:{width:1280,height:720},reducedMotion:'reduce'})
p.setDefaultTimeout(4000)
const errors=[]
p.on('pageerror',e=>{errors.push(e.message);console.log(e.message)})
p.on('request',r=>{if(!r.url().startsWith('file:')&&!r.url().startsWith('data:'))errors.push(r.url())})
p.on('dialog',d=>d.accept())
const click=op=>p.click('[data-op="'+op+'"]:visible',{timeout:2500})
for(const file of ['game/index.html','雨停之前.html']){
await p.goto(require('node:url').pathToFileURL(file).href)
await click('sound');await click('start');await click('next')
await p.keyboard.press('ArrowRight')
await click('save');await click('store-1')
await p.reload();await click('resume')
await click('load');await click('read-1')
await p.setViewportSize({width:375,height:812})
const play=()=>p.evaluate(()=>{
  let n=0
  while(!document.querySelector('#choices,.ending')&&n++<600)document.getElementById('canvas').click()
  return document.querySelector('.ending h2')?.textContent||document.querySelector('#choices h2')?.textContent
})
await play()
for(let i=0;i<13&&await p.locator('#choices').count();i++){
  await click('pick-0')
  await play()
}
assert.equal(await p.textContent('.ending h2'),'两份豆浆')
await click('echo');await click('close')
await click('log');await p.locator('.log.choice').last().click()
await click('pick-1');assert.equal(await play(),'多走一站')
await click('save')
const download=p.waitForEvent('download');await click('export');const save=await (await download).path()
await click('home');await click('start')
await p.setInputFiles('#import',save)
await p.waitForSelector('.ending',{timeout:2000})
await click('home');await click('endings');await click('read-dawn')
assert.equal(await p.textContent('.ending h2'),'两份豆浆')
for(const [choices,title] of [['0100021000','天气不限'],['12101112211','多出来的窗光']]){
  await click('home');await click('start')
  for(const i of choices){
    await play()
    await click('pick-'+i)
  }
  assert.equal(await play(),title)
}
await p.setViewportSize({width:1280,height:720})
}
assert.deepEqual(errors,[])
console.log('两种版本均已读到四个结局，存读档与回看通过。')
}finally{await browser.close()}
})()
