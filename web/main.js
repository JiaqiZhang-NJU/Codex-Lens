import {recapAction} from './recap.js';
import {controlActions,controlAction} from './controls.js';
import {fieldPicker,preview} from './discretion.js';
import {billDialog,editTask,changeNotes,saveReport} from './tasks.js';
import {bookActions,bookAction} from './ledger.js';
import {day,span,add,DAY,rows,safeCell} from './calc.js';
import {$,icon,act,num,time,label,metrics,esc} from './widgets.js';
import {names,initial,blankFilters,build,header,view,picker,filterDialog,priceDialog,detail,one,modal,tooltip,sessionName,reportHeads,reportRows} from './views.js';

import {movePlan} from './personal.js';
import {preferenceForm,readPrefs} from './quota.js';
const v=initial(),dlg=$('#dialog'),tip=$('#tip');
let revision=0,busy=false,stopped=false,lastDay='',pending=false,toastTimer,scanTimer,scanAt=0,off=false;
let lastFocus,lastPlot,noticeAt;
function fitTicks(){
 const columns=$('#plotScroll .columns');
 if(!columns)return;
 const n=v.bins.length,w=columns.clientWidth/n;
 const need={hour:44,day:38,month:55}[v.unit];
 const step=Math.ceil(need/w);
 const manyDays=v.unit==='hour'&&v.b-v.a>26*3600000;
 const stride=manyDays?[1,2,3,4,6,8,12,24].find(k=>k>=step)||24:step;
 const start=Math.floor((stride-1)/2);
 const labels=columns.querySelectorAll('.bar small');
 for(let i=0;i<labels.length;i++){
  const el=labels[i],ok=(i-start)%stride===0;
  el.hidden=!ok;
  if(!ok)continue;
  const t=v.bins[i].key;
  const s=manyDays&&new Date(t).getHours()===0?day(t).slice(5):label(t,v.unit);
  el.textContent=s;
  el.style.marginLeft=Math.max((need-w)/2-w*i,Math.min(0,w*(n-i-.5)-need/2))+'px'
 }
}
window.addEventListener('resize',fitTicks);
function toast(msg,ms=2500){
 if(stopped)return;
 $('#toast').textContent=msg;$('#toast').classList.add('visible');
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast')?.classList.remove('visible'),ms)
}
async function request(path,post){
 const r=await fetch(path,post!==undefined?{method:'POST',headers:{'X-Lens':'1','Content-Type':'application/json'},body:JSON.stringify(post)}:{});
 if(!r.ok)throw Object.assign(new Error('HTTP '+r.status),{status:r.status});
 return await r.json()
}
function hideTip(){tip.style.display='none'}
function showTip(el,x,y){
 if(!v.data||!el)return;
 tip.innerHTML=tooltip(v,el);tip.style.display='block';
 const b=el.getBoundingClientRect();
 const px=x??b.left+b.width/2,py=y??b.top;
 tip.style.left=Math.max(6,Math.min(innerWidth-tip.offsetWidth-8,px+14))+'px';
 tip.style.top=Math.max(5,py+tip.offsetHeight+25>innerHeight?py-tip.offsetHeight-12:py+16)+'px'
}
function route(){
 if(stopped)return;
 const h=location.hash.slice(1);
 v.route=Object.hasOwn(names,h)?h:'overview';
 v.sort=v.sorts?.[v.route]||(v.route==='sessions'?'end':v.route==='costs'?'cost':'total');
 v.picked=new Set();v.pickNames={};
 v.page=1;v.search='';v.metric=v.route==='costs'?'cost':'token';v.exclude=[];
 document.body.classList.remove('menuOpen');
 if(dlg.open)dlg.close();
 if(v.data)render();
 window.scrollTo(0,0)
}
function go(next){
 if(v.route===next){render();return}
 location.hash=next
}

