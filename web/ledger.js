import {protect} from './sealed.js';
import {$,esc,act,num,time,select,table} from './widgets.js';
import {modal} from './views.js';
import {accountLabel,day} from './calc.js';

const mib=bytes=>bytes>=1073741824?(bytes/1073741824).toFixed(1)+' GiB':(bytes/1048576).toFixed(1)+' MiB';
const button=(name,txt,value='')=>act(name,txt,'btn',value);
const main=(name,txt,value='')=>act(name,txt,'btn primary',value);
const back=button('vault','返回账本'), cancel=button('close','取消');
const when=x=>esc(x.slice(0,4)+'-'+x.slice(4,6)+'-'+x.slice(6,8)+' '+x.slice(9,11)+':'+x.slice(11,13)+':'+x.slice(13,15));
const textInput=(key,val,ph)=>`<input type="text" maxlength="64" data-name="${esc(key)}" value="${esc(val||'')}" placeholder="${esc(ph)}">`;
let vault, group='project';

const maneuvers={merge:'合并备份',restore:'恢复备份',discard:'移除历史',clear:'收缩数据库',rebuild:'重建索引',repair:'备份并修复',retrySource:'重新读取来源'};
function differences(r){
 if(!r)return '<p>尚无维护记录</p>';
 const fields={rows:'有效调用',total:'总 Token',sessions:'会话',tasks:'已归属任务',samples:'额度样本'};
 return `<section class="changeSummary"><div class="head"><b>${maneuvers[r.action]} · ${time(r.at,true)}</b><span class="pill">${r.installed?'已完成':'未替换账本'}</span></div>
 <div class="deltaGrid">${Object.entries(fields).map(([k,label])=>{
   const a=r.before[k],b=r.after[k],delta=b-a;
   return `<div><small>${label}</small><strong>${num(b)}</strong><small>原 ${num(a)} · ${delta?(delta>0?'+':'')+num(delta):'无变化'}</small></div>`
 }).join('')}</div>
 ${r.installed?'':'<p>上方展示临时库的核对结果。'+(r.loss?'检测到调用或用量下降。':'存在来源异常或汇总不一致。')+'已保留原账本。</p>'}</section>`
}
function recoveryLog(){
 const last=vault.recent.find(r=>r.installed);
 const undo=last&&vault.backups.some(b=>b.id===last.safety);
 return modal('维护记录',`<section class="book"><p>仅保存最近八次操作。每项展示操作后数值，下方为原值与增减量。回退会先备份当前账本，恢复快照后重新扫描本机日志。</p>
 ${last?`<div class="bookTools">${undo?button('chooseBackup','撤销最近一次'+maneuvers[last.action],last.safety):'上次操作的备份已移除'}</div>`:''}
 ${vault.recent.map(differences).join('')||'<p>尚未进行账本维护。</p>'}</section>`,back,true)
}
function inspect(data,open,query='',only=false,page=1){
 const draw=()=>{
  const list=(only?data.items.slice(0,data.issues):data.items).filter(o=>(o.name+' '+o.state+' '+o.error).toLowerCase().includes(query.toLowerCase()));
  const pages=Math.max(1,Math.ceil(list.length/8));
  page=Math.min(page,pages);
  const items=list.slice((page-1)*8,page*8).map(o=>`<div class="preference bookRow"><div class="sourceName"><span class="pill">${o.state}</span> ${esc(o.name)}
   <small>${num(o.n)} 条源记录 · ${num(o.bad)} 条解析异常 ${esc(o.error)}</small></div>${o.available?button('retryOne','重新读取',o.id):'<small>等待来源</small>'}</div>`).join('');
  $('#sourceRows').innerHTML=(items||'<p>没有符合条件的来源。</p>')+`<div class="pager"><small>${list.length} 份 · ${page} / ${pages}</small><div class="row"><button class="btn" id="prevSource" ${page===1?'disabled':''}>上一页</button><button class="btn" id="nextSource" ${page===pages?'disabled':''}>下一页</button></div></div>`;
  $('#prevSource').onclick=()=>{page--;draw()};
  $('#nextSource').onclick=()=>{page++;draw()}
 };
 open(modal('数据异常中心',`<section class="book"><div class="bookStats"><div><small>全部来源</small><b>${num(data.items.length)} 份</b></div><div><small>需要检查</small><b>${data.issues} 份</b></div><div><small>保留或已导入</small><b>${data.items.filter(o=>o.stored).length} 份</b></div></div>
 <p>异常来源优先列出。源记录含重复项。重新读取只扫描选中日志并校验结果，失败时保留原账本。</p></section>
 <div class="sourceTools"><input type="search" id="sourceQuery" placeholder="搜索来源、状态或异常类型" aria-label="搜索来源"><label><input type="checkbox" id="onlyFaults"> 只看异常</label></div>
 <div id="sourceRows"></div>`,back+button('health','检查完整性'),true));
 $('#sourceQuery').oninput=e=>{query=e.target.value.trim();page=1;draw()};
 $('#onlyFaults').onchange=e=>{only=e.target.checked;page=1;draw()};
 draw()
}

