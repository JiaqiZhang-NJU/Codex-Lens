import {taskTools,badge} from './controls.js';
import {modelLabel} from './discretion.js';
import {esc,act,empty,icon,num,money,time,pct,pagination,table,role,windowName,select} from './widgets.js';

// A single call has a nullable cost. Only aggregates include the call counts.
const unpriced=x=>x.cost==null||(x.n>0&&x.missing===x.n);
const cash=x=>unpriced(x)?'未计价':money(x.cost,4)+(x.missing?' *':'');
const uid=k=>k.slice(0,5).toUpperCase();
const stat=(a,b,c='')=>`<div><small>${a}</small><strong>${b}</strong><small>${c}</small></div>`;
const label=t=>`<span class="taskTag">${esc(t)}</span>`;

const connection=(kind,link)=>link===3?'手动指定':link===1?'父子轮次相同':link===2?'按时间推断':kind==='main'?'主会话':'父轮次未确认';

function span(x){
 const sec=Math.round((x.end-x.start)/1000);
 return sec<=0?'单一时刻':sec<60?sec+' 秒':sec<3600?Math.floor(sec/60)+' 分钟':Math.floor(sec/3600)+' 时 '+Math.floor(sec/60)%60+' 分'
}

export function taskPage(v){
 const {assigned:a,unassigned:u,list,found,page}=v.report,s=v.summary;
 const match=['n','i','c','o','w','q','unknown','missing','total'].every(k=>a[k]+u[k]===s[k])&&Math.abs(a.cost+u.cost-s.cost)<Math.max(.000001,Math.abs(s.cost)*1e-9);
 const picked=v.picked??=new Set();
 const summary=`<section class="card taskIntro">
 <div class="head"><h2>任务用量核对</h2><span class="pill ${match?'':'risk'}">${match?'已核对 · '+num(s.n)+' 次调用':'与全局汇总有差异'}</span></div>
 <div class="billStats">${stat('当前范围总 Token',num(s.total),'输入与输出合计')+stat('任务内 Token',num(a.total),num(a.items)+' 个任务 · '+num(a.n)+' 次调用')+stat('未归属 Token',num(u.total),u.n?act('taskBill','查看 '+num(u.n)+' 次调用','link','unassigned'):'无缺失轮次')+stat('子智能体占比',pct(a.agents+u.agents,s.total),num(a.agents+u.agents)+' Token')}</div>
 <div class="taskStack" aria-label="已归属与未归属用量" style="background:${s.total?'var(--orange)':'var(--track)'}"><i style="width:${s.total?100*a.total/s.total:0}%"></i></div>
 <div class="head taskPrefs"><small>默认按轮次归集，缺少标识的记录单列。已按时间推断关联 ${num(a.inferred)} Token，人工指定 ${num(a.manualN)} 次。搜索只影响下方排行。</small>${act('titleTasks',v.cfg.titleTasks?'已启用会话标题':'使用会话标题命名','btn'+(v.cfg.titleTasks?' chosen':''),'',v.cfg.hideNames?'disabled':'')}</div></section>`;
 const max=Math.max(1,...list.map(x=>x.total));
 const rows=list.map((x,i)=>`<tr><td><input type="checkbox" class="taskPick" data-task="${x.k}" aria-label="选择 ${esc(x.name)}" ${picked.has(x.k)?'checked':''}></td>
 <td><div class="row"><span class="rank">${(page-1)*15+i+1}</span><div>${act('taskBill',esc(x.name),'taskName',x.k)} ${badge(x)}
 <small>${esc(x.projects>1?x.projects+' 个项目':x.projectName)} · ${time(x.start)} ${x.members>1?' · 已合并 '+x.members+' 项':''}</small></div></div>
 ${x.tags.length?`<div class="taskLabels">${x.tags.map(label).join('')}</div>`:''}</td>
 <td><b>${num(x.total)}</b><div class="meter"><b style="width:${100*x.total/max}%"></b></div></td><td>${num(x.n)}</td>
 <td>${pct(x.c,x.i)}</td><td>${pct(x.agents,x.total)}</td><td>${span(x)}</td><td>${cash(x)}</td><td>${act('taskBill','账单 '+icon('right',14),'link',x.k)}</td></tr>`);
 return summary+`<section class="card rankbox taskRank">
 <div class="head"><div class="row wrap"><h2>任务排行</h2>${act('taskMerge','合并所选 · '+picked.size,'btn','',picked.size<2?'disabled':'')}${picked.size?act('taskClear','清除','link'):''}</div>
 <div class="row wrap"><label class="search">${icon('search',16)}<input id="search" type="search" value="${esc(v.search)}" aria-label="搜索任务" placeholder="名称、标签、项目或模型"></label>${select('sort',{total:'Token 从高到低',cost:'费用从高到低',n:'调用最多',end:'最近使用',q:'推理最多'},v.sort,'排序')}</div></div>
 ${rows.length?table(['选择','任务 / 项目','总 Token','调用','缓存命中','子智能体','首末跨度','API 等值',''],rows,'tasks')+pagination(found,page,15):empty(v.search?'没有匹配的任务':'所选范围没有已归属的任务')}
 <small class="note">打开账单查看时间线、模型用量和同类任务预算。合并后可以拆分。${s.missing?'* 部分调用未计价，金额仅含已知项。':''}</small></section>`
}