const client=crypto.randomUUID();
let serial=0,cursor,signature,loadedMinute,lastSaved='',saveQueue=Promise.resolve(),lastRevision=0;
function setup(){
 v.rates={...v.data.rates,...v.cfg.rates};
 v.byID=new Map();v.ids=new Map();v.labels=new Map()
}
function applyMeta(obj){
 for(const [k,[path,name]] of Object.entries(obj.projects||{})){v.ids.set(k,path);v.labels.set(k,name)}
 for(const s of obj.threads||[])v.byID.set(s.id,s);
}
function paintTheme(){document.documentElement.dataset.theme=v.cfg.theme}
function query(){
 const {route,a,b,now,sort,unit,filters,search}=v;
 if(route==='digest')return {route,now,period:v.reportPeriod||'month',anchor:v.reportAnchor||day(now)};
 const key=route==='sessions'?v.sessionMode:route==='models'?v.group:route==='overview'?v.tab:'project';
 const page=['models','projects','sessions','tasks','costs'].includes(route)?v.page:1;
 return {route,a,b,now,sort,unit,filters,search,key,page}
}
function remember(){
 const {preset,custom,filters,unit,sorts,group,sessionMode,tab}=v;
 const prefs={preset,custom,filters:{...filters},unit,sorts:{...sorts},group,sessionMode,tab};
 const id=JSON.stringify(prefs);
 if(id===lastSaved)return;
 lastSaved=id;
 saveQueue=saveQueue.then(()=>request('view',prefs)).catch(()=>{lastSaved='';toast('视图偏好未保存')})
}
function patch(base,updates){
 for(const [path,value,op] of updates){
  if(!path.length){base=value;continue}
  let target=base;
  for(let i=0;i<path.length-1;i++)target=target[path[i]];
  const k=path.at(-1);
  if(op==='append')target[k].push(...value);
  else target[k]=value
 }
 return base
}
async function render(force=false){
 if(!v.data||stopped)return;
 const id=++serial;
 v.now=Date.now();
 [v.a,v.b]=span(v.preset,v.now,v.data.stats.first,v.custom);
 if(v.unit==='hour'&&v.b-v.a>32*DAY)v.unit='day';
 if(v.b-v.a>730*DAY&&v.unit==='day'&&['overview','costs'].includes(v.route))v.unit='month';
 const p=query(),key=JSON.stringify({...p,now:0}),minute=Math.floor(v.now/60000);
 const same=signature===key&&cursor&&v.report;
 if(!same||loadedMinute!==minute||lastRevision!==revision||force){
  try{
   const res=await request('query',{...p,client,previous:same?cursor:undefined});
   if(id!==serial||stopped)return;
   if(dlg.open){pending=true;return}
   v.report=res.full??patch(v.report,res.delta);
   signature=key;cursor=res.token;loadedMinute=minute;lastRevision=revision;
   applyMeta(v.report)
  }catch(e){
   if(id!==serial)return;
   signature=null;console.error(e);toast('统计读取失败，请重试');return
  }
 }
 lastDay=day(v.now);remember();paint()
}
async function options(){
 const values=await request('options',{});
 applyMeta(values);v.options=values.options
}
function paint(){
 if(!v.data)return;
 hideTip();
 const active=document.activeElement;
 const focus=active?.dataset.act,sel=active?.dataset.sel,val=active?.dataset.value,cur=active?.id==='search'?[active.selectionStart,active.selectionEnd]:null;
 const scrolls=[...document.querySelectorAll('#page .tablebox,#plotScroll')].map(n=>[n.id,n.scrollLeft]);
 const y=scrollY;v.now=Date.now();lastDay=day(v.now);
 build(v);
 const {nav,foot,actions}=header(v);
 $('#title').textContent=names[v.route];document.title=names[v.route]+' · Codex Lens';
 for(const [id,content] of [['#nav',nav],['#sidefoot',foot],['#actions',actions],['#page',view(v)]]){
  if($(id)._last!==content){$(id).innerHTML=content;$(id)._last=content}
 }
 for(const [id,x] of scrolls){const el=document.getElementById(id);if(el)el.scrollLeft=x}
 if($('#plotScroll')){
  const key=[v.a,v.b,v.unit].join('/');
  if(key!==lastPlot)$('#plotScroll').scrollLeft=$('#plotScroll').scrollWidth;
  lastPlot=key;fitTicks()
 }else lastPlot=null;
 if(cur&&$('#search')){
  const s=$('#search');s.focus({preventScroll:true});s.setSelectionRange(...cur)
 }else if(focus||sel){
  const el=[...document.querySelectorAll('main [data-act],main [data-sel],aside [data-act]')].find(n=>focus?n.dataset.act===focus&&n.dataset.value===val:n.dataset.sel===sel);
  el?.focus({preventScroll:true})
 }
 if(y!==scrollY)window.scrollTo(0,y)
}
let lastPulse=0,detailSerial=0;
function updateNote(expired=false){
 const d=v.detail,el=$('#snapshotNote');
 if(!d||!el)return;
 d.expired=expired||!!d.expired;
 el.hidden=!(d.expired||d.rev!==lastPulse);
 if(d.expired)$('#snapshotText').textContent='快照已到期。请刷新后再翻页或导出。'
}
function forget(d){if(d?.params.snapshot)request('forget',{snapshot:d.params.snapshot}).catch(()=>{})}
function status(p){
 lastPulse=p.rev;updateNote();
 v.tray=p.tray;v.startup=p.startup;
 if(p.notice&&p.notice.at!==noticeAt&&Date.now()-p.notice.at<20000){
  noticeAt=p.notice.at;toast(p.notice.message,8500)
 }
 $('#live').innerHTML=p.error?'<i></i>等待重试':p.progress?'<i></i>建立索引中':`<i></i>实时更新 <span>· ${time(p.last,true).slice(11)}</span>`;
 $('#live').title=`每 ${p.interval} 秒检查日志`;
 const issueCount=Object.keys(v.data?.stats.errors||{}).length;
 const warn=[p.warning,p.error,issueCount?issueCount+' 份日志读取失败，请检查数据与设置。':''].filter(Boolean);
 $('#alert').textContent=warn.join(' ');
 if(!revision&&$('#progress')){
  const [n,t]=p.progress||[0,0];
  $('#progress').innerHTML=t?`正在建立索引　${n} / ${t}<progress max="${t}" value="${n}"></progress>`:'正在加载索引…'
 }
 if(scanAt&&p.last>=scanAt){
  scanAt=0;clearTimeout(scanTimer);toast('已同步本地日志')
 }
}
async function sync(){
 if(busy||stopped)return;
 busy=true;
 try{
  const p=await request('pulse');
  if(stopped)return;
  off=false;status(p);
  if(!p.rev&&!revision){clearTimeout(scanTimer);scanTimer=setTimeout(sync,300)}
  if(p.settings.privateMode&&!v.cfg?.privateMode){
   if(dlg.open)dlg.close();
   resetList();
  }
  if(dlg.open){pending=true;return}
  const pref=JSON.stringify(p.settings)!==JSON.stringify(v.cfg);
  v.settingsVersion=p.settingsVersion;
   if(pref){v.cfg=p.settings;paintTheme()}
  if(p.rev&&p.rev!==revision){
   const data=await request('data');
   if(stopped)return;
   if(dlg.open){pending=true;return}
   if(!v.data){
    const prefs=await request('view');
    Object.assign(v,prefs,{filters:{...blankFilters(),...prefs.filters}});
    v.sort=prefs.sorts[v.route]||v.sort
   }
   v.data=data;setup();revision=p.rev;await render(true);status(p)
  }else if(v.data&&(pref||!signature||lastDay!==day(Date.now())||Date.now()-v.now>60000)){
   if(pref)setup();
   await render(pref)
  }
 }catch(e){
  if(stopped)return;
  if(!off)console.error(e);
  off=true;
  $('#live').textContent='连接中断';
  $('#alert').innerHTML='本地服务未响应，正在重试。若已退出，请重新打开 Codex Lens。 '+act('retry','重试','link');
 }finally{busy=false}
}
async function save(patch){
 const changes=Object.fromEntries(Object.entries(patch).filter(([k,x])=>JSON.stringify(v.cfg[k])!==JSON.stringify(x)));
 const before=Object.fromEntries(Object.keys(changes).map(k=>[k,v.cfg[k]]));
 const btn=dlg.querySelector('.primary');
 if(btn)btn.disabled=true;
 try{
  const result=await request('settingsPatch',{version:v.settingsVersion,changes,before});
  if(result.settings.privateMode&&!v.cfg.privateMode)resetList();
  v.cfg=result.settings;v.settingsVersion=result.settingsVersion;paintTheme();setup();
  if(dlg.open)dlg.close();
  await render(true);toast('已保存')
 }catch(e){if(e.status===409){if(dlg.open)dlg.close();await sync();toast('另一个窗口已修改同一设置。未覆盖，请核对后重试。',6000)}else toast('设置未保存，请检查数据目录或连接')}
 finally{if(btn)btn.disabled=false}
}
function open(html){
 hideTip();
 if(!dlg.open)lastFocus=document.activeElement;
 dlg.innerHTML=html;
 if(!dlg.open)dlg.showModal();
 dlg.querySelector('.dlgBody').scrollTop=0;
 dlg.querySelector('button')?.focus({preventScroll:true})
}
function close(){dlg.close()}
function resetList(){v.search='';v.page=1;v.picked=new Set();v.pickNames={}}
function period(k){
 v.preset=k;
 const [a,b]=span(k,Date.now(),v.data.stats.first,v.custom);
 v.unit=b-a<=2*DAY?'hour':'day';
 resetList();if(dlg.open)close();render()
}

