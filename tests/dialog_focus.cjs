const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const pending=[];
const context={fetch:url=>new Promise((resolve,reject)=>pending.push({url,resolve,reject}))};
for(const name of ['comparison controller','job history']){
 const block=source.split(`/* PhotoDock ${name} begin */`)[1].split(`/* PhotoDock ${name} end */`)[0];
 vm.runInNewContext(block,context);
}
function rootFor(kind){
 const doc={body:{id:'body'},activeElement:null},nodes={},listeners={};
 const ids=kind==='history'?['history-close','row-result','history-newer','history-older','history-refresh']:
 ['compare-fit','compare-zoom','compare-close','compare-show-reference','compare-show-result','compare-viewport','compare-range'];
 function node(id,focusable=true){
  let disabled=false;
  const el={id,tabIndex:focusable?0:-1,visible:true,textContent:'',
   get disabled(){return disabled;},set disabled(value){disabled=value;if(value&&doc.activeElement===el)doc.activeElement=doc.body;},
   focus(){if(!disabled)doc.activeElement=el;},matches:()=>disabled,getClientRects(){return this.visible?[{}]:[];}};
  nodes['#'+id]=el;return el;
 }
 const controls=ids.map(id=>node(id));
 if(kind==='history')node('history-status',false);
 else for(const id of ['surface','result','reference','status','note','title','value','info'])node('compare-'+id,false);
 const entry=node('job-history-open');doc.querySelector=()=>entry;
 const root={open:false,ownerDocument:doc,querySelector:s=>nodes[s],querySelectorAll:()=>controls,
  contains:el=>controls.includes(el),focus(){doc.activeElement=root;},
  addEventListener:(type,fn)=>(listeners[type]??=[]).push(fn),
  showModal(){root.open=true;controls[0].focus();},close(){root.open=false;for(const fn of listeners.close||[])fn();},
  key(key,shiftKey=false){let prevented=false;const event={key,shiftKey,target:doc.activeElement,preventDefault(){prevented=true;}};for(const fn of listeners.keydown||[])fn(event);return prevented;}};
 return {root,doc,nodes,controls,entry};
}
async function tabs(){
 for(const kind of ['history','compare']){
  const {root,doc,controls}=rootFor(kind);
  if(kind==='history')new context.PhotoDockJobs.JobHistory(root,()=>{});
  else new context.PhotoDockCompare.ComparisonViewer(root);
  root.showModal();const first=controls[0],last=controls.at(-1);
  first.focus();assert.equal(root.key('Tab',true),true,kind+' reverse boundary must be contained');assert.equal(doc.activeElement,last);
  assert.equal(root.key('Tab'),true,kind+' forward boundary must be contained');assert.equal(doc.activeElement,first);
  controls[1].focus();assert.equal(root.key('Tab'),false,'Interior native tab order must remain available');
  last.disabled=true;first.focus();assert.equal(root.key('Tab',true),true);assert.equal(doc.activeElement,controls.at(-2),'Disabled control must be skipped');
  controls.at(-2).visible=false;first.focus();root.key('Tab',true);assert.equal(doc.activeElement,controls.at(-3),'Hidden control must be skipped');
  assert.equal(root.key('Escape'),false,'Containment must preserve native cancellation');
  root.open=false;assert.equal(root.key('Tab',true),false,'Closed dialog must not trap keys');
 }
 console.log('Dialog focus contracts passed: both dialogs, boundaries, interior order, disabled/hidden controls, native cancellation');
}
async function pagination(){
 const {root,doc,nodes,entry}=rootFor('history');
 const rendered=[];const history=new context.PhotoDockJobs.JobHistory(root,jobs=>rendered.push(Array.from(jobs).map(j=>j.id)));
 const resolve=(n,jobs,next)=>pending[n].resolve({ok:true,json:async()=>({jobs:jobs.map(id=>({id})),next_cursor:next})});
 const opening=history.open();resolve(0,['latest'],'6');await opening;
 nodes['#history-older'].focus();const older=nodes['#history-older'].onclick();assert.equal(doc.activeElement,doc.body);
 resolve(1,['oldest'],null);await older;assert.equal(doc.activeElement,nodes['#history-newer'],'Last page must focus an enabled paging control');
 nodes['#history-newer'].focus();const newer=nodes['#history-newer'].onclick();resolve(2,['latest'],'6');await newer;
 assert.equal(doc.activeElement,nodes['#history-older'],'First page must focus an enabled paging control');
 nodes['#history-refresh'].focus();const failed=nodes['#history-refresh'].onclick();pending[3].reject(Error('generated offline'));await failed;
 assert.equal(doc.activeElement,nodes['#history-refresh'],'Failed refresh must restore its keyboard origin');assert.deepEqual(rendered.at(-1),['latest']);
 nodes['#history-refresh'].focus();const nested=nodes['#history-refresh'].onclick();const comparisonFocus={id:'compare-viewport'};doc.activeElement=comparisonFocus;
 resolve(4,['updated'],'6');await nested;assert.equal(doc.activeElement,comparisonFocus,'History completion must not steal focus from an opened comparison');
 nodes['#history-refresh'].focus();const closing=nodes['#history-refresh'].onclick();root.close();assert.equal(doc.activeElement,entry);
 resolve(5,['late'],null);await closing;assert.equal(doc.activeElement,entry,'Late response must not move focus after cancellation');
 console.log('History paging focus contracts passed: first/last page, retry error, nested focus preserved, cancelled late response');
}
(process.argv[2]==='pagination'?pagination():tabs()).catch(error=>{console.error(error);process.exitCode=1;});