function advice(data){
 const {bill:x,counts:c,peers:p}=data;
 const lines=[];
 if(c.context)lines.push('出现 '+c.context+' 次上下文增长。先检查重复贴入的大文件、日志和工具输出，任务切换时可带摘要另开会话。');
 if(c.cache)lines.push('缓存命中率骤降 '+c.cache+' 次。检查当时模型和公共提示词是否改变，复用相同前缀可减少重复输入。');
 if(x.agents/x.total>.25)lines.push('子智能体占比 '+pct(x.agents,x.total)+'。给各自分配独立范围，避免重复读取相同材料。');
 if(p?.n>=3&&x.total>p.buffer)lines.push('本次超过同类任务的 75 分位用量，建议先检查时间线中输入量较大的调用。');
 if(x.missing)lines.push('有 '+num(x.missing)+' 次调用没有单价，先补全对应日期的价格再比较金额。');
 if(!lines.length)lines.push('本次没有触发上下文和缓存异常阈值。后续可用同一标签比较重复任务的消耗。');
 return lines
}

function change(x){
 return (x.minutes===10080?'周额度':windowName(x.minutes)+'额度')+'同期已用 +'+x.change+' 个百分点 · '+time(x.start)+' 至 '+time(x.end)+(x.other?' · 另有 '+x.other+' 次同账号调用':' · 未发现其他本机并发调用')
}

function budgetPanel(v,p,accounts){
 if(!p||p.n<3)return '<p>当前筛选内不足 3 个更早的同类任务，暂不估算预算。可以扩大日期范围，或为相近任务设置相同标签。</p>';
 const cells=p.breakdown.map(x=>`<tr><td>${esc(modelLabel(v,x.model))}</td><td>${esc(x.effort||'未记录')}</td><td>${x.n}</td><td>${num(x.tokens)}</td><td>${num(x.buffer)}</td><td>${x.cost==null?'样本不足':money(x.cost,4)}</td></tr>`);
 return `<div class="budgetLine">${stat('同'+p.basis+'历史',p.n+' 项','仅比较本任务前结束的记录')+stat('Token 中位数',num(p.tokens),'建议预留 '+num(p.buffer)+' Token')+stat('API 等值中位数',p.cost==null?'样本不足':money(p.cost,4),p.budget==null?'完整计价不足 3 项':'建议预留 '+money(p.budget,4))}</div>
 ${accounts.filter(a=>a.estimate!=null).map(a=>`<p>按本次同期的比例换算，下一次 ${windowName(a.minutes)}额度参考用量约 ${a.estimate} 个百分点。仅供规划，跨设备活动会影响结果。</p>`).join('')}
 ${cells.length?table(['历史单模型任务','推理强度','任务数','Token 中位数','75 分位','API 等值中位数'],cells,'peerRows'):''}
 <p>按相同标签优先，其次按相同项目。建议预留取第 75 百分位，价格仅含完整计价任务。分组比较仅含单一模型和强度的任务，难度差异会影响结果。</p>`
}