async function download(report=false,detail=false){
 const p=detail?v.detail.params:query();
 const items=report?reportRows(v):null;
 let blob;
 if(report){
  const body='\ufeff'+[reportHeads,...items].map(l=>l.map(safeCell).join(',')).join('\r\n');
  blob=new Blob([body],{type:'text/csv;charset=utf-8'})
 }else{
  toast('正在导出所有匹配记录…');
  const r=await fetch('csv',{method:'POST',headers:{'X-Lens':'1','Content-Type':'application/json'},body:JSON.stringify(p)});
  if(detail&&r.status===409){updateNote(true);return}
  if(!r.ok)throw Error('HTTP '+r.status);
  if(r.headers.get('X-Count')==='0'){toast('没有可导出的记录');return}
  blob=await r.blob()
 }
 const url=URL.createObjectURL(blob),a=document.createElement('a');
 a.href=url;a.download=p.task?'Codex-Lens-task.csv':'Codex-Lens_'+(report?v.unit+'_':'')+day(p.a)+'_'+day(p.b-1)+'.csv';a.click();
 setTimeout(()=>URL.revokeObjectURL(url),30000);
 toast(report?'已生成 '+num(items.length)+' 条记录':'已生成完整明细')
}
async function showTask(params,page=1){
 const seq=++detailSerial,old=v.detail;
 const rev=old&&params.snapshot?old.rev:lastPulse;
 let data;
 try{data=await request('detail',{...params,page})}
 catch(err){if(err.status===409){updateNote(true);return}if(err.status===400){toast('该任务已变更，请刷新排行');return}throw err}
 if(seq!==detailSerial||v.route!=='tasks'){if(!params.snapshot)forget({params:data});return}
 if(!params.snapshot&&old)forget(old);
 v.detail={data,params:{...params,snapshot:data.snapshot},rev};
 open(billDialog(v,modal));updateNote();
 if(page>1||params.snapshot)$('#taskTimeline')?.scrollIntoView({block:'start'})
}
async function showDetail(title,params,page=1){
 const seq=++detailSerial,old=v.detail;
 const at=old&&params.snapshot?old.rev:lastPulse;
 let data;
 try{data=await request('detail',{...params,page})}
 catch(err){if(err.status===409){updateNote(true);return}throw err}
 if(seq!==detailSerial){if(!params.snapshot)forget({params:data});return}
 if(!params.snapshot&&old)forget(old);
 applyMeta(data);
 const items=data.items.map(([sid,call])=>rows({sessions:[{...v.byID.get(sid),calls:[call]}],rates:v.data.rates},v.cfg).all[0]);
 v.detail={title,items,total:data.total,params:{...params,snapshot:data.snapshot},rev:at};v.dialogPage=data.page;
 open(detail(v));updateNote()
}
function validatePrices(){
 const rates=Object.create(null);
 for(const el of dlg.querySelectorAll('input[type=number]'))if(!el.reportValidity())return;
 for(const tr of dlg.querySelectorAll('[data-model]')){
  const model=tr.dataset.model;
  const inputs=[...tr.querySelectorAll('input')];
  if(inputs.every(e=>!e.value))continue;
  const values=inputs.map((e,i)=>e.value===''?v.data.rates[model]?.[i]:e.valueAsNumber);
  if(!values.every(Number.isFinite)){const input=inputs.find(e=>!e.value);input.focus();input.setCustomValidity('请补全三个单价');input.reportValidity();input.oninput=()=>input.setCustomValidity('');return}
  rates[model]=values
 }
 save({rates,speed:$('#speed').checked,write12:$('#write12').checked,monthly:Number($('#monthly').value)})
}


