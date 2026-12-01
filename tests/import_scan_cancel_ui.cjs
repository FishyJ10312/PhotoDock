const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockImports}=require('../web/imports.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
class Element{
 constructor(){this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this.innerHTML='';this.children=[];this.listeners={};this.attrs={};this.classes=new Set();this.dataset={};this.classList={add:s=>this.classes.add(s),remove:s=>this.classes.delete(s),toggle:(s,on)=>on?this.classes.add(s):this.classes.delete(s)};}
 addEventListener(name,callback){this.listeners[name]=callback;}
 setAttribute(name,value){this.attrs[name]=value;}
 replaceChildren(){this.children=[];this.innerHTML='';}
 focus(){this.focused=true;}
 querySelectorAll(){return [];}
 showModal(){this.open=true;}
 close(){this.open=false;this.listeners.close?.();}
}
const record=(id,status='scanning',extra={})=>({scan_id:id,backend:'card',source:'/Volumes/CAMERA',status,worker_active:status==='scanning'||status==='cancelling',can_cancel:status==='scanning'||status==='ready',entries:status==='ready'?[{name:'A.JPG',kind:'image',bytes:10,captured:'2026-10-14',source_key:'key-'+id,selection_index:0}]:[],summary:status==='ready'?{total:1,selected:1,photos:1,videos:0,unknown:0,bytes:10}:{},warnings:[],...extra});
const state=(scans=[],active)=>({available:{card:{available:true},sony:{available:true}},destination:'/photos',tasks:[],scans,activity:{scans:active===undefined?scans.filter(s=>s.worker_active).length:active,tasks:0}});
function fixture(){
 const pending=[],nodes={};for(const match of html.matchAll(/id="(imports-[^"]+)"/g))nodes['#'+match[1]]=new Element();
 const scopes=['today','date','all'].map(value=>Object.assign(new Element(),{value,checked:value==='today'}));
 const buttons=['card','sony'].map(importBackend=>Object.assign(new Element(),{dataset:{importBackend}}));
 nodes['#imports-rating'].value='0';nodes['#imports-media'].value='all';nodes['#imports-source-dialog'].open=false;
 const doc={querySelector:selector=>selector==='input[name="imports-scope"]:checked'?scopes.find(s=>s.checked):nodes[selector],querySelectorAll:selector=>selector==='[data-import-backend]'?buttons:selector==='input[name="imports-scope"]'?scopes:[]};
 const api=(endpoint,body)=>new Promise((resolve,reject)=>pending.push({endpoint,body,resolve,reject}));
 const ui=new PhotoDockImports(doc,api,()=>{},()=>{});ui.renderState(state());ui.chooseCard('/Volumes/CAMERA');
 const take=endpoint=>{const request=pending.find(request=>!request.handled&&request.endpoint===endpoint);assert.ok(request,'Missing request '+endpoint);request.handled=true;return request;};
 const close=()=>{ui.visible=false;ui.activeScan=null;ui.scanRequest=null;ui.scanCancel=null;ui.state=state();++ui.stateEpoch;clearTimeout(ui.timer);ui.timer=null;};
 return {ui,pending,nodes,take,close};
}
async function settle(request,value){request.resolve(value);for(let i=0;i<8;i++)await Promise.resolve();}
async function reject(request,message){request.reject(Error(message));for(let i=0;i<8;i++)await Promise.resolve();}
(async()=>{
 assert.ok(html.indexOf('id="imports-scan-activity"')<html.indexOf('id="inbox-view"'),'Scan controls must stay outside every hidden workspace view');
 const f=fixture(),{ui,pending,nodes,take}=f;
 const checking=ui.scan();const initial=take('/api/imports/scan');assert.equal(nodes['#imports-scan-stop'].disabled,true,'Stop waits until the server supplies a scan ID');
 nodes['#imports-media'].value='video';nodes['#imports-media'].onchange();assert.equal(ui.scanId,null);assert.equal(nodes['#imports-scan'].disabled,true);assert.equal(nodes['#imports-scan-activity'].hidden,false);const count=pending.length;await ui.scan();assert.equal(pending.length,count,'Changing conditions cannot launch another scan before the old worker exits');
 await settle(initial,{scan_id:'old-scan',status:'scanning'});await settle(take('/api/imports/state'),state([record('old-scan')]));await checking;
 assert.equal(ui.scanId,null,'A late scan acknowledgement must not reclaim the changed selection');assert.equal(ui.activeScan.scan_id,'old-scan');assert.equal(nodes['#imports-scan-stop'].disabled,false);assert.match(nodes['#imports-scan-activity-note'].textContent,/上一次检查仍在后台/);
 const stopping=nodes['#imports-scan-stop'].onclick();const stop=take('/api/imports/scan/cancel');assert.deepEqual(stop.body,{scan_id:'old-scan'});const once=pending.length;await ui.cancelScan('old-scan');assert.equal(pending.length,once,'Double stop clicks must produce one cancellation request');
 ui.renderState(state([record('old-scan','ready',{worker_active:true,can_cancel:true})],1));assert.equal(ui.selection,null);assert.equal(nodes['#imports-start'].disabled,true,'Ready racing a stop request must not resurrect selection');
 await reject(stop,'网络暂时不可用');await stopping;assert.equal(nodes['#imports-scan-stop'].disabled,false);assert.equal(nodes['#imports-scan-stop'].textContent,'重试停止检查');assert.equal(nodes['#imports-scan'].disabled,true);assert.equal(ui.selection,null);
 const retry=nodes['#imports-scan-stop'].onclick();const retryRequest=take('/api/imports/scan/cancel');await settle(retryRequest,{scan_id:'old-scan',status:'cancelling',worker_active:true,can_cancel:false});await settle(take('/api/imports/state'),state([record('old-scan','cancelling',{can_cancel:false})],1));await retry;
 assert.equal(nodes['#imports-scan-stop'].disabled,true);assert.match(nodes['#imports-scan-activity-title'].textContent,/正在停止检查/);assert.equal(nodes['#imports-scan'].disabled,true);const awaiting=pending.length;await ui.cancelScan('old-scan');assert.equal(pending.length,awaiting,'An acknowledged stop cannot be resent while the worker exits');
 ui.renderState(state([record('old-scan','cancelled',{worker_active:true,can_cancel:false})],1));assert.equal(nodes['#imports-scan'].disabled,true,'Cancelled status alone is not evidence that the worker exited');assert.equal(nodes['#imports-scan-activity'].hidden,false);
 ui.renderState(state([record('old-scan','cancelled',{worker_active:false,can_cancel:false})],0));assert.equal(nodes['#imports-scan-activity'].hidden,true);assert.equal(nodes['#imports-scan'].disabled,false);assert.equal(nodes['#imports-start'].disabled,true);assert.match(nodes['#imports-status'].textContent,/检查已停止，未开始导入/);
 ui.renderState(state([record('old-scan','ready',{worker_active:false})],0));ui.renderScan(record('old-scan','ready',{worker_active:false}));assert.equal(ui.selection,null);assert.equal(ui.scanId,null);assert.equal(nodes['#imports-start'].disabled,true);assert.equal(pending.filter(p=>p.endpoint==='/api/imports/start').length,0,'Cancellation must remain read-only through late success');f.close();

 // Leaving the workspace does not orphan the global scan or start a hidden
 // import. A completed preview discarded on leave stays discarded on return.
 const leaving=fixture();const scan=leaving.ui.scan();await settle(leaving.take('/api/imports/scan'),{scan_id:'leaving',status:'scanning'});await settle(leaving.take('/api/imports/state'),state([record('leaving')]));await scan;
 assert.equal(leaving.ui.scanId,'leaving');leaving.ui.setVisible(false);assert.equal(leaving.ui.scanId,null);assert.equal(leaving.nodes['#imports-scan-activity'].hidden,false);assert.ok(leaving.ui.timer,'Only the existing read-only scan keeps GET polling while the page is hidden');
 leaving.ui.renderState(state([record('leaving','ready',{worker_active:false})],0));assert.equal(leaving.ui.selection,null);assert.equal(leaving.ui.timer,null);assert.match(leaving.nodes['#imports-status'].textContent,/按当前条件重新检查/);
 const returnView=leaving.ui.setVisible(true);const get=leaving.take('/api/imports/state');assert.equal(get.body,undefined,'Returning must only GET status');await settle(get,state([record('leaving','ready',{worker_active:false})],0));await returnView;assert.equal(leaving.ui.selection,null);assert.equal(leaving.nodes['#imports-start'].disabled,true);leaving.close();

 // Scan ID and source remain available across a backend switch. Authentication
 // stays out of both the global status text and the cancellation request.
 const sony=fixture();sony.ui.scanId='sony';sony.ui.setBackend('sony');sony.nodes['#imports-sony-password'].value='private-auth';sony.ui.renderState(state([record('sony','scanning',{backend:'sony',source:'wifi:192.168.1.20',auth:{password:'private-auth'}})]));sony.ui.setBackend('card');sony.ui.setVisible(false);
 assert.equal(sony.nodes['#imports-scan-activity-source'].textContent,'索尼相机');assert.doesNotMatch(sony.nodes['#imports-scan-activity-note'].textContent,/private-auth/);const cancelHidden=sony.ui.cancelScan();const request=sony.take('/api/imports/scan/cancel');assert.deepEqual(request.body,{scan_id:'sony'});await settle(request,{scan_id:'sony',status:'cancelled',worker_active:false,can_cancel:false});await settle(sony.take('/api/imports/state'),state([record('sony','cancelled',{backend:'sony',worker_active:false,can_cancel:false})],0));await cancelHidden;assert.equal(sony.ui.timer,null);assert.equal(sony.nodes['#imports-scan-activity'].hidden,true);assert.equal(Object.values(sony.nodes).some(node=>node.focused),false,'Background scan exit cannot move focus in the current workspace');sony.close();

 // A worker may finish between pointer-down and Stop being handled. The
 // explicit cancellation still revokes the unused ready preview.
 const race=fixture();race.ui.scanId='race';race.ui.renderState(state([record('race','ready',{worker_active:true})],1));assert.equal(race.ui.selection,null);assert.equal(race.nodes['#imports-start'].disabled,true);assert.equal(race.nodes['#imports-scan-stop'].disabled,false);
 race.ui.renderState(state([record('race','ready',{worker_active:false})],0));assert.equal(race.ui.selection.count,1);assert.equal(race.nodes['#imports-start'].disabled,false);const raceCancel=race.ui.cancelScan('race');assert.equal(race.ui.selection,null);assert.equal(race.nodes['#imports-start'].disabled,true);await settle(race.take('/api/imports/scan/cancel'),{scan_id:'race',status:'cancelled',worker_active:false,can_cancel:false});await settle(race.take('/api/imports/state'),state([record('race','cancelled',{worker_active:false,can_cancel:false})],0));await raceCancel;race.ui.renderState(state([record('race','ready',{worker_active:false})],0));assert.equal(race.ui.selection,null);assert.equal(race.nodes['#imports-start'].disabled,true);race.close();

 // The service-wide worker count also blocks buttons during the short interval
 // where a cancelled scan record is done but its registered wrapper remains.
 const registered=fixture();registered.ui.renderState(state([record('cleanup','cancelled',{worker_active:false,can_cancel:false})],1));assert.equal(registered.nodes['#imports-scan'].disabled,true);assert.equal(registered.nodes['#imports-start'].disabled,true);assert.equal(registered.nodes['#imports-scan-activity'].hidden,false);registered.ui.renderState(state([record('cleanup','cancelled',{worker_active:false,can_cancel:false})],0));assert.equal(registered.nodes['#imports-scan'].disabled,false);registered.close();
 console.log('Read-only scan cancellation UI passed: source/filter/view changes, service-wide worker exit, late ready suppression, actual stop and retry, double-click safety, hidden GET-only polling, unused-ready race, no auth exposure or automatic import');
})().catch(error=>{console.error(error);process.exitCode=1;});
