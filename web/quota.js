import {evidence} from './evidence.js';
import {personal} from './personal.js';
import {accountLabel,day,DAY,HOUR} from './calc.js';
import {esc,icon,act,empty,select,segment,dot,ring,linePlot,table,time,duration,windowName,num,short} from './widgets.js';

const alias=(v,k)=>v.cfg.privateMode?("账号 "+Math.max(1,v.data.quotas.findIndex(q=>q.account===k)+1)):(!v.cfg.hideNames&&v.cfg.accountLabels?.[k||'anonymous'])||accountLabel(k);
const decimal=x=>x==null?'—':x.toFixed(2);
const key=(q,w)=>(q.account||'anonymous')+'/'+w.minutes;

function budget(q,w,cfg,now){
 const stamp=w.time??q.time;
 const valid=!w.invalid&&now<w.reset&&now>=stamp-120000;
 const fresh=valid&&now-stamp<=6*HOUR;
 const left=100-w.used,suggest=fresh?left/Math.max(1,(w.reset-now)/DAY):null;
 const spent=fresh&&day(now)===day(stamp)?w.today.spent:null;
 const custom=cfg.budgets[key(q,w)],limit=custom??suggest;
 const over=spent==null?null:spent-limit;
 const live=fresh&&w.end>now&&left>0;
 return {valid,fresh,left,suggest,spent,custom,limit,over,live}
}
function management(v){
 const q=v.quota;
 const options=Object.fromEntries([['','最近活跃账号'],...v.data.quotas.map(q=>[q.account||'anonymous',alias(v,q.account)])]);
 if(v.filters.account&&!(v.filters.account in options))options[v.filters.account]='所选账号无额度记录';
 const tools=`<div class="filterline"><div class="row wrap">${select('quotaAccount',options,v.filters.account,'额度账号')}<small>${q?`${esc(alias(v,q.account))} · ${esc(q.plan||'Codex')} · 最近更新 ${time(q.time,true)}`:'与账号筛选同步'}</small></div>${act('budget',icon('settings',16)+'预算与提醒')}</div>`;
 if(!q?.windows?.length)return tools+`<section class="card">${empty('没有可用的 Codex 额度快照')}<p>使用订阅账号完成一次会话后，若日志返回额度信息，这里会自动更新。</p></section>`;
 const w=q.windows.find(w=>String(w.minutes)===v.window)||q.windows.find(w=>w.minutes===10080)||q.windows[0];
 const {valid,fresh,left,suggest,spent,custom,limit,over,live}=budget(q,w,v.cfg,v.now);
 const switcher=segment('window',Object.fromEntries(q.windows.map(w=>[w.minutes,windowName(w.minutes)])),String(w.minutes));
 const estimate=w.invalid?'窗口时间异常':!valid?'等待重置后快照':!left?'额度已用完':!fresh?'快照超过 6 小时':!w.slope?'样本不足':!live?'预测已过期':w.end>=w.reset?'预计可用至重置':time(w.end)+' 耗尽';
 const state=!live?estimate:w.end<w.reset?'预计提前耗尽':over>0?'今日已超预算':'预计可用至重置';
 const low=left<=Math.max(0,...v.cfg.thresholds);
 const danger=valid&&(low||over>0||live&&w.end<w.reset);
 const partial=w.today.partial;
 const balance=over==null?'—':(partial&&over<=0?'最多剩余 ':over>0?(partial?'至少超出 ':'超出 '):'剩余 ')+decimal(Math.abs(over));
 const bound=t=>t>=w.reset?'重置后':time(t);
 const info=[
  ['每日预算'+(custom?' · 自定':' · 建议'),valid&&limit!=null?decimal(limit)+'%':'—',custom&&suggest!=null?'动态建议 '+decimal(suggest)+'%':'按剩余时间分配'],
  ['今日已用',spent!=null?(partial?'≥ ':'')+decimal(spent)+'%':'—',spent!=null?'从 '+time(w.today.from).slice(-5)+' 开始观测':'等待今日采样'],
  ['今日预算差额',balance,over!=null?'单位为百分点':'暂无对比'],
  ['按综合速度推算',estimate,live&&w.end<w.reset?'约可用 '+duration(w.end-v.now):'重置 '+time(w.reset)]
 ];
 const rates=[...w.recent,w.average,w.habit,w.slope];
 const max=Math.max(...rates,0.01);
 const paceNames=['近 1 小时','近 3 小时','近 24 小时','本周期均速','历史同期 · '+w.days+' 天','综合速度'];
 const speeds=rates.map((r,i)=>`<div><small>${paceNames[i]}</small><b>${decimal(r)}</b><div class="track"><i style="width:${(r||0)/max*100}%"></i></div></div>`).join('');
 const until=valid?'距重置 '+duration(w.reset-v.now):'旧快照已停用';
 const horizon=live&&w.bounds[0]<w.reset?bound(w.bounds[0])+' 至 '+bound(w.bounds[1]):live?'两种情景均可用至重置':'等待有效预测';
 const forecast=live?[1,3].filter(h=>(w.time??q.time)+h*HOUR<=w.reset).map(h=>`未来 ${h} 小时约用 ${decimal(Math.min(left,h*(h===1?w.short:w.three)))}%`).join('，'):'';
 return tools+`<section class="card quotaPanel">
 <div class="head"><div class="row wrap">${switcher}<span class="pill ${danger?'risk':''}">${state}</span></div><small>${icon('clock',14)} ${until} · 采样 ${time(w.time??q.time,true)}</small></div>
 <div class="quotaMain">${ring([valid?left:0,0,0,0,0,valid?w.used:0],valid?+left.toFixed(1)+'%':'—','额度剩余')}
 <div class="qmetrics">${info.map(([n,s,caption])=>`<div><small>${n}</small><strong>${s}</strong><small>${caption}</small></div>`).join('')}</div></div>
 <div class="head"><h2>消耗速度</h2><small>每小时消耗的百分点</small></div>
 <div class="paceGrid">${speeds}</div>
 <p class="muted">估计活跃 ${decimal(w.active)} 小时，休息或缺少记录 ${decimal(Math.max(0,w.elapsed-w.active))} 小时。${forecast?forecast+'。':''}</p></section>
 ${evidence(v,w,live)}
 ${personal(v,w,live,fresh)}
 <section class="card quotaPanel"><div class="head"><h2>本周期已用额度</h2><small>${dot(0)}实测　${dot(2)}综合预测</small></div>
 ${linePlot(w.series,w.reset-w.minutes*60000,w.reset,w.reset,w.used,live?w.end:0,live?w.curve:null)}
 <div class="head scenario"><span>快慢情景　<b>${horizon}</b></span><span>理论剩余　<b>${live&&w.tokens?'约 '+short(w.tokens)+' Token':'—'}</b></span></div>
 <details><summary>用量变动记录 · ${num(w.count)} 次采样</summary><div class="samples">${table(['采样时间','已用','剩余'],w.series.slice().reverse().map(([ts,u])=>`<tr><td>${time(ts,true)}</td><td>${u}%</td><td>${+(100-u).toFixed(2)}%</td></tr>`),'quotaRows')}</div></details>
 </section>
 <section class="card prose"><div class="head"><h2>近期周期对比</h2><small>同一账号、套餐和窗口</small></div>
 ${w.history.length?table(['重置时间','最后采样','末次已用','采样次数'],w.history.map(([r,u,t,n])=>`<tr><td>${time(r,true)}</td><td>${time(t,true)}</td><td>${u}%</td><td>${num(n)}</td></tr>`),'cycles'):'<p>还没有可对比的已结束周期。</p>'}
 <p>末次快照可能早于重置时间。相邻快照间隔不超过 15 分钟计为活跃，缺少记录的时段无法判断是否在使用其他设备。</p></section>
 <section class="card prose"><h2>预测口径</h2>
 <p>额度只跟随账号。${q.limited?'当前账号的密集采样已限制为最近 50,000 条。统计总量不受影响。':''}每天的建议值为剩余额度除以剩余天数，不足一天按一天。今日已用只计算本窗口内可观测的变化，缺少午夜基线时显示下限。多台设备、整数取整或用量回补会影响差额。</p>
 <p>至少 3 次采样、2 个百分点的变化，长窗口跨度至少 30 分钟，短窗口至少 10 分钟。按独立周期的历史误差选择模型，结合近期速度、周期均速、活动强度与同期进度。短周期按启动后的时段学习，长周期按本地小时学习，工作日和周末分别拟合。快慢情景仅供试算。快照超过 6 小时、重置或缺少样本时暂停外推。</p>
 <p>剩余 Token 依据同一账号的本机 GPT 主会话和子智能体 Token 与额度变化的比例估算，排除明确的 API、其他提供方和自动审批。不同模型与缓存比例会改变消耗。理论容量仅供参考。</p></section>`
}

