import {DAY,HOUR} from './calc.js';
import {time,esc,dot} from './widgets.js';

const pct=x=>x==null?'—':x.toFixed(2)+'%';
const error=s=>s.error===null?'暂无对照':s.error.toFixed(2)+' 个百分点';
const compact=(title,value,caption)=>`<div><small>${title}</small><strong>${value}</strong><small>${caption}</small></div>`;

export function simulate(left,units,spend,keep){
 const balance=left-spend*units;
 return {balance:Math.max(0,balance),gap:Math.max(0,keep-balance),ceiling:Math.max(0,left-keep)/Math.max(units,1e-9)}
}
function result(left,units,spend,keep,unit){
 const r=simulate(left,units,spend,keep);
 return `<span>到重置时剩余 <b>${pct(r.balance)}</b></span> <span>为预留 ${+keep.toFixed(1)}%，每${unit}最多用 <b>${pct(r.ceiling)}</b></span> <span class="${r.gap>.005?'fall':'rise'}">${r.gap>.005?'还需少用 '+r.gap.toFixed(2)+' 个百分点':'按计划可达目标'}</span>`
}
function planner(v,w,fresh){
 if(!fresh||w.used>=100)return '<p class="muted">有可用余额与近期快照后，可以模拟到重置时的用量。</p>';
 const key=JSON.stringify([v.quota.account,v.quota.plan,w.minutes,w.reset]);
 const left=100-w.used,day=w.reset-v.now>DAY,unit=day?'天':'小时',units=(w.reset-v.now)/(day?DAY:HOUR);
 const maxKeep=Math.floor(left*10)/10;
 const pref=v.plan?.key===key&&v.plan.day===day?v.plan:null;
 const spend=pref?.spend??Math.min(100,+((day?v.cfg.budgets[(v.quota.account||'anonymous')+'/'+w.minutes]:null)??(left/units)).toFixed(1));
 const keep=Math.min(maxKeep,pref?.keep??Math.min(5,maxKeep));
 v.plan={key,day,spend,keep};
 return `<div class="simulator" data-left="${left}" data-units="${units}">
 <div class="head"><h2>剩余额度模拟器</h2><small>从现在到重置还有 ${units.toFixed(2)} ${unit} · 不影响提醒设置</small></div>
 <div class="planRows">${[['spend','计划每'+unit+'用',100,spend],['keep','重置前预留',maxKeep,keep]].map(([name,title,max,value])=>`<label>${title}<output id="${name}Text">${value.toFixed(1)}%</output><input type="range" id="${name}" aria-label="${title}" min="0" max="${max}" step=".1" value="${value}"></label>`).join('')}</div>
 <div class="head scenario" id="planResult" aria-live="polite">${result(left,units,spend,keep,unit)}</div></div>`
}
export function movePlan(v,el){
 const root=el.closest('.simulator');
 if(!root||!v.plan)return;
 v.plan[el.id]=el.valueAsNumber;
 root.querySelector('#'+el.id+'Text').textContent=el.valueAsNumber.toFixed(1)+'%';
 const {spend,keep,day}=v.plan;
 root.querySelector('#planResult').innerHTML=result(+root.dataset.left,+root.dataset.units,spend,keep,day?'天':'小时')
}
function comparison(rows){
 if(!rows.length)return '<p class="muted">还没有到时可核对的一小时预测。缺少目标时刻的采样会跳过。</p>';
 return `<div class="head"><h3>一小时预测与实测</h3><small>${dot(0)}预测　<span class="actualDot"></span>实测 · 最近 ${rows.length} 个验证点</small></div>
 <div class="trialChart"><div class="levels"><small>100%</small><small>50%</small><small>0%</small></div><div class="pairs">
 ${rows.map(([t,p,q])=>`<div tabindex="0" role="img" aria-label="${time(t)}，预计 ${p}%，实测 ${q}%" title="${time(t)} 预计 ${p}% / 实测 ${q}%"><i style="height:${p}%"></i><i style="height:${q}%"></i></div>`).join('')}</div></div>
 <div class="head checkDates"><small>${time(rows[0][0])}</small><small>${time(rows.at(-1)[0])}</small></div>`
}
function rhythm(hours){
 const max=Math.max(0.01,...hours.flat().filter(x=>x!=null));
 return `<div class="head"><h3>活跃时段</h3><small>颜色越深，每小时消耗越高 · 灰色代表缺少采样</small></div>${hours.map((arr,i)=>{
 const high=Math.max(0,...arr),peak=arr.indexOf(high);
 return `<div class="slotRow"><small>${i?'周末':'工作日'}</small><div>${arr.map((x,h)=>`<i title="${h} 时 · ${x==null?'缺少采样':x+' 个百分点/小时'}" style="--mass:${x==null?'0%':Math.round(15+85*x/max)+'%'}"></i>`).join('')}</div><small>${high>0?'高峰 '+peak+' 时':'待观察'}</small></div>`
 }).join('')}<div class="slotRow"><small></small><div class="head">${['00','06','12','18','24'].map(h=>'<small>'+h+'</small>').join('')}</div></div>`
}
export function personal(v,w,live,fresh){
 const r=w.validation;
 if(!r)return '';
 const prob=r.probability;
 const risk=!live?'待观察':w.end<w.reset?'高':w.scenarios[2].left<=0?'中':'低';
 const evidence=prob==null?'同档样本不足，暂不显示概率':'按 '+r.peers+' 个同档周期校准';
 const score=s=>s.n+' / '+s.total+' 个目标有实测';
 return `<section class="card quotaPanel personal" id="personal">
 <div class="head"><h2>个人使用节奏</h2><small>${esc(w.mode)} · 采样覆盖 ${Math.round(w.coverage*100)}% · 历史模型权重 ${Math.round(w.weight*100)}%</small></div>
 <div class="quotaFacts">${compact('提前耗尽风险',risk+(live&&prob!=null?' · '+prob+'%':''),live?evidence:'等待近期有效预测')+compact('预测可信度',live?w.confidence:'暂无','参考历史误差及采样覆盖')+compact('回测一小时平均误差',error(r.one),score(r.one))+compact('回测三小时平均误差',error(r.three),score(r.three))}</div>
 ${live?`<div class="profiles">${w.scenarios.map(({scale,left,end},i)=>compact(['保守','常规','高强度'][i]+' · '+Math.round(scale*100)+'% 速度',end&&end<w.reset?time(end)+' 耗尽':'剩余 '+pct(left),'按当前快照推算至重置')).join('')}</div>`:'<p class="muted">当前样本不足、额度耗尽或预测失效，已暂停情景推算。</p>'}
 ${planner(v,w,fresh)}
 </section><section class="card quotaPanel personal">
 <div class="head"><h2>历史回测</h2><small>最近 ${r.cycles} 个已结束周期 · 逐次用当时已知数据重算</small></div>
 ${comparison(r.one.values)}
 ${rhythm(w.hours)}
 <p class="muted">按周期进度约 ${r.step}% 时判断，${r.confirmed} 个周期可以核对。正确预警 ${r.hits} 次，漏报 ${r.missed} 次，误报 ${r.false} 次。${r.brier==null?'历史概率样本不足。':'在 '+r.scored+' 次可核对的概率预测中，Brier 分数为 '+r.brier+'，越接近 0 越好。'}高风险表示常规速度预计会提前耗尽，中风险表示仅高强度情景会提前耗尽。历史耗尽比例按相似进度和消耗档位估算，无法保证未来结果。</p>
 </section>`
}
