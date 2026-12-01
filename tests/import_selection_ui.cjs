const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockImports,ImportSelection,taskHTML}=require('../web/imports.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
class Element{
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this._html='';this.children=[];this.listeners={};this.attrs={};this.classes=new Set();this.dataset={};this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),toggle:(s,on)=>on?this.classes.add(s):this.classes.delete(s)};}
 set innerHTML(value){
  this._html=value;this.checks=[];
  for(const match of value.matchAll(/<input type="checkbox" data-import-index="(-?\d+)"[^>]*>/g)){
   const checkbox=new Element(),row=new Element();checkbox.dataset.importIndex=match[1];checkbox.checked=/ checked(?:\s|>)/.test(match[0]);checkbox.disabled=/ disabled(?:\s|>)/.test(match[0]);checkbox.closest=()=>row;this.checks.push(checkbox);
  }
  this.taskControls=[];for(const match of value.matchAll(/<button[^>]*data-import-action="([^"]+)"[^>]*data-import-task="([^"]+)"[^>]*>/g)){const button=new Element();button.dataset.importAction=match[1];button.dataset.importTask=match[2];if(/data-import-resume-blocked="true"/.test(match[0]))button.dataset.importResumeBlocked='true';button.disabled=/ disabled(?:\s|>)/.test(match[0]);this.taskControls.push(button);}
 }
 get innerHTML(){return this._html;}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focused=true;}
 querySelectorAll(selector){return selector==='[data-import-index]'?(this.checks||[]):selector==='[data-import-action]'?(this.taskControls||[]):[];}
 showModal(){this.open=true;}
 close(){this.open=false;this.listeners.close?.();}
}
function fixture(){
 const pending=[],nodes={};for(const match of html.matchAll(/id="(imports-[^"]+)"/g))nodes['#'+match[1]]=new Element();
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(),{value,checked:value==='today'}));
 const buttons=['card','sony'].map(importBackend=>Object.assign(new Element(),{dataset:{importBackend}}));
 nodes['#imports-rating'].value='0';nodes['#imports-media'].value='all';nodes['#imports-source-dialog'].open=false;
 const doc={querySelector:selector=>selector==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):nodes[selector],querySelectorAll:selector=>selector==='[data-import-backend]'?buttons:selector==='input[name="imports-scope"]'?scopes:[]};
 const api=(endpoint,body)=>new Promise((resolve,reject)=>pending.push({endpoint,body,resolve,reject}));
 const ui=new PhotoDockImports(doc,api,()=>{},()=>{});
 return {ui,pending,nodes,scopes};
}
const entry=index=>({name:'SAME.JPG',source_key:'opaque-'+index,selection_index:index,kind:index%2?'video':'image',bytes:10,captured:'2026-10-14',rating:0,protected:false,slot:index%2+1});
const result=(id='scan-one',total=250)=>({scan_id:id,backend:'card',status:'ready',entries:Array.from({length:Math.min(total,200)},(_,i)=>entry(i)),summary:{total,selected:total,unknown:0,photos:Math.ceil(total/2),videos:Math.floor(total/2),bytes:total*10},warnings:[]});
const state=scan=>({available:{card:{available:true},sony:{available:true}},destination:'/photos',tasks:[],scans:[scan]});
const page=(number,total=250,id='scan-one')=>({scan_id:id,page:number,page_size:100,total,total_pages:Math.ceil(total/100),entries:Array.from({length:Math.min(100,total-number*100)},(_,i)=>entry(number*100+i)),summary:result(id,total).summary});
function checked(nodes,index){return nodes['#imports-preview'].querySelectorAll('[data-import-index]').find(e=>Number(e.dataset.importIndex)===index);}
async function settle(pending,index,value){pending[index].resolve(value);await Promise.resolve();await Promise.resolve();}
(async()=>{
 const s=new ImportSelection(10,{photos:5,videos:5,bytes:100});assert.deepEqual(s.payload(),{mode:'all'});assert.equal(s.bits[1],3,'Unused tail bits must be zero');
 s.set(0,false,entry(0));s.set(9,false,entry(9));assert.equal(s.count,8);assert.deepEqual(s.stats,{photos:4,videos:4,bytes:80});
 const payload=s.payload(),encoded=Buffer.from(payload.bits,'base64');assert.equal(encoded[0],254);assert.equal(encoded[1],1);assert.equal(payload.total,10);
 s.selectNone();assert.equal(s.count,0);s.set(8,true,entry(8));assert.equal(Buffer.from(s.payload().bits,'base64')[1],1);s.selectAll();assert.deepEqual(s.payload(),{mode:'all'});
 const large=new ImportSelection(100000,{photos:100000,videos:0,bytes:1000000});assert.equal(large.bits.length,12500);large.selectNone();large.set(99999,true,entry(99999));assert.equal(large.count,1);assert.equal(Buffer.from(large.payload().bits,'base64').length,12500);
 assert.throws(()=>new ImportSelection(100001),/数量无效/);assert.equal(large.set(100000,true,entry(100000)),false);
 const {ui,pending,nodes}=fixture();assert.equal(nodes['#imports-media'].value,'all');ui.chooseCard('/Volumes/CARD');ui.scanId='scan-one';ui.renderState(state(result()));
 assert.equal(pending.length,0,'Ready state first-page preview must not trigger another camera scan or redundant page request');
 assert.equal(ui.selection.count,250);assert.match(nodes['#imports-page-label'].textContent,/第 1–100 个 \/ 共 250 个/);assert.equal(nodes['#imports-preview'].querySelectorAll('[data-import-index]').length,100);
 assert.match(nodes['#imports-start'].textContent,/250 个文件/);assert.match(nodes['#imports-watch-note'].textContent,/本次拍摄日期保持不变/);
 const originalCheckbox=checked(nodes,0);originalCheckbox.checked=false;originalCheckbox.onchange();assert.equal(ui.selection.count,249);assert.match(nodes['#imports-selection-count'].textContent,/已选 249 个 · 排除 1 个/);assert.match(nodes['#imports-watch-note'].textContent,/仅补齐选中的这批，不追加新拍文件/);
 ui.renderState(state(result()));assert.equal(ui.selection.count,249);assert.equal(checked(nodes,0),originalCheckbox,'State polling must preserve the current checkbox DOM and focus');
 const next=ui.loadPage(1);assert.deepEqual(pending[0].body,{scan_id:'scan-one',page:1,page_size:100});assert.equal(nodes['#imports-start'].disabled,true);await settle(pending,0,page(1));await next;assert.equal(ui.page,1);assert.equal(ui.selection.has(0),false);
 ui.selectNone();assert.equal(ui.selection.count,0);assert.equal(nodes['#imports-start'].disabled,true);ui.selectPage();assert.equal(ui.selection.count,100);assert.deepEqual(ui.selection.stats,{photos:50,videos:50,bytes:1000});
 await ui.loadPage(0);const second=checked(nodes,1);assert.equal(second.checked,false);second.checked=true;second.onchange();assert.equal(ui.selection.count,101);assert.equal(ui.selection.has(0),false);assert.equal(ui.selection.has(1),true);assert.equal(ui.selection.has(100),true);assert.equal(ui.selection.has(200),false,'Same filenames across slots cannot become the selection identity');
 const late=ui.loadPage(2);await ui.loadPage(0);await settle(pending,1,page(2));await late;assert.equal(ui.page,0,'An old page response must not replace a newer page');assert.equal(ui.selection.count,101);
 const failed=ui.loadPage(2,true);pending[2].reject(Error('read failed'));await failed;assert.equal(ui.page,0);assert.equal(ui.selection.count,101);assert.equal(nodes['#imports-page-retry'].hidden,false);assert.match(nodes['#imports-page-label'].textContent,/保留之前的选择/);
 const retry=nodes['#imports-page-retry'].onclick();await settle(pending,3,page(2));await retry;assert.equal(ui.page,2);assert.equal(nodes['#imports-preview'].querySelectorAll('[data-import-index]').length,50);assert.match(nodes['#imports-page-label'].textContent,/第 201–250 个/);
 const beforeStart=ui.selection.payload();nodes['#imports-watch'].checked=true;const starting=ui.start();assert.deepEqual(pending[4].body,{scan_id:'scan-one',watch:true,selection:beforeStart});assert.equal(beforeStart.mode,'fixed');
 ui.renderState(state(result()));assert.equal(nodes['#imports-start'].disabled,true,'Background state polling must not unlock a pending start');const countBefore=pending.length;await ui.start();assert.equal(pending.length,countBefore,'A pending start survives background ready refresh without a duplicate submission');
 const flags=Buffer.from(beforeStart.bits,'base64');assert.ok(flags[0]&(1<<1));assert.equal(flags[0]&(1<<0),0);assert.ok(flags[100>>3]&(1<<(100%8)));assert.equal(flags[200>>3]&(1<<(200%8)),0);
 await settle(pending,4,{id:'import-one'});await settle(pending,5,state(result()));await starting;assert.equal(nodes['#imports-start'].disabled,true,'Consumed scan cannot restart through polling');
 ui.scanId='scan-two';ui.renderState(state(result('scan-two')));const sourceChanged=ui.loadPage(2);nodes['#imports-media'].value='video';nodes['#imports-media'].onchange();assert.equal(ui.scanId,null);assert.equal(ui.selection,null);await settle(pending,6,page(2,250,'scan-two'));await sourceChanged;assert.equal(ui.selection,null);assert.equal(nodes['#imports-page-label'].textContent,'尚未扫描');
 const scan=ui.scan();assert.equal(pending[7].body.media,'video');assert.equal(pending[7].body.scope,'today');await settle(pending,7,{scan_id:'scan-video',status:'scanning'});await settle(pending,8,state({...result('scan-video',1),entries:[{...entry(0),kind:'video'}],summary:{total:1,selected:1,photos:0,videos:1,unknown:0,bytes:10}}));await scan;assert.equal(ui.selection.stats.videos,1);assert.equal(ui.selection.fixed,false);
 for(let i=0;i<20;i++)ui.cachePage(i,[entry(0)]);assert.ok(ui.pages.size<=8,'Browser page cache must remain bounded independently of bitset');
 ui.setVisible(false);assert.equal(ui.timer,null);
 const invalid=fixture();invalid.ui.scanId='scan-one';invalid.ui.renderState(state(result()));const corrupt=invalid.ui.loadPage(1);const corruptPage=page(1);corruptPage.entries[0].selection_index=99;await settle(invalid.pending,0,corruptPage);await corrupt;assert.equal(invalid.ui.selection,null);assert.equal(invalid.ui.scanId,null);assert.equal(invalid.nodes['#imports-start'].disabled,true,'Mismatched selection indices must invalidate the reviewed scan');invalid.ui.setVisible(false);
 const task={id:'task-one',backend:'sony',status:'paused',total:2,done:1,scope:'today',day:'2026-10-14',media:'photo',selection_mode:'fixed',excluded_count:3,destination:'/photos/<keep>'};
 const stoppingHTML=taskHTML({...task,worker_active:true,can_resume:false});assert.match(stoppingHTML,/正在暂停/);assert.match(stoppingHTML,/data-import-resume-blocked="true" disabled/);assert.match(stoppingHTML,/2026-10-14（已固定）/);assert.match(stoppingHTML,/仅照片 · 含 RAW/);assert.match(stoppingHTML,/固定手选 · 排除 3 个/);assert.match(stoppingHTML,/title="\/photos\/&lt;keep&gt;"/);
 const authHTML=taskHTML({...task,worker_active:false,needs_auth:true,can_resume:false});assert.doesNotMatch(authHTML,/data-import-action="resume"/);assert.match(authHTML,/重新输入相机认证信息并扫描；已归档原片保留/);assert.match(authHTML,/data-import-action="cancel"/);
 assert.match(taskHTML({...task,scope:'all',media:'video',selection_mode:'all',worker_active:false,needs_auth:false,can_resume:true}),/全部日期 \/ 仅视频 \/ 全选符合条件/);
 assert.doesNotMatch(taskHTML({id:'legacy',backend:'card',status:'paused'}),/data-import-resume-blocked/,'Older task fields must remain compatible');
 const locked=fixture();locked.ui.renderState({...state(result()),tasks:[{...task,worker_active:true,can_resume:false}]});const blocked=locked.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(button=>button.dataset.importAction==='resume');assert.equal(blocked.disabled,true,'Binding must preserve server resume block rather than clear disabled');await blocked.onclick();assert.equal(locked.pending.length,0,'Blocked resume must not send a control request');locked.ui.setVisible(false);
 console.log('Import selection UI passed: 100k compact bitset, full pagination, same-name independence, type filters, cross-page and polling persistence, stale-response/error recovery, explicit subset reconnection');
})().catch(error=>{console.error(error);process.exitCode=1;});
