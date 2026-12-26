'use strict';
const $=id=>document.getElementById(id);
const esc=value=>String(value??'Unavailable').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const n=(x,suffix='',digits=2)=>Number.isFinite(x)?Number(x.toFixed(digits))+suffix:'—';
const when=x=>x&&Number.isFinite(+x)?new Date(+x*1000).toISOString().slice(0,19).replace('T',' ')+' UTC':'Unavailable';
const icons={
 overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 graph:'M8 2h8v6H8z M2 16h7v6H2z M15 16h7v6h-7z M12 8v4 M5 16v-4h14v4',
 risk:'M2 13h5l3-9 4 16 3-7h5',
 incidents:'M12 3 2 21h20z M12 10v4m0 3v.1',
 advice:'M11 2Q11 11 2 12Q11 13 11 22Q12 13 21 12Q12 11 11 2 M20 2v5m-2.5-2.5h5',
 recovery:'M4 12a8 8 0 1 0 2-5L3 10m0-6v6h6 M12 8v5l3 2',
 demo:'M5 3v18l15-9z',
 audit:'M12 2 3 6v6q0 6 9 10 9-4 9-10V6z M8 12l3 3 5-6',
 costs:'M18 6H9a3 3 0 0 0 0 6h6a3 3 0 0 1 0 6H6 M12 2v20',
 refresh:'M20 10a8 8 0 1 0-1 7 M20 4v6h-6',
 server:'M3 3h18v7H3z M3 14h18v7H3z M6 6.5h1m-1 11h1',
};
const pages={overview:'Overview',graph:'Infrastructure',risk:'Predictive risk',incidents:'Incidents',advice:'AI advisory',recovery:'Recovery & DR',demo:'Local demo',costs:'Cloud costs',audit:'Audit history'};
const icon=name=>'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" stroke="currentColor" fill="none" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[name]+'"/></svg>';
function badge(label){
 const text=String(label||'unavailable');
 const color=/unavailable|unknown|idle/i.test(text)?'dim':/failed|denied|critical|stopped/i.test(text)?'bad':/warning|pending|open|stale|synthetic/i.test(text)?'warn':/healthy|verified|passed|normal|resolved|live/i.test(text)?'good':'';
 return '<span class="badge '+color+'">'+esc(text)+'</span>';
}
const stat=(title,value,hint,key)=>`<article class="stat"><div class="split">${esc(title)} ${icon(key)}</div><strong>${esc(value)}</strong><p>${esc(hint)}</p></article>`;
const panel=(title,body,right='')=>`<article><div class="title split"><h2>${esc(title)}</h2>${right}</div>${body}</article>`;
const list=rows=>'<div class="list">'+(rows.length?rows.map(s=>'<section>'+s+'</section>').join(''):'<section class="muted">No evidence available</section>')+'</div>';
const link=(key,text)=>'<a class="inline" href="#'+key+'">'+esc(text)+' →</a>';
function table(cols,rows){
 return '<div class="scroll"><table><thead><tr>'+cols.map(s=>'<th scope="col">'+s+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(s=>'<td>'+s+'</td>').join('')+'</tr>').join('')+'</tbody></table>'+(rows.length?'':'<p class="pad">No matching records</p>')+'</div>';
}
let data,selected,filter='',status='',source='',working=false;
const page=()=>Object.hasOwn(pages,location.hash.slice(1))?location.hash.slice(1):'overview';
document.querySelector('nav').innerHTML=Object.entries(pages).map(([k,title])=>(k==='incidents'?'<small>Response</small>':k==='costs'?'<small>Governance</small>':'')+`<a href="#${k}">${icon(k)}${title}</a>`).join('');
$('refresh').innerHTML=icon('refresh')+'Reload';
function mode(){
 const t=data.telemetry||{};
 return (t.sourceMode==='snapshot'?'Live capture · saved':t.sourceMode==='live'?'Live telemetry':'Telemetry unavailable')+(t.stale?' · stale':'');
}
function graph(){
 const g=data.telemetry?.graph||{}, ids=Object.keys(g.nodes||{}),edges=g.edges||[];
 if(!ids.length)return panel('Dependency map','<p class="pad">No graph available</p>');
 if(!ids.includes(selected))selected=ids[0];
 const columns=[ids.filter(k=>k.startsWith('capacity:')),ids.filter(k=>!k.startsWith('capacity:')&&!k.startsWith('az:')),ids.filter(k=>k.startsWith('az:'))];
 const h=Math.max(245,Math.max(...columns.map(c=>c.length))*91+24);
 const points={};
 columns.forEach((a,i)=>a.forEach((k,j)=>points[k]=[101+i*203,h*(j+.5)/a.length,i]));
 let svg=`<div class="graph"><svg viewBox="0 0 608 ${h}" aria-label="Infrastructure dependencies">`;
 for(const e of edges){
  if(!ids.includes(e.consumer)||!ids.includes(e.dependency))continue;
  const [x,y]=points[e.consumer],[a,b]=points[e.dependency],m=(x+a)/2;
  svg+=`<path class="edge ${[e.consumer,e.dependency].includes(selected)?'hot':''}" d="M${x+76} ${y} C${m} ${y} ${m} ${b} ${a-76} ${b}"/>`;
 }
 ids.forEach((k,i)=>{
  const [x,y,c]=points[k];
  const name=c===0?'EKS capacity':c===1?'Worker '+(columns[1].indexOf(k)+1):'Availability zone';
  const sub=c===0?k.slice(9):c===1?'…'+k.slice(-11):k.slice(3);
  svg+=`<g role="button" tabindex="0" aria-pressed="${selected===k}" aria-label="${esc(k)}" data-node="${i}" transform="translate(${x-78} ${y-31})"><rect class="node" width="156" height="62" rx="10"/><path transform="translate(11 19) scale(.9)" d="${icons[['graph','server','overview'][c]]}" stroke="${['#54dfbf','#89b8ff','#c6a8ff'][c]}" fill="none" stroke-width="1.8"/><text x="41" y="26">${name}</text><text x="41" y="44" class="secondary">${esc(sub)}</text></g>`;
 });
 const adjacent=edges.filter(e=>[e.consumer,e.dependency].includes(selected));
 return panel('Dependency map',svg+'</svg></div><div id="inspect"><strong>'+esc(selected)+'</strong><p>'+adjacent.length+' linked · '+esc(g.nodes[selected].singleton||'Select a resource to inspect its links')+'</p>'+(page()==='graph'?adjacent.map(e=>'<p>'+esc(e.consumer)+' → '+esc(e.dependency)+'<br>'+esc(e.evidence)+'</p>').join(''):'')+'</div>',page()==='graph'?badge(mode()):link('graph','Inspect'));
}
function risk(){
 const risks=data.telemetry?.risks||[];
 return panel('Worker saturation',list(risks.map(r=>{
  const o=r.observation||{},value=o.current;
  return `<div class="split"><strong>${esc(r.node)}</strong>${badge(o.state)}</div><svg class="meter ${value>=95?'bad':value>=85?'warn':''}" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect width="${Number.isFinite(value)?Math.max(0,Math.min(100,value)):0}" height="6"/></svg><div class="split"><span class="muted">CPU ${n(value,'%')}</span><span>Risk ${n(r.score,' / 100')}</span></div>`+(page()==='risk'?'<p>EWMA '+n(o.ewma,'%')+' · Confidence '+n(o.confidence*100,'%')+' · Forecast horizon '+n(o.forecastSeconds,'s')+'</p>':'');
 })),page()==='overview'?link('risk','Details'):badge(mode()));
}
function incidents(full){
 let rows=data.incidents||[];
 if(full)rows=rows.filter(r=>(!source||r.evidenceType===source)&&(!status||status===r.status)&&[r.incidentId,r.metric,r.resource].join(' ').toLowerCase().includes(filter.toLowerCase()));
 else rows=rows.slice(0,5);
 return panel('Incident history',table(['Resource','Metric','Severity','Lifecycle','Evidence','Observed'],rows.map(r=>[
 esc(r.resource)+'<small>'+esc(r.incidentId)+'</small>',esc(r.metric),badge(r.severity),badge(r.transition||r.status),badge(r.evidenceType),esc(when(r.observedAt))])),full?badge(rows.length+' records'):link('incidents','View all'));
}
function action(k,label,style=''){return '<button data-action="'+k+'" class="'+style+'" '+(working?'disabled':'')+'>'+label+'</button>'}
function demo(){
 const d=data.demo||{},m=d.metrics||{},dr=d.drEvidence||{};
 return panel('Local recovery simulation',`<div class="pad"><h3>${esc(d.classification||'Incident rehearsal')}</h3><p>${esc(d.recommendation||'Start a local simulation to review a proposed recovery. No AWS resources or workloads will change.')}</p><p>${esc(d.incidentId||'')}</p></div><div class="row pad">${d.status==='pending'?action('approve','Approve simulation','primary')+action('deny','Deny')+action('stop','Emergency stop','danger'):action('start','Start simulation','primary')}</div>`,badge(d.status||'idle'))+
 panel('Recovery timeline',list((d.steps||[]).map(x=>'<div class="split"><b>'+esc(x.stage)+'</b>'+badge(x.status)+'</div><p>'+esc(x.detail)+'</p>')),badge('simulated'))+
 '<div class="cards">'+stat('Recovery time',n(m.rtoSeconds,'s'),'Target '+n(m.targetRtoSeconds,'s'),'recovery')+stat('Availability',n(m.availability,'%'),'Failed requests '+n(m.requestFailures),'risk')+stat('Resilience',n(m.resilienceScore),'Simulated result','audit')+stat('Verification',d.verified?'Passed':d.status==='failed'?'Failed':'—','Recovery check','audit')+'</div>'+
 panel('PostgreSQL evidence','<p class="pad">'+esc(dr.environment)+' · '+esc(dr.status)+' · Rows '+n(dr.rows)+' · RTO '+n(dr.rto,'s')+' · RPO '+n(dr.rpo,'s')+'</p>',badge(dr.evidenceType));
}
function render(){
 if(!data)return;
 const k=page(),t=data.telemetry||{},readings=[...(t.readings||[]),...(t.localProbe?[t.localProbe]:[])],dr=data.dr||{},b=data.benchmark||{};
 document.querySelectorAll('nav a').forEach(a=>{a.removeAttribute('aria-current');if(a.hash==='#'+k)a.setAttribute('aria-current','page')});
 $('location').textContent=pages[k];
 const overview=k==='overview';
 let html='<div class="lead split"><div><h1>'+(overview?'Operations overview':pages[k])+'</h1><p>'+esc(mode())+' · '+esc(when(t.retrievedAt||t.observed))+'</p></div>'+(k==='demo'?badge('simulated'):'<a class="primary button" href="#demo">'+icon('demo')+'Local demo</a>')+'</div>';
 if(overview){
  const cpu=readings.filter(r=>r.metric==='CPUUtilization'&&Number.isFinite(r.value));
  const statuses=readings.filter(r=>r.metric==='StatusCheckFailed'&&Number.isFinite(r.value));
  html+='<div class="cards">'+stat('Healthy capacity',n(readings.find(x=>x.metric==='HealthyCapacity')?.value,'%'),'Dev node group','server')+
   stat('Mean CPU',n(cpu.reduce((sum,x)=>sum+x.value,0)/cpu.length,'%'),cpu.length+' measured workers','risk')+
   stat('EC2 status',statuses.length?statuses.filter(r=>r.health==='healthy').length+' / '+statuses.length:'—','Healthy workers sampled','audit')+
   stat('Self-healing','Guarded','Live execution disabled','recovery')+'</div><div class="grid">'+graph()+risk()+'</div>'+incidents(false);
 }
 if(k==='graph'){
  html+=graph()+panel('Health signals',table(['Resource','Metric','Value','Health','Source','Evidence'],readings.map(r=>[esc(r.resource),esc(r.metric),n(r.value,'%'),badge(r.health),esc(r.source),badge(r.evidenceType)])));
  const d=data.discovery||{},edges=d.graph?.edges||[];
  html+=panel('Archived topology · '+esc(when(d.timestamp)),Object.keys(d.graph?.nodes||{}).map(id=>'<details><summary>'+esc(id)+'</summary>'+edges.filter(e=>[e.consumer,e.dependency].includes(id)).map(e=>'<p>'+esc(e.consumer)+' → '+esc(e.dependency)+'<br>'+esc(e.evidence)+'</p>').join('')+'</details>').join('')||'<p class="pad">Unavailable</p>',badge('historical snapshot'));
 }
 if(k==='risk')html+=risk()+panel('Held-out detection benchmark','<p class="pad">'+n(b.windows)+' windows · Recall '+n(b.recall*100,'%')+' · False positive rate '+n(b.falsePositiveRate*100,'%')+' · Median warning lead '+n(b.medianLeadSeconds,'s')+'</p>',badge('simulated'));
 if(k==='incidents'){
  const select=(id,field,value)=>'<select aria-label="Filter by '+field+'" id="'+id+'"><option value="">All '+field+'</option>'+[...new Set(data.incidents.map(r=>r[field]).filter(Boolean))].map(v=>'<option '+(value===v?'selected':'')+'>'+esc(v)+'</option>').join('')+'</select>';
  html+='<p>Cloud history · '+esc(data.historySource||'unavailable')+' · up to 50 recent transitions</p><div class="filters row"><input type="search" aria-label="Search incidents" id="filter" placeholder="Resource, metric or ID" value="'+esc(filter)+'">'+select('source','evidenceType',source)+select('state','status',status)+'</div><div id="results">'+incidents(true)+'</div>';
 }
 if(k==='advice')html+=panel('Recommendations',list((data.recommendations||[]).map(r=>'<div class="split"><h3>'+esc(r.title)+'</h3>'+badge(r.evidenceType)+'</div><p>'+esc(r.detail)+'</p><p>'+esc(r.action)+' · '+esc(r.provider)+' · archived'+'</p>')),badge('Advisory only'));
 if(k==='demo')html+=demo();
 if(k==='recovery')html+=panel('PostgreSQL disaster recovery','<div class="pad split"><h3>'+esc(dr.status)+'</h3>'+badge(dr.evidenceType)+'</div><p class="pad">RTO '+n(dr.rtoSeconds,'s')+' · RPO '+n(dr.rpoSeconds,'s')+' · Score '+n(dr.score)+' · Integrity '+esc(dr.integrity)+'</p>')+
 panel('Recovery history',table(['Run','Status','RTO / target','Availability','Failed','Score','Evidence'],(data.recovery||[]).map(r=>[esc(r.name)+'<small>'+esc(when(r.at))+'</small>',badge(r.status),n(r.rtoSeconds,'s')+' / '+n(r.targetSeconds,'s'),n(r.availability,'%'),n(r.failedRequests),n(r.score),badge(r.evidenceType)])));
 if(k==='costs')html+=panel('Cost breakdown',table(['Service','USD','Period','Basis'],(data.costs||[]).map(c=>[esc(c.name),n(c.usd,'',7),esc(c.period),badge(c.evidenceType)])),'<span class="legend">Separate estimates and measured usage</span>');
 if(k==='audit')html+=panel('Evidence ledger',table(['Time','Action','Status','Evidence'],(data.audit||[]).map(r=>[esc(when(r.at)),esc(r.action),badge(r.status),badge(r.evidenceType)])))+'<p>Historical HMAC signatures cannot be reverified after key deletion. Asymmetric signing remains offline.</p>';
 $('view').innerHTML=html;
 document.querySelectorAll('[data-node]').forEach(el=>{
  el.onclick=()=>{selected=Object.keys(t.graph.nodes)[+el.dataset.node];render();document.querySelector('[aria-pressed="true"]').focus({preventScroll:true})};
  el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();el.onclick()}};
 });
 document.querySelectorAll('[data-action]').forEach(el=>el.onclick=()=>load(el.dataset.action));
 if(k==='incidents')for(const id of ['filter','source','state'])$(id).oninput=()=>{filter=$('filter').value;source=$('source').value;status=$('state').value;$('results').innerHTML=incidents(true)};
}
async function load(action){
 if(working)return;
 working=true;
 $('refresh').disabled=true;
 $('notice').textContent='';
 document.querySelectorAll('[data-action]').forEach(el=>el.disabled=true);
 try{
  if(action){
   const r=await fetch('/api/demo/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-CloudSentinel':'dashboard'},body:JSON.stringify(action==='start'?{}:{incidentId:data.demo.incidentId})});
   if(r.status===409)$('notice').textContent='The simulation changed. Review the current state before continuing.';
   else if(!r.ok)throw Error('Simulation request rejected. Reload to verify the current state.');
   else data.demo=await r.json();
  }
  const r=await fetch('/api/dashboard',{cache:'no-store'});
  if(!r.ok)throw Error('No data');
  data=await r.json();
 }catch(e){$('notice').textContent=action?'Could not confirm the simulation. Reload before continuing.':'Dashboard unavailable. Check the local API and reload.';if(!data)$('view').textContent='No operational evidence loaded.'}
 finally{working=false;$('refresh').disabled=false;render()}
}
window.onhashchange=()=>{render();window.scrollTo(0,0)};
$('refresh').onclick=()=>load();
load();
