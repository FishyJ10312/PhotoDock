/* Independent contracts executing real studio mutation, canvas and submit code. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const version=source.match(/state\.version!=='([^']+)'/)[1];
const plain=value=>JSON.parse(JSON.stringify(value));
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const ids=Array.from({length:5},(_,i)=>String.fromCharCode(97+i).repeat(32));
const region=[.2,.2,.7,.8],jobId='f'.repeat(32);

function harness(){
 const nodes={},images=[],calls=[],focuses=[];let mode='long',send=async()=>({id:jobId}),fetcher;
 const doc={body:{id:'body'},activeElement:null,querySelectorAll:s=>s==='.photo'?[]:[]};doc.activeElement=doc.body;
 const node=selector=>nodes[selector]??=(function(){
  let html='';const classes=new Set(),capture=new Set();
  const n={id:selector.slice(1),buttons:[],disabled:false,checked:false,value:'',textContent:'',attrs:{},
   classList:{add:v=>classes.add(v),remove:v=>classes.delete(v),toggle:(v,on)=>on?classes.add(v):classes.delete(v),contains:v=>classes.has(v)},
   setAttribute(k,v){this.attrs[k]=v;},querySelectorAll:s=>s==='[data-studio-action]'?n.buttons:[],
   focus(options){doc.activeElement=n;focuses.push({id:n.id,options});},closest:()=>null,
   setPointerCapture(id){capture.add(id);},hasPointerCapture:id=>capture.has(id),
   releasePointerCapture(id){capture.delete(id);n.releases=(n.releases||0)+1;n.onlostpointercapture?.({pointerId:id});},
   getBoundingClientRect:()=>({left:0,top:0,width:1000,height:500}),
   getContext:()=>({drawImage:image=>n.drawnSrc=image.src,fillRect(){},strokeRect(){}}),
   get innerHTML(){return html;},set innerHTML(value){
    for(const button of n.buttons){button.isConnected=false;if(doc.activeElement===button)doc.activeElement=doc.body;}
    html=value;n.buttons=Array.from(value.matchAll(/<button[^>]*data-studio-id="([^"]*)" data-studio-action="([^"]*)"([^>]*)>/g),m=>{
     const blocked=m[3].match(/data-studio-blocked="([^"]*)"/)?.[1];
     const b={dataset:{studioId:m[1],studioAction:m[2],studioBlocked:blocked},disabled:/ disabled(?: |$)/.test(m[3]),isConnected:true,
      closest:s=>s==='[data-studio-action]'?b:null,
      focus(options){doc.activeElement=b;focuses.push({id:b.dataset.studioId,action:b.dataset.studioAction,options});},
      click(){b.focus({preventScroll:true});return b.onclick?.();}};return b;
    });
   }};return n;
 })();
 node('#fusion-mode').value='smooth';node('#export-format').value='png';node('#feather-input').value='8';
 const assets=ids.map((id,index)=>({id,name:'SAME.JPG',kind:'image',bytes:100,preview:true,
  source_identity:{password:'PRIVATE_IDENTITY'},locator:{camera:'PRIVATE_LOCATOR'},auth:'PRIVATE_AUTH',index}));
 let reply={version,imaging:true,jobs:[],assets,running:false,clients:0,pending_count:0,
  counts:{total:assets.length,bytes:500},config:{nas:'',library:'/generated'},events:[]};
 fetcher=async()=>({ok:true,json:async()=>reply});
 const context={document:doc,$:s=>s==='input[name="mode"]:checked'?{value:mode}:node(s),
  Image:class{constructor(){this.width=1000;this.height=500;images.push(this);}load(){this.onload?.();}fail(){this.onerror?.();}},
  esc:s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  bytes:String,api:async(route,params)=>{calls.push({route,params});return send(route,params);},
  fetch:(...args)=>fetcher(...args),toast(){},syncConnection(){},renderJobs(){},showView(){}};
 vm.createContext(context);
 const globals=source.match(/^let state = .*$/m)[0];
 const mutations=source.slice(source.indexOf('function photo('),source.indexOf('function renderJobList('));
 const canvas=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
 const refresh=source.slice(source.indexOf('async function refresh()'),source.indexOf("$('#receiver-toggle').onclick"));
 vm.runInContext(globals+"\nlet lastAssets='',lastJobs='';\n"+mutations+'\n'+canvas+'\n'+refresh+`\n
 globalThis.fixture={init(s){state=s;serviceOnline=true;view='studio';selected=[...s.assets.map(a=>a.id)];renderAssets();renderCanvas();},
  action:studioSelectionAction,change:changeSelection,render:renderCanvas,renderAssets,compose,params:composeParams,refresh,
  problem:composeProblem,update:updateComposeControls,notice:previewDraftFeedback,
  region(value){roi=value;drawCanvas();},jobs(value){state.jobs=value;updateComposeControls();},
  current(){return {selected:[...selected],roi,dragStart,dragPointerId,canvasMainId,canvasLoadingId,canvasLoadError,
   canvasSrc:canvasImage?.src||null,editable:canvasEditable(),composeSubmitting,composeSyncPending,lastPreviewRequest};}};`,context);
 const api=context.fixture;api.init(reply);
 return {api,node,nodes,images,calls,doc,focuses,reply,ids,
  mode(value){mode=value;api.update();},sendWith(fn){send=fn;},fetchWith(fn){fetcher=fn;},
  button(id,action){return node('#selected-strip').buttons.find(b=>b.dataset.studioId===id&&b.dataset.studioAction===action);}};
}

async function run(name){
 const h=harness(),{api,images,ids,node}=h;images[0].load();
 if(name==='order_and_region'){
  api.region(region);const initialImages=images.length;
  assert.equal(api.action(ids[2],'earlier'),true);
  assert.deepEqual(plain(api.params(false).ids),[ids[0],ids[2],ids[1],ids[3],ids[4]]);
  assert.deepEqual(plain(api.current().roi),region);assert.equal(images.length,initialImages);
  assert.equal(api.action(ids[4],'remove'),true);assert.deepEqual(plain(api.current().roi),region);
  assert.equal(api.action(ids[0],'main'),false);assert.deepEqual(plain(api.current().roi),region);
  assert.equal(api.action(ids[2],'main'),true);assert.equal(api.current().roi,null);assert.equal(api.current().canvasSrc,null);
  assert.deepEqual(plain(api.params(false).ids),[ids[2],ids[0],ids[1],ids[3]]);
  images.at(-1).load();api.region(region);api.action(ids[2],'remove');assert.equal(api.current().roi,null);
  assert.deepEqual(plain(api.current().selected),[ids[0],ids[1],ids[3]]);
  api.change([ids[0],ids[1]]);images.at(-1).load();h.mode('portrait');api.region(region);await api.compose(false);
  assert.deepEqual(plain(h.calls[0].params.ids),[ids[0],ids[1]]);assert.deepEqual(plain(h.calls[0].params.roi),region);
 }else if(name==='late_image'){
  api.region(region);api.action(ids[1],'main');const old=images.at(-1);
  api.action(ids[2],'main');const current=images.at(-1);
  assert.equal(api.current().roi,null);old.load();old.fail();assert.equal(api.current().canvasSrc,null);
  current.load();old.fail();old.load();assert.equal(api.current().canvasSrc,'/preview/'+ids[2]);assert.equal(api.current().canvasLoadError,false);
  api.region(region);api.change([]);current.load();current.fail();
  assert.equal(api.current().canvasSrc,null);assert.equal(api.current().roi,null);assert.equal(api.current().selected.length,0);
 }else if(name==='pointer_and_focus'){
  const canvas=node('#roi-canvas');canvas.onpointerdown({clientX:200,clientY:100,pointerId:9});
  canvas.onpointermove({clientX:700,clientY:400,pointerId:9});assert.deepEqual(plain(api.current().roi),region);
  const old=h.button(ids[3],'earlier');old.click();
  assert.equal(api.current().dragStart,null);assert.equal(api.current().dragPointerId,null);assert.equal(canvas.releases,1);
  canvas.onpointermove({clientX:800,clientY:450,pointerId:9});assert.deepEqual(plain(api.current().roi),region);
  assert.equal(h.doc.activeElement.dataset.studioId,ids[3]);assert.equal(h.doc.activeElement.dataset.studioAction,'earlier');
  old.onclick();assert.deepEqual(plain(api.current().selected),[ids[0],ids[3],ids[1],ids[2],ids[4]],'A stale button must act on its asset ID, not its old index');
  h.doc.activeElement=canvas;api.renderAssets();assert.equal(h.doc.activeElement,canvas);
 }else if(name==='pending_ack'){
  api.region(region);let accept;h.sendWith(()=>new Promise(resolve=>accept=resolve));
  const submitted=api.compose(true);assert.equal(api.current().composeSubmitting,true);
  assert.equal(api.action(ids[1],'main'),false);assert.equal(api.change([]),false);
  node('#center-roi').onclick();assert.deepEqual(plain(api.current().roi),region);assert.equal(api.current().editable,false);
  node('#roi-canvas').onpointerdown({clientX:100,clientY:100,pointerId:3});assert.equal(api.current().dragStart,null);
  await assert.rejects(api.compose(false),/正在提交/);assert.equal(h.calls.length,1);
  accept({id:jobId});await submitted;
  assert.equal(api.current().composeSubmitting,false);assert.equal(api.current().editable,true);
  api.action(ids[1],'main');assert.equal(api.current().roi,null);
  assert.deepEqual(plain(h.calls[0].params.ids),ids,'Accepted payload must keep the original selection snapshot');
 }else if(name==='slow_refresh'){
  let deliver;h.fetchWith(()=>new Promise(resolve=>deliver=resolve));
  const submitted=api.compose(true);await tick();
  assert.equal(api.current().composeSubmitting,false);assert.equal(api.current().composeSyncPending,true);
  assert.equal(api.action(ids[2],'main'),true,'POST acknowledgement unlocks draft editing before GET completes');
  images.at(-1).load();api.region(region);assert.equal(api.current().editable,true);
  await assert.rejects(api.compose(false),/确认处理任务状态/);assert.equal(h.calls.length,1);
  h.reply.jobs=[{id:jobId,preview:true,status:'running'}];deliver({ok:true,json:async()=>h.reply});await submitted;
  assert.deepEqual(plain(api.current().selected),[ids[2],ids[0],ids[1],ids[3],ids[4]]);assert.deepEqual(plain(api.current().roi),region);
  assert.match(api.notice(),/已变化.*旧预览/);assert.match(api.problem(),/已有处理任务/);
 }else if(name==='failed_refresh'){
  h.fetchWith(async()=>{throw Error('generated GET failure');});await api.compose(true);
  assert.equal(api.current().composeSubmitting,false);assert.equal(api.current().composeSyncPending,false);
  assert.equal(api.action(ids[3],'main'),true);images.at(-1).load();api.region(region);
  await assert.rejects(api.compose(false),/本地服务连接/);assert.equal(h.calls.length,1);
  h.fetchWith(async()=>({ok:true,json:async()=>h.reply}));await api.refresh();
  assert.equal(api.current().editable,true);assert.equal(api.problem(),'');
 }else if(name==='late_preview'){
  h.sendWith(async()=>{h.reply.jobs=[{id:jobId,status:'queued',preview:true}];return {id:jobId};});await api.compose(true);
  api.region(region);api.action(ids[1],'main');images.at(-1).load();api.region([.3,.3,.8,.9]);
  const current=plain(api.current());h.reply.jobs=[{id:jobId,status:'done',preview:true}];await api.refresh();
  assert.deepEqual(plain(api.current().selected),current.selected);assert.deepEqual(plain(api.current().roi),current.roi);
  assert.match(api.notice(),/已变化.*旧预览/);assert.equal(api.current().lastPreviewRequest.key,current.lastPreviewRequest.key);
  assert.deepEqual(plain(h.calls[0].params.ids),ids);assert.equal(api.problem(),'');
  await api.compose(false);assert.deepEqual(plain(h.calls[1].params.ids),current.selected);
 }else if(name==='private_payload'){
  h.mode('portrait');api.change([ids[1],ids[0]]);images.at(-1).load();api.region(region);await api.compose(false);
  assert.equal(h.calls[0].route,'/api/compose');assert.equal(h.calls.length,1);
  const params=plain(h.calls[0].params);
  assert.deepEqual(Object.keys(params).sort(),['mode','preserve_motion','small_people','remove_people','clean_roi','shadow_cleanup','detail_roi',
   'fusion','ids','roi','protect_roi','align','match_exposure','preview','format','feather'].sort());
  assert.deepEqual(params.ids,[ids[1],ids[0]]);assert.deepEqual(params.roi,region);
  assert.equal(params.preview,false);assert.equal(params.format,'png');assert.equal(params.feather,.08);
  const serialized=JSON.stringify(params)+node('#selected-strip').innerHTML;
  for(const secret of ['PRIVATE_IDENTITY','PRIVATE_LOCATOR','PRIVATE_AUTH','source_identity','locator'])assert.ok(!serialized.includes(secret));
 }else throw Error('Unknown independent studio contract: '+name);
 console.log('Independent studio selection contract passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
