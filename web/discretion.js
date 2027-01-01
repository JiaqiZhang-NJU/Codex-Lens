import {esc,act} from './widgets.js';

export function modelLabel(v,k){
 return !v.cfg.privateMode||Object.hasOwn(v.data.rates,k)?k:'其他模型'
}

export function fieldPicker(v,modal){
 const keys=[
    "本地时间",
    "项目目录",
    "会话 ID",
    "父会话 ID",
    "轮次 ID",
    "角色",
    "提供方",
    "模型",
    "推理强度",
    "服务档位",
    "输入",
    "缓存命中",
    "缓存写入",
    "未命中输入(含写入)",
    "输出",
    "其中推理",
    "总 Token",
    "API 等值 USD",
    "记录来源",
    "账号代号",
    "计费来源",
];
 const selected=v.cfg.exportColumns;
 const inputs=keys.map((label,i)=>{
  const masked=v.cfg.anonymousExport&&[1,2,3,4,6,8,9,19].includes(i)||i===1&&v.cfg.hideNames;
  return '<label><input type="checkbox" value="'+i+'" '+(selected.includes(i)?'checked':'')+'>'+esc(label)+(masked?'<small>留空</small>':'')+'</label>'
 }).join('');
 return modal('明细导出字段','<p>适用于所有调用和任务 CSV，按原顺序排列。隐私规则始终优先。汇总 CSV 只包含时间和汇总指标。</p><div class="fieldGrid">'+inputs+'</div><p>保存后，可在明细或任务账单中先查看实际导出样本。</p>',
 act('fieldsAll','全选')+act('fieldsSafe','常用指标')+act('fieldsSave','保存字段','btn primary'),true)
}

export async function preview(params,modal){
 const p=await fetch('csv',{method:'POST',headers:{'X-Lens':'1','Content-Type':'application/json'},body:JSON.stringify({...params,preview:true})});
 if(!p.ok)throw Error();
 return modal('隐私预览 · 调用 CSV','<p>按当前设置显示表头和最多三条真实数据，仅在本机预览。分享前请确认空白列和日期精度。</p><pre class="csvPreview">'+esc(await p.text())+'</pre>',act('close','完成','btn primary'),true)
}