let lockedFile;
function passwordScreen(open,id){
 const save=id!=='';
 const body=`<section class="book">
 <p>${save?'用 AES-256-GCM 加密导出的备份。口令至少 10 个字符，遗失后无法找回。压缩包最大 512 MiB。':'仅打开可信备份。解密后将在本机保存一份未加密的副本，之后才可演练、合并或恢复。'}</p>
 <div class="bookFields"><label>备份口令<input id="secret" type="password" autocomplete="new-password" maxlength="512"></label>${save?'<label>再次输入<input id="secretAgain" type="password" autocomplete="new-password" maxlength="512"></label>':''}</div>
 <small>口令只在当前浏览器中处理。程序不会加密现有数据库、定期备份或原始日志。</small></section>`;
 open(modal(save?'导出加密备份':'解锁备份',body,cancel+main(save?'saveLocked':'openLocked',save?'加密并下载':'解锁并导入',id)));
 $('#secret').focus()
}

function library(v){
 const c=v.cfg;
 const scheduled=vault.backups.filter(b=>b.scheduled).length;
 const stats=[['账本大小',mib(vault.db)],['所有备份',mib(vault.backupSize)],['磁盘可用',mib(vault.free)]];
 const selects=[
 ['原文件移除后','retention',{'-1':'长期保留',30:'保留 30 天',90:'保留 90 天',365:'保留 365 天',0:'随原文件移除'}],
 ['定期备份','schedule',{off:'关闭',daily:'每天',weekly:'每周'}]
 ];
 return modal('历史账本',`<section class="book">
 <div class="bookStats">${stats.map(([k,t])=>`<div><small>${k}</small><b>${t}</b></div>`).join('')}</div>
 <div class="bookTools">${button('inspect','数据异常中心 · '+vault.problems)}${button('changes','维护记录与回退')}${button('history','历史记录 · '+num(vault.history.length))}${button('health','检查完整性')}${button('backupList','备份管理 · '+num(vault.backups.length))}</div>
 ${vault.recent.length?differences(vault.recent[0]):''}
 <div class="spaceLine"><small>数据库可回收 ${mib(vault.reclaim)} · 事务文件 ${mib(vault.wal)} · 重建建议预留 ${mib(vault.db*4+33554432)}</small>${button('clearCache','收缩数据库')}</div>
 <h3>保留策略</h3><div class="bookFields">
 ${selects.map(([l,k,items])=>`<div class="bookSelect">${l}${select(k,items,String(c[k]),l)}</div>`).join('')}
 <label>最多保留几份<input type="number" id="copies" min="1" max="30" required value="${c.copies}"></label>
 <label>备份容量上限（MiB）<input type="number" id="maxMiB" min="32" max="102400" required value="${c.maxMiB}"></label></div>
 <p>保留天数从检测到文件消失时算起。目录离线或手动导入的记录单独保留。缩短期限会在后续扫描中清除到期的历史，建议先备份。</p>
 <p>程序运行期间检查备份周期，错过周期后首次启动时补一份。数量和空间上限只适用于定期快照（当前 ${scheduled} 份），不清理手动、导入和操作前的备份。</p>
 <h3>迁移到另一台电脑</h3><p>先创建备份，再从备份管理导出 ZIP。导入只保存通过校验的副本，确认后才会合并或恢复。备份含路径、用量、账号代号、标签及偏好，不含对话正文。可选择加密导出，常规 ZIP 和本机副本均为明文。请只导入可信文件。</p>
 <div class="bookTools">${button('backup','立即备份')}${button('pickZip','导入 ZIP 或加密备份')}<input id="zip" type="file" accept=".zip,.clens" hidden></div></section>`,cancel+main('saveBook','保存策略'),true)
}

