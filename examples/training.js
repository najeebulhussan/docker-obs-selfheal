// Local training fixture. This file is excluded from the Docker build.
window.training=(()=>{
  const t=Date.now()/1000, services=[
    ['checkout-api','manual',0],['catalog','active',1],['reports','observe',1],['demo','active',1]
  ].map(([name,mode,n])=>({name,mode,health:n,until:null,attempts:name==='demo'?null:Number(name==='catalog')}));
  const incidents=[];
  function add(service,action,age,steps){
    const started=t-age;
    const events=steps.map((step,i)=>({step,at:started+i*7}));
    incidents.unshift({service,action,started,events,id:1081+incidents.length,state:steps.at(-1),
      changed:events.at(-1).at,expires:started+600});
  }
  add('reports','maintenance',12000,['paused_15m']);
  add('demo','rotate',7100,['applied','resolved']);
  add('checkout-api','restart',6400,['waiting','approved','requested','verified']);
  add('catalog','restart',3500,['dispatching','requested','verified']);
  add('reports','restart',1900,['observe','resolved']);
  add('demo','prune',780,['applied','resolved']);
  add('catalog','restart',488,['dispatching','requested','verified']);
  add('checkout-api','restart',84,['waiting']);
  function step(r,s){
    r.state=s;r.changed=Date.now()/1000;r.events.push({at:r.changed,step:s});
  }
  return {
    read(){
      const now=Date.now()/1000;
      for(const s of services)if(s.until&&s.until<=now)s.until=null;
      for(const r of incidents)if(r.state==='waiting'&&r.expires<=now)step(r,'expired');
      return {now,services,incidents,sources:{prometheus:1,listener:1,alertmanager:1,loki:1,demo:1}};
    },
    apply(body){
      if(body.action==='maintenance'){
        const s=services.find(s=>s.name===body.service);
        s.until=body.minutes?Date.now()/1000+body.minutes*60:null;
        for(const r of incidents)if(r.service===s.name&&r.state==='waiting')step(r,'cancelled');
        add(s.name,'maintenance',t-Date.now()/1000,[body.minutes?'paused_'+body.minutes+'m':'resumed']);
        return {result:'updated'};
      }
      const r=incidents.find(r=>r.id===body.id);
      if(r.state!=='waiting'||r.expires<=Date.now()/1000)throw new Error('409');
      if(body.action==='deny'){step(r,'denied');return {result:'denied'};}
      step(r,'approved');step(r,'requested');
      const s=services.find(s=>s.name===r.service);s.attempts++;
      setTimeout(()=>{s.health=1;step(r,'verified');load();},3200);
      return {result:'requested'};
    }
  };
})();
