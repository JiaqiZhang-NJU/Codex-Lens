import {$,act,esc,time,num,pct,money,role,table} from './widgets.js';
import {modelLabel} from './discretion.js';
import {day} from './calc.js';

const confidence={direct:'轮次明确',review:'建议复核',manual:'已人工指定',unassigned:'待归属'};
export const badge=x=>`<span class="pill ${x.confidence==='review'?'risk':''}">${confidence[x.confidence]}</span>`;
const reason=s=>s.link===3?'手动指定':s.missingTurn?'缺少轮次':s.link===2?'按时间推断':s.link===1?'父子轮次一致':s.kind==='main'?'主会话':'父轮次未确认';
const percent=(n,d)=>d?pct(n,d):'—';

export function taskTools(v,d){
 const x=d.bill;
 const gap=d.peers?.savings;
 const estimate=gap?`<p class="budgetNote">同${d.peers.basis}的 ${d.peers.n} 个更早任务中，若用量回到第 75 分位至中位数，预计可少用 <b>${num(gap[0])}～${num(gap[1])} Token</b>。工作量和质量要求可能不同，不能视为承诺。</p>`:'';
 const bars=new Map(d.trend.map(a=>[a.slot,a]));
 const max=Math.max(1,...d.trend.map(p=>p.total));
 const trend=Array.from({length:Math.max(1,...d.trend.map(p=>p.slot+1))},(_,i)=>{
   const p=bars.get(i),from=x.start+i*d.bucket;
   const desc=time(from,true)+' 至 '+time(Math.min(x.end,from+d.bucket-1),true)+' · '+num(p?.total||0)+' Token · '+(p?.n||0)+' 次调用';
   return `<div title="${desc}" aria-label="${desc}" role="img" tabindex="0"><i style="height:${p?Math.max(2,p.total/max*100):0}%"></i></div>`
 }).join('');
 const per=d.modelCosts.map(m=>`<tr><td>${esc(modelLabel(v,m.model))}</td><td>${esc(m.effort||'未记录')}</td><td>${num(m.total)}</td><td>${percent(m.total-m.unknown,m.total)}</td><td>${m.total>m.unknown?money(m.cost*1e6/(m.total-m.unknown),4):'未计价'}</td></tr>`);
 return `<section class="sourceAudit"><div class="head"><div class="row wrap">${badge(x)}<small>时间推断 ${num(x.inferredN)} 次 · 人工 ${num(x.manualN)} 次 · 待确认 ${num(x.uncertainN)} 次</small></div>
 <div class="row wrap">${act('attribution','复核归属')}${x.k==='unassigned'?'':act('taskBudget',Object.hasOwn(v.cfg.spending.task,x.k)?'调整任务预算':'设任务预算','btn',x.k)}</div></div>
 <small>当前调用的计价覆盖率 ${percent(x.n-x.missing,x.n)} · Token 覆盖率 ${percent(x.total-x.unknown,x.total)}</small>
 <h3>任务消耗趋势</h3><div class="runTrend">${trend}</div><div class="head"><small>${time(x.start,true)}</small><small>每格约 ${+(d.bucket/60000).toFixed(1)} 分钟</small><small>${time(x.end,true)}</small></div>
 <details><summary>比较单位成本</summary>${table(['模型','推理强度','总 Token','计价 Token 占比','每百万已计价 Token 等值'],per,'unitPrices')}<p>按任务内实际输入、缓存和输出构成计算，最多 12 组。不同任务组合会影响单位成本。</p></details>
 ${estimate}</section>`
}

function assignmentRows(d,filter=''){
 const rows=d.sources.map((s,i)=>[s,i,reason(s)]).filter(([s,i,r])=>!filter||(role[s.kind]+' #'+s.id+' '+r+' '+time(s.start,true)).includes(filter)).map(([s,i,r])=>`<tr><td>${role[s.kind]} #${s.id}</td><td>${time(s.start,true)}</td><td>${r}</td><td>${num(s.n)}</td><td>${num(s.total)}</td><td>${act('reassign','调整','link',i)}</td></tr>`);
 return table(['来源','首条调用','依据','调用','Token',''],rows,'sourceTurns')
}

