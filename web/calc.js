// All periods are calendar periods in the browser's local timezone. End is exclusive.
export const DAY=86400000, HOUR=3600000;
export const pad=n=>String(n).padStart(2,'0');
export function day(t){const d=new Date(t);return [d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('-')}
export function floor(t,unit='day'){
 const d=new Date(t);
 if(unit==='hour') return t-d.getMinutes()*60000-d.getSeconds()*1000-d.getMilliseconds();
 d.setHours(0,0,0,0);
 if(unit==='month') d.setDate(1);
 if(unit==='week') d.setDate(d.getDate()-(d.getDay()+6)%7);
 return +d;
}
export function add(t,n,unit='day'){
 const d=new Date(t);
 if(unit==='hour')return t+n*HOUR;
 if(unit==='month'){
  const dd=d.getDate(); d.setDate(1);d.setMonth(d.getMonth()+n);
  d.setDate(Math.min(dd,new Date(d.getFullYear(),d.getMonth()+1,0).getDate()));
 } else d.setDate(d.getDate()+(unit==='week'?7*n:n));
 return +d
}
export function span(preset,now,first,custom){
 let a=floor(now),b=add(a,1);
 if(preset==='custom') return [+new Date(custom[0]+'T00:00:00'),add(+new Date(custom[1]+'T00:00:00'),1)];
 if(preset==='all')a=Math.min(a,floor(first||now));
 else if(['month','week'].includes(preset))a=floor(now,preset);
 else if(preset==='yesterday'){b=a;a=add(a,-1)}
 else if(Number(preset))a=add(a,1-Number(preset));
 return [a,b]
}
export function charge(c,rates,cfg){
 const overrides=cfg.priceHistory?.[c.model];
 const date=overrides&&Object.keys(overrides).filter(x=>x<=day(c.t)).sort().at(-1);
 if(!date&&!Object.hasOwn(rates,c.model))return null;
 const [input,read,output]=overrides?.[date]??rates[c.model];
 const isGPT=c.model.startsWith('gpt-'), isDS=c.model.startsWith('deepseek-');
 const long=isGPT&&c.i>272000;
 let factor=cfg.speed&&isGPT&&['priority','fast'].includes(c.tier)?2:1;
 if(isDS){
  const d=new Date(c.t),h=d.getUTCHours();
  if(d.getUTCDay()>=1&&d.getUTCDay()<=5&&((h>=1&&h<4)||(h>=6&&h<10)))factor=2;
 }
 const base=(long?2:1)*factor/1e6;
 const parts=[base*input*(c.i-c.c-c.w),base*read*c.c,base*input*c.w*(cfg.write12?2.5:1.25),output*c.o*(long?1.5:1)*factor/1e6];
 return {parts,total:parts.reduce((a,b)=>a+b,0),long,factor}
}
export const billLabels={plan:'订阅',api:'API',unknown:'未知来源'};
export const accountLabel=id=>id?'账号 '+id.slice(0,8).toUpperCase():'未知账号';
export function rows(data,cfg){
 const rates={...data.rates,...cfg.rates},all=[];
 const byID=new Map(data.sessions.map(s=>[s.id,s]));
 const labels=new Map(),ids=new Map();
 for(const s of data.sessions){
  let root=s,depth=0;
  while(byID.has(root.parent)&&depth++<32)root=byID.get(root.parent);
  for(const [t,model,effort,tier,i,c,w,o,q,turn,derived,source,account,billing,cwd] of s.calls){
  const path=cwd||s.path||root.path||'未记录项目';
  const project=/^[a-z]:\//i.test(path)?path.toLowerCase():path;
  ids.set(project,path);

   const row={s,t,model,effort,tier,i,c,w,o,q,turn,derived,project,path,kind:s.kind,provider:(source??s.provider)||'未知',account:account||'anonymous',billing:billing||'unknown',id:s.id,root:root.id,total:i+o};
   row.price=charge(row,rates,cfg); all.push(row)
  }
 }
 for(const [key,path] of ids){
  let parts=path.split('/'),name=parts.at(-1);
  if(/^20\d\d-\d\d-\d\d$/.test(parts.at(-2)))name=parts.at(-2).slice(5)+' / '+name;
  labels.set(key,name);
 }
 all.sort((a,b)=>a.t-b.t);
 return {all,ids,labels,byID,rates}
}
export function blank(){
 return {i:0,c:0,w:0,o:0,q:0,n:0,total:0,cost:0,missing:0,unknown:0,parts:[0,0,0,0],start:Infinity,end:0,ids:new Set(),models:new Set()}
}
export function collect(x,c){
 x.i+=c.i;x.c+=c.c;x.w+=c.w;x.o+=c.o;x.q+=c.q;x.total+=c.total;x.n++;
 x.start=Math.min(x.start,c.t);x.end=Math.max(x.end,c.t);
 x.ids.add(c.id);x.models.add(c.model);
 if(c.price){x.cost+=c.price.total;for(let i=0;i<4;i++)x.parts[i]+=c.price.parts[i]}
 else{x.missing++;x.unknown+=c.total}
 return x
}
export function sum(a){return a.reduce(collect,blank())}
export function within(all,a,b){return all.filter(c=>c.t>=a&&c.t<b)}
export function group(all,key,sort='total'){
 const m=new Map();
 for(const row of all){
  const k=row[key];
  if(!m.has(k))m.set(k,{...blank(),key:k,first:row});
  collect(m.get(k),row)
 }
 return [...m.values()].sort((a,b)=>b[sort]-a[sort])
}
export function buckets(all,a,b,unit){
 const bins=new Map();
 for(let t=floor(a,unit);t<b;t=add(t,1,unit))bins.set(t,{...blank(),key:t});
 for(const c of all){
  const x=bins.get(floor(c.t,unit));if(x)collect(x,c)
 }
 return [...bins.values()]
}
export function compare(all,now,unit){
 const a=floor(now,unit),prev=add(a,-1,unit),end=add(now,-1,unit);
 const current=within(all,a,now+1),past=within(all,prev,Math.min(a,end+1));
 const x=sum(current),y=sum(past);
 const points=buckets(current,a,now+1,unit==='day'?'hour':'day').map(k=>k.total);
 return {x,y,points,pct:y.total?(x.total/y.total-1)*100:null}
}
export function safeCell(v){
 let s=String(v??'');
 if(/^[\s\uFEFF]*[=+\-@\t\r\n]/.test(s))s="'"+s;
 return '"'+s.replaceAll('"','""')+'"'
}
export function exportCSV(all,privateMode){
 const lines=[['本地时间','项目目录','会话 ID','父会话 ID','轮次 ID','角色','提供方','模型','推理强度','服务档位','输入','缓存命中','缓存写入','未命中输入(含写入)','输出','其中推理','总 Token','API 等值 USD','记录来源','账号代号','计费来源']];
 for(const c of all)lines.push([new Date(c.t).toLocaleString('sv-SE',{hour12:false}),privateMode?'':c.path,c.id,c.s.parent,c.turn,c.kind,c.provider,c.model,c.effort,c.tier,c.i,c.c,c.w,c.i-c.c,c.o,c.q,c.total,c.price?c.price.total.toFixed(8):'',c.derived?'累计差分':'单次用量',privateMode?'':accountLabel(c.account==='anonymous'?'':c.account),billLabels[c.billing]]);
 return '\ufeff'+lines.map(l=>l.map(safeCell).join(',')).join('\r\n')
}
