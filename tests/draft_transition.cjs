const assert=require('node:assert/strict');
const {DraftAutosave}=require('../web/drafts.js');
global.crypto??=require('node:crypto').webcrypto;
const clone=x=>JSON.parse(JSON.stringify(x));
const tick=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
class Node{
 constructor(){this.value='';this.dataset={};this.listeners={};this.classList={toggle(){}};}
 querySelectorAll(){return [];}setAttribute(){}addEventListener(k,f){this.listeners[k]=f;}
 showModal(){this.open=true;}close(){this.open=false;}focus(){}
}
const doc=()=>({nodes:{},querySelector(s){return this.nodes[s]??=new Node();},addEventListener(){}});

async function fixture(){
 let current={ids:['photo'],value:0};
 const records=new Map([['old',{id:'old',name:'旧草稿',revision:6,draft:clone(current)}]]);
 const calls=[];const createGate=deferred(),saveGate=deferred();let holdSave=true,createFailures=0;
 const api=async(path,body={})=>{
  calls.push({path,body:clone(body)});
  if(path.endsWith('/list'))return {library_key:'qa',drafts:clone([...records.values()])};
  if(path.endsWith('/get'))return body.id?{...clone(records.get(body.id)),issues:[],assets:[]}:{revision:0,draft:null,issues:[],assets:[]};
  if(path.endsWith('/create')){await createGate.promise;if(createFailures>0){createFailures--;throw Error('offline');}const saved={id:body.id,name:body.name,revision:1,draft:clone(body.draft)};records.set(body.id,saved);return {saved:true,...clone(saved),updated:'now'};}
  if(path.endsWith('/save')){if(holdSave)await saveGate.promise;const old=records.get(body.id);if(body.revision!==old.revision)return {conflict:true};old.revision++;old.draft=clone(body.draft);return {saved:true,...clone(old),updated:'now'};}
  if(path.endsWith('/rename')){const old=records.get(body.id);if(body.revision!==old.revision)throw Error('草稿已在其他窗口改变，请刷新列表后重试');old.name=body.name;old.revision++;return clone(old);}
  throw Error(path);
 };
 const auto=new DraftAutosave(doc(),api,{named:true,capture:()=>clone(current),canSave:()=>true,restore:async r=>{current=clone(r.draft);}});
 await auto.start();await auto.switchTo('old');
 return {auto,records,calls,createGate,saveGate,edit:value=>current.value=value,releaseSaves:()=>{holdSave=false;saveGate.resolve();},failNextCreate:()=>createFailures++,content:()=>clone(current)};
}

