const assert=require('node:assert/strict');
const {ReviewViewer,scaleFor}=require('../web/review.js');
const {DraftAutosave}=require('../web/drafts.js');
const {PhotoDockBrush,BrushDraft}=require('../web/brush.js');
const flush=async()=>{for(let i=0;i<30;i++)await Promise.resolve();};
const defer=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
class Node{
 constructor(){this.hidden=false;this.style={};this.attrs={};this.dataset={};this.checked=true;this.clientWidth=600;this.clientHeight=400;this.scrollWidth=3000;this.scrollHeight=2000;this.scrollLeft=0;this.scrollTop=0;this.children=[];this.classList={toggle(){},add(){},remove(){}};this.listeners={};this.local={};}
 querySelector(s){return this.local[s]??=new Node();}querySelectorAll(){return this.buttons||[];}
 setAttribute(k,v){this.attrs[k]=v;}addEventListener(k,f){this.listeners[k]=f;}
 replaceChildren(...n){this.children=n;}showModal(){this.open=true;}close(){this.open=false;this.listeners.close?.();}focus(){}setPointerCapture(){}
}
const document=()=>({nodes:{},querySelector(s){return this.nodes[s]??=new Node();},addEventListener(){}});
const rows=['a','b','c'].map(id=>({id:id.repeat(32),name:id+'.JPG',rating:0,rating_revision:0}));
(async()=>{
 assert.equal(scaleFor(5000,1200,1000,500,'100'),1);assert.equal(scaleFor(5000,1200,1000,500,'fit'),.2);
 const doc=document(),root=doc.querySelector('#review-dialog');root.buttons=Array.from({length:6},(_,i)=>Object.assign(new Node(),{dataset:{reviewRating:String(i)}}));
 let urls=0;const revoked=[];global.URL.createObjectURL=()=>String(++urls);global.URL.revokeObjectURL=u=>revoked.push(u);
 global.Image=class{constructor(){this.style={};this.naturalWidth=3000;this.naturalHeight=2000;}async decode(){}};
 const first=defer();let firstLoad=true,rateGate=null;const ratings=[];
 const api=async(path,data)=>{if(path.endsWith('info'))return {...rows.find(a=>a.id===data.id)};ratings.push(data);if(rateGate)await rateGate.promise;return {...rows.find(a=>a.id===data.id),rating:data.rating,rating_revision:data.revision+1};};
 const viewer=new ReviewViewer(doc,api,{loadImage:async id=>{if(firstLoad){firstLoad=false;await first.promise;}return {blob:id,info:{kind:'original'}};}});
 viewer.open(rows[0].id,rows);await flush();viewer.move(1);viewer.move(1);first.resolve();await flush();
 assert.equal(viewer.sides.right.asset.id,rows[2].id);assert.equal(viewer.sides.right.image.alt,'c.JPG');assert.equal(urls,1,'Skipped late/queued pictures must not decode stale blobs');
 viewer.setZoom('100');assert.equal(viewer.sides.right.image.style.width,'3000px');
 viewer.pin();await flush();const pinned=viewer.sides.left.asset.id;await viewer.move(-1);await flush();assert.equal(viewer.sides.left.asset.id,pinned);assert.equal(viewer.sides.right.asset.id,rows[1].id);
 rateGate=defer();viewer.rate(5);await flush();viewer.move(-1);rateGate.resolve();await flush();assert.equal(ratings[0].id,rows[1].id);assert.equal(viewer.sides.right.asset.rating,0,'Late rating may not mark the new current photo');assert.match(doc.querySelector('#review-status').textContent,/b.JPG/);
 const count=ratings.length;viewer.key({key:'4',target:{tagName:'INPUT'}});assert.equal(ratings.length,count);viewer.key({key:'3',target:{tagName:'BUTTON'},preventDefault(){}});await flush();assert.equal(ratings.at(-1).id,rows[0].id);
 // A focused sync checkbox must not swallow navigation, zoom or rating shortcuts.
 const sync=doc.querySelector('#review-sync');sync.tagName='INPUT';sync.type='checkbox';
 viewer.key({key:'ArrowRight',target:sync,preventDefault(){}});await flush();
 assert.equal(viewer.sides.right.asset.id,rows[1].id,'Direction keys must still flip after clicking sync');
 viewer.key({key:'z',target:sync,preventDefault(){}});assert.equal(viewer.zoom,'fit');
 viewer.key({key:'4',target:sync,preventDefault(){}});await flush();assert.equal(ratings.at(-1).rating,4);
 const lastRatingCount=ratings.length;
 for(const target of [{tagName:'INPUT',type:'text'},{tagName:'TEXTAREA'},{tagName:'SELECT'},{tagName:'DIV',isContentEditable:true}])viewer.key({key:'5',target,preventDefault(){throw Error('Editing must retain its key');}});
 assert.equal(ratings.length,lastRatingCount);
 viewer.sides.right.viewport.scrollLeft=900;viewer.scrolled('right');assert.deepEqual(viewer.sides.left.center,viewer.sides.right.center);
 root.close();assert.equal(viewer.sides.right.image,null);assert.equal(viewer.sides.left.url,null);assert.equal(revoked.length,urls);
 // A new navigation page failure must retain its current photo and unlock navigation.
 const pageDoc=document();pageDoc.querySelector('#review-dialog').buttons=[];
 const pager=new ReviewViewer(pageDoc,api,{loadImage:async()=>({blob:'x',info:{kind:'original'}}),canPage:()=>true,page:async()=>{throw Error('offline');}});
 pager.open(rows[2].id,rows);await flush();await pager.move(1);assert.equal(pager.sides.right.asset.id,rows[2].id);assert.equal(pager.pageBusy,false);assert.match(pageDoc.querySelector('#review-status').textContent,/offline/);pager.root.close();
 // A pending metadata response cannot roll a just-saved rating back in a pinned panel.
 const raceDoc=document(),infoGate=defer();raceDoc.querySelector('#review-dialog').buttons=[];let waitInfo=false;
 const race=new ReviewViewer(raceDoc,async(path,data)=>{if(path.endsWith('info')&&waitInfo){await infoGate.promise;return rows[0];}return rows[0];},{loadImage:async()=>({blob:'x',info:{kind:'original'}})});
 race.open(rows[0].id,rows);await flush();waitInfo=true;race.request('left',rows[0]);await flush();race.sides.left.asset={...rows[0],rating:5,rating_revision:2};infoGate.resolve();await flush();assert.equal(race.sides.left.asset.rating,5);assert.equal(race.sides.left.asset.rating_revision,2);race.root.close();
 // A missing original remains browseable as an explicitly labelled cache, with relink.
 const cacheDoc=document();cacheDoc.querySelector('#review-dialog').buttons=[];let cacheOnly=true;
 const cacheViewer=new ReviewViewer(cacheDoc,api,{loadImage:async()=>({blob:'x',info:{kind:cacheOnly?'cached':'embedded'}})});
 cacheViewer.open(rows[0].id,rows);await flush();assert.equal(cacheViewer.sides.right.failed,true);assert.equal(cacheDoc.querySelector('#review-relink').hidden,false);assert.match(cacheViewer.sides.right.note.textContent,/仅缓存缩略图/);
 cacheViewer.setZoom('100');assert.equal(cacheViewer.sides.right.image.style.width,'3000px');cacheOnly=false;await cacheDoc.querySelector('#review-retry').onclick();await flush();assert.equal(cacheViewer.sides.right.failed,false);assert.equal(cacheDoc.querySelector('#review-relink').hidden,true);assert.match(cacheViewer.sides.right.note.textContent,/RAW 内嵌预览/);cacheViewer.root.close();
 // Auto-save acknowledgements and another window cannot erase newer local edits.
 const ddoc=document();let current={ids:[],value:0},store=null,revision=0,saveGate=null,fail=false,restored=null;const calls=[];
 const draftApi=async(path,body)=>{calls.push({path,body});if(path.endsWith('/get'))return {revision,draft:store,assets:[],issues:[],updated:'now'};
  if(fail)throw Error('offline');if(saveGate)await saveGate.promise;
  if(body.revision!==revision)return {conflict:true,revision};store=JSON.parse(JSON.stringify(body.draft));return {saved:true,revision:++revision,updated:'now'};};
 const auto=new DraftAutosave(ddoc,draftApi,{capture:()=>JSON.parse(JSON.stringify(current)),canSave:()=>true,restore:async result=>{restored=result.draft;current=restored;}});
 await auto.start();assert.equal(calls.length,1);current.value=1;saveGate=defer();const writing=auto.flush();current.value=2;saveGate.resolve();await writing;assert.equal(auto.dirty(),true);saveGate=null;await auto.flush();assert.equal(store.value,2);assert.equal(auto.dirty(),false);
 fail=true;current.value=3;await auto.flush();assert.equal(auto.error,true);assert.equal(store.value,2);fail=false;await ddoc.querySelector('#draft-retry').onclick();assert.equal(store.value,3);
 revision++;store={ids:['other-window'],value:4};current.value=5;await auto.flush();assert.ok(auto.pending);assert.equal(store.value,4);await auto.flush();assert.equal(store.value,4);await auto.restore();assert.deepEqual(current,store);assert.equal(auto.pending,null);assert.equal(auto.dirty(),false);
 const reload=new DraftAutosave(document(),draftApi,{capture:()=>({ids:[],value:0}),canSave:()=>true,restore:async()=>{}});await reload.start();assert.ok(reload.pending);await reload.flush();assert.equal(store.value,4,'Loading a page never writes empty defaults over the saved draft');await reload.useCurrent();assert.equal(store.value,0,'Replacing a saved draft needs its explicit UI action');
 // Active strokes are restored with their frame ownership, but never confirmed automatically.
 const fake=Object.create(PhotoDockBrush.prototype);fake.draft=new BrushDraft();fake.draft.setSelection(rows.map(r=>r.id));fake.draft.setEnabled(true);fake.draft.add(rows[0].id,{mode:'add',radius:.02,points:[[.2,.3]]});fake.draft.add(rows[1].id,{mode:'erase',radius:.01,points:[[.5,.6]]});fake.draft.confirm();
 const snapshot=fake.snapshot();fake.root={open:false};fake.cancelActive=()=>{};fake.renderControls=()=>{};fake.restoreSnapshot(snapshot,rows.map(r=>r.id),rows);assert.deepEqual(fake.snapshot(),snapshot);assert.equal(fake.payload().confirmed,false);snapshot.frames[0].strokes[0].points[0][0]=.9;assert.equal(fake.payload().frames[0].strokes[0].points[0][0],.2);
 clearTimeout(auto.timer);clearTimeout(reload.timer);
 console.log('Review, rating races, draft persistence/conflict and brush restoration contracts passed');
})().catch(e=>{console.error(e);process.exit(1);});
