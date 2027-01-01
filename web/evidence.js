import {DAY,HOUR} from './calc.js';
import {act,esc,num,table,time} from './widgets.js';

const activities={
 parallel:['多智能体并行迹象','同一五分钟内多个子智能体有调用。先结束空闲分支，再启动下一批任务。'],
 long:['长时持续活动','连续活跃已超过三小时，可能有后台任务。检查仍在运行的会话，按重置时间安排下一批。'],
 steady:['连续开发','最近半小时多段都有调用。用联合预算安排下一段连续工作。'],
 missing:['本机观察不足','存在长采样间隔或额度变化缺少对应本机活动。也可能有其他设备在使用，先核对新快照。'],
 brief:['短时零散使用','短时用量波动大。连续任务开始后，建议根据新快照重新估算。'],
 quiet:['夜间或低活跃','近期活动较少，连续开发恢复后实际消耗可能上升。']
};
const names={profile:'个人节奏',recent:'近期速度',cycle:'周期均速',clock:'历史同期',peers:'同期进度',activity:'活动强度',sparse:'稀疏采样'};
const horizons={one:'一小时',three:'三小时',end:'耗尽时间'};
const digit=x=>x==null?'—':Number(x).toFixed(2);
const pct=x=>digit(x)+'%';
const metric=(k,x)=>x==null?'—':digit(x)+(k==='end'?' 小时':' 点');
const forecast=(k,x,t,reset)=>x==null?'—':k==='end'?(t+x*HOUR>=reset-1?'至重置':time(t+x*HOUR)):pct(x);
const fact=(title,value,sub)=>`<div><small>${title}</small><b>${value}</b><small>${sub}</small></div>`;
const tabs=(action,options,active)=>`<div class="eTabs">${Object.entries(options).map(([k,label])=>act(action,label,k===active?'btn chosen':'btn',k,`aria-pressed="${k===active}"`)).join('')}</div>`;
const scenes={light:['零散使用',2,5],normal:['连续开发',5,10],heavy:['高强度并行',8,15]};

export function allowance(windows,now,scene){
 const [short,week]=[300,10080].map(m=>windows.find(w=>w.minutes===m));
 if(!short||!week)return null;
 const [,hours,reserve]=scenes[scene]||scenes.normal;
 if([short,week].some(w=>w.invalid||w.reset<=now||w.time>now+120000||now-w.time>6*HOUR))return null;
 const a=Math.max(0,100-short.used-reserve)/((short.reset-now)/HOUR);
 const days=Math.max(1,(week.reset-now)/DAY);
 const daily=Math.max(0,100-week.used-reserve)/days;
 const b=daily/Math.min(hours,(week.reset-now)/HOUR);
 const scale=(allowed,w)=>allowed<=0?0:w.slope&&w.end>now&&w.short>0?allowed/w.short:null;
 const x=scale(a,short),y=scale(b,week);
 return {hours,reserve,a,b,daily,x,y,scale:x==null||y==null?null:Math.min(x,y)}
}

function paired(v){
 const id=v.quotaScene||'normal';
 const p=allowance(v.quota.windows,v.now,id);
 const title=`<div class="head"><h2>五小时与周额度联合预算</h2>${tabs('quotaScene',Object.fromEntries(Object.entries(scenes).map(([k,d])=>[k,d[0]])),id)}</div>`;
 if(!p)return `<section id="combined" class="card quotaPanel">${title}<p class="muted">等待同一账号的两种有效快照。缺少一种、已重置或超过六小时未更新时，暂停计算联合预算。</p></section>`;
 const cap=p.scale==null?'待观察':p.scale===0?'已触及预留':p.scale>=1?'常规速度可行':'约降至 '+Math.max(1,Math.floor(p.scale*100))+'%';
 const reason=p.scale==null?'缺少可靠的近期速度':p.x===p.y?'两种额度同时约束':p.x<p.y?'五小时窗口更紧':'周额度更紧';
 return `<section id="combined" class="card quotaPanel">${title}
 <div class="evFacts">
 ${fact('五小时窗口 · 每小时',pct(p.a),'至下一次重置，按时长平分')}
 ${fact('本周 · 每天',pct(p.daily),'剩余不足一天按一天分配')}
 ${fact('周额度 · 每活跃小时',pct(p.b),'假设每天活跃 '+p.hours+' 小时')}
 ${fact('相对预计消耗速度',cap,reason)}
 </div>
 <p class="muted">各自预留 ${p.reserve} 个百分点。两种额度独立计算，按各自每小时上限与预计速度的比值取更紧的一项，不相加。情景试算不更改提醒规则。</p></section>`
}

function prediction(w,k,live){
 const a=w.adaptive,d=a.intervals[k];
 const expires=k==='one'?w.time+HOUR:k==='three'?w.time+3*HOUR:w.reset;
 if(!d||!live||expires>w.reset)return fact(horizons[k],'—',expires>w.reset?'该时点已跨重置':'缺少新鲜预测');
 const value=x=>forecast(k,x,w.time,w.reset);
 const desc=d.band?d.band.map(value).join(' 至 '):'仅 '+d.n+' 个历史周期，暂不报区间';
 return fact(k==='end'?'预计耗尽':horizons[k]+'后累计已用',value(d.point),desc)
}