async function desktopAction(a,x,btn){
 const done=act('close','知道了','btn primary');
 const cancel=act('close','取消');
 const name=id=>esc(id.slice(0,8)+' '+id.slice(9,11)+':'+id.slice(11,13)+':'+id.slice(13,15));
 if(a==='background')return save({background:!v.cfg.background});
 if(a==='startup'){
  const result=await request('startup',{enabled:!v.startup});
  v.startup=result.enabled;await render();toast(v.startup?'下次登录 Windows 时将在后台启动':'已关闭登录启动');return
 }
 if(a==='update'){
  btn.disabled=true;btn.textContent='正在检查…';
  try{
   const result=await request('update',{});
   const t=result.available?'发现新版本 '+result.version:result.version===v.data.version?'当前已是最新版本':'当前版本高于网站稳定版';
   open(modal(t,`<p>已安装 ${esc(v.data.version)}，网站稳定版 ${esc(result.version)}。程序不会自动下载或安装更新。</p><a class="link" href="https://jqzhang.top/codex-lens/" target="_blank" rel="noopener noreferrer">查看发布说明与下载</a>`,done))
  }catch{open(modal('暂时无法检查更新','<p>请检查网络，稍后重试。离线统计仍可使用。</p>',done))}
  finally{btn.disabled=false;btn.textContent='检查更新'}
  return
 }
 if(a==='backups'){
  const items=await request('backups');
  const rows=items.map(b=>`<div class="preference"><div>${name(b.id)}<small>v${esc(b.version)} · ${(b.size/1048576).toFixed(2)} MiB${b.auto?' · 自动备份':''}</small></div>${act('chooseBackup','选择','btn',b.id)}</div>`).join('');
  return open(modal('恢复本地备份',rows||'<p>还没有备份，可以先在数据与设置中创建。</p>',cancel))
 }
 if(a==='chooseBackup')return open(modal('恢复数据库与偏好',`<p>使用 ${name(x)} 的快照替换索引和偏好，恢复前会自动备份。保留原日志和本机增量。后台、通知、保留策略、定期备份、隐私与导出字段设置不变。</p>`,cancel+act('restore','确认恢复','btn primary',x)));
 if(a==='clearCache')return open(modal('清理并重建缓存','<p>将重建索引并收缩数据库，按当前保留策略保留历史。操作前自动备份。原始日志不受影响。</p>',cancel+act('clearStorage','确认清理','btn warn')));
 if(['clearStorage','backup','restore'].includes(a)){
  await saveQueue;
  open(modal('正在处理本地数据','<p>请稍候。数据量较大时可能需要一些时间。</p>'));
  try{
   const result=await request(a==='clearStorage'?'clear':a,{id:x});
   if(a==='restore'){location.reload();return}
   if(a==='backup')return open(modal('备份完成',`<p>备份 ${name(result.id)} 已通过数据库完整性检查。</p><p><code>${v.cfg.hideNames?'已隐藏本地目录':esc(v.data.folder)+'/backups/'+esc(result.id)}</code></p>`,done));
   close();await sync();toast(result.ok?'已备份并重建缓存':'存在来源异常或统计差异，请检查账本。')
  }catch{open(modal('本地操作未完成','<p>请检查备份完整性、剩余空间和数据目录权限。原始 Codex 日志未修改。</p>',done))}
 }
}

