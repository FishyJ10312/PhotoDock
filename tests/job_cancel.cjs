const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const block=source.slice(source.indexOf('/* PhotoDock job history begin */'),source.indexOf('/* PhotoDock job history end */'));
const context={console};vm.createContext(context);vm.runInContext(block,context);
const JobCancellation=context.PhotoDockJobs.JobCancellation;
const id='a'.repeat(32),other='b'.repeat(32),running={id,status:'running',phase:'preparing',can_cancel:true};
async function run(name){
 let finish,calls=0;const announced=[];
 const c=new JobCancellation({post:()=>{calls++;return new Promise(resolve=>finish=resolve);},onChange(){},announce:x=>announced.push(x)});
 if(name==='pending'){
  const first=c.request(id);const second=c.request(id);assert.equal(calls,1);assert.equal(c.isPending(id),true);
  finish({id,accepted:true,status:'cancelling'});await first;await second;
  assert.equal(c.isPending(id),false);assert.equal(c.view(running).status,'cancelling');assert.equal(c.view(running).can_cancel,false);
  c.observe([{id,status:'cancelled',can_cancel:false}]);assert.equal(c.view(running).status,'cancelled');assert.match(announced.at(-1),/已停止/);
 }else if(name==='unconfirmed'){
  c.post=async()=>{throw Error('offline')};await c.request(id);
  assert.match(c.message(id),/未确认/);assert.match(c.message(id),/继续/);assert.equal(c.view(running).status,'running');assert.equal(c.isPending(id),false);
 }else if(name==='malformed'){
  c.post=async()=>({accepted:true,status:'cancelling'});await c.request(id);
  assert.match(c.message(id),/未确认/);assert.equal(c.view(running).status,'running');
 }else if(name==='saving'){
  c.post=async()=>({id,accepted:false,status:'running',reason:'已进入最终保存，完成后可查看成片'});await c.request(id);
  assert.match(c.message(id),/保存/);assert.doesNotMatch(c.message(id),/已停止/);assert.equal(c.view(running).status,'running');
 }else if(name==='late_ack'){
  const request=c.request(id);c.observe([{id,status:'cancelled',can_cancel:false}]);
  finish({id,accepted:true,status:'cancelling'});await request;
  assert.equal(c.view(running).status,'cancelled');assert.match(c.message(id),/已停止/);
  c.observe([running]);assert.equal(c.view(running).status,'cancelled');assert.equal(c.view({...running,id:other}).status,'running');
 }else if(name==='lost_ack_resolved_by_poll'){
  c.post=async()=>{throw Error('connection lost')};await c.request(id);assert.match(c.message(id),/未确认/);
  c.observe([{id,status:'cancelled',can_cancel:false}]);assert.match(c.message(id),/已停止/);assert.equal(c.view(running).status,'cancelled');
 }else if(name==='invalid'){
  await c.request('../different-task');assert.equal(calls,0);assert.equal(c.isPending('../different-task'),false);
 }else if(name==='cleanup_warning'){
  c.post=async()=>({id,accepted:true,status:'cancelled'});await c.request(id);
  c.observe([{id,status:'cancelled',can_cancel:false,error:'临时资源需要检查'}]);
  assert.match(c.message(id),/资源需要检查/);assert.match(announced.at(-1),/资源需要检查/);
 }else throw Error('unknown case');
 console.log('PASS '+name);
}
run(process.argv[2]).catch(e=>{console.error(e);process.exitCode=1});