function anomaly(x){
 const cache=x.type==='cache',unit=cache?'%':' Token';
 return role[x.kind]+' · '+(cache?'缓存下降':'上下文增长')+'　'+(cache?x.before:num(x.before))+unit+' → '+(cache?x.after:num(x.after))+unit
}

export function billDialog(v,modal){
 const d=v.detail.data,x=d.bill,k=x.k;
 const values=stat('总 Token',num(x.total),num(x.n)+' 次调用 · '+span(x))+stat('缓存命中',pct(x.c,x.i),'缓存输入 '+num(x.c))+stat('推理 Token',num(x.q),'包含在 '+num(x.o)+' 输出中')+stat('API 等值',cash(x),x.missing?num(x.missing)+' 次未计价':'按各次调用生效价格');
 const all=k==='unassigned';
 const row=r=>`<tr><td>${time(r.t,true)}</td><td>${role[r.kind]} #${r.id}<small>${esc(modelLabel(v,r.model))} · ${esc(r.effort)}</small></td><td>${num(r.i)}</td><td>${pct(r.c,r.i)}</td><td>${num(r.o)}</td><td>${num(r.q)}</td><td>${num(r.total)}</td><td>${cash(r)}</td></tr>`;
 const total=x.total||1;
 const parts=[x.total-x.agents-x.approval,x.agents,x.approval];
 const distribution=parts.map((amount,i)=>`<i style="width:${100*amount/total}%"></i>`).join('');
 const errors=d.anomalies.map(a=>`<div class="taskIssue"><time>${time(a.t,true)}</time><span>${anomaly(a)}</span></div>`).join('');
 const models=d.modelCosts.map(m=>`<tr><td>${esc(modelLabel(v,m.model))}</td><td>${esc(m.effort||'未记录')}</td><td>${num(m.n)}</td><td>${num(m.total)}</td><td>${pct(m.c,m.i)}</td><td>${cash(m)}</td></tr>`);
 const peers=d.edges.map(e=>`<tr><td>${role[e.kind]} #${e.id}</td><td>${e.parent?'#'+e.parent:'—'}</td><td>${all&&e.link!==3?'缺少轮次':connection(e.kind,e.link)}</td><td>${num(e.total)}</td><td>${pct(e.total,x.total)}</td></tr>`);
 const canSplit=Object.values(v.cfg.taskNotes||{}).some(m=>m.into===k);
 const title=all?'未归属调用':'任务账单 · '+x.name;
 const scope=!!v.detail.params.fullScope;
 const body=`<div class="bill">
 <div id="snapshotNote" class="row wrap" hidden><small id="snapshotText">有新记录，账单和导出仍使用打开时的快照。</small>${act('taskReload','刷新账单','link')}</div>
 <div class="head"><small>${esc(x.projects>1?x.projects+' 个项目':x.projectName)} · ${time(x.start,true)} 至 ${time(x.end,true)} · ${scope?'全部历史':'当前筛选范围'}</small>
 <div class="row wrap">${!all&&!scope?act('taskAll','查看完整任务','link',k):''}${all||v.cfg.hideNames?'':act('taskEdit','命名与标签','link',k)}${canSplit?act('taskSplit','拆分','link',k):''}</div></div>
 ${x.tags.map(label).join('')}<div class="billStats">${values}</div>
 <div class="taskStack">${distribution}</div>
 <div class="head billLegend">${['主会话','子智能体','自动审批'].map((l,i)=>`<span>${l}　<b>${num(parts[i])}</b> · ${pct(parts[i],x.total)}</span>`).join('')}</div>
 <small>输入 ${num(x.i)} · 其中缓存写入 ${num(x.w)} · 输出 ${num(x.o)} · 时间按首末调用计算，可能包含休息时间。</small>
 ${taskTools(v,d)}
 ${all?'<p>未归属记录可能没有轮次标识，也可能是手动移入的调用。请逐个复核来源。</p>':`<section class="billQuota">${d.accounts.length?d.accounts.map(a=>`<b>${change(a)}</b>`).join(''):'没有可核对的同期额度变化。'}<small>额度为账号级快照，可能包含并发或其他设备的使用，无法直接归因于本任务。</small></section>`}
 ${!all?`<h3>异常与节省建议</h3><ul>${advice(d).map(t=>'<li>'+esc(t)+'</li>').join('')}</ul>
 ${errors?'<small>按时间显示前 12 个异常点</small>'+errors:''}
 <h3>同类任务与下次预算</h3>${budgetPanel(v,d.peers,d.accounts)}`:''}
 <h3>执行时间线</h3>
 <div id="taskTimeline">${table(['时间','来源 / 模型','输入','缓存命中','输出','其中推理','总 Token','API 等值'],d.items.map(row),'taskCalls')+pagination(x.n,d.page,30,'taskPage')}</div>
 <h3>主会话与子智能体</h3>${table(['会话','父会话','关联依据','总 Token','占比'],peers,'taskEdges')}
 <p>会话编号只在本张账单内有效。按时间推断要求整个子轮次只落在一个父轮次的调用跨度内。按用量最多显示 20 组关联。</p>
 <h3>模型与推理强度</h3>${table(['模型','推理强度','调用','总 Token','缓存命中','API 等值'],models,'taskModels')}<p>按总 Token 展示前 12 组。* 金额只包含已计价的调用。</p></div>`;
 return modal(title,body,act('detailPreview','预览 CSV')+act('exportDetail','调用 CSV')+act('taskReport',icon('export',16)+'导出分析报告','btn primary'),true)
}


