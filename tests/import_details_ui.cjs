const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {ImportDetails,taskRange,summaryHTML,summaryCaption,entryRows,safeCount}=require('../web/import_details.js');
const {PhotoDockImports,taskHTML}=require('../web/imports.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
class Element{
 constructor(doc){this.doc=doc;this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this._html='';this.children=[];this.buttons=[];this.listeners={};this.attrs={};this.dataset={};this.classes=new Set();this.isConnected=true;this.focusCount=0;this.open=false;this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),contains:s=>this.classes.has(s),toggle:(s,on)=>on===undefined?(this.classes.has(s)?this.classes.delete(s):this.classes.add(s)):(on?this.classes.add(s):this.classes.delete(s))};}
 set innerHTML(value){
  this._html=value;for(const old of this.buttons)old.isConnected=false;this.buttons=[];
  for(const match of value.matchAll(/<button\b([^>]*?)>([\s\S]*?)<\/button>/g)){
   if(!/data-import-(action|details)=/.test(match[1]))continue;
   const button=new Element(this.doc);button.parentView=this.doc?.nodes['#imports-view'];
   for(const attr of match[1].matchAll(/data-(import-[a-z-]+)="([^"]*)"/g))button.dataset[attr[1].replace(/-([a-z])/g,(_,letter)=>letter.toUpperCase())]=attr[2];
   button.disabled=/\sdisabled(?:\s|$)/.test(match[1]);this.buttons.push(button);
  }
 }
 get innerHTML(){return this._html;}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focusCount++;if(this.doc)this.doc.activeElement=this;}
 getClientRects(){return this.parentView?.classes.has('hidden')?[]:[{}];}
 closest(selector){return selector==='[data-import-details]'?this.dataset.importDetails?this:null:selector==='[data-import-action]'?this.dataset.importAction?this:null:selector==='.view'?this.parentView:null;}
 querySelectorAll(selector){return selector==='[data-import-details]'?this.buttons.filter(b=>b.dataset.importDetails):selector==='[data-import-action]'?this.buttons.filter(b=>b.dataset.importAction):[];}
 showModal(){this.open=true;}
 close(){if(!this.open)return;this.open=false;this.listeners.close?.();}
}
function fixture({integration=false,noDialog=false,noClass=false}={}){
 const requests=[],doc={nodes:{},activeElement:null};
 for(const match of html.matchAll(/id="([^"]+)"/g))doc.nodes['#'+match[1]]=new Element(doc);
 if(noDialog)delete doc.nodes['#import-details-dialog'];
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(doc),{value,checked:value==='today'}));
 const backends=['card','sony'].map(importBackend=>Object.assign(new Element(doc),{dataset:{importBackend}}));
 doc.querySelector=selector=>selector==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):doc.nodes[selector];
 doc.querySelectorAll=selector=>selector==='[data-import-backend]'?backends:selector==='input[name="imports-scope"]'?scopes:selector==='[data-import-details]'?doc.nodes['#imports-tasks'].querySelectorAll(selector):[];
 doc.nodes['#imports-rating'].value='0';doc.nodes['#imports-media'].value='all';
 const api=(endpoint,body)=>new Promise((resolve,reject)=>requests.push({endpoint,body,resolve,reject}));
 const oldClass=global.PhotoDockImportDetails;
 if(integration){if(noClass)delete global.PhotoDockImportDetails;else global.PhotoDockImportDetails=ImportDetails;}
 const ui=integration?new PhotoDockImports(doc,api,()=>{},()=>{}):new ImportDetails(doc,api);
 if(integration){if(oldClass===undefined)delete global.PhotoDockImportDetails;else global.PhotoDockImportDetails=oldClass;}
 const take=()=>{const request=requests.find(request=>!request.handled);assert.ok(request,'Missing details request');request.handled=true;return request;};
 const cleanup=()=>{clearTimeout(ui.timer);doc.nodes['#import-details-dialog']?.close();};
 return {ui,doc,nodes:doc.nodes,requests,take,cleanup};
}
const entries=(count,start=0,extra={})=>Array.from({length:count},(_,index)=>({row_id:index+start+1,source_key:'key'+(index+start),name:'FRAME'+(index+start)+'.JPG',kind:'photo',bytes:1024,captured:'2026-10-14T09:03:02',status:'queued',error:'',archive_path:null,...extra}));
const totals=(extra={})=>({row_total:205,selected_total:203,total:203,done:30,duplicates:20,completed:50,unfinished:153,failed:1,error_count:3,bytes_done:1024,statuses:{queued:150,archiving:2,error:1,done:30,duplicate:20,excluded:2},...extra});
function result(id,{filter='all',page=0,total=205,taskExtra={},summaryExtra={},entryExtra={},...extra}={}){
 return {task:{id,backend:'card',source_name:'CAMERA',source:'/Volumes/CAMERA',scope:'today',day:'2026-10-14',media:'all',selection_mode:'fixed',excluded_count:7,destination:'/originals',...taskExtra},summary:totals(summaryExtra),filter,page,page_size:100,total,total_pages:Math.max(1,Math.ceil(total/100)),entries:entries(Math.min(100,total-page*100),page*100,entryExtra),...extra};
}
async function settle(request,value){request.resolve(value);for(let i=0;i<6;i++)await Promise.resolve();}
async function fail(request,message){request.reject(Error(message));for(let i=0;i<6;i++)await Promise.resolve();}
const state=tasks=>({available:{card:{available:true},sony:{available:true}},destination:'/current-originals',tasks,scans:[],activity:{scans:0,tasks:0}});