function labels(v){
 const personal=group==='project',items=v.options[group];
 const inputs=items.map(x=>{
  const display=personal?(v.ids.get(x)||x):accountLabel(x==='anonymous'?'':x);
  return [esc(display),textInput(x,v.cfg[group+'Labels'][x],'留空使用默认名称')]
 });
 return modal('项目与账号别名',`<div class="bookTools">${button('labelType','项目','project')}${button('labelType','账号','account')}</div>
 <p>请先保存当前分组，再切换。隐藏名称时别名也会隐藏。</p><div class="bookNames">${inputs.length?table([personal?'项目目录':'账号代号','显示名称'],inputs.map(([label,input])=>`<tr><td>${label}</td><td>${input}</td></tr>`),'labelRows'):'当前没有记录'}</div>`,cancel+main('saveLabels','保存别名'),true)
}

function calendar(v,model){
 const c=v.cfg,all=[...new Set([...v.options.model,...Object.keys(v.rates),...Object.keys(c.priceHistory)])].sort();
 model=model||v.options.model[0]||all[0];
 const history=c.priceHistory[model]||{};
 const rows=Object.entries(history).sort(([a],[b])=>b.localeCompare(a)).map(([d,r])=>`<tr><td>${esc(d)}</td>${r.map(x=>`<td>${x}</td>`).join('')}<td>${act('deleteDate','移除','link',d)}</td></tr>`);
 return modal('模型价格日历',`<section class="book">
 <p>按本地日期和模型计价，单位为每百万 Token 美元。新单价生效至下一次变更。基础价可在费用分析中修改。</p>
 <div class="bookFields"><div class="bookSelect">模型${select('calendarModel',Object.fromEntries(all.map(x=>[x,x])),model,'选择模型')}</div><label>生效日期<input id="effective" type="date" min="2000-01-01" max="2099-12-31" required value="${day(Date.now())}"></label></div>
 <div class="bookRates">${['普通输入','缓存读取','输出'].map((k,i)=>`<label>${k}<input type="number" required step="any" min="0" max="1000000" data-rate="${i}" placeholder="${v.rates[model]?.[i]??'未计价'}"></label>`).join('')}</div>
 <p>同一生效日再次保存会替换该日价格。只影响 API 等值估算。</p>
 ${rows.length?table(['生效日期','输入','缓存','输出',''],rows,'priceLog'):'<p>此模型尚未设置分段单价。</p>'}</section>`,cancel+main('saveDate','保存价格'),true)
}

