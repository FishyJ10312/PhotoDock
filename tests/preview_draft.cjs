const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const harnessSource=fs.readFileSync(path.join(__dirname,'studio_readiness.cjs'),'utf8').split('async function run(name)')[0];
const harnessModule={exports:{}};
vm.runInNewContext(harnessSource+'\nmodule.exports=harness;', {require,__dirname,module:harnessModule});
const harness=harnessModule.exports,A='a'.repeat(32),B='b'.repeat(32),C='c'.repeat(32);
const job=id=>({id,status:'done',preview:true});
const message=h=>h.node('#preview-feedback').textContent;
async function tracked(h,id=A){h.sendWith(async()=>({id}));h.reply.jobs=[job(id)];await h.api.compose(true);}
async function run(name){
 const h=harness();
 if(name==='edit'){
  await tracked(h);assert.match(message(h),/当前选片和参数已有预览/);
  h.node('#feather-input').value='20';h.api.update();assert.match(message(h),/参数已变化.*旧预览/);
  assert.equal(h.node('#compose-btn').disabled,false,'A stale preview must advise without forcing another preview');
  await h.api.compose(false);assert.equal(h.calls.at(-1)[1].feather,.2);assert.equal(h.calls.at(-1)[1].format,'png');
  assert.equal(h.calls[0][1].feather,.08,'Old submission must retain its parameters');
  h.node('#feather-input').value='8';h.api.update();assert.match(message(h),/当前选片和参数已有预览/,'Returning to the same effective settings can reuse the preview');
  h.api.select(['1','0']);assert.match(message(h),/参数已变化.*旧预览/,'Selection order changes the main frame');
 }else if(name==='pending'){
  let finish;h.sendWith(()=>new Promise(resolve=>finish=resolve));
  const first=h.api.compose(true);h.node('#feather-input').value='20';h.api.select(['1','0']);
  await assert.rejects(h.api.compose(true),/正在提交/);assert.equal(h.calls.length,1);
  h.reply.jobs=[job(A)];finish({id:A});await first;
  assert.match(message(h),/参数已变化.*旧预览/,'Late acceptance cannot claim that the changed draft was previewed');
  assert.deepEqual(Array.from(h.calls[0][1].ids),['0','1']);assert.equal(h.calls[0][1].feather,.08);
 }else if(name==='history'){
  h.reply.jobs=[job(A)];h.api.update();assert.match(message(h),/历史预览.*尚未.*核对/,'Reloaded history must not be declared current without a snapshot');
  await tracked(h,B);assert.match(message(h),/当前选片和参数已有预览/);
  h.reply.jobs=[job(C),job(B)];h.api.update();assert.match(message(h),/历史预览.*尚未.*核对/,'A different newest preview must not inherit another job snapshot');
 }else if(name==='scope'){
  h.node('#fusion-mode').value='clean';h.node('#people-check').checked=true;h.node('#small-people-check').checked=true;
  h.node('#preserve-motion-check').checked=true;h.api.select(['0','1','2','3','4']);await tracked(h);
  assert.match(message(h),/当前选片和参数已有预览/);
  h.api.region([.2,.2,.6,.6]);h.api.update();
  assert.match(message(h),/当前选片和参数已有预览/,'An inactive region does not change the submitted operation');
  h.node('#shadow-check').checked=true;h.api.update();
  assert.match(message(h),/参数已变化.*旧预览/,'Attached-shadow cleanup changes the water-preserving operation');
  h.node('#shadow-check').checked=false;h.api.update();
  assert.match(message(h),/当前选片和参数已有预览/,'Returning to the original shadow option reuses the exact preview');
  h.node('#small-people-check').checked=false;h.api.update();assert.match(message(h),/参数已变化.*旧预览/);
  h.node('#small-people-check').checked=true;h.node('#align-check').checked=true;h.api.update();assert.match(message(h),/参数已变化.*旧预览/);
  h.node('#align-check').checked=false;h.node('#export-format').value='jpg';h.api.update();assert.match(message(h),/参数已变化.*旧预览/);
 }else throw Error('Unknown preview draft contract');
 console.log('Preview draft contract passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
