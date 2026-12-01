const assert=require('node:assert/strict');
const {LibraryBrowser}=require('../web/library.js');
const nodes=new Map(),buttons=['all','image','raw','video'].map(k=>({dataset:{libraryKind:k},setAttribute(){}}));
function node(id){if(!nodes.has(id))nodes.set(id,{value:'',textContent:'',hidden:false,disabled:false,setAttribute(){},classList:{add(){},remove(){}}});return nodes.get(id);}
const doc={querySelector:node,querySelectorAll:()=>buttons};
const pending=[],rendered=[];
const browser=new LibraryBrowser(doc,(url,body)=>new Promise((resolve,reject)=>pending.push({url,body,resolve,reject})),()=>rendered.push(browser.rows.map(a=>a.id)));
const asset=id=>({id,name:id+'.JPG',kind:'image',bytes:42,preview:true});
function reply(i,rows,next=null,total=rows.length,upper='400'){
 const p=pending[i];p.resolve({assets:rows,upper,next_cursor:next,page_size:60,total,library_total:400,
 filters:{name:p.body.name,kind:p.body.kind,start:p.body.start,end:p.body.end}});
}
(async()=>{
 const first=browser.setVisible(true);assert.ok(node('#library-next').disabled);
 reply(0,Array.from({length:60},(_,i)=>asset(String(400-i))),'341',400);await first;
 browser.capture(['400'],browser.rows);assert.equal(browser.display.index,0);
 const next=node('#library-next').onclick();assert.equal(pending[1].body.before,'341');assert.equal(pending[1].body.upper,'400');
 reply(1,[asset('1'),asset('2')],null,400);await next;
 const merged=browser.merge([asset('new')]);assert.ok(merged.some(a=>a.id==='400'));
 browser.capture(['400','1'],merged);assert.deepEqual([...browser.selected.keys()],['400','1']);
 const olderSelected=browser.merge([]);assert.ok(olderSelected.some(a=>a.id==='400'));
 const previous=node('#library-prev').onclick();assert.equal(pending[2].body.upper,'400');assert.equal(pending[2].body.before,undefined);
 reply(2,Array.from({length:60},(_,i)=>asset(String(400-i))),'341',400);await previous;
 assert.deepEqual([...browser.selected.keys()],['400','1'],'Paging cannot reorder the main and source');
 browser.observeTotal(401);assert.equal(node('#library-updates').hidden,false);
 const slow=browser.load({name:'old',kind:'raw',start:'',end:''});
 const fast=browser.load({name:'new',kind:'video',start:'',end:''});
 reply(4,[{...asset('video'),kind:'video'}]);await fast;reply(3,[{...asset('raw'),kind:'raw'}]);await slow;
 assert.equal(browser.rows[0].id,'video');assert.equal(browser.display.filters.name,'new');
 const failed=browser.load({name:'failure',kind:'all',start:'',end:''});pending[5].reject(Error('generated offline'));await failed;
 assert.equal(browser.rows[0].id,'video');assert.equal(browser.loading,false);assert.equal(node('#library-retry').hidden,false);
 const retry=node('#library-retry').onclick();reply(6,[]);await retry;assert.equal(browser.rows.length,0);
 assert.deepEqual([...browser.selected.keys()],['400','1'],'Even empty search must retain selected inputs');
 browser.capture(['1'],browser.merge([]));assert.deepEqual([...browser.selected.keys()],['1']);browser.capture([],[]);assert.equal(browser.selected.size,0);
 const broken=browser.load({name:'',kind:'all',start:'',end:''});pending[7].resolve({assets:[asset('a')],upper:'0'});await broken;assert.match(node('#library-status').textContent,/响应不完整/);
 console.log('Library UI passed: bounded pages, stable cursor, cross-page selection, newest response wins, errors, retry, empty filter, selection release');
})().catch(e=>{console.error(e);process.exitCode=1;});
