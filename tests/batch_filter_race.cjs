/* Generated metadata only. Real library/batch controllers and app callback;
   transport replies are released explicitly, without browser or live service. */
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {LibraryBrowser}=require('../web/library.js');
const {BatchRatings}=require('../web/batch_ratings.js');
const clone=x=>JSON.parse(JSON.stringify(x));
class Node{
 constructor(dataset={}){this.dataset=dataset;this.value='';this.textContent='';this.attrs={};this.classList={add(){},remove(){},toggle(){}};}
 setAttribute(k,v){this.attrs[k]=v;}
}
const nodes=new Map(),ratings=['all','unrated','1','2','3','4','5'].map(libraryRating=>new Node({libraryRating}));
const kinds=['all','image','raw','video'].map(libraryKind=>new Node({libraryKind}));
const stars=[0,1,2,3,4,5].map(batchRating=>new Node({batchRating:String(batchRating)}));
const doc={querySelector:s=>{if(!nodes.has(s))nodes.set(s,new Node());return nodes.get(s);},querySelectorAll:s=>({'[data-library-rating]':ratings,'[data-library-kind]':kinds,'[data-batch-rating]':stars}[s]||[])};
const requests=[];
const qaUrl=process.env.PHOTODOCK_QA_URL;
if(qaUrl){const u=new URL(qaUrl);assert.equal(u.hostname,'127.0.0.1');assert.notEqual(u.port,'8765');assert.notEqual(u.port,'18765');}
const api=(url,body)=>new Promise((resolve,reject)=>{
 const request={url,body:clone(body),resolve,reject,settled:false};requests.push(request);
 if(qaUrl)request.network=fetch(qaUrl+url,{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':process.env.PHOTODOCK_QA_TOKEN},body:JSON.stringify(body)}).then(async r=>{const data=await r.json();if(!r.ok)throw Error(data.error);return data;});
});
const asset=(id,rating,revision=0)=>({id:id.repeat(32),name:'GENERATED_'+id+'.JPG',kind:'image',rating,rating_revision:revision});
const A=asset('a',3),B=asset('b',5),C=asset('c',3),saved={...A,rating:5,rating_revision:1};
let batch;
const library=new LibraryBrowser(doc,api,()=>batch?.paint());
const context={recentAssets:[A,B,C],state:{assets:[A,B,C]},libraryBrowser:library,renderAssets:()=>batch?.paint()};
vm.createContext(context);
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
vm.runInContext(source.slice(source.indexOf('function applyBatchRatings'),source.indexOf('if(typeof PhotoDockBatch')),context);
batch=new BatchRatings(doc,api,{rows:()=>library.rows,render:()=>batch.paint(),onSaved:context.applyBatchRatings});
const choose=rating=>ratings.find(b=>b.dataset.libraryRating===rating).onclick();
async function replyList(request,rows){
 const result=request.network?await request.network:{assets:clone(rows),upper:'3',next_cursor:null,page_size:60,total:rows.length,library_total:3,notes_revision:'1',filters:{...request.body}};
 request.response_filters=result.filters;request.settled=true;request.resolve(result);
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 const initial=choose('3');await replyList(requests[0],[A,B,C]);await initial;
 library.capture([C.id,B.id],library.rows); // unrelated darkroom order must survive
 batch.enabled=true;batch.toggle(A);
 const marking=batch.rate(5),markRequest=requests.at(-1);
 assert.equal(markRequest.url,'/api/review/ratings');
 // The real HTTP variant holds delivery only after SQLite has committed.
 const markResult=markRequest.network?await markRequest.network:{assets:[saved]};
 const changing=choose('5'),newerList=requests.at(-1);
 assert.equal(newerList.body.rating_filter,'5');
 markRequest.settled=true;markRequest.resolve(markResult);await marking;
 const spawned=requests.filter(r=>r.url==='/api/library'&&!r.settled&&r!==newerList);
 // Complete every outstanding response so the failure measures the visible
 // final result, rather than merely the number/order of internal requests.
 await replyList(newerList,[saved,B]);await changing;
 for(const r of spawned)await replyList(r,r.body.rating_filter==='3'?[saved,B,C]:[saved,B]);
 await tick();
 const evidence={transport:qaUrl?'isolated-real-http':'controlled-replies',requested_filter:'5',pressed_filter:ratings.find(b=>b.attrs['aria-pressed']==='true')?.dataset.libraryRating,displayed_filter:library.display.filters.rating_filter,displayed_ids:library.rows.map(a=>a.id),displayed_total:library.display.total,batch_ids:[...batch.selected.keys()],batch_count:doc.querySelector('#batch-count').textContent,batch_status:doc.querySelector('#batch-status').textContent,batch_revision:batch.selected.get(A.id).rating_revision,darkroom_ids:[...library.selected.keys()],request_filters:requests.filter(r=>r.url==='/api/library').map(r=>r.body.rating_filter),response_filters:requests.filter(r=>r.url==='/api/library').map(r=>r.response_filters.rating_filter)};
 console.log(JSON.stringify(evidence,null,2));
 assert.equal(library.display.filters.rating_filter,'5','Late batch acknowledgement must not replace the newer requested rating filter');
 assert.deepEqual(library.rows.map(a=>a.id),[A.id,B.id]);
 assert.equal(library.display.total,2);
 assert.deepEqual([...batch.selected.keys()],[A.id]);
 assert.equal(batch.selected.get(A.id).rating_revision,1);
 assert.deepEqual([...library.selected.keys()],[C.id,B.id]);
 assert.equal(doc.querySelector('#batch-count').textContent,'已勾选 1 个 · 本页 1 个');
 assert.match(doc.querySelector('#batch-status').textContent,/已为 1 个文件标记 5 星/);
 console.log('PASS: delayed batch save keeps the newer filter, exact selected ids and darkroom order');
})().catch(e=>{console.error(e);process.exitCode=1;});