function preferenceForm(v){
 const q=v.quota,c=v.cfg;
 const toggles=[['alerts','面板提醒'],['early','预计提前耗尽'],['notify','同时发送 Windows 通知']];
 return `<div class="quotaForm">
 ${q?`<h3>${esc(alias(v,q.account))} · 每日预算</h3><p>单位为额度百分点。留空时根据剩余时间自动分配。</p>
 <div class="dates">${q.windows.map(w=>`<label>${windowName(w.minutes)}窗口<input type="number" data-limit="${key(q,w)}" step="0.01" min="0.01" max="100" placeholder="自动" value="${c.budgets[key(q,w)]??''}"></label>`).join('')}</div>`:''}
 <h3>提醒规则 · 全部账号</h3>
 <div class="checks">${toggles.map(([k,s])=>`<label><input type="checkbox" id="${k}" ${c[k]?'checked':''}>${s}</label>`).join('')}</div>
 <label>剩余百分比阈值，逗号分隔，最多 12 项<input id="thresholds" type="text" value="${c.thresholds.join(', ')}" maxlength="100" placeholder="留空关闭阈值提醒"></label>
 <label>一小时内消耗达到多少个百分点提醒，填 0 关闭<input id="burst" type="number" min="0" max="100" step="any" required value="${c.burst}"></label>
 <div class="dates">${['静默开始','静默结束'].map((s,i)=>`<label>${s}<input type="time" required id="quiet${i}" value="${c.quiet[i]}"></label>`).join('')}</div>
 <p>起止相同则全天允许提醒。每个周期内同一规则只提醒一次。静默结束后只提醒仍有效的情况。程序运行时生效，系统通知可能受 Windows 设置限制。</p></div>`
}
function readPrefs(v,dlg){
 const field=id=>dlg.querySelector('#'+id);
 const t=field('thresholds'),thresholds=t.value.split(/[\s,，]+/).filter(Boolean).map(Number);
 t.setCustomValidity(thresholds.length<=12&&thresholds.every(x=>Number.isFinite(x)&&x>0&&x<=100)?'':'请填写 1 至 12 个大于 0 且不超过 100 的数字，或留空。');
 for(const el of dlg.querySelectorAll('input'))if(!el.reportValidity())return;
 const budgets={...v.cfg.budgets};
 for(const el of dlg.querySelectorAll('[data-limit]')){
  if(el.value)budgets[el.dataset.limit]=el.valueAsNumber;
  else delete budgets[el.dataset.limit]
 }
 return {budgets,thresholds,burst:field('burst').valueAsNumber,quiet:[field('quiet0').value,field('quiet1').value],
  ...Object.fromEntries(['alerts','early','notify'].map(k=>[k,field(k).checked]))}
}

export {budget,management,preferenceForm,readPrefs};
