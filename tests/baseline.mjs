// Run against the v1.2.0 calc.js, after the legacy executable benchmark.
import {readFileSync} from 'node:fs';
import {gunzipSync} from 'node:zlib';
import {rows,group,compare,sum,span,within,buckets} from '../web/calc.js';
const now=Date.now();
const start=performance.now();
const blob=JSON.parse(gunzipSync(readFileSync(process.argv[2])));
const {all}=rows(blob,{rates:{}});
console.log('Decoded and priced',all.length,'records in',Math.round(performance.now()-start),'ms');
for(const [kind,n] of [['overview',14],['id',30],['project',90],['model',30],['reports',366],['filtered',14]]){
 const [a,b]=span(String(n),now,0);
 const ms=[];
 let total;
 for(let i=0;i<25;i++){
  const tic=performance.now();
  const base=kind==='filtered'?all.filter(c=>c.model==='gpt-6.3-astra'):all;
  const items=within(base,a,b);
  total=sum(items).total;
  buckets(items,a,b,'day');
  group(items,'model');
  if(['overview','filtered'].includes(kind)){
   for(const u of ['day','week','month'])compare(base,now,u);
   group(items,'project')
  }else if(kind!=='reports')group(items,kind);
  ms.push(performance.now()-tic)
 }
 ms.sort((a,b)=>a-b);
 console.log(kind,'total',total,'p50/p95 ms',ms[12].toFixed(2),ms[23].toFixed(2))
}
