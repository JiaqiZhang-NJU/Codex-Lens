import {pad,day,add,HOUR} from './calc.js';
export const $=s=>document.querySelector(s);
export const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const colors=['#3968f6','#22c4ac','#ffae50','#9073f8','#62b7f9','#98a7c0'];
export const num=n=>Math.round(n).toLocaleString('en-US');
export function short(n,digits=2){
 if(Math.abs(n)<1000)return num(n);
 let u=Math.min(4,Math.floor(Math.log10(Math.abs(n))/3));
 let x=+(n/1000**u).toFixed(digits);
 if(x>=1000&&u<4){x=1;u++}
 return x+['','K','M','B','T'][u]
}
export const money=(n,d=2)=>n>0&&n<10**-d?'<$'+(10**-d).toFixed(d):'$'+n.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
export const pct=(a,b)=>b?(100*a/b).toFixed(1)+'%':'—';
export function time(t,full=false){
 if(!t)return '—';
 const d=new Date(t);
 return day(t).slice(full?0:5)+' '+pad(d.getHours())+':'+pad(d.getMinutes())+(full?':'+pad(d.getSeconds()):'')
}
export function duration(t){
 if(!Number.isFinite(t))return '—';
 if(t<=0)return '已到期';
 let min=Math.ceil(t/60000),h=Math.floor(min/60);
 return (h>=24?Math.floor(h/24)+' 天 ':'')+(h%24?h%24+' 小时 ':'')+(h<24&&min%60?min%60+' 分钟':'')
}
export const windowName=m=>m===10080?'每周':m%1440===0?(m/1440)+' 天':m%60===0?(m/60)+' 小时':m+' 分钟';
export const role={main:'主会话',agent:'子智能体',review:'自动审批'};
export const tierName={default:'标准 / 未标记',priority:'快速',ultrafast:'极速',flex:'Flex',fast:'快速'};
const paths={
 tasks:'M9 5H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-4M9 3h6v4H9zM8 14l2.5 2.5L16 11',
 quality:'m12 2 8 3v6c0 5-3 8-8 11-5-3-8-6-8-11V5l8-3ZM8 12l3 3 5-6',
 reports:'M3 4h18v16H3zM3 9h18M3 14h18M10 9v11',
 overview:'M3 4a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v6H3zM14 3h6a1 1 0 0 1 1 1v4h-7zM3 14h7v7H4a1 1 0 0 1-1-1zM14 12h7v8a1 1 0 0 1-1 1h-6z',
 projects:'M3 18V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18',
 models:'m12 3 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5',
 sessions:'M4 3h16v15H9l-5 3V3ZM8 8h8M8 12h5',
 quota:'M3 19a10 10 0 1 1 18 0H3ZM12 15l5-6M6 14h1M8 9h.1M12 7v1M17 14h1',
 costs:'M4 6h15a2 2 0 0 1 2 2v11H4a2 2 0 0 1-2-2V6.5a2 2 0 0 1 1.6-2L17 2v4M21 11h-6v4h6',
 settings:'M9.5 3 10 1.8h4L15 5l2 .9 3-1 2 3.6-2.4 2.4v2.2l2.4 2.4-2 3.6-3-1-2 .9-1 3.2h-4L9 19l-2-.9-3 1-2-3.6 2.4-2.4v-2.2L2 8.5l2-3.6 3 1L9 5zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Z',
 moon:'M20.5 14A8 8 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z',
 sun:'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
 refresh:'M20 10a8 8 0 1 0-1.5 7.4M20 4v6h-6',
 export:'M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5',
 arrow:'M5 12h14m-6-6 6 6-6 6',right:'m9 6 6 6-6 6',left:'m15 6-6 6 6 6',down:'m6 9 6 6 6-6',
 menu:'M3 5h18M3 12h18M3 19h18',close:'m6 6 12 12M6 18 18 6',
 calendar:'M3 5h18v16H3zM7 3v5M17 3v5M3 11h18',filter:'M3 6h8m4 0h6M3 12h2m4 0h12M3 18h11m4 0h3M11 4v4M5 10v4M14 16v4',
 activity:'M2 12h5l3-8 4 16 3-8h5',
 info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 11v5m0-9v.3',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 check:'m4 12 5 5 11-11',chart:'M4 20v-8m5 8V4m5 16V8m5 12V2',
 storage:'M20 6c0 4-16 4-16 0s16-4 16 0v12c0 4-16 4-16 0V6m0 6c0 4 16 4 16 0',
 monitor:'M3 4h18v13H3zM9 21h6m-3-4v4',
 clock:'M12 22a10 10 0 1 1 0-20 10 10 0 0 1 0 20ZM12 6v6l4 2',
 uptrend:'M3 17l7-7 4 4 7-8m-5 0h5v5',eye:'M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
 power:'M12 2v10M7 5a9 9 0 1 0 10 0',
};
export function icon(k,n=18){
 return `<svg aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]||''}"/></svg>`
}
export const act=(a,label,cls='btn',value='',extra='')=>`<button class="${cls}" data-act="${a}" data-value="${esc(value)}" ${extra}>${label}</button>`;
export const ib=(a,k,label,value='')=>act(a,icon(k),'icon',value,`title="${label}" aria-label="${label}"`);
export const empty=(msg='所选范围暂无用量')=>`<div class="empty">${icon('chart',28)}<span>${msg}</span></div>`;
export const dot=(i)=>`<i class="dot" style="background:${colors[i%colors.length]}"></i>`;
export function segment(key,choices,active){
 return '<div class="segment">'+Object.entries(choices).map(([v,k])=>act(key,k,active===v?'on':'',v,`aria-pressed="${v===active}"`)).join('')+'</div>'
}
export function select(key,options,selected,label,cls=''){
 return `<label class="select ${cls}"><select aria-label="${label}" data-sel="${key}">${Object.entries(options).map(([v,k])=>`<option value="${esc(v)}" ${selected===v?'selected':''}>${esc(k)}</option>`).join('')}</select>${icon('down',14)}</label>`
}
export function spark(points,id,color){
 if(!points.length)return '';
 if(points.length===1)points=[0,...points];
 const max=Math.max(...points,1);
 const p=points.map((v,i)=>[i*108/(points.length-1),32-v/max*28]);
 let path='M'+p[0].join(' ');
 for(let i=1;i<p.length;i++){
  const mid=(p[i-1][0]+p[i][0])/2;
  path+=' C'+mid+' '+p[i-1][1]+' '+mid+' '+p[i][1]+' '+p[i].join(' ');
 }
 return `<svg aria-hidden="true" class="spark" viewBox="0 0 108 39" preserveAspectRatio="none"><defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".22"/><stop offset="1" stop-color="${color}" stop-opacity=".015"/></linearGradient></defs><path d="${path} V39H0Z" fill="url(#${id})"/><path d="${path}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linecap="round"/></svg>`
}
export function ring(slices,center,caption,small=false){
 let offset=0;
 const total=slices.reduce((n,x)=>n+x,0)||1;
 let parts=slices.map((x,i)=>{
  const ratio=x/total*100,gap=(ratio<100&&!small)?Math.min(.65,ratio*.25):0;
  const piece=x?`<circle cx="60" cy="60" r="50" pathLength="100" stroke="${colors[i]}" stroke-dasharray="${ratio-gap} ${100-ratio+gap}" stroke-dashoffset="${-offset}"/>`:'';
  offset+=ratio;
  return piece
 }).join('');
 return `<div class="ring ${small?'small':''}"><svg viewBox="0 0 120 120" aria-hidden="true" fill="none" stroke-width="${small?11:14}" style="transform:rotate(-90deg)"><circle cx="60" cy="60" r="50" stroke="var(--track)"/>${parts}</svg><div><strong>${center}</strong><small>${caption}</small></div></div>`
}
export function label(t,u,full=false){
 if(u==='hour')return (full?day(t)+' ':'')+pad(new Date(t).getHours())+':00';
 return u==='month'?day(t).slice(0,7):day(t).slice(full?0:5)
}
export const metrics={
 token:['未命中输入','缓存命中','输出'],
 cost:['普通输入','缓存命中','输出','缓存写入'],
 count:['调用记录'],
 output:['其他输出','推理输出'],
 hit:['缓存命中率'],
};
export function parts(x,metric){
 if(metric==='cost')return [x.parts[0],x.parts[1],x.parts[3],x.parts[2]];
 if(metric==='count')return [x.n];
 if(metric==='hit')return [x.i?100*x.c/x.i:0];
 if(metric==='output')return [x.o-x.q,x.q];
 return [x.i-x.c,x.c,x.o]
}
function scale(max){
 const e=10**Math.floor(Math.log10(max||1)),n=(max||1)/e;
 return [1,1.2,1.5,2,2.5,3,4,5,6,8,10].find(x=>x>=n)*e
}
export function bars(bins,unit,metric,disabled){
 if(!bins.some(x=>x.n))return empty();
 const values=bins.map(x=>parts(x,metric).map((n,i)=>disabled.includes(i)?0:n));
 const top=metric==='hit'?100:scale(Math.max(...values.map(a=>a.reduce((n,v)=>n+v,0))));
 const fmt=n=>metric==='hit'?num(n)+'%':metric==='cost'?money(n,top<.1?4:top<10?2:top<100?1:0):(n<10?String(+n.toFixed(2)):short(n,1));
 const ticks=Array.from({length:5},(_,i)=>fmt(top*(4-i)/4));
 const labels=bins.map((x,i)=>{
  const children=values[i].map((val,j)=>val>0?`<span style="height:${val/top*100}%;background:${colors[j]}"></span>`:'').join('');
  return `<button class="bar" data-act="bin" data-value="${i}" data-tip="bar" aria-label="${label(x.key,unit,true)}，${num(x.total)} Token，查看记录"><span class="stack">${children}</span><small>${label(x.key,unit)}</small></button>`
 }).join('');
 return `<div class="plot"><div class="axis">${ticks.map(t=>'<span>'+t+'</span>').join('')}</div><div class="scrollplot" id="plotScroll"><div class="columns" style="min-width:${bins.length*14}px;--n:${bins.length}">${ticks.map(()=>'<i></i>').join('')}<div class="bars">${labels}</div></div></div></div>`
}
export function linePlot(data,start,end,reset,used,when,curve){
 const w=800,h=154;
 const x=t=>Math.min(w,Math.max(0,(t-start)/(end-start)*w)),y=u=>(100-u)*h/100;
 const path=data.map(([t,u],i)=>(i?'L':'M')+x(t)+' '+y(u)).join(' '),last=data.at(-1)[0];
 const future=curve?.length?curve:[[last,used],[Math.min(reset,when),used+(100-used)*Math.min(1,(reset-last)/(when-last||1))]];
 const pred=when&&when>last&&used<100?`<path d="${future.map(([t,u],i)=>(i?"L":"M")+x(t)+" "+y(u)).join(" ")}" stroke="var(--orange)" stroke-dasharray="6 5" stroke-width="2" fill="none" vector-effect="non-scaling-stroke"/>`:'';
 return `<div class="curve"><div class="axis">${[100,75,50,25,0].map(n=>'<span>'+n+'%</span>').join('')}</div>
 <div class="curvebody"><svg viewBox="0 0 800 154" preserveAspectRatio="none">
 <defs><linearGradient id="fade${reset}" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--blue)" stop-opacity=".22"/><stop offset="1" stop-color="var(--blue)" stop-opacity=".03"/></linearGradient></defs>
 ${[0,25,50,75,100].map(n=>`<path d="M0 ${y(n)}h800" stroke="var(--line)" stroke-dasharray="4 4"/>`).join('')}
 <path d="${path} V154 H${x(data[0][0])}Z" fill="url(#fade${reset})"/>
 <path d="${path}" stroke="var(--blue)" stroke-width="2.5" fill="none" vector-effect="non-scaling-stroke"/>${pred}
 </svg><b style="left:${x(last)/8}%;top:${100-used}%" title="已用 ${used}%"></b>
 <div class="ticks">${[0,.25,.5,.75,1].map(n=>'<span>'+time(start+(end-start)*n).slice((end-start)>30*HOUR?0:6,(end-start)>30*HOUR?5:11)+'</span>').join('')}</div></div></div>`
}
export function table(headers,rows,cls=''){
 return `<div class="tablebox" id="table-${cls}"><table class="${cls}"><thead><tr>${headers.map(k=>'<th>'+k+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`
}
export function pagination(count,page,per,key='page'){
 const n=Math.max(1,Math.ceil(count/per));
 return `<div class="pager"><small>共 ${num(count)} 条</small><div class="row">${act(key,icon('left',15),'icon',page-1,'aria-label="上一页" '+(page===1?'disabled':''))}<span>${page} / ${n}</span>${act(key,icon('right',15),'icon',page+1,'aria-label="下一页" '+(page===n?'disabled':''))}</div></div>`
}

