const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {DraftAutosave}=require('../web/drafts.js');
const {BatchRatings}=require('../web/batch_ratings.js');
class Node{constructor(){this.value='';this.dataset={};this.classList={toggle(){}};this.listeners={};}querySelectorAll(){return [];}setAttribute(){}addEventListener(k,f){this.listeners[k]=f;}showModal(){this.open=true;}close(){this.open=false;}focus(){}}
const doc=()=>({nodes:{},querySelector(s){return this.nodes[s]??=new Node();},querySelectorAll(){return [];},addEventListener(){}});
const clone=x=>JSON.parse(JSON.stringify(x));
const defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
(async()=>{
 let current={ids:['a'],value:1},stored={ids:['a'],value:1},revision=1,gate=null,fail=false,conflict=false;const calls=[];
 const api=async(path,body)=>{calls.push({path,body});if(path.endsWith('/list'))return {library_key:'qa',drafts:[]};
 if(path.endsWith('/get'))return body.id?{draft:{ids:['b'],value:9},revision:4,name:'B',issues:[],assets:[]}:{draft:clone(stored),revision,issues:[],assets:[]};
 if(path.endsWith('/save')){if(gate)await gate.promise;if(fail)throw Error('offline');if(conflict)return {conflict:true,revision};stored=clone(body.draft);return {saved:true,revision:++revision,updated:'now'};}
 };
 const auto=new DraftAutosave(doc(),api,{capture:()=>clone(current),canSave:()=>true,restore:async r=>{current=clone(r.draft);}});
 await auto.start();await auto.restore();current.value=2;gate=defer();const saving=auto.flush();const switching=auto.switchTo('b');await Promise.resolve();assert.equal(auto.id,null);assert.equal(current.value,2,'Cannot switch while earlier save is pending');gate.resolve();await saving;await switching;assert.equal(stored.value,2);assert.equal(auto.id,'b');assert.equal(current.value,9);gate=null;
 current.value=10;fail=true;await assert.rejects(auto.switchTo('c'),/尚未确认保存/);assert.equal(auto.id,'b');assert.equal(current.value,10);fail=false;auto.error=false;await auto.flush();assert.equal(calls.at(-1).path,'/api/drafts/save');assert.equal(calls.at(-1).body.id,'b');
 current.value=11;conflict=true;await assert.rejects(auto.switchTo('c'),/尚未确认保存/);assert.equal(current.value,11);assert.equal(auto.id,'b');conflict=false;
 // Recovery choice plus fresh local edits must not be dropped by switching away.
 await assert.rejects(auto.switchTo('c'),/未保存编辑/);assert.equal(current.value,11);
 clearTimeout(auto.timer);
 // A batch owns immutable ids/revisions even across page changes and async completion.
 let page=[{id:'a',rating_revision:2},{id:'b',rating_revision:3}],sent=null,saved=null;const batchGate=defer();const batch=new BatchRatings(doc(),async(path,data)=>{sent=clone(data);await batchGate.promise;return {assets:data.items.map(i=>({id:i.id,rating:data.rating,rating_revision:i.revision+1}))};},{rows:()=>page,render(){},onSaved:r=>saved=r});
 batch.selectPage();page=[{id:'c',rating_revision:4}];batch.toggle(page[0]);const marking=batch.rate(5);batch.toggle({id:'d',rating_revision:0});assert.deepEqual(sent.items.map(i=>i.id),['a','b','c']);batchGate.resolve();await marking;assert.equal(saved.length,3);assert.equal(batch.selected.has('d'),false);assert.deepEqual([...batch.selected.values()].map(a=>a.rating_revision),[3,4,5]);
 const appSource=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');let reloads=0;const context={recentAssets:[],state:{assets:[]},libraryBrowser:{rows:[{id:'a',rating:0}],selected:new Map(),display:{index:1,filters:{kind:'all'}},load:()=>reloads++},renderAssets(){}};vm.createContext(context);vm.runInContext(appSource.slice(appSource.indexOf('function applyBatchRatings'),appSource.indexOf("if(typeof PhotoDockBatch")),context);context.applyBatchRatings([{id:'a',rating:5}]);assert.equal(reloads,0,'Unfiltered page must not jump after batch rating');assert.equal(context.libraryBrowser.rows[0].rating,5);context.libraryBrowser.display.filters.rating_filter='3';context.applyBatchRatings([{id:'a',rating:0}]);assert.equal(reloads,1,'Changed rating membership refreshes filtered results');
 // Exercise the actual large-view callback, not a duplicated integration stub.
 const ledger=new Map([['a',{id:'a',rating:0,rating_revision:0}],['b',{id:'b',rating:0,rating_revision:0}]]);
 let localPage=[...ledger.values()],localSent=null;
 const localBatch=new BatchRatings(doc(),async(_path,data)=>{
  localSent=clone(data);
  if(data.items.some(i=>ledger.get(i.id).rating_revision!==i.revision))throw Error('星级已在其他窗口修改');
  const assets=data.items.map(i=>({...ledger.get(i.id),rating:data.rating,rating_revision:i.revision+1}));
  for(const a of assets)ledger.set(a.id,a);return {assets};
 },{rows:()=>localPage,render(){},onSaved(){}});
 const reviewContext={document:doc(),api:async()=>{},PhotoDockReview:{ReviewViewer:class{constructor(_doc,_api,options){this.options=options;this.root={open:true};}}},
  reviewViewer:null,reviewRatingsChanged:false,batchRatings:localBatch,recentAssets:[],state:{assets:[]},
  libraryBrowser:{rows:localPage,selected:new Map(),display:{filters:{}},load(){throw Error('Unexpected page reset');}},renderAssets(){}};
 vm.createContext(reviewContext);vm.runInContext(appSource.slice(appSource.indexOf("if(typeof PhotoDockReview"),appSource.indexOf('function applyBatchRatings')),reviewContext);
 localBatch.selectPage();localPage=[{id:'c',rating:0,rating_revision:0}];
 const individual={id:'a',rating:3,rating_revision:1};ledger.set('a',individual);
 reviewContext.reviewViewer.options.onRating(individual);
 await localBatch.rate(5);
 assert.deepEqual([...ledger.values()].map(a=>a.rating),[5,5],'After individual review, the existing cross-page batch must still succeed');
 assert.deepEqual(localSent.items,[{id:'a',revision:1},{id:'b',revision:0}]);
 reviewContext.reviewViewer.options.onRating({id:'c',rating:4,rating_revision:1});
 assert.deepEqual([...localBatch.selected.keys()],['a','b'],'Rating an unselected photo must not expand the batch');
 reviewContext.reviewViewer.options.onRating(individual);
 assert.equal(localBatch.selected.get('a').rating_revision,2,'Late older replies must not roll selected revisions back');
 assert.equal(localBatch.selected.get('a').rating,5);
 // A true external change still blocks the whole batch, without an automatic retry.
 ledger.set('b',{id:'b',rating:2,rating_revision:2});await localBatch.rate(4);
 assert.deepEqual([...ledger.values()].map(a=>a.rating),[5,2]);
 assert.match(localBatch.$('#batch-status').textContent,/其他窗口/);
 const responseGate=defer();let raceSent;
 const racingBatch=new BatchRatings(doc(),async(_path,data)=>{raceSent=data;await responseGate.promise;return {assets:[{id:'a',rating:2,rating_revision:1}]};},{rows:()=>[],render(){},onSaved(){}});
 racingBatch.toggle({id:'a',rating:0,rating_revision:0});const pendingRating=racingBatch.rate(2);
 racingBatch.acceptSaved([{id:'a',rating:4,rating_revision:2}]);
 assert.deepEqual(raceSent.items,[{id:'a',revision:0}],'A confirmed later write must not mutate the submitted request');
 responseGate.resolve();await pendingRating;
 assert.equal(racingBatch.selected.get('a').rating,4,'An older batch reply must not replace a newer confirmed note');
 assert.equal(racingBatch.selected.get('a').rating_revision,2);
 console.log('Named draft save barriers/conflicts, cross-page batches, and local rating handoff passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
