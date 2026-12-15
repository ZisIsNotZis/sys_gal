// 每次根据玩家操作序列重建。演员只接收给自己的可见事件，不读取玩家选项或彼此的记录。
(function(){
  function actor(who, trace, omit) {
    const memory = new Map()
    return {
      hear(event) {
        if (event.by === who || event.to.includes(who)) {
          if (omit !== who + '/' + event.key) memory.set(event.key, event)
        }
      },
      remembers(key) { return memory.has(key) },
      choose(day, scene, actions) {
        const offers = actions.map(([name, base, motive, reasons={}, needs=[]])=>{
          const causes = Object.entries(reasons).filter(([id])=>memory.has(id))
            .map(([id, weight])=>({event: memory.get(id), weight}))
          const possible = needs.every(id=>memory.has(id))
          return {name,motive,base,causes,possible,value:base+causes.reduce((v,c)=>v+c.weight,0)}
        })
        const chosen = offers.filter(a=>a.possible).sort((a,b)=>b.value-a.value)[0]
        if(!chosen) throw Error(scene)
        trace.push({day,who,scene,offers,chosen})
        return chosen.name
      }
    }
  }
  window.ensemble = function(omit) {
    const events=[],trace=[]
    const cast=Object.fromEntries(['mum','tang'].map(w=>[w,actor(w,trace,omit)]))
    function tell(day, by, to, key, text) {
      if(events.some(e=>e.key===key)) throw Error('重复事实 '+key)
      const event=Object.freeze({day,by,to:to.split(' '),key,text})
      events.push(event)
      Object.values(cast).forEach(a=>a.hear(event))
    }
    return {events,trace,tell,
      mother:(...args)=>cast.mum.choose(...args),
      xiaolan:(...args)=>cast.tang.choose(...args),
      knows:(who,k)=>cast[who].remembers(k)}
  }
})()