function metadata(name,tags){
 return `<div class="taskFields"><label>任务名称<input id="taskName" maxlength="80" value="${esc(name||'')}" placeholder="留空使用默认名称"></label>
 <label>标签<input id="taskTags" maxlength="180" value="${esc((tags||[]).join('，'))}" placeholder="开发，测试，发布"></label>
 <small>使用逗号分隔，最多 8 个标签，每个不超过 20 字。名称与标签仅保存在本机设置和备份中。</small></div>`
}

export function editTask(v,a,k,modal){
 const notes=v.cfg.taskNotes||{};
 if(a==='taskMerge'){
  const keys=[...v.picked];
  const root=keys[0];
  return modal('合并 '+keys.length+' 个任务',`<p>把所选任务合并到第一项。合并对全部历史生效，原调用和其他任务的名称会保留，可以拆分。</p>
  <ul class="pickedList">${keys.map(t=>'<li>'+esc(v.cfg.hideNames?'任务 '+uid(t):v.pickNames[t])+'</li>').join('')}</ul>
  ${v.cfg.hideNames?'':metadata(notes[root]?.name,notes[root]?.tags)}`,act('close','取消')+act('taskCommit','确认合并','btn primary',root,'data-mode="merge"'))
 }
 if(a==='taskSplit')return modal('拆分已合并任务','<p>按原始用户轮次恢复排行。保留原来的名称与标签。由父子关系归集的调用仍在同一账单内。</p>',act('close','取消')+act('taskCommit','确认拆分','btn primary',k,'data-mode="split"'));
 return modal('命名与标签',metadata(notes[k]?.name,notes[k]?.tags),act('close','取消')+act('taskCommit','保存','btn primary',k,'data-mode="edit"'))
}