const kindName=k=>k==='project'?'项目':'任务';
function limitButton(r){return act(r.kind==='task'?'taskBudget':'projectBudget','编辑','link',r.key)}
export function spending(v){
 const rows=v.report.limits;
 const items=rows.map(x=>{
   const texts=['tokens','usd'].filter(k=>x.limits[k]).map(k=>{
     const amount=y=>k==='tokens'?num(y)+' Token':money(y,4);
     const used=Math.min(1,x[k]/x.limits[k]);
     return `<div class="limitPart">${amount(x[k])} / ${amount(x.limits[k])}<div class="meter"><b style="width:${used*100}%"></b></div></div>`
   }).join('');
   return `<div class="limitItem"><div><b>${esc(x.title)}</b><small>${kindName(x.kind)} · ${x.kind==='project'?'本月':'完整历史'}${x.found?'':' · 暂无记录'}${x.missing?' · '+x.missing+' 次未计价':''}</small></div><div>${texts}</div><div class="row wrap"><span class="pill ${x.exceeded.length?'risk':''}">${x.exceeded.length?'已达预算':'未达预算'}</span>${limitButton(x)}</div></div>`
 });
 return `<section class="card prose"><div class="head"><h2>项目与任务预算</h2>${act('budget','通知设置')}</div>
 ${items.join('')||'<p>在项目分析的每一行或单个任务账单中设置 Token 或 API 等值上限。</p>'}
 <p>预算不跟随筛选。项目从本月一日累计，任务统计整个任务。提醒${v.cfg.alerts?'已启用，遵守静默时段':'已关闭'}。未计价调用只参与 Token 上限。</p></section>`
}

export function priceCoverage(v){
 const x=v.summary,items=v.report.unpriced;
 const rows=items.map((m,i)=>`<tr><td>${act('model',esc(modelLabel(v,m.key)),'link',m.key)}</td><td>${num(m.n)}</td><td>${num(m.total)}</td><td>${time(m.start)}</td><td>${act('fillPrice','补录单价','btn',i)}</td></tr>`);
 return `<section class="card prose"><div class="head"><h2>未计价模型 · ${num(items.length)}</h2>${act('pricing','编辑单价','btn')}</div>
 <p>按调用计价 ${percent(x.n-x.missing,x.n)}，按 Token 计价 ${percent(x.total-x.unknown,x.total)}。金额只累计已知部分。</p>
 ${rows.length?table(['模型','未计价调用','未计价 Token','最早缺价',''],rows,'missingRates'):'<p>当前区间没有未计价的调用。</p>'}</section>`
}

export const controlActions=new Set('titleTasks attribution reassign confirmAssign projectBudget taskBudget setLimit deleteLimit fillPrice'.split(' '));

