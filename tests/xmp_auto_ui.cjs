const assert=require('node:assert/strict');
const {AutoXmpStatus}=require('../web/xmp-auto.js');
const defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
class Node{constructor(){this.dataset={};this.textContent='';this.innerHTML='';this.hidden=false;this.classList={toggle(){}};}}
const aid='a'.repeat(32),bid='b'.repeat(32);
function document(){const nodes={},state=new Node(),retry=new Node();state.dataset.xmpAsset=aid;state.dataset.xmpRating='3';retry.dataset.xmpAutoRetry=aid;return {hidden:false,state,retry,addEventListener(){},querySelector(s){return nodes[s]??=new Node();},querySelectorAll(s){return s==='[data-xmp-asset]'?[state]:s==='[data-xmp-auto-retry]'?[retry]:[];}};}
const report=(status,rating=3)=>({assets:[{asset_id:aid,rating,revision:1,status,message:status==='error'?'disk offline':''}],summary:{[status]:1},failures:status==='error'?[{asset_id:aid,name:'<unsafe>.ARW',message:'disk offline'}]:[]});
(async()=>{
 const doc=document(),gate=defer(),retryGate=defer(),calls=[];let first=true,next=report('writing',5);
 const api=async(route,body)=>{calls.push({route,body});if(route.endsWith('/retry'))return retryGate.promise;if(first){first=false;return gate.promise;}return next;};
 const auto=new AutoXmpStatus(doc,api);clearTimeout(auto.timer);
 const old=auto.refresh();auto.observeIntent([aid]);gate.resolve(report('saved',3));await old;
 assert.equal(auto.waiting.has(aid),true,'An older status reply cannot confirm a newly changed rating');assert.ok(!doc.state.textContent.includes('已保存'));
 await auto.refresh();assert.match(doc.state.textContent,/保存中/);assert.equal(doc.retry.hidden,true);
 next=report('error',5);await auto.refresh();assert.match(doc.state.textContent,/失败/);assert.equal(doc.retry.hidden,false);assert.match(doc.querySelector('#xmp-auto-status').textContent,/失败/);assert.ok(doc.querySelector('#xmp-auto-failures').innerHTML.includes('&lt;unsafe&gt;'));
 const retry=auto.retry(auto.failures.map(a=>a.asset_id));auto.failures.push({asset_id:bid});retryGate.resolve(report('pending',5));await retry;
 const request=calls.find(a=>a.route.endsWith('/retry'));assert.deepEqual(request.body.ids,[aid],'Retry scope cannot expand when more failures arrive');assert.ok(calls.every(a=>!a.route.includes('/xmp-sync/')),'Status UI must never create write/sync jobs');
 next=report('saved',5);await auto.refresh();assert.match(doc.state.textContent,/已保存.*5/);assert.equal(doc.retry.hidden,true);auto.dispose();
 const infoDoc=document(),empty=new AutoXmpStatus(infoDoc,async()=>({assets:[],summary:{},failures:[]}));await empty.refresh();assert.match(infoDoc.state.textContent,/尚无自动保存记录/);empty.dispose();
 const offlineDoc=document();let offline=false;const offlineAuto=new AutoXmpStatus(offlineDoc,async()=>{if(offline)throw Error('offline');return report('saved',3);});await offlineAuto.refresh();
 const beforeModal=offlineDoc.querySelector('#xmp-auto-status').textContent;const modal={contains:e=>e===offlineDoc.state};offlineDoc.activeElement={closest:()=>modal};offlineDoc.state.getAttribute=()=>'status';offline=true;await offlineAuto.refresh();
 assert.match(offlineDoc.state.textContent,/无法确认/,'An open review must expose a disconnected status instead of stale saved feedback');assert.equal(offlineDoc.querySelector('#xmp-auto-status').textContent,beforeModal,'Do not announce from the inert library');assert.equal(offlineDoc.state.dataset.xmpState,'unknown');offlineDoc.activeElement=null;offlineAuto.paint();assert.match(offlineDoc.querySelector('#xmp-auto-status').textContent,/无法确认/);offline=false;await offlineAuto.refresh();assert.match(offlineDoc.state.textContent,/已保存.*3/);offlineAuto.dispose();
 console.log('Auto XMP UI passed: stale replies, persistent errors, frozen retry, exact rating, upgrade state, offline review, inert announcements and no client-created writes');
})().catch(e=>{console.error(e);process.exitCode=1;});