export const bookActions=new Set('inspect changes retryOne confirmRetry drill secure saveLocked openLocked vault saveBook setBook history discard confirmDiscard health repair confirmRepair backupList exportZip removeZip deleteZip pickZip importZip merge confirmMerge calendar saveDate deleteDate labels labelType saveLabels anonymousExport'.split(' '));
export async function bookAction(a,x,ctx){
 const {v,open,request,options,save,toast,sync,close}=ctx;
 const c=v.cfg;
 const ok=main('close','知道了');
 const show=(title,p)=>open(modal(title,'<p>'+p+'</p>',back+ok));
 const wait=t=>open(modal(t,'<p>请稍候，处理期间请保持面板打开。</p>'));
 const confirm=(t,p,f)=>open(modal(t,`<p>${p}</p>`,back+act(f,'确认'+t,'btn warn',x)));
 const refresh=async()=>{vault=await request('vault',{})};
 try{
 if(a==='changes'){await refresh();return open(recoveryLog())}
 if(a==='inspect')return inspect(await request('sources',{}),open);
 if(a==='retryOne')return confirm('重新读取','先创建备份，再对选中的单份来源进行完整读取和差异校验。','confirmRetry');
 if(a==='confirmRetry'||a==='confirmRepair'){
   wait('正在验证临时账本');
   const t=await request(a==='confirmRetry'?'retrySource':'repair',{id:x});
   return open(modal(t.ok?'已完成读取与复核':'校验未通过，已保留原账本',differences({...t,action:a==='confirmRetry'?'retrySource':'repair',at:Date.now()})+'<p>操作前的安全备份已保留。</p>',back+button('inspect','查看来源'),true))
 }
 if(a==='drill'){
   wait('正在演练恢复');
   const t=await request('drill',{id:x});
   const s=t.restored;
   return open(modal(t.ok?'恢复演练通过':'未通过恢复演练',`<p>已在临时目录还原备份并核对文件、数据库和统计汇总。当前账本和设置未被替换。</p>
   <div class="bookStats"><div><small>有效调用</small><b>${num(s.rows)}</b></div><div><small>总 Token</small><b>${num(s.total)}</b></div><div><small>会话 / 任务</small><b>${num(s.sessions)} / ${num(s.tasks)}</b></div></div><p>仅验证备份自身能否恢复，不代表原始日志完整。</p>`,button('backupList','返回备份管理')+ok,true))
 }
 if(a==='secure')return passwordScreen(open,x);
 if(a==='anonymousExport')return c.privateMode?toast('请先关闭统一隐私模式'):save({anonymousExport:!c.anonymousExport});
 if(a==='vault'){await refresh();return open(library(v))}
 if(a==='saveBook'){
   if(!$('#copies').reportValidity()||!$('#maxMiB').reportValidity())return;
   const retention=+document.querySelector('[data-sel=retention]').value;
   const next={retention,schedule:document.querySelector('[data-sel=schedule]').value,copies:$('#copies').valueAsNumber,maxMiB:$('#maxMiB').valueAsNumber};
   if(retention!==c.retention&&retention>=0){vault.next=next;return confirm('调整保留期','已超出新期限的离线文件统计会被移除。原始日志、手动备份和导入记录不会修改。','setBook')}
   return save(next)
 }
 if(a==='setBook')return save(vault.next);
 if(a==='health'){
   wait('正在核对账本');
   const t=await request('health',{});
   return open(modal(t.ok?'完整性检查通过':t.consistent?'来源不完整':'统计需要修复',`<p>来源读取异常 ${t.errors} 份，目录离线 ${t.offline} 个。数据库自检${t.integrity?'通过':'异常'}。共 ${num(t.rows)} 条调用，明细 ${num(t.total)} Token，小时汇总 ${num(t.hourly)} Token，任务汇总 ${num(t.tasks)} Token。会话计数 ${num(t.sessions)} 条。</p><p>修复会先创建备份，再重建汇总和索引。</p>`,back+button('repair','备份并修复')))
 }
 if(a==='repair')return confirm('修复账本','将先备份当前数据，再从日志和保留的历史记录重建统计。','confirmRepair');

 if(a==='history'){
   await refresh();
   const rows=vault.history.map((s,i)=>`<div class="preference"><div>${c.hideNames?'记录 '+(i+1):esc(s.project||'未记录项目')}<small>${s.imported?'导入':'保留'} · ${time(s.saved,true)} · ${s.n} 条源记录 ${c.hideNames?'':esc(s.sid.slice(-10))}</small></div>${button('discard','删除',s.key)}</div>`);
   return open(modal('保留的历史记录',rows.join('')||'<p>暂时没有离线文件或导入的记录。</p>',back,true))
 }
 if(a==='discard')return confirm('删除历史记录','从当前账本移除该来源的统计。仍有副本的调用会保留。原始日志和独立备份不受影响。','confirmDiscard');
 if(a==='confirmDiscard'){await request('discard',{id:x});close();await sync();return toast('已移除选定的历史记录')}
 if(a==='backupList'){
   await refresh();
   const rows=vault.backups.map(b=>`<div class="preference bookRow"><div>${when(b.id)}<small>${b.scheduled?'定期':b.imported?'已导入':b.auto?'操作前':'手动'} · ${mib(b.size)}</small></div><div class="bookTools">${button('drill','演练',b.id)}${button('exportZip','ZIP',b.id)}${button('secure','加密导出',b.id)}${button('merge','合并',b.id)}${button('chooseBackup','恢复',b.id)}${button('removeZip','删除',b.id)}</div></div>`);
   return open(modal('备份管理',rows.join('')||'<p>尚无备份。可先创建一份备份。</p>',back+button('backup','立即备份'),true))
 }
 if(a==='exportZip'||a==='saveLocked'){
   const lock=a==='saveLocked',pass=lock?$('#secret').value:'';
   if(lock&&pass!==$('#secretAgain').value)return toast('两次口令不一致');
   if(lock&&Array.from(pass).length<10)return toast('请使用至少 10 个字符的口令');
   if(lock)wait('正在加密备份');
   toast('正在校验并打包备份…');
   const r=await fetch('exportZip',{method:'POST',headers:{'X-Lens':'1'},body:JSON.stringify({id:x})});
   if(!r.ok)throw Error();
   let blob=await r.blob();
   if(lock){
    try{blob=await protect(blob,pass)}catch(e){return show('加密未完成',esc(e.message))}
   }
   const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download='CodexLens-'+x+(lock?'.clens':'.zip');link.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
   if(lock)return show('加密备份已导出','请将口令与备份分开保存。建议导入后演练一次，以确认能够恢复。');
   return toast('已导出备份，请妥善保管')
 }
 if(a==='pickZip'){
   const file=$('#zip');file.value='';lockedFile=null;
   file.onchange=()=>{if(file.files[0])bookAction('importZip',file.files[0],ctx)};
   return file.click()
 }
 if(a==='importZip'||a==='openLocked'){
   if(a==='importZip'&&x.name.toLowerCase().endsWith('.clens')){lockedFile=x;return passwordScreen(open,'')}
   if(a==='openLocked'){
     const pass=$('#secret').value;
     wait('正在解锁备份');
     try{x=await protect(lockedFile,pass,true)}catch(e){return show('未能解锁',esc(e.message))}finally{lockedFile=null}
   }
   wait('正在校验备份');
   const r=await fetch('importZip',{method:'POST',headers:{'X-Lens':'1'},body:x});
   if(!r.ok)throw Error();
   await r.json();
   return open(modal('备份已导入','<p>当前账本尚未修改。请在备份管理中选择合并或恢复。</p>',back+main('backupList','查看备份')))
 }
 if(a==='merge')return confirm('增量合并','先创建安全备份，然后补入当前账本缺少的调用和额度快照。不会覆盖当前偏好。','confirmMerge');
 if(a==='confirmMerge'){wait('正在合并账本');const t=await request('merge',{id:x});return show('合并完成','新增 '+num(t.added)+' 条有效调用，涉及 '+num(t.sources)+' 个会话。')}
 if(a==='removeZip')return confirm('删除备份','将永久删除 '+when(x)+' 的这份备份。当前账本不受影响。','deleteZip');
 if(a==='deleteZip'){await request('forgetBackup',{id:x});return bookAction('backupList','',ctx)}
 if(a==='calendar'){
   if(c.privateMode)return toast('请先关闭统一隐私模式再编辑价格');
   await options();
   const redraw=model=>{open(calendar(v,model));const el=document.querySelector('[data-sel=calendarModel]');el.onchange=()=>redraw(el.value)};
   return redraw(x)
 }
 if(a==='deleteDate'||a==='saveDate'){
   const model=document.querySelector('[data-sel=calendarModel]').value;
   const history={...c.priceHistory},dates={...history[model]};
   if(a==='deleteDate'){delete dates[x]}else{
    for(const el of document.querySelectorAll('dialog input'))if(!el.reportValidity())return;
    dates[$('#effective').value]=[...document.querySelectorAll('dialog [data-rate]')].map(el=>el.valueAsNumber)
   }
   if(Object.keys(dates).length)Object.defineProperty(history,model,{value:dates,enumerable:true,configurable:true});else delete history[model];
   return save({priceHistory:history})
 }
 if(a==='labels'||a==='labelType'){
   if(c.hideNames)return toast('请先关闭隐藏名称模式，再编辑别名');
   if(a==='labels')await options();group=x||'project';return open(labels(v))
 }
 if(a==='saveLabels'){
   const labels=new Map(Object.entries(c[group+'Labels']));
   for(const el of document.querySelectorAll('dialog [data-name]')){if(el.value.trim())labels.set(el.dataset.name,el.value.trim());else labels.delete(el.dataset.name)}
   return save({[group+'Labels']:Object.fromEntries(labels)})
 }
 }catch{open(modal('操作未完成','<p>请检查备份文件、目录权限和剩余空间。ZIP 文件须为本程序导出的完整备份。若来源已重新连接，请刷新账本。</p>',back+ok))}
}
