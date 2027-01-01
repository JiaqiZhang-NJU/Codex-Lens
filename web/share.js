// Both formats use the same allow-listed statistics and geometry. Never serialize the UI, filters or local state.
import {esc,num,pct,short,money} from './widgets.js';
import {pad} from './calc.js';

export const periods={day:'日报',week:'周报',month:'月报',year:'年报'};
export function heading(r){
 const stamp=r.period==='year'?r.start.slice(0,4)+' 年度':r.period==='month'?r.start.slice(0,7):r.start;
 return stamp+(r.period==='year'?'使用报告':' 使用'+periods[r.period])
}
export function tone(amount,peak){
 const s=amount/(peak||1);
 return s>.65?4:s>.32?3:s>.1?2:s>0?1:0
}

const W=1000,H=1414,ink='#142743',blue='#2458d8',green='#087e77',muted='#546781',paper='#ffffff',line='#e4ebf6';
const ramp=['#eaf0f8','#d8e5ff','#96b7ff','#5483ea','#244fb9'];
const font='"Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif';
const amount=x=>x.n&&x.n===x.missing?'未计价':money(x.cost)+(x.missing?' *':'');

export function layout(r){
 const items=[],s=r.summary;
 const rect=(x,y,w,h,color)=>items.push({x,y,w,h,color});
 function text(x,y,value,size=18,color=ink,bold=false,max=950-x){
  const txt=String(value);
  const units=Array.from(txt).reduce((a,c)=>a+(/[\u0000-\u007f]/.test(c)?.64:1.06),0);
  items.push({x,y,txt,size:Math.min(size,Math.floor(max*10/Math.max(1,units))/10),color,bold})
 }
 const rule=y=>rect(50,y,900,1,line);
 rect(0,0,W,H,paper);rect(0,0,W,10,blue);
 text(50,61,'CODEX LENS',22,blue,true);
 text(753,61,'本地报告  /  匿名导出',17,muted);
 text(50,125,heading(r),41,ink,true);
 text(606,123,r.start+'  至  '+r.through,20,muted);
 rect(50,160,900,134,'#f1f5fd');
 for(const [x,k,label,note,w] of [
   [73,'总 Token',num(s.total),num(s.n)+' 次调用',242],
   [335,'活跃天数',r.active+' 天','最长连续 '+r.best+' 天',171],
   [521,'API 等值估算',amount(s),'未计价 '+num(s.missing)+' 次',195],
   [735,'Token 计价率',pct(s.total-s.unknown,s.total),'调用计价率 '+pct(s.n-s.missing,s.n),192]]){
  text(x,197,k,17,muted);text(x,243,label,31,x===73?blue:ink,true,w);text(x,276,note,16,muted,false,w)
 }
 text(52,335,'输入 '+num(s.i),18,ink,false,198);
 text(270,335,'其中缓存 '+num(s.c),18,muted,false,245);
 text(530,335,'输出 '+num(s.o),18,ink,false,184);
 text(733,335,'其中推理 '+num(s.q),18,muted,false,211);
 rule(364);
 const daily=r.period==='day';
 text(50,413,daily?'每小时用量':'每日用量',24,ink,true);
 text(386,411,'用量最高  '+(daily?pad(r.peak)+':00':r.peakDay)+'   /   '+num(daily?r.hours[r.peak]:r.peakTokens)+' Token',18,muted);
 if(r.period==='year'){
  const first=r.days[0].weekday,dx=866/Math.ceil((r.days.length+first)/7);
  for(const j of [0,2,4,6])text(50,476+j*16,'一二三四五六日'[j],13,muted);
  r.days.forEach((d,i)=>{
    const x=84+Math.floor((first+i)/7)*dx;
    if(d.date.endsWith('-01'))text(x,450,Number(d.date.slice(5,7))+'月',14,muted);
    rect(x,464+d.weekday*16,dx-2,14,d.future?'#fafbfe':ramp[tone(d.total,r.peakTokens)])
  });
  text(50,615,'单日 Token',15,muted);text(155,615,'少',15,muted);
  ramp.forEach((color,i)=>rect(183+i*21,601,16,16,color));
  text(298,615,'多',15,muted)
 }else{
  const bins=daily?r.hours:r.days.map(d=>d.total),max=Math.max(...bins,1),step=900/bins.length;
  bins.forEach((n,i)=>{
   const h=n?Math.max(2,126*n/max):0,x=50+i*step;
   rect(x+step*.13,575-h,.74*step,h,n===max?blue:'#9abaff');
   if(daily?i%3===0:r.period==='week'||i%3===0)text(x+step*.15,610,daily?pad(i)+':00':r.days[i].date.slice(r.period==='week'?5:8),16,muted)
  });
  rect(50,576,900,1,line)
 }
 if(!daily)text(503,615,'活跃高峰  '+pad(r.peak)+':00–'+pad(r.peak+1)+':00  /  '+num(r.hours[r.peak])+' Token',16,muted);
 rule(642);
 text(50,692,'模型成本',24,ink,true);text(388,690,'按 Token 排序，列出前五项。自定义模型合并为其他模型。',16,muted);
 const cols=[50,325,470,685,819,955];
 function modelRow(i,row){
  row.forEach((v,j)=>text(cols[j],736+i*38,v,i?18:16,i?ink:muted,false,cols[j+1]-12))
 }
 modelRow(0,['模型','调用','Token','计价率','API 等值']);
 r.models.slice(0,5).forEach((m,i)=>modelRow(i+1,[m.model,num(m.n),num(m.total),pct(m.total-m.unknown,m.total),amount(m)]));
 rule(954);
 text(50,1001,'项目用量',24,ink,true);text(515,1001,'任务用量',24,ink,true);
 text(664,999,'已归集 '+num(r.taskCount)+' 项  /  '+pct(r.assigned,s.total)+' Token',16,muted);
 for(const [x,kind,rows,color] of [[50,'项目',r.projectRanks,blue],[515,'任务',r.leaders,green]]){
  if(!rows.length)text(x,1054,'本期暂无可归集的记录',17,muted);
  rows.slice(0,5).forEach((m,i)=>{
   const y=1051+i*40;
   text(x,y,kind+' '+pad(i+1),17,muted);rect(x+82,y-12,153,10,line);
   rect(x+82,y-12,153*m.total/(rows[0].total||1),10,color);
   text(x+250,y,num(m.total)+' Token',17,ink,false,180)
  })
 }
 rule(1245);
 text(50,1284,'按本地日期汇总，编号只在本期有效。任务中有 '+num(r.inferred)+' Token 按时间推断，'+num(r.manual)+' 次调用由人工指定。',16,muted);
 text(50,1317,'API 等值按已知单价估算，与订阅账单可能不同。星号表示含未计价调用。计价率按 Token 计算。',16,muted);
 text(50,1372,'Codex Lens   /   '+periods[r.period],17,blue,true);
 text(767,1372,'仅含汇总数据    /    1 页',15,muted);
 return items
}

