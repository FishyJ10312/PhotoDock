/* Real BatchRatings controller + real isolated HTTP, with a minimal DOM seam. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {BatchRatings}=require('../web/batch_ratings.js');
const cfg=JSON.parse(fs.readFileSync(0,'utf8'));
const clone=x=>JSON.parse(JSON.stringify(x));
class Node{constructor(){this.attrs={};this.classList={toggle(){}};}setAttribute(k,v){this.attrs[k]=v;}}
const nodes=new Map(),doc={querySelector:s=>{if(!nodes.has(s))nodes.set(s,new Node());return nodes.get(s);},querySelectorAll:()=>[]};
const trace=[];
async function api(route,body){
 const response=await fetch(cfg.url+route,{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':cfg.token},body:JSON.stringify(body)});
 const data=await response.json();trace.push({route,body:clone(body),status:response.status});
 if(!response.ok)throw Error(data.error||'Request failed');return data;
}
(async()=>{
 const info=async()=>Promise.all(cfg.ids.map(id=>api('/api/review/info',{id})));
 let page=await info(),saved=[];
 const batch=new BatchRatings(doc,api,{rows:()=>page,render(){},onSaved:rows=>saved.push(clone(rows))});
 batch.enabled=true;batch.selectPage();
 const before=clone([...batch.selected.values()]);
 await batch.rate(5);
 const afterFirst=await info();
 assert.deepEqual(afterFirst.map(a=>a.rating),cfg.mode==='before_failure'?[0,0]:[5,5]);
 assert.equal(batch.busy,false);assert.equal(doc.querySelector('#batch-clear').disabled,false);
 // An incomplete acknowledgement cannot authorize a local revision advance.
 assert.equal(saved.length,0,'Incomplete/unconfirmed response must not invoke onSaved or show success');
 assert.deepEqual([...batch.selected.values()],before,'Unconfirmed write must keep the exact ids and original revisions');
 assert.doesNotMatch(doc.querySelector('#batch-status').textContent,/已为 .*标记/,'Must not report confirmed success for an incomplete acknowledgement');
 const initialMessage=doc.querySelector('#batch-status').textContent;
 page=await info();batch.paint();
 assert.deepEqual([...batch.selected.values()],before,'A fresh list alone must not rebase an uncertain selection');
 if(cfg.external){
  await api('/api/review/rating',{id:cfg.ids[1],rating:2,revision:1});
  await batch.rate(5);
  assert.deepEqual((await info()).map(a=>a.rating),[5,2],'An external change must reject the entire retry');
  assert.deepEqual([...batch.selected.values()],before);assert.equal(saved.length,0);
  assert.match(doc.querySelector('#batch-status').textContent,/其他窗口/);
  // Explicit user reselect of the latest visible rows is the only conflict recovery.
  batch.$('#batch-clear').onclick();page=await info();batch.selectPage();await batch.rate(4);
  assert.deepEqual((await info()).map(a=>a.rating),[4,4]);
 }else{
  await batch.rate(5);
  assert.deepEqual((await info()).map(a=>[a.rating,a.rating_revision]),[[5,1],[5,1]],'Same-rating retry must confirm, without duplicate increments');
  assert.deepEqual([...batch.selected.values()].map(a=>a.rating_revision),[1,1]);assert.equal(saved.length,1);
  await batch.rate(3);assert.deepEqual((await info()).map(a=>[a.rating,a.rating_revision]),[[3,2],[3,2]],'Next distinct rating must use the recovered revision');
 }
 assert.deepEqual([...batch.selected.keys()],cfg.ids);
 console.log(JSON.stringify({mode:cfg.mode,external:cfg.external,initialMessage,passed:true,trace}));
})().catch(error=>{console.error(error.stack);console.error(JSON.stringify({mode:cfg.mode,trace}));process.exitCode=1;});
