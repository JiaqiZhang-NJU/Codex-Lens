import assert from 'node:assert/strict';
import {add,day,charge,span,floor,rows,sum,group,compare,buckets,exportCSV,safeCell,HOUR} from '../web/calc.js';
const cfg={rates:{},speed:false,write12:false};
const prices={'gpt-test':[8,.4,40],'deepseek-v4-flash':[.15,.003,.6]};
const c={model:'gpt-test',i:200000,c:120000,w:10000,o:8000,q:2000,tier:'priority'};
const near=(x,y)=>assert.ok(Math.abs(x-y)<1e-8,`${x} != ${y}`);
near(charge(c,prices,cfg).total,(70000*8+120000*.4+10000*10+8000*40)/1e6);
near(charge(c,prices,{...cfg,speed:true}).total,charge(c,prices,cfg).total*2);
assert.equal(charge({...c,i:272000},prices,cfg).long,false);
near(charge({...c,i:272001},prices,cfg).total,(142001*16+120000*.8+10000*20+8000*60)/1e6);
assert.equal(charge({...c,model:'other'},prices,cfg),null);
const bill=t=>charge({...c,model:'deepseek-v4-flash',t:Date.parse(t)},prices,cfg).total;
near(bill('2026-12-31T02:00:00Z'),2*bill('2026-12-31T04:00:00Z'));
near(bill('2026-12-31T02:00:00Z'),2*bill('2026-12-27T02:00:00Z'));
const now=+new Date(2026,11,31,16,15);
assert.equal(day(floor(now,'week')),'2026-12-28');
assert.equal(day(add(now,-1,'month')),'2026-11-30');
assert.equal(day(add(+new Date(2024,2,31),-1,'month')),'2024-02-29');
assert.deepEqual(span('14',now,0).map(day),['2026-12-18','2027-01-01']);
assert.deepEqual(span('custom',now,0,['2026-01-01','2026-12-31']).map(day),['2026-01-01','2027-01-01']);
const sample={id:'XX',kind:'main',path:'C:/tmp/one',provider:'openai',calls:[[-36,-1,0].flat()].flat().map((n,i)=>[now+n*HOUR,i===0?'unknown':'gpt-test','high','default',1000,300,100,100,10,'turn',0])};
const {all}=rows({sessions:[sample],rates:prices},cfg);
assert.equal(all[0].total,1100);
assert.equal(group(all,'model')[0].total,2200);
assert.equal(sum(all).missing,1);
assert.equal(sum(all).unknown,1100);
assert.equal(sum(all).total,3300);
assert.equal(sum(all).q,30);
assert.equal(compare(all,now,'day').pct,100);
assert.equal(buckets(all,...span('14',now,0),'day').length,14);
assert.equal(buckets(all,...span('14',now,0),'day').at(-1).n,2);
assert.ok(!exportCSV(all,true).includes('C:/tmp'));
assert.ok(exportCSV(all,false).includes('C:/tmp'));
assert.equal(safeCell('=bad'),'"\'=bad"');
assert.equal(safeCell('a"b'),'"a""b"');
console.log('Date ranges, changes, prices, aggregations and CSV verified.');
const switched={...sample,provider:'custom',calls:[
 [now,'gpt-test','high','default',100,10,0,50,5,'t1',0,'openai','fake1','plan','C:/before'],
 [now+1,'deepseek-v4-flash','low','priority',100,10,0,50,1,'t2',0,'custom','fake2','api','C:/after']
]};
const mapped=rows({sessions:[switched],rates:prices},cfg).all;
assert.deepEqual(mapped.map(x=>[x.provider,x.billing,x.project]),[['openai','plan','c:/before'],['custom','api','c:/after']]);
assert.equal(group(mapped,'account').length,2);
assert.ok(exportCSV(mapped,false).includes('FAKE1'));
assert.ok(!exportCSV(mapped,true).includes('FAKE1'));


import {budget} from '../web/quota.js';
const week={minutes:10080,reset:now+144*HOUR,used:63,today:{spent:8.32}};
const config={budgets:{}},q={time:now,account:'test'};
const b=budget(q,week,config,now);
assert.equal(b.suggest.toFixed(2),'6.17');
assert.equal(b.over.toFixed(2),'2.15');
config.budgets['test/10080']=9;
assert.equal(budget(q,week,config,now).over.toFixed(2),'-0.68');
assert.equal(budget(q,week,config,now+7*HOUR).spent,null);
assert.equal(budget(q,week,config,week.reset).valid,false);
console.log('Dynamic budget, overrides, staleness and reset verified.');

import {simulate} from '../web/personal.js';
const planned=simulate(37,5.75,8,5);
assert.equal(planned.balance,0);
assert.equal(planned.gap,14);
assert.equal(planned.ceiling.toFixed(2),'5.57');
assert.equal(simulate(37,5.75,0,5).balance,37);
assert.equal(simulate(37,5.75,3,5).gap,0);
console.log('Quota scenarios, reserve targets and hourly/day budget simulation verified.');
