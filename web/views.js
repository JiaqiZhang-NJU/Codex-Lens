import {day,span,within,group,compare,sum,buckets,DAY,HOUR,floor} from './calc.js';
import {colors,esc,icon,act,ib,dot,empty,segment,select,spark,ring,label,metrics,parts,bars,linePlot,table,pagination,role,tierName,time,duration,windowName,money,num,pct,short} from './widgets.js';

const names={overview:'用量概览',reports:'用量报表',projects:'项目分析',models:'模型分析',sessions:'会话明细',quota:'额度预测',costs:'费用分析',settings:'数据与设置'};
const ranges={today:'今天',yesterday:'昨天',week:'本周',month:'本月','7':'近 7 天','14':'近 14 天','30':'近 30 天','90':'近 90 天',all:'全部历史',custom:'自定义'};
const blankFilters=()=>({project:'',model:'',effort:'',kind:'',tier:'',provider:''});
const initial=()=>({route:'overview',preset:'14',custom:[],filters:blankFilters(),metric:'token',unit:'day',page:1,search:'',sort:'total',tab:'project',group:'model',exclude:[],sessionMode:'root',selected:'',dialogPage:1,mode:'active'});
function human(x){return x.replace(/^gpt-/i,'GPT-').replace(/-(astra|luna|terra|sol)$/i,(_,v)=>' '+v[0].toUpperCase()+v.slice(1)).replace('codex-auto-review','自动审批').replace('deepseek-v4-flash','DeepSeek V4 Flash')}
function build(v){
 const {all,filters,preset,custom,now}=v;
 const [a,b]=span(preset,now,all[0]?.t,custom);
 const f=Object.entries(filters).filter(([k,x])=>x);
 v.base=f.length?all.filter(c=>f.every(([k,x])=>c[k]===x)):all;
 v.current=within(v.base,a,b);
 v.a=a;v.b=b;v.summary=sum(v.current);
 if(v.unit==='hour'&&b-a>32*DAY)v.unit='day';
 v.bins=buckets(v.current,a,b,v.unit);
 v.modelGroups=group(v.current,'model');
}
function projectName(v,key){
 return v.cfg.hideNames?'项目 '+(v.privateIDs.get(key)||'—'):v.labels.get(key)||key
}
function sessionName(v,id){
 const s=v.byID.get(id);
 if(!s)return '会话 '+id.slice(-8);
 if(!v.cfg.hideNames&&s.title)return s.title;
 if(!v.cfg.hideNames&&s.kind==='main'&&s.path)return s.path.split('/').at(-1)+' · '+id.slice(-6);
 return role[s.kind]+' · '+id.slice(-8)
}
function header(v){
 const k=v.route;
 const active=k==='overview'?'overview':k;
 const link=r=>`<a class="navitem ${active===r?'on':''}" href="#${r}" ${active===r?'aria-current="page"':''}>${icon(r,19)}${names[r]}</a>`;
 const nav=`<div class="navgroup">数据分析</div>${['overview','reports','projects','models','sessions'].map(link).join('')}<div class="navgroup">订阅与费用</div>${['quota','costs'].map(link).join('')}`;
 const foot=`${link('settings')}<div class="footnote">${icon('monitor',17)}<div>本地运行<small>仅此设备可访问</small></div></div>`;
 const actions=`${ib('theme',v.cfg.theme==='dark'?'sun':'moon',v.cfg.theme==='dark'?'浅色模式':'深色模式')}${ib('refresh','refresh','立即扫描')}${k==='settings'||k==='quota'?'':act('export',icon('export',16)+'导出明细','btn primary','',v.current.length?'':'disabled')}`;
 return {nav,foot,actions}
}
function formatCost(x){
 return x.missing===x.n&&x.n?'未计价':money(x.cost)+(x.missing?' *':'')
}
function compareCards(v){
 const list=['day','week','month'],txt=['今日','本周','本月'],prev=['较昨日','较上周','较上月'];
 const pieces=list.map((unit,i)=>{
  const {x,y,points,pct:delta}=compare(v.base,v.now,unit);
  const trend=delta===null?'<small>上期无记录</small>':`<span class="${delta>0?'rise':delta<0?'fall':''}">${delta>0?'↑':delta<0?'↓':''} ${Math.abs(delta).toFixed(1)}%</span> <small>${prev[i]}</small>`;
  return act('period',`<div class="kicker"><span class="tileicon">${icon(['activity','chart','calendar'][i],16)}</span>${txt[i]} Token</div><div class="big">${num(x.total)}</div><div class="change">${trend}</div>${spark(points,'sp'+i,colors[[0,1,3][i]])}`,'card kpi k'+i,['today','week','month'][i],`data-tip="period" data-text="${txt[i]} ${num(x.total)} Token · 上期同期 ${num(y.total)} Token | ${num(x.n)} 条调用记录 · 点击查看该时段"`)
 });
 const q=v.data.quota,w=q?.windows?.find(w=>w.minutes===10080)||q?.windows?.[0];
 const live=w&&w.reset>v.now;
 const r=live?+(100-w.used).toFixed(2):0;
 const when=live?`<small>${time(w.reset)} 重置</small>`:`<small>${w?'等待新的用量快照':'日志暂无额度快照'}</small>`;
 pieces.push(act('goto',`<div class="kicker"><span class="tileicon">${icon('quota',16)}</span>${w?windowName(w.minutes)+'额度剩余':'剩余额度'}${icon('right',14)}</div><div class="big">${live?r+'%':'—'}</div><div class="change">${when}</div><div class="gauge"><svg viewBox="0 0 60 60" fill="none" stroke-width="6"><circle cx="30" cy="30" r="25" stroke="var(--track)"/><circle cx="30" cy="30" r="25" stroke="var(--orange)" stroke-linecap="round" pathLength="100" stroke-dasharray="${r} 100" transform="rotate(-90 30 30)" opacity="${r?1:0}"/></svg></div>`,'card kpi k3','quota',`title="账号级快照，独立于筛选 · ${time(q?.time,true)}"`));
 return `<div class="cards">${pieces.join('')}</div>`
}
function filters(v){
 const active=Object.values(v.filters).filter(Boolean).length;
 const labels={project:'项目',model:'模型',kind:'来源',tier:'档位',effort:'推理强度',provider:'提供方'};
 const chips=Object.entries(v.filters).filter(([,x])=>x).map(([k,x])=>act('clear',esc(k==='project'?projectName(v,x):k==='kind'?role[x]:k==='tier'?tierName[x]||x:k==='model'?human(x):x)+icon('close',13),'chip',k,`aria-label="移除${labels[k]}筛选"`)).join('');
 const period=`${icon('calendar',16)}<span>${ranges[v.preset]}</span><i></i>${day(v.a)} <em>至</em> ${day(v.b-1)} ${icon('down',15)}`;
 return `<div class="filterline"><div class="row wrap">${act('range',period,'btn date')}${act('filter',icon('filter',16)+'筛选'+(active?' ('+active+')':''),active?'btn chosen':'btn')}${chips}${active?act('clear','重置','link','all'):''}</div><small class="timezone">${icon('clock',14)} ${esc(Intl.DateTimeFormat().resolvedOptions().timeZone)} · 本地时间</small></div>`
}
function summary(v){
 const x=v.summary;
 const cells=[['总 Token',num(x.total)],['缓存命中率',pct(x.c,x.i)],['调用记录',num(x.n)],['涉及会话',num(x.ids.size)],['API 等值估算',formatCost(x)]];
 return `<div class="card statline">${cells.map(([k,val])=>`<div><small>${k}</small><strong>${val}</strong></div>`).join('')}</div>`
}
function trend(v){
 const x=v.summary;
 const headline={token:num(x.total),cost:formatCost(x),count:num(x.n),output:num(x.o),hit:pct(x.c,x.i)}[v.metric];
 const leg=metrics[v.metric].map((k,i)=>metrics[v.metric].length>1?act('legend',dot(i)+k,v.exclude.includes(i)?'off':'',i,`aria-pressed="${!v.exclude.includes(i)}"`):'<span>'+dot(i)+k+'</span>').join('');
 const info={token:'未命中输入含缓存写入，输出含推理。点击图例可单独隐藏大项，点击柱形查看该时段的调用。',cost:'按已知单价估算，未定价调用不计入金额。',count:'每条去重后的用量记录计一次，可能与服务端请求数有差异。',output:'推理是输出的一部分，其余输出包括工具参数和文本。',hit:'命中率为缓存命中输入占全部输入的比例。'}[v.metric];
 const foot=[['输入',x.i],['其中命中',x.c],['输出',x.o],['其中推理',x.q],['命中率',pct(x.c,x.i)]];
 return `<section class="card chart">
 <div class="head"><h2>用量趋势 <span class="help" tabindex="0" data-tip="note" data-text="${info}">${icon('info',15)}</span></h2><div class="row wrap">${select('metric',{token:'Token 用量',count:'调用次数',output:'输出构成',hit:'缓存命中率',cost:'API 等值'},v.metric,'趋势指标')}${segment('unit',v.b-v.a>32*DAY?{day:'天',month:'月'}:{hour:'时',day:'天',month:'月'},v.unit)}</div></div>
 <div class="plothead"><div class="legend">${leg}</div><small>${v.metric==='hit'?'区间':'合计'} <b>${headline}</b></small></div>
 ${bars(v.bins,v.unit,v.metric,v.exclude)}
 ${v.route==='overview'&&x.n?`<div class="chartfoot">${foot.map(([name,val])=>`<div title="${name} ${typeof val==='number'?num(val):val}"><small>${name}</small><b>${typeof val==='number'?short(val):val}</b></div>`).join('')}</div>`:''}
 </section>`
}
function distribution(v){
 const total=v.summary.total,top=v.modelGroups.slice(0,3),rest=total-top.reduce((n,x)=>n+x.total,0);
 if(rest)top.push({key:'其他模型',total:rest,rest:true});
 const list=top.map((x,i)=>act(x.rest?'goto':'model',`${dot(i)}<span>${esc(human(x.key))}</span><b>${short(x.total)}</b><small>${pct(x.total,total)}</small>`,'share',x.rest?'models':x.key,`title="${esc(x.key)} · ${num(x.total)} Token"`)).join('');
 return `<section class="card distribution"><div class="head"><h2>模型分布</h2><a class="link" href="#models">全部模型 ${icon('right',14)}</a></div>${total?`<div class="donut">${ring(top.map(x=>x.total),short(total),'总 Token')}</div><div class="shares">${list}</div>`:empty()}</section>`
}
function bucketName(v,key,k){
 if(key==='project')return projectName(v,k);
 if(key==='model')return human(k);
 if(key==='kind')return role[k];
 if(key==='id'||key==='root')return sessionName(v,k);
 if(key==='tier')return Object.hasOwn(tierName,k)?tierName[k]:k;
 return k
}
function matches(v,k,x){
 const term=v.search.trim().toLowerCase();
 if(!term)return true;
 let listing=bucketName(v,k,x.key)+' '+[...x.models].join(' ');
 if(!v.cfg.hideNames)listing+=' '+x.key+' '+x.first.path;
 return listing.toLowerCase().includes(term)
}
function exportItems(v){
 if(!v.search.trim()||!['projects','sessions','models'].includes(v.route))return v.current;
 const key=v.route==='projects'?'project':v.route==='sessions'?v.sessionMode:v.group;
 const match=new Set(group(v.current,key).filter(x=>matches(v,key,x)).map(x=>x.key));
 return v.current.filter(c=>match.has(c[key]))
}
const reportHeads=['时段','总 Token','输入','缓存命中','缓存写入','未命中输入','输出','其中推理','命中率','调用记录','会话数','API 等值 USD','未计价记录'];
function reportRows(v){
 return v.bins.map(x=>[label(x.key,v.unit,true),x.total,x.i,x.c,x.w,x.i-x.c,x.o,x.q,pct(x.c,x.i),x.n,x.ids.size,x.n===x.missing?'':x.cost.toFixed(6),x.missing]).reverse()
}
function reports(v){
 const units=v.b-v.a>32*DAY?{day:'按天',month:'按月'}:{hour:'按小时',day:'按天',month:'按月'};
 const per=20,page=Math.min(Math.max(1,Math.ceil(v.bins.length/per)),v.page);
 const body=v.bins.slice().reverse().slice((page-1)*per,page*per).map((x,i)=>{
  const index=v.bins.length-(page-1)*per-i-1;
  return `<tr><td>${act('bin',label(x.key,v.unit,true),'link',index,x.n?'':'disabled')}</td><td><b>${num(x.total)}</b></td><td>${num(x.i)}</td><td>${num(x.c)}</td><td>${num(x.i-x.c)}</td><td>${num(x.o)}</td><td>${num(x.q)}</td><td>${pct(x.c,x.i)}</td><td>${num(x.n)}</td><td>${formatCost(x)}</td></tr>`
 });
 return `<section class="card rankbox"><div class="head">${segment('unit',units,v.unit)}${act('exportReport',icon('export',15)+'导出汇总','btn')}</div>
 ${table(['时段','总 Token','输入','缓存命中','未命中输入','输出','其中推理','命中率','调用记录','API 等值'],body,'details')}${pagination(v.bins.length,page,per)}
 <small class="note">点击时段查看调用。按本机时间统计，空白时段按 0 显示。* 只包含已计价的记录。</small></section>`
}
function browse(v,key,compact=false){
 const summary=v.summary;
 const isSess=['id','root'].includes(key);
 const labels={model:'模型',project:'项目',id:'会话',root:'主会话组',effort:'推理强度',kind:'会话来源',tier:'服务档位',provider:'提供方'};
 const list=group(v.current,key,compact?(isSess?'end':'total'):v.sort).filter(x=>compact||matches(v,key,x));
 const per=compact?5:15;
 const page=compact?1:Math.min(v.page,Math.max(1,Math.ceil(list.length/per)));
 const columns=[labels[key],'总 Token','未命中输入','缓存命中','输出','其中推理','命中率',isSess?'最近调用':'调用记录','API 等值',''];
 const rows=list.slice((page-1)*per,page*per).map((x,i)=>{
  const s=x.first.s, actType=isSess?'detail':'group',u=x.key,roleName=key==='root'&&x.ids.size>1?x.ids.size+' 个会话':role[s.kind];
  const name=bucketName(v,key,u);
  const title=key==='project'?v.ids.get(u):u;
  const subtitle=isSess?roleName+' · '+projectName(v,x.first.project):key==='project'?x.ids.size+' 个会话':key==='model'?u:x.models.size+' 种模型';
  const mark=key==='model'?dot(i%6):key==='project'?`<span class="rank">${i+1+(page-1)*per}</span>`:isSess?icon('sessions',17):'';
  return `<tr><td><button class="record" data-act="${actType}" data-key="${key}" data-value="${esc(u)}" title="${esc(v.cfg.hideNames?name:title)}">${mark}<span>${esc(name)}${compact?'':'<small>'+esc(subtitle)+'</small>'}</span></button></td>
  <td><strong>${num(x.total)}</strong><div class="meter"><b style="width:${summary.total?x.total/summary.total*100:0}%"></b></div></td>
  <td>${num(x.i-x.c)}</td><td>${num(x.c)}</td><td>${num(x.o)}</td><td>${num(x.q)}</td><td>${pct(x.c,x.i)}</td><td>${isSess?time(x.end):num(x.n)}</td><td>${formatCost(x)}</td>
  <td>${act(actType,icon('right',16),'icon',u,`data-key="${key}" aria-label="查看${esc(name)}"`)}</td></tr>`
 });
 if(!rows.length)return empty(v.search?'没有匹配的记录':'所选范围暂无用量');
 return table(columns,rows,'records')+(compact?'':pagination(list.length,page,per))+(summary.missing?`<small class="note">* 金额只包含已定价的记录，有 ${num(summary.missing)} 条未计价。${act('goto','查看费用','link','costs')}</small>`:'')
}
function ranking(v){
 return `<section class="card rankbox"><div class="head">${segment('tab',{project:'项目排行',root:'最近会话',model:'模型排行'},v.tab)}<a class="link" href="#${{project:'projects',root:'sessions',model:'models'}[v.tab]}">查看全部 ${icon('right',14)}</a></div>${browse(v,v.tab,true)}</section>`
}
function listing(v){
 const p=v.route,key=p==='models'?v.group:p==='sessions'?v.sessionMode:'project';
 const controls=p==='models'?segment('groupBy',{model:'按模型',effort:'推理强度',tier:'服务档位',provider:'提供方'},key):p==='sessions'?segment('sessionMode',{root:'合并子会话',id:'独立会话'},key):'<h2>项目用量</h2>';
 return `<section class="card rankbox"><div class="head">${controls}<div class="row wrap"><label class="search">${icon('search',16)}<input type="search" id="search" placeholder="搜索名称或模型" aria-label="搜索名称或模型" value="${esc(v.search)}"></label>${select('sort',{total:'Token 从高到低',cost:'费用从高到低',n:'调用最多',end:'最近使用',q:'推理最多'},v.sort,'排序')}</div></div><div id="results">${browse(v,key)}</div></section>`
}