function diagnostics(w,k,record){
 const a=w.adaptive,base=a.replay[k],live=w.journal?.stats[k];
 const source=record?live:base;
 if(!source)return '';
 const hit=source.covered,den=source.bands;
 const cards=fact('平均绝对误差',metric(k,source.error),'越低越好')+
 fact('中位绝对误差',metric(k,source.median),k==='end'?'只看实际提前用完':'一半误差不超过此值')+
 fact('实测 / 目标',num(source.n)+' / '+num(source.total),record?'含等待中和缺测的目标':num(source.cycles)+' 个可核对周期')+
 fact('区间覆盖率',den?digit(hit/den*100)+'%':'样本不足',hit+' / '+den+' 个带区间的预测');
 const models=a.models[k]||[];
 const rows=models.map(m=>{
   const s=record?w.journal.models[k].find(x=>x.model===m.model):m;
   return `<tr><td>${names[m.model]}</td><td><div class="confidenceBar"><span><i style="width:${100*m.weight}%"></i></span>${(100*m.weight).toFixed(1)}%</div></td><td>${(k==='end'||w.time+(k==='one'?1:3)*HOUR<=w.reset)?forecast(k,m.point,w.time,w.reset):'跨重置'}</td><td>${metric(k,s?.error)}</td><td>${record?s?.n:m.cycles}</td></tr>`
 });
 const details=rows.length?`<details class="evDetails"><summary>模型权重与个人表现</summary>${table(['模型','当前权重','单独预测','平均误差',record?'预测数':'周期数'],rows,'modelAudit')}
 <p class="muted">回测误差按独立周期等权统计，历史不足时保留先验。缺少同期观测的候选会沿用个人节奏。权重为当前时点，无权重的模型仅作对照。</p></details>`:'';
 return `<div class="evFacts">${cards}</div>${details}`
}

function history(w,k,now){
 const j=w.journal;
 if(!j||!j.n)return '<p class="muted">还没有实时预测。新鲜、有足够信息的快照到达后，程序才会保存当时的预测。历史回放不会写入这里。</p>';
 const alerts=j.alerts;
 const rows=j.recent.filter(x=>k in x.predicted).map(x=>{
    const actual=x.actual[k],deadline=k==='end'?x.reset:x.at+(k==='one'?1:3)*HOUR+HOUR/6;
    const state=actual?forecast(k,actual[1],x.at,x.reset):k==='end'&&x.early===false?'至重置':deadline<now?'缺测':'待核对';
    return `<tr><td>${time(x.created,true)}<small>采样 ${time(x.at,true)}</small></td><td>${esc(activities[x.mode]?.[0]||'未知')}</td><td>${pct(x.used)}</td><td>${forecast(k,x.predicted[k],x.at,x.reset)}</td><td>${state}</td><td>${actual?metric(k,Math.abs(actual[1]-x.predicted[k])):'—'}</td></tr>`
 });
 return `<p class="muted">共 ${j.n} 条实时记录，涉及 ${j.cycles} 个重置周期。已核实提前耗尽预警 ${alerts.n} 条，命中 ${alerts.hits}、误报 ${alerts.false}、漏报 ${alerts.missed}。${alerts.scored?'风险校准 Brier 分数 '+alerts.brier+'（'+alerts.scored+' 条）':'可校准概率不足。'}</p>
 ${rows.length?table(['生成时间','使用状态','当时已用','预测','实测','绝对误差'],rows,'journalRows'):'<p class="muted">最近十六条预测中没有此跨度的目标。</p>'}`
}

export function evidence(v,w,live){
 const a=w.adaptive;
 if(!a)return paired(v);
 const mode=a.activity;
 const [label,tip]=activities[mode.mode];
 const selected=v.forecastHorizon||'one',record=v.forecastSet!=='past';
 const replay=a.replay[selected];
 const active=w.time<=v.now&&v.now-w.time<6*HOUR&&w.reset>v.now;
 const examples=replay.values.slice(-8).reverse().map(([ts,p,o])=>{
   const format=x=>selected==='end'?metric(selected,x):pct(x);
   return `<tr><td>${time(ts,true)}</td><td>${format(p)}</td><td>${format(o)}</td><td>${metric(selected,Math.abs(p-o))}</td></tr>`
 });
 return `<section class="card quotaPanel" id="trajectory">
 <div class="head"><h2>额度预测与区间</h2><span class="pill">${active?label:'等待新快照'}</span></div>
 <div class="evFacts">${prediction(w,'one',live)}${prediction(w,'three',live)}${prediction(w,'end',live)}
 ${fact('独立历史周期',num(a.cycles),'本机近半小时 '+num(mode.calls)+' 次调用')}</div>
 <p class="muted">${active?tip:'当前预测已暂停。'} 区间根据相似进度的历史误差估算，目标覆盖 80%，至少 8 个可核对周期才显示。未达到重置时间的周期不参与训练。</p></section>
 ${paired(v)}
 <section class="card quotaPanel" id="accuracy">
 <div class="head"><h2>预测与实测</h2>${tabs('forecastSet',{issued:'真实记录',past:'历史回测'},record?'issued':'past')}</div>
 <div class="head">${tabs('forecastHorizon',horizons,selected)}<small>${record?'保留生成时的数值，不会用新算法改写':'只用预测时已经观测到的数据重算'}</small></div>
 ${diagnostics(w,selected,record)}
 ${record?history(w,selected,v.now):examples.length?table(['实测时刻','历史重算','实测','绝对误差'],examples,'journalRows'):'<p class="muted">暂无已结束的可比周期。</p>'}
 <p class="muted">从采样时刻起预测，目标后 10 分钟内无同周期快照即记为缺测。未录到耗尽不计入耗尽时间误差。点指额度百分点。实时记录每个窗口最多每半小时一条，仅存本机，最长 180 天、合计 2,048 条。</p>
 </section>`
}
