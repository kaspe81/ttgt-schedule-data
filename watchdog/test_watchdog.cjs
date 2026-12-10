const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname + '/Code.gs', 'utf8');
const ctx = vm.createContext({console, Date});
vm.runInContext(source, ctx);
const slot = Date.parse('2026-12-10T12:07:00Z');
const minute = 60000;
const state = {attempts:0,lastAttempt:0,done:false};
const run = (status, conclusion, event='schedule', display_title='TTGT schedule', time=slot) =>
  ({status,conclusion,event,display_title,created_at:new Date(time).toISOString()});
test('UTC slots, grace, bounded window and exact cron parity', () => {
  const slots = vm.runInContext('SLOTS.join(",")', ctx);
  const expected = [5,7,9,11,12,13,14,15,16,17,18,19].map(h=>h*60+7)
    .concat([11,12,13,14,15,16].map(h=>h*60+37)).sort((a,b)=>a-b).join(',');
  assert.equal(slots,expected);
  assert.equal(ctx.dueSlot(slot+minute),slot);
  assert.equal(ctx.dueSlot(slot+20*minute),null);
  assert.equal(ctx.dueSlot(Date.parse('2026-12-10T04:59:00Z')),null);
  assert.equal(ctx.planWatchdog(slot+minute,slot,state,[]),'idle');
  assert.equal(ctx.planWatchdog(slot+2*minute,slot,state,[]),'dispatch');
});
test('scheduled success, unrelated bootstrap, queued or running work',()=>{
  const now=slot+3*minute;
  assert.equal(ctx.planWatchdog(now,slot,state,[run('completed','success')]),'done');
  assert.equal(ctx.planWatchdog(now,slot,state,[run('completed','success','workflow_dispatch','TTGT watchdog')]),'done');
  assert.equal(ctx.planWatchdog(now,slot,state,[run('completed','success','workflow_dispatch','TTGT bootstrap')]),'dispatch');
  assert.equal(ctx.planWatchdog(now,slot,state,[run('queued',null)]),'hold');
  assert.equal(ctx.planWatchdog(now,slot,state,[run('in_progress',null,'workflow_dispatch','TTGT bootstrap')]),'hold');
  assert.equal(ctx.planWatchdog(now,slot,state,[run('completed','success','schedule','TTGT schedule',slot-minute)]),'dispatch');
});
test('bounded retry and cooldown after ambiguous delivery',()=>{
  const first={attempts:1,lastAttempt:slot+2*minute};
  assert.equal(ctx.planWatchdog(slot+6*minute,slot,first,[]),'hold');
  assert.equal(ctx.planWatchdog(slot+7*minute,slot,first,[]),'dispatch');
  assert.equal(ctx.planWatchdog(slot+13*minute,slot,{attempts:2,lastAttempt:slot+7*minute},[]),'hold');
  assert.equal(ctx.planWatchdog(slot+13*minute,slot,{...state,done:true},[]),'idle');
});
test('tick persists attempt before POST, does not repeat while queued, then completes',()=>{
  let now=slot+2*minute, runs=[], posts=0, stateAtPost=null;
  const store={WATCHDOG_ENABLED:'true',GITHUB_TOKEN:'fake-test-token'};
  const mock=vm.createContext({
    Date:class extends Date {static now(){return now;}},
    console:{log(){},warn(){}},
    PropertiesService:{getScriptProperties:()=>({getProperty:k=>store[k],setProperty:(k,v)=>{store[k]=v;}})},
    LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock(){}})},
    UrlFetchApp:{fetch:(url,opts)=>{
      if(opts.method==='post'){
        posts++;stateAtPost=JSON.parse(store.WATCHDOG_STATE);
        assert.equal(JSON.parse(opts.payload).inputs.mode,'watchdog');
        return {getResponseCode:()=>204,getContentText:()=>''};
      }
      return {getResponseCode:()=>200,getContentText:()=>JSON.stringify({workflow_runs:runs})};
    }}
  });
  vm.runInContext(source,mock);
  mock.watchdogTick();
  assert.equal(posts,1);
  assert.equal(stateAtPost.attempts,1);
  now+=minute;runs=[run('queued',null,'workflow_dispatch','TTGT watchdog')];mock.watchdogTick();
  assert.equal(posts,1);
  now+=minute;runs=[run('completed','success','workflow_dispatch','TTGT watchdog')];mock.watchdogTick();
  assert.equal(JSON.parse(store.WATCHDOG_STATE).done,true);
  mock.watchdogTick();assert.equal(posts,1);
});
