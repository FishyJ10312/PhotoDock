const assert=require('node:assert/strict');
const {XmpSync}=require('../web/xmp-sync.js');
const defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
class Node{
 constructor(){this.hidden=false;this.disabled=false;this.listeners={};this.classList={toggle(){}};this.open=false;}
 addEventListener(k,f){this.listeners[k]=f;}replaceChildren(){this.innerHTML='';}showModal(){this.open=true;}close(){this.open=false;this.listeners.close?.();}
}
const document=()=>({nodes:{},querySelector(s){return this.nodes[s]??=new Node();}});
const asset=(id,revision=1)=>({id:id.repeat(32),rating_revision:revision});
const ready={id:'c'.repeat(32),status:'ready',total:2,checked:2,syncable:2,completed:0,failed:0,skipped:0,items:[{id:'a'.repeat(32),name:'<unsafe>.ARW',rating:3,action:'create',status:'planned'}]};
(async()=>{
 const doc=document(),gate=defer(),calls=[];let failApply=true;
 const api=async(route,body)=>{calls.push({route,body});if(route.endsWith('/plan'))return gate.promise;if(route.endsWith('/apply')&&failApply)throw Error('reply lost');return {...ready,status:'done',completed:2,message:'XMP saved'};};
 const sync=new XmpSync(doc,api),original=[asset('a'),asset('b')];const pending=sync.open(original);await sync.open([asset('d')]);original[0].rating_revision=7;
 assert.equal(calls.length,1,'A second opener cannot replace a pending selection');assert.equal(calls[0].body.items.length,2);assert.equal(calls[0].body.items[0].revision,1);
 sync.root.close();gate.resolve(ready);await pending;assert.equal(calls.length,1,'Closing cannot apply or restart a task');assert.equal(sync.task.id,ready.id);
 assert.ok(doc.querySelector('#xmp-items').innerHTML.includes('&lt;unsafe&gt;'));assert.ok(!doc.querySelector('#xmp-items').innerHTML.includes('<unsafe>'));
 assert.equal(doc.querySelector('#xmp-apply').disabled,false);
 await sync.act('apply');assert.equal(calls.filter(x=>x.route.endsWith('/apply')).length,1);assert.match(doc.querySelector('#xmp-status').textContent,/刷新原任务/);assert.equal(sync.task.id,ready.id);
 await sync.refresh();assert.equal(calls.at(-1).route,'/api/xmp-sync/status');assert.equal(calls.at(-1).body.id,ready.id);assert.equal(sync.task.status,'done');assert.equal(doc.querySelector('#xmp-apply').disabled,true);
 await sync.act('apply');assert.equal(calls.filter(x=>x.route.endsWith('/apply')).length,1,'A completed batch cannot be applied again by the client');
 const zeroDoc=document(),zero=new XmpSync(zeroDoc,async()=>({...ready,items:[{...ready.items[0],rating:0}]}));await zero.open([asset('a')]);assert.match(zeroDoc.querySelector('#xmp-summary').textContent,/写入 0.*清除 XMP/);zero.root.close();
 const history=new XmpSync(document(),async(route)=>{assert.equal(route,'/api/xmp-sync/latest');return {task:{...ready,status:'interrupted'}};});
 await history.history();assert.equal(history.task.status,'interrupted');assert.equal(history.$('#xmp-apply').disabled,true);assert.equal(history.$('#xmp-recheck').hidden,true);history.root.close();
 console.log('XMP UI passed: frozen pending selection, uncertain acknowledgement recovery, no automatic writes, escaped results and restart history');
})().catch(e=>{console.error(e);process.exitCode=1;});
