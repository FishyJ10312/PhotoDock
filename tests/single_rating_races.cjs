/* Regression for the real-browser QA0580 failures after closing a rating
   dialog before its save reply. Actual app callbacks + library/batch controllers;
   generated rows and explicit transport gates, no production library access. */
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {LibraryBrowser}=require('../web/library.js');
const {BatchRatings}=require('../web/batch_ratings.js');
const clone=x=>JSON.parse(JSON.stringify(x)),tick=()=>new Promise(r=>setImmediate(r));
class Node{
 constructor(dataset={}){this.dataset=dataset;this.value='';this.textContent='';this.attrs={};this.classList={add(){},remove(){},toggle(){}};}
 setAttribute(k,v){this.attrs[k]=v;}
}
function fixture(){
 const nodes=new Map(),ratings=['all','3','5'].map(libraryRating=>new Node({libraryRating}));
 const doc={querySelector:s=>{if(!nodes.has(s))nodes.set(s,new Node());return nodes.get(s);},querySelectorAll:s=>s==='[data-library-rating]'?ratings:[]};
 const requests=[],api=(url,body)=>new Promise(resolve=>requests.push({url,body:clone(body),resolve,settled:false}));
 let batch;const library=new LibraryBrowser(doc,api,()=>batch?.paint());
 batch=new BatchRatings(doc,api,{rows:()=>library.rows,render:()=>batch.paint()});
 const ctx={document:doc,api,libraryBrowser:library,batchRatings:batch,recentAssets:[],state:{assets:[]},renderAssets:()=>batch.paint(),reviewRatingsChanged:false,
  PhotoDockReview:{ReviewViewer:class {constructor(_doc,_api,options){this.root={open:true};this.options=options;}}}};
 vm.createContext(ctx);
 const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
 vm.runInContext(source.slice(source.indexOf("if(typeof PhotoDockReview"),source.indexOf('function applyBatchRatings')),ctx);
 const reply=(r,rows,next=null,total=rows.length)=>{r.settled=true;r.resolve({assets:clone(rows),upper:'75',next_cursor:next,page_size:60,total,library_total:75,notes_revision:'1',filters:{name:'',kind:'all',start:'',end:'',...(r.body.rating_filter?{rating_filter:r.body.rating_filter}:{})}});};
 const save=()=>{let release;const promise=new Promise(r=>release=r).then(saved=>ctx.reviewViewer.options.onRating(saved));return {release,promise};};
 const close=()=>{ctx.reviewViewer.root.open=false;ctx.reviewViewer.options.onClose();};
 return {doc,requests,library,batch,ctx,reply,save,close,choose:rating=>ratings.find(b=>b.dataset.libraryRating===rating).onclick(),ratings};
}
const row=(n,rating=3,revision=0)=>({id:n.toString(16).padStart(32,'0'),name:'GENERATED_'+n+'.JPG',kind:'image',rating,rating_revision:revision});
async function filter(){
 const f=fixture(),{library,batch,ctx,requests,reply}=f,A=row(73),B=row(74,5),C=row(72),saved=row(73,5,1);
 let op=f.choose('3');reply(requests.at(-1),[B,A,C]);await op;
 library.capture([C.id,B.id],library.rows);batch.enabled=true;batch.toggle(A);
 const saving=f.save();f.close();op=f.choose('5');const oldRead=requests.at(-1);
 saving.release(saved);await saving.promise;
 const fresh=requests.filter(r=>!r.settled&&r!==oldRead);
 for(const r of fresh)reply(r,r.body.rating_filter==='3'?[B,saved,C]:[B,saved]);
 await tick();reply(oldRead,[B,saved]);await op;await tick();
 console.log(JSON.stringify({case:'filter',pressed:f.ratings.find(b=>b.attrs['aria-pressed']==='true')?.dataset.libraryRating,display:library.display.filters,total:library.display.total,requests:requests.map(r=>r.body),batch_count:f.doc.querySelector('#batch-count').textContent}));
 assert.equal(library.display.filters.rating_filter,'5','Late single acknowledgement must not replace the requested five-star filter');
 assert.deepEqual(library.rows.map(a=>a.id),[B.id,A.id]);assert.equal(library.display.total,2);
 assert.deepEqual([...batch.selected.keys()],[A.id]);assert.equal(batch.selected.get(A.id).rating_revision,1);
 assert.deepEqual([...library.selected.keys()],[C.id,B.id]);assert.equal(ctx.reviewRatingsChanged,false);
}
async function page(){
 const f=fixture(),{library,batch,ctx,requests,reply}=f;
 const first=Array.from({length:60},(_,i)=>row(75-i)),second=Array.from({length:15},(_,i)=>row(15-i)),saved=row(11,5,1);
 let op=library.setVisible(true);reply(requests.at(-1),first,'16',75);await op;
 library.capture([first[0].id,first[1].id],first);
 op=library.navigate(1);reply(requests.at(-1),second,null,75);await op;
 batch.enabled=true;batch.toggle(second[4]);
 const saving=f.save();f.close();op=library.navigate(-1);reply(requests.at(-1),first,'16',75);await op;
 op=library.navigate(1);const oldRead=requests.at(-1);
 saving.release(saved);await saving.promise;
 const fresh=requests.filter(r=>!r.settled&&r!==oldRead);
 for(const r of fresh){assert.equal(r.body.before,'16');assert.equal(r.body.upper,'75');reply(r,second.map(a=>a.id===saved.id?saved:a),null,75);}
 await tick();reply(oldRead,second,null,75);await op;await tick();
 console.log(JSON.stringify({case:'page',index:library.display.index,total:library.display.total,rating:library.rows[4].rating,batch_rating:batch.selected.get(saved.id).rating,refreshes:fresh.length}));
 assert.equal(library.display.index,1,'Keep the newly requested unfiltered page');assert.equal(library.display.total,75);
 assert.equal(library.rows[4].rating,5,'A late pre-save page must not roll the confirmed single rating back to three stars');
 assert.equal(library.rows[4].rating_revision,1);assert.deepEqual(library.rows.map(a=>a.id),second.map(a=>a.id));
 assert.deepEqual([...batch.selected.keys()],[saved.id]);assert.equal(batch.selected.get(saved.id).rating_revision,1);
 assert.deepEqual([...library.selected.keys()],[first[0].id,first[1].id]);
 // An idle unfiltered acknowledgement should preserve the current page with no new query.
 const count=requests.length;ctx.reviewViewer.options.onRating(saved);assert.equal(requests.length,count);
 // An open viewer still defers filtered membership refresh until it closes.
 op=f.choose('3');reply(requests.at(-1),[row(10),saved]);await op;
 ctx.reviewViewer.root.open=true;const start=requests.length;ctx.reviewViewer.options.onRating(saved);
 assert.equal(requests.length,start);f.close();assert.equal(requests.length,start+1);reply(requests.at(-1),[row(10),saved]);await tick();
}
const cases={filter,page};assert.ok(cases[process.argv[2]],'Pass filter or page');
cases[process.argv[2]]().then(()=>console.log('PASS: single-rating '+process.argv[2]+' overlap preserves result, batch scope and darkroom order')).catch(e=>{console.error(e);process.exitCode=1;});