(async()=>{
 // Structure and labels separate a task ledger from current disk/card/NAS checks.
 assert.ok(html.indexOf('src="/import_details.js"')<html.indexOf('src="/imports.js"'));
 const dialogHTML=html.split('<dialog id="import-details-dialog"')[1].split('</dialog>')[0];
 for(const label of ['未完成','已完成','需处理','本次任务的导入记录','整张卡或 NAS','位置未再次校验','开始时未选中的文件'])assert.ok(dialogHTML.includes(label),label);
 assert.doesNotMatch(dialogHTML,/data-import-action|type="file"|<img|<video|CSV/);
 for(const bad of [-1,NaN,Infinity,'7',1.5,Number.MAX_SAFE_INTEGER+1])assert.equal(safeCount(bad),null);
 assert.equal(safeCount(0),0);assert.equal(safeCount(Number.MAX_SAFE_INTEGER),Number.MAX_SAFE_INTEGER);
 assert.match(summaryHTML(totals()),/<b>3<\/b><span>需处理<\/span>/);assert.match(summaryHTML(totals()),/<b>2<\/b><span>不在当前范围<\/span>/);
 assert.doesNotMatch(summaryHTML({row_total:-1,done:NaN,duplicates:Infinity,unfinished:'99',error_count:1.5,statuses:{excluded:'<img>'}}),/NaN|Infinity|<img|-1|99/);
 assert.equal((summaryHTML().match(/<b>—<\/b>/g)||[]).length,6);
 assert.match(summaryCaption(totals()),/当前范围 203 个文件/);
 assert.match(taskRange(result('r').task),/2026-10-14（已固定）.*照片和视频.*手选范围已固定.*排除 7 个/);
 assert.match(taskRange({scope:'all',media:'video',selection_mode:'all'}),/全部日期.*仅视频.*按条件全选/);
 const escaped=entryRows([{name:'<img onerror="x">.MP4',kind:'video',bytes:-1,captured:'<script>d</script>',slot:1,status:'archiving',receipt_status:'error',error:'<img src=x>',archive_name:'<b>name</b>',archive_path:'/<script>path</script>" onmouseover="x'}]);
 assert.doesNotMatch(escaped,/<img|<script|<b>name| onmouseover="x|href=|<a /);assert.match(escaped,/&lt;img/);assert.match(escaped,/大小不明/);assert.match(escaped,/归档需处理/);assert.match(escaped,/卡槽 1/);
 const awaiting=entryRows(entries(1,0,{status:'archiving',receipt_status:'done'}));assert.match(awaiting,/等待归档/);assert.doesNotMatch(awaiting,/已归档|已存在/,'A successful receipt is not a completed task item');
 const falseArchive=entryRows(entries(1,0,{status:'error',archive_name:'SUCCESS.JPG',archive_path:'/originals/SUCCESS.JPG'}));assert.match(falseArchive,/需处理.*尚无归档记录/);assert.doesNotMatch(falseArchive,/SUCCESS.JPG|\/originals/,'A malformed error row cannot borrow an archive path to appear successfully archived');
 const recordedArchive=entryRows(entries(1,0,{status:'duplicate',archive_name:'<b>name</b>',archive_path:'/<script>path</script>" onmouseover="x'}));assert.match(recordedArchive,/已存在/);assert.match(recordedArchive,/&lt;script&gt;path&lt;\/script&gt;&quot;/);assert.doesNotMatch(recordedArchive,/<script|<b>name| onmouseover="x/);
 assert.match(entryRows(entries(1,0,{status:'excluded'})),/不在当前范围/);
 assert.match(entryRows(entries(1,0,{status:'done'})),/已归档.*未找到可关联的归档记录/);
 assert.equal((entryRows(entries(101)).match(/<tr>/g)||[]).length,100);

 const f=fixture(),{ui,nodes,take,requests}=f;
 assert.equal(requests.length,0,'Initialization cannot read records, scan media, or connect hardware');
 const opening=ui.open('task-a');const first=take();assert.equal(first.endpoint,'/api/imports/task_entries');assert.deepEqual(first.body,{id:'task-a',page:0,page_size:100,filter:'all'});
 assert.equal(nodes['#import-details-next'].disabled,true);assert.equal(nodes['#import-details-close'].disabled,false);
 await settle(first,result('task-a'));await opening;
 assert.match(nodes['#import-details-range'].textContent,/已固定/);assert.match(nodes['#import-details-destination'].textContent,/本次导入位置（记录）：\/originals/);assert.equal(nodes['#import-details-destination'].title,'/originals');
 assert.equal(nodes['#import-details-next'].disabled,false);assert.equal(nodes['#import-details-prev'].disabled,true);
 assert.match(nodes['#import-details-page'].textContent,/1–100.*205/);assert.equal((nodes['#import-details-rows'].innerHTML.match(/<tr>/g)||[]).length,100);
 const next=nodes['#import-details-next'].onclick(),nextRequest=take();assert.equal(nextRequest.body.page,1);assert.equal(nodes['#import-details-next'].disabled,true);
 await settle(nextRequest,result('task-a',{page:1}));await next;assert.match(nodes['#import-details-page'].textContent,/101–200/);
 const last=nodes['#import-details-next'].onclick(),lastRequest=take();await settle(lastRequest,result('task-a',{page:2}));await last;
 assert.equal((nodes['#import-details-rows'].innerHTML.match(/<tr>/g)||[]).length,5);assert.equal(nodes['#import-details-next'].disabled,true);
 const oldRows=nodes['#import-details-rows'].innerHTML;
 nodes['#import-details-filter'].value='error';const changing=nodes['#import-details-filter'].onchange(),errorRequest=take();assert.deepEqual(errorRequest.body,{id:'task-a',page:0,page_size:100,filter:'error'});
 assert.match(nodes['#import-details-display'].textContent,/仍显示「全部记录」第 3 页/);assert.equal(nodes['#import-details-prev'].disabled,true);
 await fail(errorRequest,'记录读取失败 <script>');await changing;
 assert.equal(nodes['#import-details-rows'].innerHTML,oldRows);assert.match(nodes['#import-details-display'].textContent,/全部记录.*上次结果/);assert.equal(ui.display.filter,'all');assert.equal(nodes['#import-details-filter'].value,'error');
 assert.equal(nodes['#import-details-status'].textContent,'记录读取失败 <script>','API errors are set as text, not HTML');assert.equal(nodes['#import-details-retry'].hidden,false);
 const retry=nodes['#import-details-retry'].onclick(),retryRequest=take();assert.equal(retryRequest.body.filter,'error');assert.equal(retryRequest.body.page,0);
 await settle(retryRequest,result('task-a',{filter:'error',total:3,entryExtra:{status:'archiving',receipt_status:'error',receipt_error:'Disk full'}}));await retry;
 assert.match(nodes['#import-details-display'].textContent,/当前显示「需处理」.*3 个/);assert.match(nodes['#import-details-rows'].innerHTML,/归档需处理.*Disk full/);assert.equal(nodes['#import-details-retry'].hidden,true);
 const refreshed=nodes['#import-details-refresh'].onclick(),refreshRequest=take();assert.equal(refreshRequest.body.page,0);await settle(refreshRequest,result('task-a',{filter:'error',total:0}));await refreshed;
 assert.match(nodes['#import-details-rows'].innerHTML,/此筛选下没有文件记录/);assert.equal(nodes['#import-details-next'].disabled,true);assert.equal(nodes['#import-details-prev'].disabled,true);
 // Rapid filter switches reject out-of-order results, including their finally blocks.
 const slow=ui.load('completed',0),slowRequest=take(),fast=ui.load('unfinished',0),fastRequest=take();
 await settle(slowRequest,result('task-a',{filter:'completed',total:50,entryExtra:{status:'done',name:'STALE.JPG'}}));await slow;assert.equal(ui.loading,true);
 await settle(fastRequest,result('task-a',{filter:'unfinished',total:153}));await fast;assert.equal(ui.display.filter,'unfinished');assert.doesNotMatch(nodes['#import-details-rows'].innerHTML,/STALE/);
 const refreshAfterPaging=nodes['#import-details-next'].onclick(),paging=take();await settle(paging,result('task-a',{filter:'unfinished',page:1,total:153}));await refreshAfterPaging;
 const manualRefresh=nodes['#import-details-refresh'].onclick(),manualRequest=take();assert.equal(manualRequest.body.page,0,'Refresh starts at page zero when live task counts may shrink');await settle(manualRequest,result('task-a',{filter:'unfinished',total:2}));await manualRefresh;
 // Inconsistent responses cannot replace a trustworthy old snapshot or mark rows completed.
 const validRows=nodes['#import-details-rows'].innerHTML;
 for(const malformed of [{total:-1},{total_pages:NaN},{page_size:1000},{entries:[null]},{entries:[]},{task:{id:'another-task'}}]){
  const badLoad=ui.load('all',0),badRequest=take();await settle(badRequest,result('task-a',{total:1,...malformed}));await badLoad;
  assert.equal(nodes['#import-details-rows'].innerHTML,validRows);assert.equal(ui.display.filter,'unfinished');assert.match(nodes['#import-details-status'].textContent,/返回不完整/);
 }
 const unknownCounts=ui.load('all',0),unknownRequest=take();await settle(unknownRequest,result('task-a',{total:1,summary:{row_total:NaN,selected_total:-1,done:'100',duplicates:Infinity,unfinished:null,error_count:'x'}}));await unknownCounts;
 assert.match(nodes['#import-details-summary-caption'].textContent,/当前范围 — 个/);assert.doesNotMatch(nodes['#import-details-summary'].innerHTML,/NaN|Infinity|100|x/);
 // Switching tasks clears metadata/rows immediately; old requests cannot cross into the new task.
 const oldTaskLoad=ui.load('all',0),oldTaskRequest=take(),newTask=ui.open('task-b'),newTaskRequest=take();
 assert.equal(nodes['#import-details-destination'].textContent,'');assert.doesNotMatch(nodes['#import-details-rows'].innerHTML,/FRAME/);
 await settle(newTaskRequest,result('task-b',{total:1,taskExtra:{backend:'sony',scope:'all',day:null,media:'photo',selection_mode:'all',source_name:'ILCE-7M5'},entryExtra:{name:'NEW.ARW',kind:'raw'}}));await newTask;
 await settle(oldTaskRequest,result('task-a',{total:1,entryExtra:{name:'OLD.JPG'}}));await oldTaskLoad;
 assert.equal(ui.id,'task-b');assert.match(nodes['#import-details-title'].textContent,/索尼/);assert.match(nodes['#import-details-rows'].innerHTML,/NEW.ARW.*RAW/);assert.doesNotMatch(nodes['#import-details-rows'].innerHTML,/OLD/);
 const closingLoad=ui.load('completed',0),closingRequest=take();nodes['#import-details-close'].onclick();assert.equal(ui.id,null);assert.equal(ui.loading,false);
 await settle(closingRequest,result('task-b',{filter:'completed',total:1,entryExtra:{name:'LATE.JPG'}}));await closingLoad;assert.equal(ui.id,null);assert.doesNotMatch(nodes['#import-details-rows'].innerHTML,/LATE/);
 assert.ok(requests.every(request=>request.endpoint==='/api/imports/task_entries'),'Details never read files, mutate tasks, or reconnect cameras');
 const readCount=requests.length;await new Promise(resolve=>setTimeout(resolve,20));assert.equal(requests.length,readCount,'No polling is launched after reading or closing details');
 f.cleanup();

 // Legacy builds and absent dialog fixtures do not instantiate an unavailable controller.
 for(const options of [{noClass:true},{noDialog:true}]){
  const legacy=fixture({integration:true,...options});assert.equal(legacy.ui.details,null);assert.equal(legacy.requests.length,0);
  legacy.ui.visible=true;legacy.ui.renderState(state([{id:'legacy',status:'done',total:1,done:1,failed:1}]));
  const details=legacy.nodes['#imports-tasks'].querySelectorAll('[data-import-details]');assert.equal(details.length,1);assert.equal(details[0].disabled,true);assert.equal(legacy.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').length,0);
  await details[0].onclick();assert.equal(legacy.requests.length,0);legacy.cleanup();
 }
 const integrated=fixture({integration:true});assert.ok(integrated.ui.details instanceof ImportDetails);assert.equal(integrated.requests.length,0);
 integrated.ui.visible=true;const imported=[{id:'completed',status:'done',backend:'card',total:1,done:1,error_count:0},{id:'cancelled',status:'cancelled',backend:'card',total:3,done:1,error_count:2,failed:0}];
 integrated.ui.renderState(state(imported));let buttons=integrated.nodes['#imports-tasks'].querySelectorAll('[data-import-details]');assert.equal(buttons.length,2);assert.equal(integrated.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').length,0);assert.ok(buttons.every(button=>!button.disabled));
 assert.match(integrated.nodes['#imports-tasks'].innerHTML,/2 需处理/);assert.match(taskHTML({id:'legacy-error',status:'done',failed:1}),/1 失败/);
 assert.doesNotMatch(taskHTML({id:'unsafe"<img>',status:'cancelled'}),/<img/);
 // A background state refresh keeps keyboard focus on the same task's fresh details button.
 const oldButton=buttons[1];oldButton.focus();integrated.ui.renderState(state(imported));buttons=integrated.nodes['#imports-tasks'].querySelectorAll('[data-import-details]');assert.notEqual(buttons[1],oldButton);assert.equal(integrated.doc.activeElement,buttons[1]);
 const openIntegrated=buttons[1].onclick(),openRequest=integrated.take();assert.equal(openRequest.body.id,'cancelled');assert.equal(openRequest.endpoint,'/api/imports/task_entries');
 const buttonBeforeRefresh=buttons[1];integrated.ui.renderState(state(imported));buttons=integrated.nodes['#imports-tasks'].querySelectorAll('[data-import-details]');assert.equal(buttons[1].focusCount,0,'Background task refresh cannot steal focus into a task button while the dialog is open');
 await settle(openRequest,result('cancelled',{total:3,taskExtra:{status:'cancelled'}}));await openIntegrated;
 integrated.nodes['#import-details-close'].onclick();assert.equal(integrated.doc.activeElement,buttons[1],'Closing finds the current opener after the task DOM was replaced');assert.equal(buttonBeforeRefresh.isConnected,false);
 const hiddenOpen=buttons[0].onclick(),hiddenRequest=integrated.take();await settle(hiddenRequest,result('completed',{total:1}));await hiddenOpen;
 integrated.ui.visible=false;integrated.nodes['#imports-view'].classList.add('hidden');const libraryFocus=new Element(integrated.doc);libraryFocus.focus();integrated.nodes['#import-details-close'].onclick();assert.equal(integrated.doc.activeElement,libraryFocus,'Closing a dialog whose task page is hidden cannot steal another workspace focus');
 integrated.cleanup();
 console.log('Import task details UI passed: explicit read-only ledger, task/filter/page races, stale-result labels, safe counts, receipt failures, pagination, retry, close and task focus guards');
})().catch(error=>{console.error(error);process.exitCode=1;});