export function changeNotes(v,k,mode,name,tags){
 const notes=structuredClone(v.cfg.taskNotes||{});
 if(mode==='split'){
  for(const note of Object.values(notes))if(note.into===k)note.into='';
 }else{
  if(name!=null){
   const values=[...new Set(tags.split(/[,，]/).map(x=>x.trim()).filter(Boolean))];
   if(values.length>8||values.some(x=>x.length>20))throw Error('最多 8 个标签，每个不超过 20 个字。');
   notes[k]={name:name.trim(),tags:values,into:''}
  }
  if(mode==='merge'){
   const selected=v.picked;
   for(const note of Object.values(notes))if(selected.has(note.into))note.into=k;
   for(const t of selected)if(t!==k)notes[t]={...notes[t],into:k}
  }
 }
 for(const [t,n] of Object.entries(notes))if(!(n.tags?.length||n.name||n.into))delete notes[t];
 if(Object.keys(notes).length>2000)throw Error('当前最多保存 2,000 条任务设置。');
 return notes
}

export function reportText(v){
 const data=v.detail.data,x=data.bill,anon=v.cfg.anonymousExport||v.cfg.hideNames;
 const title=x.k==='unassigned'?'未归属调用':anon?'任务分析':x.name;
 const lines=['Codex Lens · '+title];
 const price=x=>unpriced(x)?'未计价':'$'+x.cost.toFixed(6)+(x.missing?'（仅已计价部分）':'');
 if(!anon)lines.push('项目 '+(x.projects>1?x.projects+' 个项目':x.projectName),'标签 '+(x.tags.join(' / ')||'无'),time(x.start,true)+' 至 '+time(x.end,true));
 lines.push(v.detail.params.fullScope?'范围为全部历史':'范围为打开账单时的筛选结果','', '用量账单',
 '调用 '+x.n+' 次　总 Token '+x.total,'输入 '+x.i+'　其中缓存命中 '+x.c+'　缓存写入 '+x.w+'　命中率 '+pct(x.c,x.i),
 '输出 '+x.o+'　其中推理 '+x.q,'API 等值 '+price(x)+'　未计价 '+x.missing+' 次',
 '主会话 '+(x.total-x.agents-x.approval)+'　子智能体 '+x.agents+'　自动审批 '+x.approval,
 '按时间推断关联 '+x.inferred+' Token，人工指定 '+x.manualN+' 次。');
 if(x.k!=='unassigned'){
  lines.push('','节省建议',...advice(data));
  lines.push('上下文增长 '+data.counts.context+' 次　缓存骤降 '+data.counts.cache+' 次');
  if(!anon){
   lines.push(...data.anomalies.map(r=>time(r.t,true)+' '+anomaly(r)));
   lines.push('','同期额度变化仅作参考，不能直接归因于本任务。',...data.accounts.map(change));
  }
  const p=data.peers;
  lines.push('','下次预算');
  if(p?.n>=3){
   lines.push('按同类任务第 75 分位至中位数参考，可能少用 '+p.savings.join('～')+' Token。工作量不同，不能保证节省。');
   lines.push('参考 '+p.n+' 个同'+p.basis+'历史任务，中位数 '+Math.round(p.tokens)+' Token，建议预留 '+p.buffer+' Token（第 75 百分位）。');
   if(p.budget!=null)lines.push('完整计价样本 '+p.priced+' 个，建议预留 $'+p.budget.toFixed(6)+' API 等值。');
   if(!anon)for(const z of p.breakdown)lines.push([z.model,z.effort,z.n+' 个任务','中位数 '+z.tokens+' Token',z.cost==null?'价格样本不足':price(z)].join('　'))
  }else lines.push('同类历史任务样本不足。');
 }
 if(!anon)lines.push('','模型与推理强度（按用量前 12 组）',...data.modelCosts.map(m=>[m.model,m.effort,m.n+' 次',m.total+' Token',price(m)].join('　')));
 lines.push('','API 等值按本机配置估算。实际消费以服务商记录为准。');
 if(anon)lines.push('已隐藏名称、标签、模型与详细时间。');
 return lines.join('\r\n')+'\r\n'
}

export function saveReport(v){
 const blob=new Blob(['\ufeff',reportText(v)],{type:'text/plain;charset=utf-8'});
 const href=URL.createObjectURL(blob),a=document.createElement('a');
 a.href=href;a.download='Codex-Lens-task.txt';a.click();
 setTimeout(()=>URL.revokeObjectURL(href),30000)
}