async function contracts(){
 const f=await fixture();const {auto}=f;f.edit(2);auto.$('#draft-name-input').value='新草稿';
 const create=auto.submitName();await tick();
 // Same route as the autosave timer / visibility handler firing during creation.
 const lateSave=auto.flush();await tick();f.createGate.resolve();await create;
 const newId=auto.id;f.releaseSaves();await lateSave;
 assert.equal(auto.id,newId);
 assert.equal(auto.name,'新草稿','A late old-draft save must not rename the newly created draft');
 assert.equal(auto.revision,1,'The new draft must keep its own revision');
 assert.equal(f.calls.filter(c=>c.path.endsWith('/save')).length,0,'No old autosave may start during creation');
 assert.equal(f.records.get('old').draft.value,0);
 f.edit(3);await auto.flush();assert.equal(f.records.get(newId).draft.value,3);assert.equal(f.records.get('old').draft.value,0);
 clearTimeout(auto.timer);
 // A save already in flight must finish before the new identity is created.
 const waiting=await fixture();waiting.edit(1);const oldSave=waiting.auto.flush();waiting.edit(2);
 waiting.auto.$('#draft-name-input').value='等待中的新版本';const waitingCreate=waiting.auto.submitName();await tick();
 assert.equal(waiting.calls.some(c=>c.path.endsWith('/create')),false);
 waiting.releaseSaves();await oldSave;await tick();
 assert.equal(waiting.records.get('old').draft.value,1);
 assert.equal(waiting.calls.filter(c=>c.path.endsWith('/save')).length,1);
 await waiting.auto.flush();waiting.createGate.resolve();await waitingCreate;
 assert.equal(waiting.auto.revision,1);assert.equal(waiting.records.get(waiting.auto.id).draft.value,2);
 waiting.edit(3);await waiting.auto.flush();assert.equal(waiting.records.get(waiting.auto.id).draft.value,3);
 assert.equal(waiting.records.get('old').draft.value,1);clearTimeout(waiting.auto.timer);
 // Failure leaves the prior identity and local edits intact, unlocks saving,
 // and reuses the create request id when the photographer retries.
 const failed=await fixture();failed.edit(2);failed.auto.$('#draft-name-input').value='失败重试';failed.failNextCreate();failed.createGate.resolve();
 await assert.rejects(failed.auto.submitName(),/offline/);
 assert.equal(failed.auto.applying,false);assert.equal(failed.auto.id,'old');assert.equal(failed.auto.revision,6);
 assert.equal(failed.auto.name,'旧草稿');assert.equal(failed.auto.dirty(),true);assert.equal(failed.content().value,2);
 assert.equal(failed.records.size,1);assert.ok(failed.auto.timer,'Auto-save remains scheduled after a failed create');
 await failed.auto.submitName();
 const attempts=failed.calls.filter(c=>c.path.endsWith('/create'));
 assert.equal(attempts[0].body.id,attempts[1].body.id);assert.equal(failed.records.size,2);assert.equal(failed.auto.name,'失败重试');
 clearTimeout(failed.auto.timer);
 // An active draft's title may change elsewhere without changing its content.
 const renamed=await fixture();renamed.releaseSaves();const remote=renamed.records.get('old');remote.name='其他窗口改名';remote.revision++;
 remote.draft={value:0,ids:['photo']}; // Object key order is not editing intent.
 await renamed.auto.listDrafts();await renamed.auto.rowAction('rename','old');renamed.auto.$('#draft-name-input').value='刷新后改名';
 await renamed.auto.submitName();assert.equal(renamed.auto.name,'刷新后改名');assert.equal(renamed.auto.revision,8);assert.equal(renamed.auto.pending,null);
 renamed.edit(3);await renamed.auto.flush();assert.equal(remote.draft.value,3);clearTimeout(renamed.auto.timer);
 // Refreshing metadata cannot acknowledge unseen content from another window.
 const changed=await fixture();const other=changed.records.get('old');other.name='外部新版本';other.revision++;other.draft.value=9;
 await changed.auto.listDrafts();await changed.auto.rowAction('rename','old');changed.auto.$('#draft-name-input').value='不应覆盖';
 await assert.rejects(changed.auto.submitName(),/内容|恢复/);assert.equal(changed.content().value,0);assert.equal(changed.auto.pending.draft.value,9);
 assert.equal(other.name,'外部新版本');assert.equal(changed.calls.filter(c=>c.path.endsWith('/rename')).length,0);
 await changed.auto.flush();assert.equal(other.draft.value,9);await changed.auto.restore();assert.equal(changed.content().value,9);
 await changed.auto.submitName();assert.equal(other.name,'不应覆盖');clearTimeout(changed.auto.timer);
 // For an inactive draft, the explicit refreshed list supplies the new version.
 const inactive=await fixture();inactive.records.set('other',{id:'other',name:'未打开草稿',revision:1,draft:{ids:['photo'],value:4}});
 await inactive.auto.listDrafts();await inactive.auto.rowAction('rename','other');inactive.auto.$('#draft-name-input').value='非当前改名';inactive.records.get('other').revision++;
 await assert.rejects(inactive.auto.submitName(),/刷新列表/);await inactive.auto.listDrafts();await inactive.auto.submitName();
 assert.equal(inactive.records.get('other').name,'非当前改名');assert.equal(inactive.auto.id,'old');assert.equal(inactive.auto.revision,6);assert.equal(inactive.content().value,0);
 console.log('Save-as ordering/retry, refreshed rename versions and unseen-content protection passed');
}

async function httpContract(){
 const input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
 const post=async(path,body={})=>{const response=await fetch(input.url+path,{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':input.token},body:JSON.stringify(body)});const value=await response.json();if(!response.ok)throw Error(value.error);return value;};
 const oldId='a'.repeat(32);let current=clone(input.draft);
 await post('/api/drafts/create',{id:oldId,name:'旧版本',draft:current});
 for(const [revision,feather] of [[1,9],[2,10]]){current.options.feather=feather;await post('/api/drafts/save',{id:oldId,revision,draft:current});}
 const createGate=deferred(),saveAck=deferred();let saves=0;
 const api=async(path,body)=>{if(path.endsWith('/create'))await createGate.promise;const result=await post(path,body);if(path.endsWith('/save')){saves++;await saveAck.promise;}return result;};
 const auto=new DraftAutosave(doc(),api,{named:true,capture:()=>clone(current),canSave:()=>true,restore:async r=>{current=clone(r.draft);}});
 await auto.start();await auto.switchTo(oldId);current.options.feather=17;auto.$('#draft-name-input').value='新版本';
 const creating=auto.submitName();await tick();const timerFlush=auto.flush();createGate.resolve();await creating;
 const newId=auto.id;saveAck.resolve();await timerFlush;
 assert.equal(auto.name,'新版本');assert.equal(auto.revision,1);assert.equal(saves,0);
 current.options.feather=19;await auto.flush();assert.equal(auto.revision,2);
 const old=await post('/api/drafts/get',{id:oldId}),saved=await post('/api/drafts/get',{id:newId});
 assert.equal(old.draft.options.feather,10);assert.equal(old.revision,3);
 assert.equal(saved.draft.options.feather,19);assert.equal(saved.revision,2);
 clearTimeout(auto.timer);
 console.log(JSON.stringify({old_id:oldId,new_id:newId,old_revision:old.revision,new_revision:saved.revision,old_feather:10,new_feather:19,only_expected_new_save:saves===1}));
}
(process.argv[2]==='--http'?httpContract():contracts()).catch(e=>{console.error(e);process.exitCode=1;});
