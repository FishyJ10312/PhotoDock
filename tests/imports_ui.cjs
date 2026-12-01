const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockImports,previewHTML,taskHTML,dayString}=require('../web/imports.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
class Element{
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this.innerHTML='';this.children=[];this.listeners={};this.attrs={};this.classes=new Set();this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),toggle:(s,on)=>on===undefined?(this.classes.has(s)?this.classes.delete(s):this.classes.add(s)):(on?this.classes.add(s):this.classes.delete(s))};}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focused=true;}
 querySelectorAll(){return [];}
 showModal(){this.open=true;}
 close(){this.open=false;this.listeners.close?.();}
}
function fixture(){
 const pending=[],nodes={};for(const match of html.matchAll(/id="(imports-[^"]+)"/g))nodes['#'+match[1]]=new Element();
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(),{value,checked:value==='today'}));
 const buttons=['card','sony'].map(importBackend=>Object.assign(new Element(),{dataset:{importBackend}}));
 nodes['#imports-rating'].value='0';nodes['#imports-source-dialog'].open=false;
 const doc={querySelector:selector=>selector==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):nodes[selector],querySelectorAll:selector=>selector==='[data-import-backend]'?buttons:selector==='input[name="imports-scope"]'?scopes:[]};
 const api=(endpoint,body)=>new Promise((resolve,reject)=>pending.push({endpoint,body,resolve,reject}));
 const ui=new PhotoDockImports(doc,api,()=>{},()=>{});
 return {ui,pending,nodes,scopes,buttons};
}
const state=(extra={})=>({available:{card:{available:true},sony:{available:true}},destination:'/originals',tasks:[],scans:[],...extra});
const scanned=(id,extra={})=>({scan_id:id,backend:'card',status:'ready',entries:[{name:'A.JPG',source_key:'A-key',selection_index:0,kind:'photo',bytes:10,captured:'2026-10-14',rating:0,protected:false}],summary:{total:3,selected:1,unknown:2,photos:1,videos:0,bytes:10},warnings:[],...extra});
const resolve=async(pending,index,value)=>{pending[index].resolve(value);await Promise.resolve();await Promise.resolve();};
(async()=>{
 assert.match(html,/data-view="imports"/);assert.match(html,/src="\/imports\.js"/);
 const dialog=html.split('<dialog id="imports-source-dialog"')[1].split('</dialog>')[0];
 assert.doesNotMatch(dialog,/folder-create|folder-new|<form/,'Card source browser must provide no write operation');
 assert.match(html,/type="password" autocomplete="off"/);assert.match(html,/重启软件后需重新连接验证/);
 assert.equal(dayString(new Date(2026,0,2,0,0,0)),'2026-01-02');
 const f=fixture(),{ui,pending,nodes,scopes}=f;
 assert.equal(pending.length,0,'Initialization may not connect, discover, scan, or import');
 assert.equal(nodes['#imports-start'].disabled,true);assert.equal(nodes['#imports-watch'].checked,false);
 const showing=ui.setVisible(true);assert.equal(pending[0].endpoint,'/api/imports/state');assert.equal(pending[0].body,undefined,'Refresh must be read-only GET via wrapper');
 await resolve(pending,0,state());await showing;
 assert.equal(nodes['#imports-destination'].textContent,'/originals');assert.equal(nodes['#imports-protected'].disabled,false);
 const stale=ui.refresh();ui.setVisible(false);await resolve(pending,1,state({destination:'/stale'}));await stale;
 assert.equal(nodes['#imports-destination'].textContent,'/originals','Leaving view must reject late state');
 ui.visible=true;
 // A delayed folder read cannot override a newer selection or a closed picker.
 ui.dialog.showModal();const slow=ui.browse('/slow'),fast=ui.browse('/fast');
 assert.equal(pending[2].endpoint,'/api/imports/browse');assert.deepEqual(pending[2].body,{path:'/slow'});
 await resolve(pending,3,{path:'/fast',parent:'/',selectable:true,folders:[],favorites:[]});await fast;
 await resolve(pending,2,{path:'/slow',parent:'/',selectable:true,folders:[],favorites:[]});await slow;
 assert.equal(ui.sourceCurrent,'/fast');const closed=ui.browse('/closed');ui.dialog.close();
 await resolve(pending,4,{path:'/closed',parent:'/',selectable:true,folders:[],favorites:[]});await closed;
 assert.equal(ui.sourceCurrent,null);assert.equal(nodes['#imports-source-pick'].focused,true);
 ui.chooseCard('/Volumes/CAMERA');assert.equal(nodes['#imports-source-path'].textContent,'/Volumes/CAMERA');
 const scan=ui.scan();assert.equal(pending[5].endpoint,'/api/imports/scan');assert.equal(pending[5].body.scope,'today');assert.equal(pending[5].body.source,'/Volumes/CAMERA');assert.equal(pending[5].body.protected_only,false);
 assert.equal(nodes['#imports-start'].disabled,true);await resolve(pending,5,{scan_id:'one',status:'scanning'});
 assert.equal(pending[6].endpoint,'/api/imports/state');await resolve(pending,6,state({scans:[scanned('one')]}));await scan;
 assert.equal(nodes['#imports-start'].disabled,false);assert.match(nodes['#imports-warnings'].innerHTML,/2 个文件无法读取拍摄日期/);assert.match(nodes['#imports-warnings'].innerHTML,/不会导入/);
 assert.equal(pending.filter(p=>p.endpoint==='/api/imports/start').length,0,'Ready scan must never start automatically');
 scopes.forEach(s=>s.checked=s.value==='all');scopes[2].onchange();assert.equal(nodes['#imports-start'].disabled,true,'Filter changes must invalidate reviewed scan');
 ui.renderState(state({scans:[scanned('one')]}));assert.equal(nodes['#imports-start'].disabled,true,'An old state scan cannot reactivate a changed selection');
 ui.setBackend('sony');nodes['#imports-sony-ip'].value='192.168.1.20';nodes['#imports-sony-user'].value='camera-user';nodes['#imports-sony-password'].value='test-secret';nodes['#imports-sony-fingerprint'].value='ABC';nodes['#imports-protected'].checked=true;nodes['#imports-rating'].value='3';
 const sonyScan=ui.scan();assert.deepEqual(pending[7].body,{backend:'sony',source:'wifi:192.168.1.20',scope:'all',day:nodes['#imports-day'].value,media:'all',protected_only:true,min_rating:3,auth:{username:'camera-user',password:'test-secret',fingerprint:'ABC'}});
 await resolve(pending,7,{scan_id:'sony-one',status:'scanning'});await resolve(pending,8,state({scans:[scanned('sony-one',{backend:'sony',entries:[{name:'<img onerror=alert(1)>.ARW',source_key:'sony-key',selection_index:0,kind:'photo',bytes:10,captured:null,rating:3,protected:true,slot:1}]})]}));await sonyScan;
 assert.equal(nodes['#imports-sony-password'].value,'','Credential field must clear after scan');assert.doesNotMatch(nodes['#imports-preview'].innerHTML,/<img/);assert.match(nodes['#imports-preview'].innerHTML,/&lt;img/);assert.match(nodes['#imports-preview'].innerHTML,/日期不明/);assert.match(nodes['#imports-preview'].innerHTML,/已保护/);assert.match(nodes['#imports-preview'].innerHTML,/★★★/);
 assert.equal(nodes['#imports-watch'].checked,false,'Reconnect must remain explicit opt-in');
 nodes['#imports-watch'].checked=true;const starting=ui.start();assert.deepEqual(pending[9].body,{scan_id:'sony-one',watch:true,selection:{mode:'all'}});
 const length=pending.length;await ui.start();assert.equal(pending.length,length,'Double click cannot launch a duplicate task');
 await resolve(pending,9,{id:'task-one'});await resolve(pending,10,state({tasks:[{id:'task-one',backend:'sony',status:'waiting_reconnect',total:5,done:1,duplicates:0,bytes_done:10}]}));await starting;
 assert.equal(nodes['#imports-start'].disabled,true);assert.match(nodes['#imports-tasks'].innerHTML,/等待相机重连/);assert.match(nodes['#imports-tasks'].innerHTML,/value="20"/);
 const controlButton=new Element();const control=ui.control('task-one','resume',controlButton);assert.deepEqual(pending[11].body,{id:'task-one',action:'resume'});const controlCount=pending.length;await ui.control('task-one','resume',new Element());assert.equal(pending.length,controlCount,'Refreshing controls must not allow a duplicate pending action');await resolve(pending,11,{});await resolve(pending,12,state({tasks:[]}));await control;
 ui.scanId='failed';ui.backend='sony';ui.renderState(state({scans:[{scan_id:'failed',backend:'sony',status:'failed',error:'Authentication needed',details:{fingerprint:'SHOWN'}}]}));
 assert.match(nodes['#imports-warnings'].textContent,/SHOWN/);assert.equal(nodes['#imports-sony-fingerprint'].value,'ABC','Observed certificate may never auto-fill trusted fingerprint');
 ui.renderState(state({available:{card:{available:false},sony:{available:false,reason:'SDK missing'}}}));assert.equal(nodes['#imports-protected'].disabled,true);assert.equal(nodes['#imports-rating'].disabled,true);assert.equal(nodes['#imports-scan'].disabled,true);
 const rows=Array.from({length:150},(_,i)=>({name:'file'+i,kind:'video',bytes:1,captured:null}));assert.equal((previewHTML(rows).match(/<tr>/g)||[]).length,100,'Preview must remain bounded');
 assert.doesNotMatch(taskHTML({id:'x',status:'completed',total:1,done:1,error:'<script>bad</script>'}),/<script>|data-import-action/);
 assert.equal(ui.safeError(Error('bad test-secret auth'),'test-secret'),'bad •••••• auth');
 nodes['#imports-sony-password'].value='unsent-secret';ui.setVisible(false);assert.equal(nodes['#imports-sony-password'].value,'');assert.equal(ui.timer,null);
 console.log('Import UI contracts passed: explicit scan/start, asynchronous stale-response safety, read-only browse, date warnings, protected/rating filters, credentials, reconnection controls');
})().catch(error=>{console.error(error);process.exitCode=1;});
