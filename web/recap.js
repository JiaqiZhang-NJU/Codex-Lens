import {add,day,pad} from './calc.js';
import {act,esc,icon,num,pct,short,money,segment,table} from './widgets.js';
import {saveRecap,periods,heading,tone} from './share.js';

const hourlyLabel=h=>pad(h)+':00–'+pad(h+1)+':00';
const shifted=(s,n)=>day(add(new Date(s+'T12:00:00'),n));
const value=x=>x.n&&x.n===x.missing?'未计价':money(x.cost)+(x.missing?' *':'');
const counted=x=>x.total?pct(x.total-x.unknown,x.total):'—';

function recent(v){
 const labels={day:'昨日',week:'上周',month:'上月',year:'去年'};
 return v.data.recaps.map(x=>{
  const detail=`截至 ${x.anchor} · ${num(x.n)} 次调用 · ${num(x.active)} 天活跃 · ${num(x.total)} Token · 缓存命中 ${num(x.cached)} · 输出 ${num(x.output)}`;
  return act('digestRecent',`${labels[x.period]} <b>${short(x.total,1)}</b>`,'link',x.period,`aria-label="${labels[x.period]}报告，${detail}" title="${detail}"`)
 }).join('')
}

function tools(v,r){
 const today=day(v.now),anchor=v.reportAnchor||today,disabled=r.summary.n?'':'disabled';
 const step=(k,h,label,b)=>act('digestMove',icon(h,16),'icon',k,`title="${label}" aria-label="${label}" ${b?'disabled':''}`);
 return `<section class="card recapTools"><div class="head">
 <div class="row wrap">${segment('digestPeriod',periods,r.period)}
 <div class="row">${step('-1','left','上一期',r.start<='2000-01-01')}<input id="digestDate" type="date" min="2000-01-01" max="${today}" value="${anchor}" aria-label="报告所在日期">${step('1','right','下一期',r.end>=today)}</div>
 ${act('digestMove','本期','link','0',anchor===today?'disabled':'')}</div>
 <div class="row wrap">${act('digestSave',icon('export',15)+'匿名 HTML','btn','html',disabled)}
 ${act('digestSave',icon('export',15)+'匿名 PDF','btn primary','pdf',disabled)}</div>
 </div><div class="recapRecent"><span>上期报告 · Token</span>${recent(v)}</div>
 <small>按本地日历自动汇总全部来源，周一为一周起点。导出隐藏名称、路径和自定义模型，保留日期与用量。</small></section>`
}

function calendar(r,selected){
 const year=r.period==='year',first=r.days[0].weekday;
 const n=Math.ceil((r.days.length+first)/7);
 const lead=year?first:r.period==='month'?first:0;
 const labels=year?Array.from({length:12},(_,i)=>{
   const index=r.days.findIndex(s=>+s.date.slice(5,7)===i+1);
   return `<span style="grid-column:${Math.floor((first+index)/7)+1}">${i+1}月</span>`
 }).join(''):Array.from('一二三四五六日',x=>`<span>周${x}</span>`).join('');
 const cells=r.days.map((x,i)=>{
  const title=x.date+' · '+(x.future?'待统计':num(x.total)+' Token · '+num(x.n)+' 次调用');
  const style=i?'':`style="grid-${year?'row':'column'}:${lead+1}"`;
  const cls='heatCell shade'+tone(x.total,r.peakTokens)+(x.future?' future':'');
  return act('digestPick',year?'':`<b>${+x.date.slice(8)}</b><span>${x.future?'':short(x.total,1)}</span>`,cls,x.date,`${style} title="${title}" aria-label="${title}" aria-pressed="${x===selected}" ${x.future?'disabled':''}`)
 }).join('');
 const key=`<div class="heatKey">少${[0,1,2,3,4].map(i=>`<i class="shade${i}"></i>`).join('')}多</div>`;
 return `<div class="head"><h3>每日用量<small>点击日期查看时段</small></h3>${key}</div>
 <div class="heatScroll tablebox" id="calendarScroll"><div class="heatGrid ${year?'wholeYear':'oneMonth'}" style="--weeks:${n}">
 <div class="calLabels">${labels}</div>${year?'<div class="calDays"><span>一</span><span>三</span><span>五</span><span>日</span></div>':''}
 <div class="heatDays">${cells}</div></div></div>`
}

