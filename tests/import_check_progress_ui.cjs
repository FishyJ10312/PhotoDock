const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockImports,taskHTML}=require('../web/imports.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8'),size=1048576*48;
const file=(stage='source',fraction=.5,extra={})=>({name:'C0001.MP4',kind:'video',slot:1,bytes_total:size,bytes_done:null,progress:null,speed_bps:null,measurement:'none',check_stage:stage,read_bytes:Math.floor(size*fraction),read_total:size,read_progress:fraction,read_measurement:stage==='archive'?'archive_sha_read_bytes':'source_sha_read_bytes',...extra});
const task=(stage='source',fraction=.5,extra={},fileExtra={})=>({id:'read-task',backend:'card',status:'running',phase:'checking_existing',total:1,done:0,duplicates:0,failed:0,bytes_done:0,current_file:file(stage,fraction,fileExtra),...extra});
const state=t=>({available:{card:{available:true},sony:{available:true}},destination:'/photos',tasks:t?[t]:[],scans:[],activity:{scans:0,tasks:t?.status==='running'?1:0}});
const current=html=>html.match(/<div class="imports-current-phase"[\s\S]*?<\/div>/)?.[0]||'';
const checkBar=html=>html.match(/<progress class="imports-check-progress imports-file-progress"[^>]*>/)?.[0]||'';
const overall=html=>html.match(/<progress class="imports-overall-progress"[^>]*>/)?.[0]||'';
class Element{
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this._html='';this.controls=[];this.children=[];this.listeners={};this.attrs={};this.dataset={};this.classes=new Set();this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),toggle:(s,on)=>on?this.classes.add(s):this.classes.delete(s)};}
 set innerHTML(value){this._html=value;this.controls=[];for(const match of value.matchAll(/<button[^>]*data-import-action="([^"]+)"[^>]*data-import-task="([^"]+)"[^>]*>/g)){const button=new Element();button.dataset.importAction=match[1];button.dataset.importTask=match[2];if(/data-import-resume-blocked="true"/.test(match[0]))button.dataset.importResumeBlocked='true';button.disabled=/ disabled(?:\s|>)/.test(match[0]);this.controls.push(button);}}
 get innerHTML(){return this._html;}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focused=true;}
 querySelectorAll(selector){return selector==='[data-import-action]'?this.controls:[];}
 showModal(){this.open=true;}
 close(){this.open=false;this.listeners.close?.();}
}
function fixture(){
 const requests=[],nodes={};for(const match of html.matchAll(/id="(imports-[^"]+)"/g))nodes['#'+match[1]]=new Element();
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(),{value,checked:value==='today'}));
 const backends=['card','sony'].map(importBackend=>Object.assign(new Element(),{dataset:{importBackend}}));nodes['#imports-rating'].value='0';nodes['#imports-media'].value='all';nodes['#imports-source-dialog'].open=false;
 const doc={querySelector:s=>s==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):nodes[s],querySelectorAll:s=>s==='[data-import-backend]'?backends:s==='input[name="imports-scope"]'?scopes:[]};
 const api=(endpoint,body)=>new Promise((resolve,reject)=>requests.push({endpoint,body,resolve,reject}));const ui=new PhotoDockImports(doc,api,()=>{},()=>{});
 const take=endpoint=>{const request=requests.find(request=>!request.handled&&request.endpoint===endpoint);assert.ok(request,'Missing '+endpoint);request.handled=true;return request;};
 return {ui,nodes,requests,take};
}
async function settle(request,value){request.resolve(value);for(let i=0;i<8;i++)await Promise.resolve();}
(async()=>{
 const source=taskHTML(task());assert.match(current(source),/正在读取卡内文件核对 C0001\.MP4/);assert.match(current(source),/已读 24\.0 MB \/ 48\.0 MB · 50%/);assert.match(checkBar(source),/value="50"/);assert.match(checkBar(source),/卡内文件读取进度/);assert.match(overall(source),/value="0"/);assert.doesNotMatch(current(source),/MB\/s|ETA|剩余时间/);assert.match(source,/0 已归档 · 0 已存在/);
 const archive=taskHTML(task('archive',0));assert.match(current(archive),/正在读取电脑已归档原片核对/);assert.match(current(archive),/已读 0 B \/ 48\.0 MB · 0%/);assert.match(checkBar(archive),/value="0"/);assert.match(checkBar(archive),/电脑原片读取进度/);assert.doesNotMatch(current(archive),/已读 24\.0 MB/);
 for(const stage of ['source','archive']){const eof=taskHTML(task(stage,1));assert.match(checkBar(eof),/value="100"/);assert.match(overall(eof),/value="0"/);assert.match(eof,/0 已归档 · 0 已存在/);assert.match(current(eof),/读完后仍需确认卡内文件与电脑原片内容一致，随后才计入已存在/);}
 const staleStage=taskHTML(task('archive',.5,{}, {read_measurement:'source_sha_read_bytes'}));assert.match(current(staleStage),/正在读取电脑已归档原片核对/);assert.doesNotMatch(checkBar(staleStage),/value=/);assert.doesNotMatch(current(staleStage),/已读|50%/,'A late source read sample cannot be presented as archive read progress');
 for(const measurement of ['none','local_staged_bytes','untrusted','<script>bad</script>',null]){const value=taskHTML(task('source',.5,{}, {read_measurement:measurement,bytes_done:size,progress:1,measurement:'local_staged_bytes',speed_bps:1048576}));assert.doesNotMatch(checkBar(value),/value=/);assert.doesNotMatch(current(value),/已读|50%|MB\/s|<script>/,'Copy or unknown measurement cannot prove hash-reading progress');}
 for(const bad of [NaN,Infinity,-1,1.5,'12',null,Number.MAX_SAFE_INTEGER+1]){const value=taskHTML(task('source',.5,{}, {read_bytes:bad}));assert.doesNotMatch(checkBar(value),/value=/);assert.doesNotMatch(current(value),/已读|NaN|Infinity|-1 B/);}
 for(const bad of [NaN,Infinity,0,-1,1.5,'48',null,Number.MAX_SAFE_INTEGER+1])assert.doesNotMatch(checkBar(taskHTML(task('source',.5,{}, {read_total:bad}))),/value=/);
 for(const bad of [NaN,Infinity,-1,2,'0.5',null])assert.doesNotMatch(checkBar(taskHTML(task('source',.5,{}, {read_progress:bad}))),/value=/);
 assert.doesNotMatch(checkBar(taskHTML(task('source',.5,{}, {read_progress:.9}))),/value=/,'Fraction must agree with actual bytes read');assert.doesNotMatch(checkBar(taskHTML(task('source',1,{}, {read_bytes:size+1}))),/value=/);
 const lastByte=taskHTML(task('source',1,{}, {read_bytes:size-1,read_progress:(size-1)/size}));assert.match(checkBar(lastByte),/value="99"/);assert.match(overall(lastByte),/value="0"/);
 const roundedEOF=taskHTML(task('source',1,{}, {read_bytes:size-1,read_progress:1}));assert.match(checkBar(roundedEOF),/value="99"/);assert.doesNotMatch(checkBar(roundedEOF),/value="100"/,'A rounded-up fraction cannot override the actual last unread byte');assert.match(roundedEOF,/0 已归档 · 0 已存在/);
 const injected=taskHTML(task('source',.5,{}, {name:'<img onerror=alert(1)>".MP4'}));assert.doesNotMatch(injected,/<img/);assert.match(current(injected),/&lt;img onerror=alert\(1\)&gt;&quot;\.MP4/);assert.doesNotMatch(taskHTML(task('<script>stage</script>',.5)),/<script>/);
 const legacy=taskHTML(task(null,.5,{}, {read_measurement:'none',read_bytes:null,read_total:null,read_progress:null}));assert.match(current(legacy),/正在核对已导入文件/);assert.doesNotMatch(checkBar(legacy),/value=/,'Old check metadata retains indeterminate progress');
 assert.doesNotMatch(checkBar(taskHTML(task('source',.5,{backend:'sony'}))),/value=/,'Sony lacks a supported card-read measurement');
 for(const status of ['paused','pausing','done','completed','cancelled','failed'])assert.equal(checkBar(taskHTML(task('source',.5,{status}))),'' );
 const proofComplete=taskHTML(task('archive',1,{status:'done',duplicates:1}));assert.equal(checkBar(proofComplete),'');assert.match(overall(proofComplete),/value="100"/);assert.match(proofComplete,/0 已归档 · 1 已存在/);
 const copying=taskHTML(task('archive',1,{phase:'copying'}, {measurement:'local_staged_bytes',bytes_done:0,bytes_total:size,progress:0}));assert.equal(checkBar(copying),'');assert.match(copying,/正在复制 C0001\.MP4/);assert.match(copying,/class="imports-file-progress" max="100" value="0"/);assert.doesNotMatch(current(copying),/已读|电脑已归档原片核对/);

 // Exercise the actual controller with independently resolving GET snapshots:
 // a previous card-read reply must not roll back a newer archive-read stage.
 const f=fixture();const open=f.ui.setVisible(true);await settle(f.take('/api/imports/state'),state(task()));await open;assert.match(current(f.nodes['#imports-tasks'].innerHTML),/卡内文件核对/);
 const oldGET=f.ui.refresh(),oldRequest=f.take('/api/imports/state');const newGET=f.ui.refresh(),newRequest=f.take('/api/imports/state');await settle(newRequest,state(task('archive',0)));await newGET;await settle(oldRequest,state(task('source',1)));await oldGET;assert.match(current(f.nodes['#imports-tasks'].innerHTML),/电脑已归档原片核对/);assert.match(checkBar(f.nodes['#imports-tasks'].innerHTML),/value="0"/);
 const pause=f.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(button=>button.dataset.importAction==='pause');const pausing=pause.onclick();assert.deepEqual(f.take('/api/imports/control').body,{id:'read-task',action:'pause'});const controlRequest=f.requests.find(request=>request.endpoint==='/api/imports/control');await settle(controlRequest,{ok:true});await settle(f.take('/api/imports/state'),state(task('archive',.5,{status:'paused',worker_active:true,can_resume:false})));await pausing;assert.equal(checkBar(f.nodes['#imports-tasks'].innerHTML),'');assert.match(f.nodes['#imports-tasks'].innerHTML,/<span>正在暂停<\/span>/);
 f.ui.renderState(state(task('archive',1,{status:'paused',worker_active:false,can_resume:true})));const resume=f.nodes['#imports-tasks'].querySelectorAll('[data-import-action]').find(button=>button.dataset.importAction==='resume');const resuming=resume.onclick();const resumeRequest=f.take('/api/imports/control');assert.deepEqual(resumeRequest.body,{id:'read-task',action:'resume'});await settle(resumeRequest,{ok:true});await settle(f.take('/api/imports/state'),state(task('source',0)));await resuming;assert.match(current(f.nodes['#imports-tasks'].innerHTML),/卡内文件核对/);assert.match(checkBar(f.nodes['#imports-tasks'].innerHTML),/value="0"/);assert.doesNotMatch(current(f.nodes['#imports-tasks'].innerHTML),/电脑已归档原片核对|100%/);
 f.ui.renderState(state(task('archive',1,{status:'done',duplicates:1})));assert.equal(checkBar(f.nodes['#imports-tasks'].innerHTML),'');assert.match(overall(f.nodes['#imports-tasks'].innerHTML),/value="100"/);f.ui.setVisible(false);assert.equal(f.ui.timer,null);
 console.log('Existing-file read progress UI passed: source/archive proof-bound byte counters, EOF still unconfirmed, reset and late-GET safety, pause/resume interaction, invalid and injected fields, indeterminate legacy checks, copying/Sony compatibility');
})().catch(error=>{console.error(error);process.exitCode=1;});
