/* Integration contracts run the actual studio functions and actual brush component. */
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const brushSource=fs.readFileSync(path.join(__dirname,'../web/brush.js'),'utf8');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const version=source.match(/state\.version!=='([^']+)'/)[1];
const ids=['a','b','c','d','e'].map(s=>s.repeat(32)),jobId='f'.repeat(32);
const plain=x=>JSON.parse(JSON.stringify(x)),tick=()=>new Promise(resolve=>setImmediate(resolve));
const near=(actual,expected)=>assert.ok(Number.isFinite(actual)&&Math.abs(actual-expected)<1e-12,`${actual} != ${expected}`);

function harness(){
 const nodes={},images=[],calls=[],toasts=[];let mode='long',send=async()=>({id:jobId}),fetcher,rectDraws=0;
 const doc={body:{},activeElement:null};doc.activeElement=doc.body;
 const context2d={globalCompositeOperation:'source-over',drawImage(){},fillRect(){},strokeRect(){rectDraws++;},clearRect(){},beginPath(){},arc(){},fill(){},moveTo(){},lineTo(){},stroke(){}};
 class Element{
  constructor(id){this.id=id;this.ownerDocument=doc;this.style={};this.attrs={};this.listeners={};this.children=[];this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.textContent='';this.innerHTML='';this.clientWidth=800;this.clientHeight=500;this.scrollLeft=this.scrollTop=0;this.captured=new Set();const classes=new Set();this.classList={add:v=>classes.add(v),remove:v=>classes.delete(v),toggle:(v,on)=>on?classes.add(v):classes.delete(v),contains:v=>classes.has(v)};}
  setAttribute(k,v){this.attrs[k]=v;}
  addEventListener(k,fn){this.listeners[k]=fn;}
  querySelectorAll(){return [];}
  closest(){return null;}
  focus(){doc.activeElement=this;}
  replaceChildren(...children){this.children=children;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
  getContext(){return context2d;}
  getBoundingClientRect(){
   if(this.id==='brush-canvas')return {left:12-node('#brush-viewport').scrollLeft,top:12-node('#brush-viewport').scrollTop,width:parseFloat(node('#brush-stage').style.width)||1,height:parseFloat(node('#brush-stage').style.height)||1};
   return {left:0,top:0,width:this.clientWidth,height:this.clientHeight};
  }
  setPointerCapture(id){this.captured.add(id);}
  hasPointerCapture(id){return this.captured.has(id);}
  releasePointerCapture(id){this.captured.delete(id);this.onlostpointercapture?.({pointerId:id});}
 }
 const node=selector=>nodes[selector]??=(new Element(selector.slice(1)));
 const radios=['long','portrait'].map(value=>{const n=new Element('mode-'+value);n.value=value;Object.defineProperty(n,'checked',{get:()=>mode===value,set:checked=>{if(checked)mode=value;}});return n;});
 doc.querySelector=s=>s==='input[name="mode"]:checked'?radios.find(r=>r.value===mode):s==='input[name="mode"][value="long"]'?radios[0]:node(s);
 doc.querySelectorAll=s=>s==='input[name="mode"]'?radios:[];
 for(const match of html.matchAll(/id="(brush-[^"]+)"/g))node('#'+match[1]);
 node('#fusion-mode').value='smooth';node('#export-format').value='png';node('#feather-input').value='8';node('#brush-overlay').checked=true;node('#brush-zoom').value='fit';
 const assets=ids.map((id,i)=>({id,name:'SAME.JPG',kind:'image',bytes:50,preview:true,index:i,
  source_identity:{password:'PRIVATE_SENTINEL'},locator:{camera:'PRIVATE_LOCATOR'},auth:'PRIVATE_AUTH'}));
 const reply={version,imaging:true,jobs:[],assets,running:false,clients:0,pending_count:0,counts:{total:5,bytes:250},config:{nas:'',library:'/generated'},events:[]};
 fetcher=async()=>({ok:true,json:async()=>reply});
 const context={document:doc,$:s=>doc.querySelector(s),initialState:reply,initialIds:ids,
  Image:class{constructor(){this.width=this.naturalWidth=2000;this.height=this.naturalHeight=1000;this.src='';images.push(this);}load(){this.loaded=true;this.onload?.();}fail(){this.onerror?.();}},
  esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),bytes:String,
  toast:(message,error)=>toasts.push({message,error}),api:(route,params)=>{calls.push({route,params});return send(route,params);},
  fetch:(...args)=>fetcher(...args),syncConnection(){},renderJobs(){},showView(){}};
 vm.createContext(context);
 vm.runInContext(brushSource,context);
 const globals=source.match(/^let state = .*$/m)[0];
 const mutations=source.slice(source.indexOf('function photo('),source.indexOf('function renderJobList('));
 const canvas=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
 const refresh=source.slice(source.indexOf('async function refresh()'),source.indexOf("$('#receiver-toggle').onclick"));
 const handlers=source.slice(source.indexOf("$('#compose-btn').onclick"),source.indexOf('updateComposeControls();refresh();setInterval'));
 const guarded=source.match(/^const guarded = .*$/m)[0];
 vm.runInContext(globals+"\nlet lastAssets='',lastJobs='';\n"+guarded+'\n'+mutations+'\n'+canvas+'\n'+refresh+`\n
 state=initialState;serviceOnline=true;view='studio';selected=[...initialIds];\n`+handlers+`\n
 globalThis.fixture={action:studioSelectionAction,change:changeSelection,compose,params:composeParams,
  problem:composeProblem,update:updateComposeControls,refresh,notice:previewDraftFeedback,
  editor(){return brushEditor;},region(value){roi=value;drawCanvas();},
  jobs(value){state.jobs=value;updateComposeControls();},
  current(){return {selected:[...selected],roi,composeSubmitting,composeSyncPending,lastPreviewRequest,serviceOnline};}};
 renderAssets();renderCanvas();`,context);
 function event(u,v){const editor=context.fixture.editor(),rect=editor.canvas.getBoundingClientRect();return {clientX:rect.left+u*rect.width,clientY:rect.top+v*rect.height,pointerId:7,button:0,target:editor.canvas,preventDefault(){}};}
 const api=context.fixture;
 function open(){assert.equal(api.editor().open(),true);images.at(-1).load();}
 function paint(u=.3,v=.4){const editor=api.editor();editor.pointerDown(event(u,v));editor.pointerUp(event(u,v));}
 return {api,node,images,calls,toasts,reply,open,paint,event,rectDraws:()=>rectDraws,
  mode(value){mode=value;radios.find(r=>r.value===value).onchange?.();},
  sendWith(fn){send=fn;},fetchWith(fn){fetcher=fn;}};
}

