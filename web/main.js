import {day,span,add,within,DAY,rows,exportCSV,safeCell} from './calc.js';
import {$,icon,act,num,time,label,metrics} from './widgets.js';
import {names,initial,blankFilters,build,header,view,picker,filterDialog,priceDialog,detail,one,modal,tooltip,sessionName,listing,reportHeads,reportRows,exportItems} from './views.js';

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
 if(!r.ok)throw new Error('HTTP '+r.status);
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
 v.sort=v.route==='sessions'?'end':v.route==='costs'?'cost':'total';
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
function setup(){
 Object.assign(v,rows(v.data,v.cfg));
 v.privateIDs=new Map([...v.ids.keys()].sort().map((x,i)=>[x,String(i+1).padStart(3,'0')]))
}
function paintTheme(){document.documentElement.dataset.theme=v.cfg.theme}
function render(){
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
function status(p){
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
  if(dlg.open){pending=true;return}
  const pref=JSON.stringify(p.settings)!==JSON.stringify(v.cfg);
  if(pref){v.cfg=p.settings;paintTheme()}
  if(p.rev&&p.rev!==revision){
   const data=await request('data');
   if(stopped)return;
   if(dlg.open){pending=true;return}
   v.data=data;setup();render();revision=p.rev;status(p)
  }else if(v.data&&(pref||lastDay!==day(Date.now())||Date.now()-v.now>60000)){
   if(pref)setup();
   render()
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
 const next={...v.cfg,...patch};
 const btn=dlg.querySelector('.primary');
 if(btn)btn.disabled=true;
 try{
  await request('settings',next);v.cfg=next;paintTheme();setup();
  if(dlg.open)dlg.close();
  render();toast('已保存')
 }catch{toast('设置未保存，请检查数据目录或连接')}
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
function resetList(){v.search='';v.page=1}
function period(k){
 v.preset=k;
 const [a,b]=span(k,Date.now(),v.all[0]?.t,v.custom);
 v.unit=b-a<=2*DAY?'hour':'day';
 resetList();if(dlg.open)close();render()
}
function download(items,report=false){
 if(!items.length){toast('没有可导出的记录');return}
 const body=report?'\ufeff'+[reportHeads,...items].map(l=>l.map(safeCell).join(',')).join('\r\n'):exportCSV(items,v.cfg.hideNames);
 const url=URL.createObjectURL(new Blob([body],{type:'text/csv;charset=utf-8'}));
 const a=document.createElement('a');a.href=url;
 a.download='Codex-Lens_'+(report?v.unit+'_':'')+day(report?v.a:items[0].t)+'_'+day(report?v.b-1:items.at(-1).t)+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
 toast('已生成 '+num(items.length)+' 条记录')
}
function showDetail(title,items){
 v.detail={title,items:[...items].reverse()};v.dialogPage=1;
 open(detail(v))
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

async function handle(btn){
 const {act:a,value:x,key}=btn.dataset;
 hideTip();
 switch(a){
 case 'retry':return sync();
 case 'menu':
  document.body.classList.toggle('menuOpen');
  if(document.body.classList.contains('menuOpen'))$('#nav a')?.focus();else $('#menu').focus();
  return;
 case 'goto':return go(x);
 case 'close':return close();
 case 'theme':return save({theme:v.cfg.theme==='dark'?'light':'dark'});
 case 'privacy':return save({hideNames:!v.cfg.hideNames});
 case 'refresh':case 'rebuild':
  scanAt=Date.now();toast(a==='refresh'?'正在同步…':'正在重新读取全部历史…');
  await request(a==='refresh'?'scan':'rebuild',{});scanTimer=setTimeout(sync,500);return;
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
 case 'filter':return open(filterDialog(v));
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
 case 'detail':return showDetail(sessionName(v,x),v.current.filter(c=>c[key]===x));
 case 'bin':{
  const k=v.bins[+x].key;
  return showDetail(label(k,v.unit,true)+' · 调用明细',within(v.current,k,add(k,1,v.unit)))
 }
 case 'one':return open(one(v,+x));
 case 'back':return open(detail(v));
 case 'page':v.page=+x;render();$('.rankbox')?.scrollIntoView({block:'start'});return;
 case 'dialogPage':v.dialogPage=+x;return open(detail(v));
 case 'export':return download(exportItems(v));
 case 'exportReport':return download(reportRows(v),true);
 case 'exportDetail':return download([...v.detail.items].reverse());
 case 'window':v.window=x;break;
 case 'budget':return open(modal('预算与提醒',preferenceForm(v),act('close','取消')+act('saveBudget','保存设置','btn primary')));
 case 'saveBudget':{
  const prefs=readPrefs(v,dlg);if(prefs)return save(prefs);return
 }
 case 'pricing':return open(priceDialog(v));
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
 const k=e.target.dataset.sel;
 if(!k||dlg.open)return;
 if(k==='quotaAccount'){v.filters.account=e.target.value;resetList();render();return}
 if(k==='metric')v.exclude=[];
 if(k==='sort')v.page=1;
 v[k]=e.target.value;render()
});
document.addEventListener('input',e=>{
 const el=e.target;
 if(el.id==='search'){
  v.search=el.value;v.page=1;
  const temp=document.createElement('div');temp.innerHTML=listing(v);
  $('#results').innerHTML=temp.querySelector('#results').innerHTML;
  $('#page')._last='';return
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
 v.detail=null;
 if(pending){pending=false;sync()}
});
$('#menu').innerHTML=icon('menu');
window.addEventListener('hashchange',route);
window.addEventListener('focus',sync);
route();sync();setInterval(sync,2200);