export async function controlAction(a,x,ctx){
 const {v,open,request,save,toast,modal,bookAction}=ctx, d=v.detail?.data, cfg=v.cfg;
 const cancel=act('close','取消');
 if(a==='titleTasks')return cfg.hideNames?toast('请先解除隐藏名称'):save({titleTasks:!cfg.titleTasks});
 if(a==='attribution'){
    open(modal('复核任务归属',`<p>优先显示依靠时间推断的关联。同一来源的同一轮次可以重新指定任务。原始日志不变。</p>
    <input id="filterSource" type="search" placeholder="按来源编号、时间或依据筛选" aria-label="筛选归属">
    <div id="sourceTurns">${assignmentRows(d)}</div>`,act('close','关闭'),true));
    $('#filterSource').oninput=e=>$('#sourceTurns').innerHTML=assignmentRows(d,e.target.value.trim());
    return
 }
 if(a==='reassign'){
    const src=d.sources[+x];
    const {full}=await request('query',{route:'destinations'});
    if(!v.detail||!document.querySelector('dialog[open]'))return;
    const current=cfg.assignments[src.key]||'';
    const choices=full.choices.filter(r=>r.k!==d.bill.k||r.k===current);
    const fixed=[['','恢复自动归属'],['own','作为独立任务'],['unassigned','移至未归属调用']];
    const list=term=>[...fixed,...choices.filter(r=>!term||(r.name+' '+time(r.start,true)).toLowerCase().includes(term.toLowerCase())).map(r=>[r.k,r.name+' · '+time(r.start)+' · '+r.n+' 次'])].map(([k,label])=>`<option value="${esc(k)}" ${current===k?'selected':''}>${esc(label)}</option>`).join('');
    open(modal('调整归属',`<section class="book"><p>${role[src.kind]} #${src.id} · ${reason(src)} · 当前可见 ${num(src.n)} 次调用</p>
    <p>${src.missingTurn?'此会话中所有缺少轮次标识的调用':'此会话里同一轮次的全部调用'}会一起调整，包含日期或模型筛选以外的记录。可在新账单中恢复自动归属。</p>
    <div class="bookFields"><label>查找目标<input type="search" id="findTask" placeholder="任务名称或时间"></label><label>归属方式或目标任务<select id="destination">${list('')}</select></label></div></section>`,act('attribution','返回')+act('confirmAssign','确认调整','btn primary',x),true));
    $('#findTask').oninput=e=>{$('#destination').innerHTML=list(e.target.value.trim())};
    return
 }
 if(a==='confirmAssign'){
    const src=d.sources[+x],target=$('#destination').value;
    const assignments={...cfg.assignments};
    if(target)assignments[src.key]=target;else delete assignments[src.key];
    v.picked=new Set();v.search='';v.page=1;
    return save({assignments})
 }
 if(a==='fillPrice'){
    if(cfg.privateMode)return toast('请先关闭统一隐私模式，再编辑价格');
    const item=v.report.unpriced[+x];
    await bookAction('calendar',item.key,ctx);
    const effective=$('#effective');
    if(effective)effective.value=day(item.start);
    return
 }
 if(a==='taskBudget'||a==='projectBudget'){
    const kind=a==='projectBudget'?'project':'task';
    const rule=Object.hasOwn(cfg.spending[kind],x)?cfg.spending[kind][x]:null;
    const found=v.report.limits?.find(r=>r.kind===kind&&r.key===x);
    const title=found?.title||(kind==='project'?v.labels.get(x):d?.bill.name)||kindName(kind);
    const form=`<section class="book" id="limitForm" data-kind="${kind}"><p>${esc(title)} · ${kind==='project'?'每自然月重新累计':'按完整任务累计'}，不受日期筛选影响。两项可任选其一。</p>
    <div class="bookFields"><label>Token 上限<input id="maxTokens" type="number" step="1" min="1" max="9000000000000000" value="${rule?.tokens||''}"></label>
    <label>API 等值上限（USD）<input id="maxCost" type="number" step="any" min="0.00000001" max="1000000000" value="${rule?.usd||''}"></label></div>
    <p>达到上限后在费用分析中标记，通知遵守提醒开关及静默时段。未计价部分不产生费用提醒。不限制 Codex 运行。</p></section>`;
    return open(modal(kindName(kind)+'预算',form,(rule?act('deleteLimit','移除预算','btn warn',x):'')+cancel+act('setLimit','保存预算','btn primary',x)))
 }
 if(a==='setLimit'||a==='deleteLimit'){
    const kind=$('#limitForm').dataset.kind;
    const spending={...cfg.spending,[kind]:{...cfg.spending[kind]}};
    if(a==='deleteLimit')delete spending[kind][x];
    else{
      for(const el of document.querySelectorAll('#limitForm input'))if(!el.reportValidity())return;
      const tokens=Number($('#maxTokens').value),usd=Number($('#maxCost').value);
      if(!tokens&&!usd)return toast('请至少设置一个上限');
      Object.defineProperty(spending[kind],x,{value:{tokens,usd},enumerable:true,configurable:true})
    }
    return save({spending})
 }
}
