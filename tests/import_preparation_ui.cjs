const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockImports,taskHTML}=require('../web/imports.js'),{ImportHistory}=require('../web/import_history.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const prep=(stage='entries',checked=50000,total=100000,extra={})=>({stage,checked,total,progress:checked/Math.max(1,total),measurement:'ledger_entries_checked',...extra});
const task=(extra={},preparation=prep())=>({id:'large-card',backend:'card',status:'running',phase:'preparing',current_file:null,preparation,total:100000,done:0,duplicates:0,failed:0,bytes_done:0,worker_active:true,can_resume:false,...extra});
const area=html=>html.match(/<div class="imports-current-phase"[\s\S]*?<\/div>/)?.[0]||'';
const preparationBar=html=>html.match(/<progress class="imports-preparation-progress imports-file-progress"[^>]*>/)?.[0]||'';
const overallBar=html=>html.match(/<progress class="imports-overall-progress"[^>]*>/)?.[0]||'';
const state=t=>({available:{card:{available:true},sony:{available:true}},destination:'/photos',tasks:t?[t]:[],scans:[],activity:{scans:0,tasks:t?.worker_active?1:0}});
class Element{
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this._html='';this.controls=[];this.children=[];this.listeners={};this.attrs={};this.dataset={};this.classes=new Set();this.open=false;this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),contains:s=>this.classes.has(s),toggle:(s,on)=>on?this.classes.add(s):this.classes.delete(s)};}
 set innerHTML(value){this._html=value;this.controls=[];for(const match of value.matchAll(/<button[^>]*data-import-action="([^"]+)"[^>]*data-import-task="([^"]+)"[^>]*>/g)){const button=new Element();button.dataset.importAction=match[1];button.dataset.importTask=match[2];if(/data-import-resume-blocked="true"/.test(match[0]))button.dataset.importResumeBlocked='true';button.disabled=/ disabled(?:\s|>)/.test(match[0]);this.controls.push(button);}}
 get innerHTML(){return this._html;}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focused=true;}
 querySelectorAll(selector){return selector==='[data-import-action]'||selector==='[data-import-action],[data-import-details]'?this.controls:[];}
 contains(element){return this.controls.includes(element);}
 showModal(){this.open=true;}
 close(){this.open=false;this.listeners.close?.();}
}
function fixture(){
 const requests=[],nodes={};for(const match of html.matchAll(/id="(imports-[^"]+)"/g))nodes['#'+match[1]]=new Element();
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(),{value,checked:value==='today'})),backends=['card','sony'].map(importBackend=>Object.assign(new Element(),{dataset:{importBackend}}));nodes['#imports-rating'].value='0';nodes['#imports-media'].value='all';
 const doc={querySelector:s=>s==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):nodes[s],querySelectorAll:s=>s==='[data-import-backend]'?backends:s==='input[name="imports-scope"]'?scopes:[]};
 const api=(endpoint,body)=>new Promise((resolve,reject)=>requests.push({endpoint,body,resolve,reject}));const ui=new PhotoDockImports(doc,api,()=>{},()=>{});
 const take=endpoint=>{const request=requests.find(request=>!request.handled&&request.endpoint===endpoint);assert.ok(request,'Missing '+endpoint);request.handled=true;return request;};return {ui,nodes,doc,requests,take};
}
async function settle(request,value){request.resolve(value);for(let i=0;i<8;i++)await Promise.resolve();}
(async()=>{
 const half=taskHTML(task());assert.match(area(half),/正在核对导入清单/);assert.match(area(half),/已核对 50,000 \/ 100,000 项 · 50%/);assert.match(preparationBar(half),/value="50"/);assert.match(preparationBar(half),/导入清单核对进度/);assert.match(overallBar(half),/value="0"/);assert.match(half,/0 已归档 · 0 已存在/);assert.match(area(half),/清单核对进度。归档完成后更新数量/);assert.doesNotMatch(area(half),/KB|MB|GB| B\/s|ETA|剩余时间|正在复制/);
 for(const stage of ['entries','scope']){
  const zero=taskHTML(task({},prep(stage,0,100000)));assert.match(preparationBar(zero),/value="0"/);assert.match(area(zero),/已核对 0 \/ 100,000 项 · 0%/);
  const complete=taskHTML(task({},prep(stage,100000,100000)));assert.match(preparationBar(complete),/value="100"/);assert.match(overallBar(complete),/value="0"/);assert.match(complete,/0 已归档 · 0 已存在/,'A completed manifest stage is not a copied or archived file');
  const empty=taskHTML(task({},prep(stage,0,0)));assert.match(area(empty),/已核对 0 \/ 0 项/);assert.doesNotMatch(preparationBar(empty),/value=/);assert.doesNotMatch(area(empty),/0%|100%/,'Empty scope must not invent a completed media percentage');
 }
 const scope=taskHTML(task({},prep('scope',0,1500)));assert.match(area(scope),/正在核对选片范围/);assert.match(area(scope),/已核对 0 \/ 1,500 项 · 0%/);assert.match(preparationBar(scope),/选片范围核对进度/);assert.doesNotMatch(area(scope),/50,000|导入清单/,'The second stage has its own count and label');
 for(const stage of ['entries','scope'])for(const measurement of ['none','source_sha_read_bytes','local_staged_bytes','<img>',null]){const invalid=taskHTML(task({},prep(stage,50000,100000,{measurement})));assert.match(area(invalid),stage==='scope'?/正在核对选片范围/:/正在核对导入清单/);assert.doesNotMatch(preparationBar(invalid),/value=/);assert.doesNotMatch(area(invalid),/已核对|50%|<img/);}
 for(const field of ['checked','total'])for(const bad of [true,false,null,-1,NaN,Infinity,1.5,'50',{},[],Number.MAX_SAFE_INTEGER+1]){const invalid=taskHTML(task({},prep('entries',50000,100000,{[field]:bad})));assert.doesNotMatch(preparationBar(invalid),/value=/);assert.doesNotMatch(area(invalid),/已核对|NaN|Infinity|-1|50%/,'Malformed counts must not display invented ledger progress');}
 for(const bad of [true,false,null,-1,2,NaN,Infinity,'0.5',{},[]]){const invalid=taskHTML(task({},prep('scope',50000,100000,{progress:bad})));assert.doesNotMatch(preparationBar(invalid),/value=/);assert.doesNotMatch(area(invalid),/已核对|50%|NaN|Infinity/);}
 for(const invalid of [prep('entries',100001,100000),prep('scope',1,0),prep('scope',50000,100000,{progress:.9}),prep('scope',0,0,{progress:1})]){const result=taskHTML(task({},invalid));assert.doesNotMatch(preparationBar(result),/value=/);assert.doesNotMatch(area(result),/已核对|100%/);}
 const nearDone=taskHTML(task({},prep('entries',104857599,104857600,{progress:1})));assert.match(preparationBar(nearDone),/value="99"/);assert.doesNotMatch(preparationBar(nearDone),/value="100"/,'A rounded fraction cannot complete the last unchecked entry');
 for(const invalid of [null,undefined,{},[],{stage:'entries'},{stage:'<script>scope</script>',checked:1,total:1,progress:1,measurement:'ledger_entries_checked'}]){const result=taskHTML(task({preparation:invalid}));assert.ok(area(result));assert.doesNotMatch(preparationBar(result),/value=/);assert.doesNotMatch(result,/<script>|NaN|Infinity/);}
 const hiddenFile={name:'<img>LATE.MP4',kind:'video',bytes_total:1073741824,bytes_done:1073741824,progress:1,speed_bps:1048576,measurement:'local_staged_bytes',check_stage:'archive',read_bytes:1073741824,read_total:1073741824,read_progress:1,read_measurement:'archive_sha_read_bytes'};
 const ignoredFile=taskHTML(task({current_file:hiddenFile}));assert.doesNotMatch(area(ignoredFile),/LATE|MP4|已读|GB|MB| B\/s|100%|<img/,'Preparation cannot reuse a previous current-file measurement');
 for(const status of ['paused','pausing','done','completed','cancelled','canceled','failed','error']){const stopped=taskHTML(task({status}));assert.equal(area(stopped),'');assert.equal(preparationBar(stopped),'');}
 const stopping=taskHTML(task({status:'paused',can_resume:false}));assert.match(stopping,/正在暂停/);assert.match(stopping,/data-import-resume-blocked="true" disabled/);assert.equal(preparationBar(stopping),'');
 const cancelling=taskHTML(task({status:'cancelled'}));assert.match(cancelling,/正在取消/);assert.doesNotMatch(cancelling,/data-import-action|imports-preparation-progress/);
 const sony=taskHTML(task({backend:'sony'}));assert.match(preparationBar(sony),/value="50"/);assert.doesNotMatch(area(sony),/网络|已接收| B\/s|KB\/s|MB\/s|GB\/s/,'Ledger preparation is observable for Sony too, without claiming a network transfer');
 const runningTotals=taskHTML(task({done:20,duplicates:30,total:100}));assert.match(overallBar(runningTotals),/value="50"/);assert.match(runningTotals,/20 已归档 · 30 已存在/,'Existing completed item totals are independent of preparation counters');
 const copy=taskHTML(task({phase:'copying',current_file:{name:'NEXT.MP4',kind:'video',bytes_total:1000,bytes_done:0,progress:0,speed_bps:null,measurement:'local_staged_bytes'}}));assert.match(area(copy),/正在复制 NEXT.MP4/);assert.match(area(copy),/value="0"/);assert.equal(preparationBar(copy),'');assert.doesNotMatch(area(copy),/核对导入清单|50,000/);
 const reading=taskHTML(task({phase:'checking_existing',current_file:{name:'NEXT.MP4',kind:'video',bytes_total:1000,measurement:'none',check_stage:'archive',read_bytes:500,read_total:1000,read_progress:.5,read_measurement:'archive_sha_read_bytes'}}));assert.match(area(reading),/电脑已归档原片核对 NEXT.MP4/);assert.match(area(reading),/已读 500 B \/ 1000 B · 50%/);assert.equal(preparationBar(reading),'');
 const received=taskHTML(task({backend:'sony',phase:'receiving',current_file:{name:'NEXT.MP4',kind:'video',bytes_total:1000,bytes_done:null,progress:null,speed_bps:null,measurement:'none'}}));assert.match(area(received),/正在接收 NEXT.MP4/);assert.equal(preparationBar(received),'');assert.doesNotMatch(area(received),/已核对|50%| B\/s|KB\/s|MB\/s|GB\/s/);

 // Actual controller GET races and task controls stay independent of stage counts.
 const f=fixture(),opening=f.ui.setVisible(true);await settle(f.take('/api/imports/state'),state(task()));await opening;assert.match(preparationBar(f.nodes['#imports-tasks'].innerHTML),/value="50"/);
 const oldGET=f.ui.refresh(),oldRequest=f.take('/api/imports/state'),newGET=f.ui.refresh(),newRequest=f.take('/api/imports/state');await settle(newRequest,state(task({},prep('scope',0,1500))));await newGET;await settle(oldRequest,state(task({},prep('entries',100000,100000))));await oldGET;assert.match(area(f.nodes['#imports-tasks'].innerHTML),/核对选片范围/);assert.match(preparationBar(f.nodes['#imports-tasks'].innerHTML),/value="0"/);assert.doesNotMatch(area(f.nodes['#imports-tasks'].innerHTML),/100%/);
 const pause=f.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(b=>b.dataset.importAction==='pause'),pausing=pause.onclick(),pauseRequest=f.take('/api/imports/control');assert.deepEqual(pauseRequest.body,{id:'large-card',action:'pause'});const countBefore=f.requests.length;await pause.onclick();assert.equal(f.requests.length,countBefore,'Preparation progress may not re-enable a duplicated pending action');await settle(pauseRequest,{});await settle(f.take('/api/imports/state'),state(task({status:'paused',can_resume:false})));await pausing;assert.equal(preparationBar(f.nodes['#imports-tasks'].innerHTML),'');const resume=f.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(b=>b.dataset.importAction==='resume');assert.equal(resume.disabled,true);await resume.onclick();assert.equal(f.requests.length,countBefore+1,'Paused preparation cannot continue until the worker exits');
 const cancel=f.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(b=>b.dataset.importAction==='cancel'),cancelAction=cancel.onclick(),cancelRequest=f.take('/api/imports/control');assert.deepEqual(cancelRequest.body,{id:'large-card',action:'cancel'});await settle(cancelRequest,{});await settle(f.take('/api/imports/state'),state(task({status:'cancelled'})));await cancelAction;assert.match(f.nodes['#imports-tasks'].innerHTML,/正在取消/);assert.equal(preparationBar(f.nodes['#imports-tasks'].innerHTML),'');
 f.ui.renderState(state(task({status:'cancelled',worker_active:false,preparation:null})));assert.equal(f.ui.timer,null);assert.match(f.nodes['#imports-tasks'].innerHTML,/已取消/);f.ui.setVisible(false);clearTimeout(f.ui.timer);

 // History reuses the same renderer and only reads the explicit requested snapshot.
 const historyNodes={};for(const match of html.matchAll(/id="(import-history-[^"]+)"/g))historyNodes['#'+match[1]]=new Element();
 const historyRequests=[],historyDoc={querySelector:s=>historyNodes[s],querySelectorAll:()=>[]},historyAPI=(endpoint,body)=>new Promise(resolve=>historyRequests.push({endpoint,body,resolve}));
 const history=new ImportHistory(historyDoc,historyAPI,taskHTML),historyOpen=history.open();assert.equal(historyRequests.length,1);assert.deepEqual(historyRequests[0].body,{filter:'all',page:0,page_size:20});await settle(historyRequests[0],{filter:'all',page:0,page_requested:0,page_reset:false,reset_reason:null,revision:'1',page_size:20,total:1,total_pages:1,tasks:[task({},prep('scope',15,60))]});await historyOpen;assert.match(area(historyNodes['#import-history-tasks'].innerHTML),/正在核对选片范围.*已核对 15 \/ 60 项 · 25%/);assert.match(overallBar(historyNodes['#import-history-tasks'].innerHTML),/value="0"/);history.dialog.close();assert.equal(historyRequests.length,1);
 console.log('Import preparation UI passed: honest two-stage ledger counts, safe integers, empty ranges, no media completion, stale replies, phase resets, pause/cancel and history reuse');
})().catch(error=>{console.error(error);process.exitCode=1;});