export function html(r){
 const shapes=layout(r).map(a=>a.txt===undefined?
  `<rect x="${a.x}" y="${a.y}" width="${a.w}" height="${a.h}" fill="${a.color}"/>`:
  `<text x="${a.x}" y="${a.y}" font-size="${a.size}" font-weight="${a.bold?700:400}" fill="${a.color}">${esc(a.txt)}</text>`);
 return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>Codex Lens · ${esc(heading(r))}</title><style>
body{margin:0 auto;max-width:1000px;background:#f2f5fb;font-family:${font}}svg{display:block;width:100%;height:auto}
@page{size:A4;margin:0}@media print{body{max-width:none}svg{width:100%;max-height:100vh}}
</style><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" role="document" aria-label="匿名用量报告">
${shapes.join('\n')}</svg></html>`
}

// The page image fixes CJK rendering on other machines. A Unicode layer keeps numbers and labels searchable.
// Each character in the PDF string represents one byte, including the JPEG stream and xref offsets.
const hex=c=>c.charCodeAt(0).toString(16).padStart(4,'0').toUpperCase();
export function pdf(items,jpeg){
 const chars=new Set(),ops=['q 595 0 0 842 0 0 cm /Im0 Do Q'];
 for(const a of items){
  if(!a.txt)continue;
  const codes=a.txt.split('').map(hex);
  codes.forEach(c=>chars.add(c));
  ops.push(`BT /F1 ${(a.size*595/W).toFixed(2)} Tf 3 Tr 1 0 0 1 ${(a.x*595/W).toFixed(2)} ${(842-a.y*842/H).toFixed(2)} Tm <${codes.join('')}> Tj ET`)
 }
 const cm=['/CIDInit /ProcSet findresource begin','12 dict begin','begincmap',
  '/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def',
  '/CMapName /LensUnicode def','/CMapType 2 def','1 begincodespacerange','<0000> <FFFF>','endcodespacerange'];
 const codes=Array.from(chars);
 for(let i=0;i<codes.length;i+=90){
  const chunk=codes.slice(i,i+90);
  cm.push(chunk.length+' beginbfchar',...chunk.map(c=>`<${c}> <${c}>`),'endbfchar')
 }
 cm.push('endcmap','CMapName currentdict /CMap defineresource pop','end','end');
 const stream=(s,extra='')=>`<< ${extra} /Length ${s.length} >>\nstream\n${s}\nendstream`;
 const objects=[
  '<< /Type /Catalog /Pages 2 0 R >>',
  '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
  '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im0 4 0 R >> /Font << /F1 6 0 R >> >> /Contents 5 0 R >>',
  stream(jpeg,`/Type /XObject /Subtype /Image /Width ${W*2} /Height ${H*2} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode`),
  stream(ops.join('\n')),
  '<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [7 0 R] /ToUnicode 8 0 R >>',
  '<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> /FontDescriptor 9 0 R /DW 1000 /W [1 95 550] >>',
  stream(cm.join('\n')),
  '<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 >>'
 ];
 const offsets=['0000000000 65535 f '];
 let bytes='%PDF-1.4\n%\xE2\xE3\xCF\xD3\n';
 objects.forEach((obj,i)=>{
  offsets.push(String(bytes.length).padStart(10,'0')+' 00000 n ');
  bytes+=`${i+1} 0 obj\n${obj}\nendobj\n`
 });
 bytes+=`xref\n0 ${offsets.length}\n${offsets.join('\n')}\ntrailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${bytes.length}\n%%EOF\n`;
 return Uint8Array.from(bytes,c=>c.charCodeAt(0))
}

function renderPDF(r){
 const canvas=document.createElement('canvas');
 canvas.width=W*2;canvas.height=H*2;
 const ctx=canvas.getContext('2d',{alpha:false}),items=layout(r);
 ctx.scale(2,2);
 for(const a of items){
  ctx.fillStyle=a.color;
  if(a.txt===undefined)ctx.fillRect(a.x,a.y,a.w,a.h);
  else{ctx.font=(a.bold?'700 ':'400 ')+a.size+'px '+font;ctx.fillText(a.txt,a.x,a.y)}
 }
 return pdf(items,atob(canvas.toDataURL('image/jpeg',.96).split(',')[1]))
}

export function saveRecap(r,ext){
 if(!r.summary.n||!['pdf','html'].includes(ext))return;
 const pdfFile=ext==='pdf';
 const url=URL.createObjectURL(new Blob([pdfFile?renderPDF(r):html(r)],{type:pdfFile?'application/pdf':'text/html;charset=utf-8'}));
 const a=document.createElement('a');
 a.href=url;a.download=`Codex-Lens-${r.period}-${r.start}.${ext}`;a.click();
 setTimeout(()=>URL.revokeObjectURL(url),30000)
}