function hours(r,pick){
 const points=pick?.hours||r.hours,peak=Math.max(...points);
 const bars=points.map((x,i)=>{
  const label=hourlyLabel(i)+' · '+num(x)+' Token';
  return `<button class="hourBin" title="${label}" aria-label="${label}" data-value="${i}" data-act="digestHour"><i style="height:${x?Math.max(2,100*x/peak):0}%" class="${peak===x?'hourTop':''}"></i><span>${i%3?'':pad(i)}</span></button>`
 }).join('');
 return `<div class="head"><h3>${pick?pick.date+' 活跃时段':'活跃时段'}<small>${pick?num(pick.total)+' Token · '+num(pick.n)+' 次调用':'按小时累计'}</small></h3>
 <div class="row wrap"><small id="hourReadout" aria-live="polite">${peak?'高峰 '+hourlyLabel(points.indexOf(peak))+' · '+num(peak)+' Token':'当天没有用量'}</small>
 ${pick&&r.period!=='day'?act('digestPick','查看全期','link',''):''}</div></div>
 <div class="hourBins">${bars}</div>`
}

function rankings(r){
 const ranks=(rows,kind)=>rows.map((x,i)=>`<div class="anonRank"><span>${kind} ${pad(i+1)}</span><div class="meter"><b style="width:${100*x.total/(rows[0].total||1)}%"></b></div><b>${num(x.total)}</b><small>${esc(value(x))}</small></div>`).join('');
 const rows=r.models.map(m=>`<tr><td>${esc(m.model)}</td><td>${num(m.n)}</td><td>${num(m.total)}</td><td>${pct(m.total,r.summary.total)}</td><td>${counted(m)}</td><td>${esc(value(m))}</td></tr>`);
 return `<div class="recapRanks"><section class="card"><div class="head"><h2>项目用量</h2><small>前 5 项 · Token / API 等值</small></div>
 ${ranks(r.projectRanks,'项目')}</section>
 <section class="card"><div class="head"><h2>任务用量</h2><small>已归集 ${num(r.taskCount)} 项 · ${pct(r.assigned,r.summary.total)} Token</small></div>
 ${ranks(r.leaders,'任务')||'<p>暂无可归集的调用。</p>'}
 <small>其中按时间推断 ${num(r.inferred)} Token · 人工指定 ${num(r.manual)} 次调用</small></section></div>
 <section class="card"><div class="head"><h2>模型成本</h2><small>自定义模型合并显示</small></div>
 ${table(['模型','调用','Token','用量占比','Token 计价率','API 等值'],rows,'digestModels')}
 <small>金额按已知费率估算。星号表示含未计价调用。匿名编号按本期用量排序，跨期可能对应不同项目或任务。</small></section>`
}

export function recap(v){
 const r=v.report,x=r.summary;
 const selected=r.days.find(d=>d.date===v.digestDay);
 const stat=(name,amount,desc)=>`<div><small>${name}</small><strong>${esc(amount)}</strong><span>${esc(desc)}</span></div>`;
 const hero=`<section class="card recapMain"><div class="head"><h2>${heading(r)}</h2><small>${r.start} 至 ${r.through} · 本地时间</small></div>
 <div class="recapStats">${stat('总 Token',num(x.total),num(x.n)+' 次调用')}
 ${stat('活跃天数',r.active+' 天',r.peakTokens?'用量最高 '+r.peakDay:'区间内暂无记录')}
 ${stat('最长连续使用',r.best+' 天','截至期末连续 '+r.streak+' 天')}
 ${stat('API 等值估算',value(x),'Token 计价覆盖 '+counted(x))}</div></section>`;
 if(!x.n)return tools(v,r)+hero+'<section class="card"><h2>这段时间没有用量</h2><p>可切换到上一期或选择其他日期。</p></section>';
 return tools(v,r)+hero+`<section class="card recapChart">${r.period==='day'?'':calendar(r,selected)}
 ${hours(r,selected)}<div class="recapTotals"><span>输入 ${num(x.i)}</span><span>其中缓存命中 ${num(x.c)}</span><span>输出 ${num(x.o)}</span><span>其中推理 ${num(x.q)}</span><span>未计价 ${num(x.missing)} 次</span></div></section>`+rankings(r)
}

export function recapAction(a,x,{v,render,paint,toast}){
 if(v.route!=='digest')return;
 const r=v.report;
 if(a==='digestSave'){
  saveRecap(r,x);toast('已生成匿名 '+x.toUpperCase()+' 报告');return
 }
 if(a==='digestHour'){
  const btn=document.querySelector('.hourBin[data-value="'+x+'"]');
  document.querySelector('#hourReadout').textContent=btn.title;return
 }
 if(a==='digestPick'){v.digestDay=x===v.digestDay?'':x;paint();return}
 if(a==='digestRecent'){
   v.reportPeriod=x;v.reportAnchor=v.data.recaps.find(item=>item.period===x).anchor
 }
 if(a==='digestPeriod')v.reportPeriod=x;
 if(a==='digestMove')v.reportAnchor=x==='0'?'':x==='1'?shifted(r.end,1):shifted(r.start,-1);
 v.digestDay='';return render()
}
