const assert=require('node:assert/strict');
const {DraftAutosave}=require('../web/drafts.js');
global.crypto??=require('node:crypto').webcrypto;
const clone=x=>JSON.parse(JSON.stringify(x));
const tick=async()=>{for(let n=0;n<12;n++)await Promise.resolve();};
class Node{
 constructor(){this.value='';this.dataset={};this.classList={toggle(){}};}
 querySelectorAll(){return [];}setAttribute(){}addEventListener(){}showModal(){}close(){}focus(){}
}
const doc=()=>({nodes:{},querySelector(s){return this.nodes[s]??=new Node();},addEventListener(){}});
async function scenario(kind){
 const storage=new Map();global.localStorage={getItem:k=>storage.get(k)??null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
 const a='a'.repeat(32),b='b'.repeat(32),records=new Map([
  [a,{id:a,name:'旧版本',revision:1,draft:{ids:['p1','p2'],value:10},issues:[]}],
  [b,{id:b,name:'另一个版本',revision:1,draft:{ids:['p2','p1'],value:20},issues:[]}]
 ]);let release,createdId;const ack=new Promise(r=>release=r);const calls=[];
 const api=async(path,body={})=>{
  calls.push({path,body:clone(body)});
  if(path.endsWith('/list'))return {library_key:'close-qa',drafts:clone([...records.values()])};
  if(path.endsWith('/get'))return body.id?clone(records.get(body.id)):{revision:0,draft:null,issues:[]};
  if(path.endsWith('/create')){
   createdId=body.id;const result={saved:true,id:body.id,name:body.name,revision:1,draft:clone(body.draft),issues:[],updated:'now'};
   if(kind!=='uncommitted')records.set(body.id,result);
   await ack;return clone(result);
  }
  throw Error('Unexpected write '+path);
 };
 const page=()=>{let current={ids:[],value:0};const auto=new DraftAutosave(doc(),api,{named:true,capture:()=>clone(current),restore:async r=>{current=clone(r.draft);},canSave:()=>true});return {auto,edit:v=>current.value=v,content:()=>clone(current)};};
 const first=page();await first.auto.start();await first.auto.switchTo(a);first.edit(17);first.auto.$('#draft-name-input').value='已提交但未确认';
 if(kind==='storage-unavailable')global.localStorage={getItem(){throw Error('blocked');},setItem(){throw Error('blocked');},removeItem(){throw Error('blocked');}};
 const creating=first.auto.submitName();await tick();assert.ok(createdId);
 if(kind==='deleted')records.get(createdId).deleted=1;
 if(kind==='later-choice'||kind==='switch-back'){const other=page();await other.auto.start();await other.auto.switchTo(b);if(kind==='switch-back')await other.auto.switchTo(a);}
 if(kind!=='storage-unavailable'){
  // A fresh controller has none of the creating page's in-memory state.
  const reopened=page();await reopened.auto.start();
  const expected=kind==='committed'?createdId:kind==='later-choice'?b:a;
  assert.equal(reopened.auto.id,expected,'Reopened page must recover the committed creation unless a newer explicit choice supersedes it');
  assert.ok(reopened.auto.pending);assert.deepEqual(reopened.content(),{ids:[],value:0},'Recovery still requires the photographer to confirm');
  await reopened.auto.restore();assert.deepEqual(reopened.content(),records.get(expected).draft);
  assert.equal(calls.filter(c=>c.path.endsWith('/create')).length,1,'Reopening must not send a second create');
  assert.equal(calls.filter(c=>c.path.endsWith('/save')).length,0,'Recovery must not overwrite either draft');
  assert.equal(records.get(a).draft.value,10);assert.equal(records.get(b).draft.value,20);
  clearTimeout(reopened.auto.timer);
 }
 release();await creating;clearTimeout(first.auto.timer);
 assert.equal(records.size,kind==='uncommitted'?2:3);
}
(async()=>{for(const kind of ['committed','deleted','uncommitted','later-choice','switch-back','storage-unavailable'])await scenario(kind);delete global.localStorage;console.log('Committed-but-unacknowledged creation recovers with no duplicate or overwrite; deleted/uncommitted/newer-choice/switch-back/storage guards passed');})().catch(e=>{console.error(e);process.exitCode=1;});