function quotaView(v){
 const q=v.data.quota;
 if(!q)return `<section class="card">${empty('没有可用的 Codex 额度快照')}<p>使用 Codex 订阅账号完成一次会话后，若日志返回额度信息，这里会自动更新。</p></section>`;
 const age=v.now-q.time,stale=age>6*HOUR;
 return `<div class="filterline"><span class="muted">最近账号快照 · ${time(q.time,true)} ${stale?'（已超过 6 小时）':''}</span><span class="pill">${esc(q.plan||'Codex')} · 不受页面筛选影响</span></div>`+q.windows.map((w,i)=>{
  const valid=v.now<w.reset,left=100-w.used,forecast=valid&&w.slope&&w.end>v.now&&!stale;
  const estimate=!valid?'等待新快照':!left?'额度已用完':stale?'快照过旧':!w.slope?'样本不足':w.end<=v.now?'预测已过期':w.end>=w.reset?'预计可用至重置':time(w.end)+' 耗尽';
  const rows=[['预计耗尽时间',estimate],['平均消耗速度',w.slope?w.slope.toFixed(2)+' 个百分点 / 小时':'—'],['按当前用法可再处理',forecast&&w.tokens?'约 '+short(w.tokens)+' Token':'—'],['重置时间',time(w.reset,true)]];
  return `<section class="card quotaPanel"><div class="head"><h2>${windowName(w.minutes)}额度</h2><span class="muted">${valid?'距重置 '+duration(w.reset-v.now):'已重置，等待更新'}</span></div>
  <div class="quotaMain">${ring([valid?left:0,0,0,0,0,valid?w.used:0],valid?+left.toFixed(1)+'%':'—','额度剩余')}
  <div class="qmetrics">${rows.map(([n,s])=>`<div><small>${n}</small><strong>${s}</strong></div>`).join('')}</div></div>
  <div class="head"><h3>周期内已用额度</h3><small>${dot(0)}实测　${dot(2)}按均速推算</small></div>
  ${linePlot(w.series,w.reset-w.minutes*60000,w.reset,w.reset,w.used,forecast?w.end:0)}
  <details><summary>用量变动记录 · ${num(w.count)} 次采样</summary><div class="samples">${table(['采样时间','已用','剩余'],w.series.slice().reverse().map(([ts,u])=>`<tr><td>${time(ts,true)}</td><td>${u}%</td><td>${+(100-u).toFixed(2)}%</td></tr>`),'q'+i)}</div></details>
  </section>`
 }).join('')+`<section class="card prose"><h2>预测口径</h2><p>只使用最近账号、同一套餐和重置周期内的额度变化。以首末有效样本之间的实际小时数计算平均速度，包含离线和休息时间。至少需要 3 条采样、2 个百分点的变化，周窗口跨度至少 30 分钟，短窗口至少 10 分钟。</p>
 <p>剩余 Token 按同时段本机 GPT 主会话和子智能体 Token 与额度变化的比例估算，不包含自动审批。模型、缓存和其他设备的使用都会影响结果。若预计在重置前用不完，Token 数只表示理论容量。快照超过 6 小时不再外推。</p></section>`
}
function costView(v){
 const x=v.summary,m=sum(within(v.base,floor(v.now,'month'),v.now+1));
 const sub=v.cfg.monthly,rate=x.n?pct(x.n-x.missing,x.n):'—';
 const data=[['所选区间 API 等值',formatCost(x)],['计价覆盖率',rate],['未计价 Token',num(x.unknown)],['本月 API 等值',formatCost(m)]];
 const units=['普通输入','缓存命中','输出','缓存写入'],pay=parts(x,'cost');
 const breakdown=units.map((label,i)=>`<div class="share">${dot(i)}<span>${label}</span><b>${money(pay[i])}</b><small>${pct(pay[i],x.cost)}</small></div>`).join('');
 return `<div class="card statline">${data.map(([k,val])=>`<div><small>${k}</small><strong>${val}</strong></div>`).join('')}</div>
 <div class="charts">${trend(v)}<section class="card distribution"><div class="head"><h2>费用构成</h2><small>USD</small></div><div class="donut">${ring(pay,money(x.cost),'已计价部分')}</div><div class="shares">${breakdown}</div></section></div>
 <section class="card valueBox"><div><h2>订阅价值对比</h2><p>${sub?`本月已计价调用按 API 估算为 <b>${money(m.cost)}</b>，约为你填写的月费 ${money(sub)} 的 <b>${(m.cost/sub).toFixed(2)} 倍</b>。`:'填写每月实际支付的订阅费，即可与本月已计价的 API 等值比较。'}</p><small>按本自然月和当前筛选维度计算，忽略上方日期。含其他提供方时建议先筛选 openai。金额仅为等值模拟。</small></div>${act('pricing',icon('settings',16)+'设置单价与月费','btn')}</section>
 <section class="card rankbox"><div class="head"><h2>各模型费用</h2><small>${num(x.missing)} 条记录未计价</small></div>${browse({...v,sort:'cost'},'model')}</section>
 ${priceNote(v)}`
}
function priceNote(v){
 return `<section class="card prose"><h2>计价说明</h2><p>按 2026-12-31 的参考价或自定义单价回算，单位为美元。普通输入、缓存命中、缓存写入和输出分别计价。推理已包含在输出内。未提供单价的模型不参与金额合计，包括无法确认底层模型的自动审批。</p>
 <p>GPT 单次输入超过 272,000 时，整次输入与缓存按 2 倍、输出按 1.5 倍计算。缓存写入采用普通输入的 ${v.cfg.write12?'2.5 倍（12 小时）':'1.25 倍（30 分钟）'}。${v.cfg.speed?'带有 priority 或 fast 标记的 GPT 调用额外按 2 倍模拟。':'所有 GPT 档位按 Standard 模拟。'}DeepSeek 工作日 UTC 01–04 和 06–10 时段按低谷单价的 2 倍估算，未校正法定节假日。工具、图片及其他额外服务费用未单独计入。</p><p>参考 <a target="_blank" rel="noopener noreferrer" href="https://developers.openai.com/api/docs/pricing/">OpenAI API 价格</a> · <a target="_blank" rel="noopener noreferrer" href="https://api-docs.deepseek.com/quick_start/pricing/">DeepSeek API 价格</a>。面板不会自动联网更新。</p></section>`
}
function settingsView(v){
 const x=v.data.stats;
 const rows=[['已索引文件',num(x.loaded)+' / '+num(x.files)],['压缩日志',num(x.compressed)],['归档日志',num(x.archived)],['有用量的会话',num(v.data.sessions.length)],['有效调用记录',num(v.all.length)],['重复快照',num(x.repeats)],['继承记录已排除',num(x.inherited)],['重复文件已合并',num(x.duplicates)],['累计值重置',num(x.resets)],['累计差分补录',num(x.fallback)],['异常记录',num(x.bad)],['读取失败文件',num(Object.keys(x.errors).length)]];
 return `<section class="card prose"><div class="head"><h2>本机数据源</h2>${act('rebuild',icon('refresh',16)+'重建索引','btn')}</div><p>${v.cfg.hideNames?'已隐藏本地目录':v.data.roots.map(esc).join(' · ')}</p>
 <div class="facts">${rows.map(([name,val])=>`<div><span>${name}</span><b>${val}</b></div>`).join('')}</div>
 ${Object.keys(x.errors).length?`<p>${Object.entries(x.errors).map(([k,e])=>esc(k+' · '+e)).join('<br>')}</p>`:''}
 <p>每 4 秒检查活动与归档目录，按新增内容更新。首次建立索引或重建时会扫描完整日志。索引和设置保存在 <code>${v.cfg.hideNames?'已隐藏':esc(v.data.folder)}</code>，不写入对话正文。会话标题来自本机索引，仅在内存中使用。</p></section>
 <section class="card prose"><h2>偏好设置</h2>
 <div class="preference"><div>隐藏项目与会话名称<small>适合截图。导出时省略项目路径，会话 ID 仍会保留。</small></div>${act('privacy',v.cfg.hideNames?'已开启':'已关闭','btn'+(v.cfg.hideNames?' chosen':''))}</div>
 <div class="preference"><div>API 等值与订阅月费<small>按模型自定义价格、缓存时长与速度档位。</small></div>${act('pricing','编辑价格','btn')}</div>
 <div class="preference"><div>停止本地服务<small>关闭所有面板约 4 分钟后自动停止，也可立即停止。</small></div>${act('exit',icon('power',15)+'停止','btn warn')}</div></section>
 <section class="card prose"><h2>如何读数</h2><p>总 Token = 输入 + 输出。缓存命中、缓存写入属于输入，推理属于输出。命中率 = 缓存命中输入 ÷ 全部输入。环比按上一自然周期同一时刻计算，周一为每周起点。概览卡片跟随维度筛选，日期只控制下方图表和明细。</p>
 <p>每个去重后的用量事件记为一条调用。排除累计快照重复和可核对的分支继承记录。优先采用单次用量，缺失时才从累计值推算。项目以工作目录归类。日志缺失、旧版格式和未留存的云端任务都可能造成差异。</p></section>${priceNote(v)}<small>Codex Lens 1.0　·　<a href="NOTICE.txt" target="_blank" rel="noopener" class="link">第三方许可</a></small>`
}
function view(v){
 if(v.route==='settings')return settingsView(v);
 if(v.route==='quota')return quotaView(v);
 if(!v.all.length)return `<section class="card">${empty('还没有可统计的用量记录')}<p>请确认数据源目录中存在 Codex 会话日志。新记录写入后会自动显示。</p><a class="link" href="#settings">检查数据源 ${icon('arrow')}</a></section>`;
 if(v.route==='overview')return compareCards(v)+filters(v)+`<div class="charts">${trend(v)}${distribution(v)}</div>`+ranking(v);
 if(v.route==='costs')return filters(v)+costView(v);
 if(v.route==='reports')return filters(v)+summary(v)+reports(v);
 return filters(v)+summary(v)+listing(v)
}