async function run(name){
 const h=harness(),{api,node,calls}=h;const e=api.editor();
 if(name==='confirm_payload'){
  h.mode('portrait');node('#fusion-mode').value='deghost';
  for(const id of ['protect-check','clean-region-check','detail-check','shadow-check','people-check','small-people-check'])node('#'+id).checked=true;
  api.region([.1,.2,.6,.8]);h.open();
  assert.equal(api.params(false).mode,'long');assert.equal(api.params(false).fusion,'clean');
  for(const id of ['protect-check','clean-region-check','detail-check','shadow-check','people-check','small-people-check'])assert.equal(node('#'+id).checked,false,id);
  assert.equal(node('#preserve-motion-check').checked,true);assert.equal(api.params(false).preserve_motion,false,'Unpainted brush must not submit a false preserve-motion contract');
  h.paint(.2,.3);e.chooseFrame(ids[1]);h.images.at(-1).load();h.paint(.7,.6);
  assert.match(api.problem(),/确认/);assert.equal(calls.length,0);assert.equal(e.confirm(),true);await tick();
  assert.equal(calls.length,1);assert.equal(calls[0].route,'/api/compose');const params=plain(calls[0].params);
  assert.equal(params.preview,true);assert.equal(params.mode,'long');assert.equal(params.fusion,'clean');assert.equal(params.preserve_motion,true);assert.equal(params.remove_people,false);
  assert.equal(params.clean_roi,null);assert.equal(params.protect_roi,null);assert.equal(params.detail_roi,null);assert.equal(params.roi,null);
  assert.deepEqual(params.ids,ids);assert.equal(params.remove_brush.reference_id,ids[0]);assert.deepEqual(params.remove_brush.selection_ids,ids);
  assert.equal(params.remove_brush.confirmed,true);assert.deepEqual(params.remove_brush.frames.map(f=>f.id),[ids[0],ids[1]]);
  for(const [index,expected] of [[0,[.2,.3]],[1,[.7,.6]]]){const points=params.remove_brush.frames[index].strokes[0].points;assert.equal(points.length,1);near(points[0][0],expected[0]);near(points[0][1],expected[1]);}
  assert.ok(!JSON.stringify(params).includes('PRIVATE_'));assert.ok(!JSON.stringify(params).includes('/generated'));
  assert.equal(e.image,null);assert.equal(e.canvas.width,1);assert.equal(api.current().composeSubmitting,false);
 }else if(name==='selection_identity'){
  h.open();h.paint(.2,.3);e.chooseFrame(ids[1]);h.images.at(-1).load();h.paint(.8,.5);e.confirm();await tick();
  assert.equal(e.payload().confirmed,true);const firstSnapshot=plain(calls[0].params);
  assert.equal(api.action(ids[2],'earlier'),true);assert.equal(e.payload().confirmed,false);
  assert.deepEqual(plain(e.payload().selection_ids),[ids[0],ids[2],ids[1],ids[3],ids[4]]);
  assert.deepEqual(plain(e.payload().frames.map(f=>f.id)),[ids[0],ids[1]]);assert.match(api.problem(),/确认/);
  assert.equal(api.action(ids[1],'remove'),true);assert.deepEqual(plain(e.payload().frames.map(f=>f.id)),[ids[0]]);
  assert.equal(api.change([ids[0],ids[2],ids[3],ids[4],ids[1]]),true);assert.deepEqual(plain(e.payload().frames.map(f=>f.id)),[ids[0]],'Re-adding an old ID must not restore removed marks');
  assert.equal(api.action(ids[2],'main'),true);assert.equal(e.payload(),null,'Changing main discards every old per-source brush');assert.equal(e.enabled,true);
  assert.equal(e.draft.ids[0],ids[2]);assert.match(api.problem(),/涂选/);assert.deepEqual(plain(calls[0].params),firstSnapshot,'Old accepted task snapshot must remain unchanged');
 }else if(name==='submission_lifecycle'){
  let accept,deliver;h.sendWith(()=>new Promise(resolve=>accept=resolve));h.fetchWith(()=>new Promise(resolve=>deliver=resolve));
  h.open();h.paint();assert.equal(e.confirm(),true);const sent=plain(calls[0].params);
  assert.equal(api.current().composeSubmitting,true);assert.equal(e.draft.locked,true);assert.equal(api.action(ids[2],'earlier'),false);assert.equal(api.change([]),false);assert.equal(e.chooseFrame(ids[1]),false);
  accept({id:jobId});await tick();assert.equal(api.current().composeSubmitting,false);assert.equal(api.current().composeSyncPending,true);assert.equal(e.draft.locked,false);
  assert.equal(api.action(ids[2],'earlier'),true);const newIds=[ids[0],ids[2],ids[1],ids[3],ids[4]];
  assert.deepEqual(plain(e.payload().selection_ids),newIds);assert.equal(e.payload().confirmed,false);
  h.open();h.paint(.7,.6);assert.equal(e.payload().frames[0].strokes.length,2);
  await assert.rejects(api.compose(false),/确认处理任务状态/);assert.equal(calls.length,1);
  h.reply.jobs=[{id:jobId,preview:true,status:'running'}];deliver({ok:true,json:async()=>h.reply});await tick();
  assert.equal(api.current().composeSyncPending,false);assert.equal(e.draft.locked,false);assert.deepEqual(plain(e.payload().selection_ids),newIds);assert.match(api.problem(),/已有处理任务/);
  h.paint(.6,.2);assert.equal(e.payload().frames[0].strokes.length,3,'Running task must not lock next draft');
  assert.deepEqual(plain(calls[0].params),sent);assert.equal(sent.remove_brush.frames[0].strokes.length,1);
 }else if(name==='old_buttons_and_modes'){
  h.images[0].load();api.region([.1,.2,.6,.8]);
  const savedRectangle=plain(api.current().roi),visibleDraws=h.rectDraws();
  assert.ok(visibleDraws>0);
  h.open();
  assert.equal(h.rectDraws(),visibleDraws,'Brush mode must not draw the stored rectangle');
  assert.match(node('#roi-caption').textContent,/当前使用画笔选区/);
  assert.equal(node('#feather-input').disabled,true);
  assert.match(node('#feather-purpose').textContent,/画笔模式暂停/);
  h.paint();e.confirm();await tick();assert.equal(api.problem(),'');
  for(const id of ['protect-check','clean-region-check','detail-check'])assert.equal(node('#'+id).disabled,true,id);
  const roi=plain(api.current().roi);node('#center-roi').onclick();assert.deepEqual(plain(api.current().roi),roi);
  node('#protect-check').checked=true;assert.match(api.problem(),/矩形选区/);node('#protect-check').checked=false;
  node('#shadow-check').checked=true;assert.match(api.problem(),/识别人像/);node('#shadow-check').checked=false;
  node('#people-check').checked=true;node('#people-check').onchange();node('#shadow-check').checked=true;node('#small-people-check').checked=true;
  const combined=plain(api.params(false));assert.equal(combined.remove_people,true);assert.equal(combined.small_people,true);assert.equal(combined.shadow_cleanup,true);assert.equal(combined.preserve_motion,true);assert.ok(combined.remove_brush);
  h.mode('portrait');assert.match(api.problem(),/恰好 2 张/);h.mode('long');node('#fusion-mode').value='smooth';node('#fusion-mode').onchange();assert.match(api.problem(),/清除模式/);
  node('#fusion-mode').value='clean';node('#fusion-mode').onchange();node('#people-check').checked=false;node('#shadow-check').checked=false;
  h.open();h.paint(.4,.6);assert.match(api.problem(),/确认/);api.update();assert.equal(node('#compose-btn').disabled,true);assert.equal(node('#preview-btn').disabled,true);
  const callCount=calls.length;await node('#compose-btn').onclick();await node('#preview-btn').onclick();assert.equal(calls.length,callCount);assert.ok(h.toasts.some(t=>/确认/.test(t.message)));
  e.setEnabled(false);assert.equal(api.params(false).remove_brush,undefined);assert.equal(api.params(false).preserve_motion,false);assert.equal(node('#protect-check').disabled,false);
  assert.equal(node('#feather-input').disabled,false);
  assert.equal(node('#feather-input').value,'8');
  assert.deepEqual(plain(api.current().roi),savedRectangle);
  assert.ok(h.rectDraws()>visibleDraws,'Leaving brush mode must redraw the saved rectangle');
 }else if(name==='tracking_confirm_payload'){
  const trackId='9'.repeat(32),seedSHA='8'.repeat(64);
  const result={id:trackId,status:'done',progress:1,reference_id:ids[0],selection_ids:ids,seed_sha256:seedSHA,frames:ids.map((id,i)=>({id,mask_url:'/brush-track-mask/'+trackId+'/'+id+'/mask',uncertain_url:'/brush-track-mask/'+trackId+'/'+id+'/uncertain',selected_pixels:90,uncertain_pixels:i?7:0,review_required:i>0}))};
  h.sendWith(async route=>route==='/api/brush-tracks'?{id:trackId,status:'queued'}:{id:jobId});h.fetchWith(async route=>({ok:true,json:async()=>route==='/api/brush-tracks/'+trackId?result:h.reply}));
  function loadAll(){for(let i=0;i<h.images.length;i++)if(!h.images[i].loaded)h.images[i].load();}
  e.schedulePoll=function(epoch){this.scheduledEpoch=epoch;};h.open();h.paint(.2,.3);const seed=plain(e.draft.seedPayload());
  assert.equal(await e.track(),true);assert.match(api.problem(),/追踪/);assert.equal(node('#compose-btn').disabled,true);assert.equal(node('#preview-btn').disabled,true);assert.equal(e.confirm(),false);
  assert.equal(calls.length,1);assert.equal(calls[0].route,'/api/brush-tracks');assert.deepEqual(plain(calls[0].params),{ids,remove_brush:seed});
  await e.pollTracking();loadAll();assert.deepEqual(plain(e.payload().tracking),{id:trackId,seed_sha256:seedSHA});assert.equal(e.payload().frames.length,0);assert.match(api.problem(),/确认/);
  e.chooseFrame(ids[1]);loadAll();e.tool='erase';h.paint(.65,.7);assert.equal(e.confirm(),true);await tick();assert.equal(calls.length,2);assert.equal(calls[1].route,'/api/compose');
  const submitted=plain(calls[1].params);assert.equal(submitted.preview,true);assert.equal(submitted.remove_people,false);assert.equal(submitted.preserve_motion,true);assert.deepEqual(submitted.ids,ids);assert.deepEqual(submitted.remove_brush.tracking,{id:trackId,seed_sha256:seedSHA});assert.equal(submitted.remove_brush.confirmed,true);assert.equal(submitted.remove_brush.frames.length,1);assert.equal(submitted.remove_brush.frames[0].id,ids[1]);assert.equal(submitted.remove_brush.frames[0].strokes[0].mode,'erase');assert.ok(!JSON.stringify(submitted).includes('PRIVATE_'));
  api.action(ids[2],'earlier');assert.equal(e.draft.tracking,null);assert.equal(e.payload().confirmed,false);assert.equal(e.payload().frames.length,1);assert.equal(e.payload().frames[0].id,ids[0]);assert.deepEqual(plain(e.payload().frames[0].strokes),seed.frames[0].strokes);assert.deepEqual(plain(calls[1].params),submitted,'Accepted source/correction snapshot stays immutable across draft reordering');
 }else if(name==='offline_and_preview_identity'){
  h.open();h.paint();e.confirm();await tick();h.reply.jobs=[{id:jobId,preview:true,status:'done'}];api.jobs(h.reply.jobs);assert.match(api.notice(),/当前选片和参数已有预览/);
  h.fetchWith(async()=>{throw Error('generated offline');});await api.refresh();assert.equal(api.current().serviceOnline,false);assert.equal(e.draft.locked,false);assert.equal(node('#brush-open').disabled,true);
  assert.equal(api.action(ids[2],'earlier'),true);assert.deepEqual(plain(e.payload().selection_ids),[ids[0],ids[2],ids[1],ids[3],ids[4]]);assert.equal(e.payload().confirmed,false);
  assert.match(api.notice(),/已变化.*旧预览/);await assert.rejects(api.compose(false),/本地服务连接/);assert.equal(calls.length,1);
  h.reply.jobs=[];h.fetchWith(async()=>({ok:true,json:async()=>h.reply}));await api.refresh();assert.equal(e.draft.locked,false);assert.match(api.problem(),/确认/);
  h.open();h.paint(.5,.5);assert.equal(e.payload().confirmed,false);e.confirm();await tick();assert.equal(calls.length,2);assert.deepEqual(plain(calls[1].params.ids),[ids[0],ids[2],ids[1],ids[3],ids[4]]);
 }
 else throw Error('Unknown integration case: '+name);
 console.log('Independent brush studio contract passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
