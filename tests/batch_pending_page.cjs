/* Same read/write overlap as batch_filter_race, at an unfiltered page boundary. */
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {LibraryBrowser}=require('../web/library.js');
const {BatchRatings}=require('../web/batch_ratings.js');
class Node{constructor(){this.value='';this.attrs={};this.classList={add(){},remove(){},toggle(){}};}setAttribute(k,v){this.attrs[k]=v;}}
const nodes=new Map(),doc={querySelector:s=>{if(!nodes.has(s))nodes.set(s,new Node());return nodes.get(s);},querySelectorAll:()=>[]};
const requests=[],api=(url,body)=>new Promise(resolve=>requests.push({url,body:JSON.parse(JSON.stringify(body)),resolve,settled:false}));
let batch;const library=new LibraryBrowser(doc,api,()=>batch?.paint());
const ctx={recentAssets:[],state:{assets:[]},libraryBrowser:library,renderAssets:()=>batch?.paint()};vm.createContext(ctx);
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');vm.runInContext(source.slice(source.indexOf('function applyBatchRatings'),source.indexOf('if(typeof PhotoDockBatch')),ctx);
batch=new BatchRatings(doc,api,{rows:()=>library.rows,render:()=>batch.paint(),onSaved:ctx.applyBatchRatings});
const row=n=>({id:n.toString(16).padStart(32,'0'),name:'GENERATED_'+n+'.JPG',kind:'image',rating:0,rating_revision:0});
const first=Array.from({length:60},(_,i)=>row(62-i)),second=[row(2),row(1)],saved={...row(1),rating:5,rating_revision:1};
function reply(request,rows,next=null){request.settled=true;request.resolve({assets:rows,upper:'62',next_cursor:next,page_size:60,total:62,library_total:62,notes_revision:'1',filters:{name:'',kind:'all',start:'',end:''}});}
const tick=()=>new Promise(r=>setImmediate(r));
(async()=>{
 let op=library.setVisible(true);reply(requests.at(-1),first,'3');await op;
 op=library.navigate(1);reply(requests.at(-1),second);await op;
 batch.enabled=true;batch.toggle(second[1]);library.capture([second[0].id,second[1].id],second);
 op=library.navigate(-1);reply(requests.at(-1),first,'3');await op;
 const marking=batch.rate(5),write=requests.at(-1);
 const paging=library.navigate(1),oldRead=requests.at(-1);
 write.settled=true;write.resolve({assets:[saved]});await marking;
 const fresh=requests.filter(r=>r.url==='/api/library'&&!r.settled&&r!==oldRead);
 // New response first; the old snapshot arriving last must be ignored.
 for(const r of fresh){assert.equal(r.body.before,'3');assert.equal(r.body.upper,'62');reply(r,[second[0],saved]);}
 await tick();reply(oldRead,second);await paging;await tick();
 console.log(JSON.stringify({page_index:library.display.index,total:library.display.total,row_ratings:library.rows.map(a=>a.rating),selected_rating:batch.selected.get(saved.id).rating,batch_count:doc.querySelector('#batch-count').textContent,refreshes:fresh.length},null,2));
 assert.equal(library.display.index,1,'Keep the in-flight unfiltered page, not page one');
 assert.deepEqual(library.rows.map(a=>a.id),second.map(a=>a.id));
 assert.deepEqual(library.rows.map(a=>a.rating),[0,5],'Late pre-save list must not roll back the visible confirmed rating');
 assert.equal(library.rows[1].rating_revision,1);
 assert.deepEqual([...batch.selected.keys()],[saved.id]);
 assert.equal(doc.querySelector('#batch-count').textContent,'已勾选 1 个 · 本页 1 个');
 assert.deepEqual([...library.selected.keys()],second.map(a=>a.id));
 // Already idle/unfiltered needs no reload and must not jump pages.
 const count=requests.length;ctx.applyBatchRatings([saved]);assert.equal(requests.length,count);
 console.log('PASS: pending page and late stale list preserve confirmed ratings, exact batch and darkroom order');
})().catch(e=>{console.error(e);process.exitCode=1;});