async function handle(btn){
 const {act:a,value:x,key}=btn.dataset;
 hideTip();
 if(a.startsWith('digest'))return recapAction(a,x,{v,paint,render,toast});
 if(a==='taskBill')return showTask({...query(),search:'',task:x});
 if(a==='taskAll')return showTask({route:'tasks',task:x,fullScope:true});
 if(a==='taskPage')return showTask(v.detail.params,+x);
 if(a==='taskReload')return showTask({...v.detail.params,snapshot:undefined});
 if(a==='taskReport'){
  const p=await request('pulse');
  if(!v.detail?.data||!dlg.open)return;
  const anonymous=v.cfg.anonymousExport||v.cfg.hideNames||p.settings.anonymousExport||p.settings.hideNames;
  saveReport({...v,cfg:{...v.cfg,anonymousExport:anonymous}});toast(anonymous?'已生成匿名任务报告':'已生成任务分析报告');return
 }
 if(a==='taskClear'){v.picked=new Set();v.pickNames={};paint();return}
 if(['taskEdit','taskMerge','taskSplit'].includes(a))return open(editTask(v,a,x,modal));
 if(a==='taskCommit'){
  let taskNotes;
  try{taskNotes=changeNotes(v,x,btn.dataset.mode,$('#taskName')?.value,$('#taskTags')?.value)}
  catch(e){toast(e.message);return}
  v.picked=new Set();v.pickNames={};v.search='';v.page=1;
  return save({taskNotes})
 }
 if(controlActions.has(a)){await saveQueue;return controlAction(a,x,{v,open,request,options,save,toast,sync,close,modal,bookAction})}
 if(bookActions.has(a)){await saveQueue;return bookAction(a,x,{v,open,request,options,save,toast,sync,close})}
 switch(a){
 case 'retry':return sync();
 case 'startup':case 'background':case 'update':case 'backup':case 'backups':case 'restore':case 'chooseBackup':case 'clearCache':case 'clearStorage':return desktopAction(a,x,btn);
 case 'menu':
  document.body.classList.toggle('menuOpen');
  if(document.body.classList.contains('menuOpen'))$('#nav a')?.focus();else $('#menu').focus();
  return;
 case 'goto':return go(x);
 case 'close':return close();
 case 'theme':return save({theme:v.cfg.theme==='dark'?'light':'dark'});
 case 'privateMode':
   return save({privateMode:!v.cfg.privateMode,...(v.cfg.privateMode?{}:{hideNames:true,anonymousExport:true})});
 case 'privacy':return v.cfg.privateMode?toast('请先关闭统一隐私模式'):save({hideNames:!v.cfg.hideNames});
 case 'fields':return open(fieldPicker(v,modal));
 case 'fieldsAll':case 'fieldsSafe':
   for(const e of dlg.querySelectorAll('.fieldGrid input'))e.checked=a==='fieldsAll'||[0,10,11,14,15,16,17].includes(+e.value);return;
 case 'fieldsSave':{
   const columns=[...dlg.querySelectorAll('.fieldGrid input:checked')].map(e=>+e.value);
   return columns.length?save({exportColumns:columns}):toast('请至少选择一列')
 }
 case 'csvPreview':case 'detailPreview':{
   const p=a==='detailPreview'?v.detail.params:query();
   try{
    const content=await preview(p,modal),now=await request('pulse');
    if(now.settingsVersion!==v.settingsVersion)return toast('设置已改变，请关闭并重新预览');
    open(content)
   }catch{toast('快照已过期，请重新打开后预览')}
   return
 }
 case 'refresh':case 'rebuild':case 'forceRebuild':
  if(a==='rebuild'&&v.data.stats.retained)return open(modal('重建现有日志的索引','<p>将从现有日志重建，并按当前保留策略处理历史。操作前自动备份。</p>',act('close','取消')+act('forceRebuild','继续重建','btn warn')));
  if(dlg.open)close();
  scanAt=Date.now();toast(a==='refresh'?'正在同步…':'正在重新读取全部历史…');
  if(a==='refresh'){await request('scan',{});scanTimer=setTimeout(sync,500);return}
  scanAt=0;
  {const t=await request('rebuild',{});await sync();toast(t.ok?'已备份并重建索引':'来源异常或统计不一致，请检查账本。操作前的备份已保留。',5500)}return;
 case 'exit':return open(modal('停止本地服务','<p>所有面板将断开连接。已保存的设置和本地索引会保留。</p>',act('close','取消')+act('stop','确认停止','btn warn')));
 case 'stop':
  await request('exit',{});stopped=true;clearTimeout(toastTimer);clearTimeout(scanTimer);close();
  document.body.innerHTML='<div class="loading"><img src="logo.svg" alt=""><h2>本地服务已停止</h2><p>可以关闭此标签页。再次使用时，请重新打开 Codex Lens。</p></div>';
  return;
 case 'range':return open(picker(v));
 case 'period':return period(x);
 case 'dates':{
  const a=$('#from'),b=$('#until');
  b.setCustomValidity(b.value<a.value?'结束日期不能早于开始日期':'');
  if(!a.reportValidity()||!b.reportValidity())return;
  v.custom=[a.value,b.value];return period('custom')
 }
 case 'filter':await options();return open(filterDialog(v));
 case 'apply':
  for(const el of dlg.querySelectorAll('select'))v.filters[el.dataset.sel]=el.value;
  close();resetList();break;
 case 'clear':
  if(x==='all')v.filters=blankFilters();else v.filters[x]='';
  if(dlg.open)close();resetList();break;
 case 'unit':v.unit=x;v.page=1;break;
 case 'legend':{
  const i=+x;
  if(v.exclude.includes(i))v.exclude=v.exclude.filter(j=>i!==j);
  else if(v.exclude.length+1<metrics[v.metric].length)v.exclude.push(i);
  else v.exclude=[];
  break
 }
 case 'model':v.filters.model=x;resetList();return go('models');
 case 'tab':v.tab=x;break;
 case 'groupBy':v.group=x;resetList();break;
 case 'sessionMode':v.sessionMode=x;resetList();break;
 case 'group':
  v.filters[key]=x;resetList();return go('sessions');
 case 'detail':return showDetail(sessionName(v,x),{...query(),filters:{...v.filters,[key]:x},search:''});
 case 'bin':{
  const k=v.bins[+x].key;
  return showDetail(label(k,v.unit,true)+' · 调用明细',{...query(),a:Math.max(v.a,k),b:Math.min(v.b,add(k,1,v.unit)),search:''})
 }
 case 'one':return open(one(v,+x));
 case 'back':open(detail(v));return updateNote();
 case 'freshDetail':return showDetail(v.detail.title,{...v.detail.params,snapshot:undefined});
 case 'page':v.page=+x;await render();$('.rankbox')?.scrollIntoView({block:'start'});return;
 case 'dialogPage':return showDetail(v.detail.title,v.detail.params,+x);
 case 'export':return download();
 case 'exportReport':return download(true);
 case 'exportDetail':return download(false,true);
 case 'quotaScene':case 'forecastHorizon':case 'forecastSet':v[a]=x;paint();return;
 case 'window':v.window=x;break;
 case 'budget':return open(modal('预算与提醒',preferenceForm(v),act('close','取消')+act('saveBudget','保存设置','btn primary')));
 case 'saveBudget':{
  const prefs=readPrefs(v,dlg);if(prefs)return save(prefs);return
 }
 case 'pricing':if(v.cfg.privateMode)return toast('请先关闭统一隐私模式再编辑价格');await options();return open(priceDialog(v));
 case 'defaults':for(const input of dlg.querySelectorAll('.prices input')){input.value='';input.setCustomValidity('')}return;
 case 'savePrice':return validatePrices();
 default:return
 }
 render()
}
document.addEventListener('click',e=>{
 if(e.target.closest('#side a'))document.body.classList.remove('menuOpen');
 if(e.target===dlg){
  const b=dlg.getBoundingClientRect();
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)close()
 }
 let btn=e.target.closest('[data-act]');
 if(!btn&&e.target.closest('tr')&&!e.target.closest('button,input,a,select')&&!getSelection().toString())btn=e.target.closest('tr')?.querySelector('button[data-act]');
 if(btn&&!btn.disabled)handle(btn).catch(err=>{console.error(err);toast('操作失败，请重试')})
});
document.addEventListener('change',e=>{
 if(e.target.id==='digestDate'){
  if(!e.target.value||!e.target.checkValidity()){toast('请选择有效日期');return}
  v.reportAnchor=e.target.value;v.digestDay='';render();return
 }
 if(e.target.classList.contains('taskPick')){
  const k=e.target.dataset.task;
  v.pickNames??={};
  if(e.target.checked){v.picked.add(k);v.pickNames[k]=v.report.list.find(r=>r.k===k).name}
  else{v.picked.delete(k);delete v.pickNames[k]}
  paint();return
 }
 const k=e.target.dataset.sel;
 if(!k||dlg.open)return;
 if(k==='quotaAccount'){v.filters.account=e.target.value;resetList();render();return}
 if(k==='metric')v.exclude=[];
 if(k==='sort'){v.page=1;v.sorts[v.route]=e.target.value}
 v[k]=e.target.value;render()
});
document.addEventListener('input',e=>{
 const el=e.target;
 if(el.closest('.simulator')){movePlan(v,el);return}
 if(el.id==='search'){
  v.search=el.value;v.page=1;
  if(v.route==='tasks'){clearTimeout(v.debounce);v.debounce=setTimeout(()=>render(),200);return}
  render();return
 }
 if(el.id==='findProject'){
  const opts=dlg.querySelector('select[data-sel=project]');
  const term=el.value.trim().toLowerCase();
  for(const option of opts.options)option.hidden=!!(option.value&&term&&!option.text.toLowerCase().includes(term)&&!option.value.toLowerCase().includes(term));
  opts.value=term?[...opts.options].find(o=>o.value&&!o.hidden)?.value||'':''
 }
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'){document.body.classList.remove('menuOpen');hideTip()}
 if(e.key==='Enter'&&dlg.open&&e.target.matches('input')&&!e.isComposing)dlg.querySelector('.primary')?.click()
});
document.addEventListener('pointermove',e=>{
 if(e.pointerType==='touch'||dlg.open)return;
 const el=e.target.closest('[data-tip]');
 if(el)showTip(el,e.clientX,e.clientY);else hideTip()
});
document.addEventListener('focusin',e=>{
 const el=e.target.closest('[data-tip]');if(el&&el.matches(':focus-visible'))showTip(el);else hideTip()
});
document.addEventListener('scroll',hideTip,true);
document.addEventListener('pointerleave',hideTip);
dlg.addEventListener('close',()=>{
 if(lastFocus?.isConnected)lastFocus.focus({preventScroll:true});
 ++detailSerial;forget(v.detail);v.detail=null;
 if(pending){pending=false;sync()}
});
$('#menu').innerHTML=icon('menu');
window.addEventListener('hashchange',route);
window.addEventListener('focus',sync);
route();sync();setInterval(sync,2200);