function modal(title,body,footer='',wide=false){
 return `<div class="dlgHead"><h2 id="dlgtitle">${esc(title)}</h2>${ib('close','close','关闭')}</div><div class="dlgBody${wide?' wide':''}">${body}</div>${footer?`<div class="dlgFoot">${footer}</div>`:''}`
}
function picker(v){
 const order=['today','yesterday','week','month','7','14','30','90','all'];
 return modal('统计日期',`<div class="presets">${order.map(key=>act('period',ranges[key],'btn'+(v.preset===key?' chosen':''),key)).join('')}</div>
 <h3>自定义区间</h3><div class="dates"><label>开始日期<input id="from" type="date" required min="2000-01-01" max="${day(v.now)}" value="${day(v.a)}"></label>
 <label>结束日期<input id="until" type="date" required min="2000-01-01" max="${day(v.now)}" value="${day(v.b-1)}"></label></div>`,
 act('close','取消')+act('dates','应用区间','btn primary'))
}
function filterDialog(v){
 const items=[['project','项目'],['model','模型'],['effort','推理强度'],['kind','来源'],['tier','服务档位'],['provider','提供方']];
 const forms=items.map(([key,label])=>{
  const options=group(v.all,key).map(x=>[x.key,bucketName(v,key,x.key)]);
  const list=Object.fromEntries([['','全部'+label],...options]);
  return `<div class="entry"><span>${label}</span>${key==='project'?`<input id="findProject" type="search" placeholder="按名称筛选项目列表" aria-label="按名称筛选项目列表">`:''}${select(key,list,v.filters[key],label)}</div>`
 }).join('');
 return modal('筛选用量',`<div class="entries">${forms}</div><small>维度同时应用于各分析页面。额度预测始终使用账号快照。</small>`,act('clear','重置筛选','btn','all')+act('apply','应用筛选','btn primary'))
}
function priceDialog(v){
 const names=[...new Set([...v.all.map(c=>c.model),...Object.keys(v.rates)])].sort();
 const rows=names.map((m,i)=>`<tr data-model="${esc(m)}"><td>${esc(m)}</td>${[0,1,2].map(j=>`<td><input aria-label="${esc(m)} ${['普通输入','缓存命中','输出'][j]}" type="number" min="0" step="any" max="1000000" placeholder="${v.data.rates[m]?.[j]??'未知'}" value="${v.cfg.rates[m]?.[j]??''}"></td>`).join('')}</tr>`);
 return modal('单价与月费',`<label class="row">订阅月费（USD）<input type="number" min="0" step="any" max="1000000" id="monthly" value="${v.cfg.monthly||''}" placeholder="可选"></label><p>每百万 Token 的美元单价，灰字为默认值。整行留空恢复默认。未知模型需填全三项才计价。</p>
 ${table(['模型','普通输入','缓存命中','输出'],rows,'prices')}
 <div class="checks"><label><input type="checkbox" id="speed" ${v.cfg.speed?'checked':''}>GPT 快速档按 2 倍模拟</label><label><input type="checkbox" id="write12" ${v.cfg.write12?'checked':''}>缓存写入按 12 小时模拟</label></div>`,
 act('defaults','清除自定义单价')+act('savePrice','保存并重新计算','btn primary'),true)
}
function detail(v){
 const {title,items}=v.detail;
 const total=sum(items),per=30,page=v.dialogPage;
 const rows=items.slice((page-1)*per,per*page).map((c,i)=>`<tr><td>${act('one',time(c.t,true),'link',i+(page-1)*per)}</td><td>${esc(human(c.model))}<small>${role[c.kind]} · ${esc(c.effort)}</small></td><td>${num(c.i-c.c)}</td><td>${num(c.c)}</td><td>${num(c.o)}</td><td>${num(c.q)}</td><td>${num(c.total)}</td><td>${c.price?money(c.price.total,4):'未计价'}</td></tr>`);
 return modal(title,`<div class="subhead">${num(total.total)} Token · 缓存命中 ${pct(total.c,total.i)} · ${formatCost(total)}<small>点击时间查看单次调用详情</small></div>
 ${items.length?table(['调用时间','模型 / 来源','未命中输入','缓存命中','输出','其中推理','总 Token','API 等值'],rows,'details')+pagination(items.length,page,per,'dialogPage'):empty()}`,act('exportDetail',icon('export',16)+'导出当前明细','btn primary','',items.length?'':'disabled'),true)
}
function one(v,i){
 const c=v.detail.items[i],s=c.s;
 const list=[['调用时间',time(c.t,true)],['会话',sessionName(v,c.id)],['会话 ID',c.id],['父会话',s.parent||s.fork||'—'],['轮次 ID',c.turn||'—'],['项目',v.cfg.hideNames?projectName(v,c.project):c.path],['角色',role[c.kind]+(s.archive?' · 已归档':'')],['模型',c.model],['推理强度',c.effort],['服务档位',c.tier],['输入',num(c.i)],['其中缓存命中',num(c.c)],['其中缓存写入',num(c.w)],['未命中输入',num(c.i-c.c)],['输出',num(c.o)],['其中推理',num(c.q)],['总 Token',num(c.total)],['API 等值',c.price?money(c.price.total,6)+(c.price.long?' · 长上下文':''):'未计价'],['用量来源',c.derived?'累计差分':'单次用量']];
 return modal('调用详情',`<dl>${list.map(([k,x])=>`<dt>${k}</dt><dd>${esc(x)}</dd>`).join('')}</dl>`,act('back',icon('left',15)+'返回列表'))
}
function tooltip(v,el){
 if(el.dataset.tip==='bar'){
  const x=v.bins[+el.dataset.value],values=parts(x,v.metric);
  if(!x)return '';
  const fmt=v.metric==='cost'?n=>money(n,4):v.metric==='hit'?n=>n.toFixed(1)+'%':num;
  return `<b>${label(x.key,v.unit,true)}</b><div>总 Token <strong>${num(x.total)}</strong></div>${metrics[v.metric].map((k,i)=>`<div><span>${dot(i)}${k}</span><strong>${fmt(values[i])}</strong></div>`).join('')}<div>命中率 <strong>${pct(x.c,x.i)}</strong></div><div>调用记录 <strong>${num(x.n)}</strong></div>`
 }
 return esc(el.dataset.text).replace(' | ','<br>')
}

export {names,initial,blankFilters,build,header,view,picker,filterDialog,priceDialog,detail,one,modal,tooltip,sessionName,listing,reportHeads,reportRows,exportItems};

