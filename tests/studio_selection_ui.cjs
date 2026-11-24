const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8'),html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const decode=s=>s.replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&');
function harness(){
 const nodes={},images=[],posts=[],focusCalls=[],released=[],doc={activeElement:null},draws=[];let mode='long',send=async()=>({id:'preview-1'}),fetchGate=null,fetchFailure=false;
 class Element{
  constructor(id){this.id=id;this.value='';this.textContent='';this.checked=false;this.disabled=false;this.attrs={};this.dataset={};this.children=[];this.buttons=[];this.isConnected=true;this.classes=new Set();this._html='';this.captured=new Set();this.classList={toggle:(c,on)=>on?this.classes.add(c):this.classes.delete(c),add:c=>this.classes.add(c),remove:c=>this.classes.delete(c)};}
  set innerHTML(value){this._html=value;for(const old of this.buttons){old.isConnected=false;if(doc.activeElement===old)doc.activeElement=doc.body;}this.buttons=[];for(const match of value.matchAll(/<button\b([^>]*?)>([\s\S]*?)<\/button>/g)){const button=new Element('button');button.parent=this;for(const attr of match[1].matchAll(/([a-z-]+)="([^"]*)"/g)){button.attrs[attr[1]]=decode(attr[2]);if(attr[1].startsWith('data-'))button.dataset[attr[1].slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=decode(attr[2]);}button.disabled=/\sdisabled(?:\s|$)/.test(match[1]);button.photo=/class="photo/.test(match[1]);this.buttons.push(button);}}
  get innerHTML(){return this._html;}
  setAttribute(key,value){this.attrs[key]=value;}
  querySelectorAll(selector){return selector==='[data-studio-action]'?this.buttons.filter(b=>b.dataset.studioAction):selector==='.photo'?this.buttons.filter(b=>b.photo):[];}
  closest(selector){return selector==='[data-studio-action]'&&this.dataset.studioAction?this:selector==='#library-grid .photo'&&this.photo&&this.parent?.id==='library-grid'?this:null;}
  focus(options){doc.activeElement=this;focusCalls.push({element:this,options});}
  click(){if(!this.disabled){this.focus();return this.onclick?.();}}
  getContext(){return {drawImage:image=>draws.push(image),fillRect(){},strokeRect(){}};}
  getBoundingClientRect(){return {left:0,top:0,width:640,height:480};}
  setPointerCapture(id){this.captured.add(id);}
  hasPointerCapture(id){return this.captured.has(id);}
  releasePointerCapture(id){this.captured.delete(id);released.push(id);this.onlostpointercapture?.({pointerId:id});}
 }
 const node=s=>nodes[s]??=(new Element(s.startsWith('#')?s.slice(1):s));doc.body=new Element('body');
 const radios=[node('long'),node('portrait')];doc.querySelectorAll=s=>s==='.photo'?[...node('#recent-grid').querySelectorAll('.photo'),...node('#library-grid').querySelectorAll('.photo')]:s==='input[name="mode"]'?radios:[];
 const version=source.match(/state\.version!=='([^']+)'/)[1],A={id:'A',name:'same.JPG',kind:'image',bytes:1024,preview:true,backup:'done'},B={...A,id:'B'},C={...A,id:'C',name:'<img onerror="bad">.JPG'};
 const reply={version,imaging:true,jobs:[],assets:[A,B,C],config:{nas:'',library:'/unchanged'},running:false,clients:0,pending_count:0,counts:{total:3,bytes:3072},events:[]};
 node('#fusion-mode').value='smooth';node('#export-format').value='png';node('#feather-input').value='8';node('#align-check').checked=true;
 const context={document:doc,$:s=>s==='input[name="mode"]:checked'?{value:mode}:node(s),Image:class{constructor(){this.width=640;this.height=480;images.push(this);}},api:async(endpoint,params)=>{posts.push({endpoint,params});return send();},toast(){},showView(name){context.fixture.view(name);},syncConnection(){},renderJobs(){},fetch:async()=>{if(fetchFailure)throw Error('offline');if(fetchGate)await fetchGate();return {ok:true,json:async()=>reply};}};
 vm.createContext(context);
 const globals=source.match(/^let state = .*$/m)[0],escapeCode=source.match(/^const esc = .*$/m)[0],bytesCode=source.match(/^const bytes = .*$/m)[0];
 const gallery=source.slice(source.indexOf("$('#clear-selection').onclick"),source.indexOf('function renderJobList(')),refresh=source.slice(source.indexOf('async function refresh()'),source.indexOf("$('#receiver-toggle').onclick")),studio=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
 const events=source.slice(source.indexOf("for(const input of document.querySelectorAll('input[name=\"mode\"]'))"),source.indexOf('updateComposeControls();refresh();setInterval'));
 vm.runInContext(globals+"\nlet lastAssets='',lastJobs='';\n"+escapeCode+'\n'+bytesCode+'\n'+gallery+'\n'+refresh+'\n'+studio+'\n'+events+`\nglobalThis.fixture={
  init(s){state=s;serviceOnline=true;view='studio';renderAssets();},choose:changeSelection,act:studioSelectionAction,render:renderCanvas,refresh,compose,update:updateComposeControls,
  view(name){view=name;if(name==='studio')renderCanvas();},region(value){roi=value;drawCanvas();},
  snapshot(){return {ids:[...selected],roi:roi?.slice()||null,main:canvasMainId,image:canvasImage,loading:canvasLoadingId,epoch:canvasLoadEpoch,drag:dragStart,pointer:dragPointerId,error:canvasLoadError,submitting:composeSubmitting,sync:composeSyncPending,params:composeParams(false)};}
 };`,context);context.fixture.init(reply);
 return {api:context.fixture,nodes,node,doc,images,posts,reply,released,draws,focusCalls,A,B,C,mode(value){mode=value;radios[value==='long'?0:1].onchange();},sendWith(fn){send=fn;},gateFetch(fn){fetchGate=fn;},failFetch(value){fetchFailure=value;}};
}
const flush=async()=>{for(let i=0;i<10;i++)await Promise.resolve();};
const ids=h=>Array.from(h.api.snapshot().ids),roi=h=>h.api.snapshot().roi&&Array.from(h.api.snapshot().roi);
const strip=(h,id,action)=>h.node('#selected-strip').querySelectorAll('[data-studio-action]').find(b=>b.dataset.studioId===id&&b.dataset.studioAction===action);
const gallery=(h,id)=>h.node('#library-grid').querySelectorAll('.photo').find(b=>b.dataset.id===id);
(async()=>{
 assert.match(html,/id="selected-strip" tabindex="-1"/);assert.match(html,/id="studio-selection-note"/);
 const h=harness();h.api.choose(['A','B','C']);assert.deepEqual(ids(h),['A','B','C']);assert.equal(h.images.length,1);h.images[0].onload();h.node('#protect-check').checked=true;h.api.region([.2,.2,.7,.8]);const originalImage=h.api.snapshot().image,originalRegion=roi(h);
 assert.equal(strip(h,'A','main').disabled,true);assert.equal(strip(h,'A','earlier').disabled,true);assert.equal(strip(h,'C','later').disabled,true);assert.match(h.node('#selected-strip').innerHTML,/主图 · 姿态与选区参考/);assert.match(strip(h,'C','main').attrs['aria-label'],/<img onerror="bad">\.JPG/);assert.doesNotMatch(h.node('#selected-strip').innerHTML,/<img onerror=/);assert.match(h.node('#selected-strip').innerHTML,/&lt;img onerror=&quot;bad&quot;&gt;\.JPG/);
 const moved=strip(h,'C','earlier');moved.click();assert.deepEqual(ids(h),['A','C','B']);assert.deepEqual(roi(h),originalRegion);assert.equal(h.api.snapshot().image,originalImage);assert.equal(h.images.length,1);assert.equal(h.doc.activeElement,strip(h,'C','earlier'),'Keyboard focus follows the frame id/action, including duplicate names');
 strip(h,'B','remove').click();assert.deepEqual(ids(h),['A','C']);assert.deepEqual(roi(h),originalRegion);assert.equal(h.images.length,1);assert.equal(h.doc.activeElement,h.node('#selected-strip'),'Removing a focused row returns to the selected list');
 h.api.view('library');gallery(h,'B').click();assert.deepEqual(ids(h),['A','C','B']);assert.deepEqual(roi(h),originalRegion);h.api.view('studio');assert.equal(h.images.length,1,'Returning with the same loaded main must not load it again');assert.deepEqual(Array.from(h.api.snapshot().params.ids),['A','C','B']);assert.deepEqual(Array.from(h.api.snapshot().params.protect_roi),originalRegion);
 // Background asset ordering and temporary absence cannot silently change a main frame.
 const canvas=h.node('#roi-canvas');canvas.focus();h.reply.assets=[h.C,h.B,h.A];await h.api.refresh();assert.deepEqual(ids(h),['A','C','B']);assert.deepEqual(roi(h),originalRegion);assert.equal(h.doc.activeElement,canvas);assert.equal(h.images.length,1);
 h.reply.assets=[h.C,h.A];await h.api.refresh();assert.deepEqual(ids(h),['A','C','B']);assert.equal(strip(h,'B','main').disabled,true);assert.equal(strip(h,'B','remove').disabled,false);assert.match(h.node('#selected-strip').innerHTML,/未在当前列表/);assert.match(h.node('#compose-feedback').textContent,/不在当前列表/);h.reply.assets=[h.A,h.B,h.C];await h.api.refresh();assert.equal(strip(h,'B','main').disabled,false);
 // Main changes invalidate exactly the canvas/region that belonged to the former main.
 strip(h,'B','main').click();const loadingB=h.images.at(-1);assert.deepEqual(ids(h),['B','A','C']);assert.equal(roi(h),null);assert.equal(h.api.snapshot().image,null);strip(h,'C','main').click();const loadingC=h.images.at(-1);loadingB.onload();loadingB.onerror();assert.equal(h.api.snapshot().image,null);assert.equal(h.api.snapshot().error,false);loadingC.onload();assert.equal(h.api.snapshot().main,'C');assert.equal(h.api.snapshot().image,loadingC);loadingB.onload();assert.equal(h.api.snapshot().main,'C');
 canvas.onpointerdown({pointerId:7,clientX:64,clientY:48});canvas.onpointermove({pointerId:7,clientX:320,clientY:240});assert.equal(h.api.snapshot().pointer,7);assert.ok(roi(h));strip(h,'A','main').click();assert.ok(h.released.includes(7));assert.equal(h.api.snapshot().pointer,null);assert.equal(h.api.snapshot().drag,null);assert.equal(roi(h),null);h.images.at(-1).onload();canvas.onpointermove({pointerId:7,clientX:400,clientY:300});assert.equal(roi(h),null,'The old drag cannot draw an ROI on a different main');
 // Nonmain mutations end the active drag but preserve its latest region and loaded main.
 canvas.onpointerdown({pointerId:8,clientX:100,clientY:100});canvas.onpointermove({pointerId:8,clientX:400,clientY:300});const drawn=roi(h),loaded=h.api.snapshot().image;strip(h,'B','earlier').click();assert.ok(h.released.includes(8));assert.deepEqual(roi(h),drawn);assert.equal(h.api.snapshot().image,loaded);assert.equal(h.api.snapshot().drag,null);canvas.onpointermove({pointerId:8,clientX:500,clientY:400});assert.deepEqual(roi(h),drawn);
 const main=ids(h)[0],epoch=h.api.snapshot().epoch;assert.equal(h.api.act(main,'main'),false);assert.equal(h.api.snapshot().epoch,epoch);assert.deepEqual(roi(h),drawn,'Promoting the existing main is a no-op');
 // Repeated mode navigation or refresh keeps the image; only explicit main transitions load.
 h.api.render();assert.equal(h.api.snapshot().image,loaded);assert.equal(h.api.snapshot().epoch,epoch);
 // The first two input ids are still the actual main/source contract for portrait rescue.
 h.api.choose(['A','B']);h.mode('portrait');h.api.region([.25,.25,.7,.7]);h.sendWith(async()=>({id:'portrait-job'}));await h.api.compose(false);assert.deepEqual(Array.from(h.posts.at(-1).params.ids),['A','B']);assert.deepEqual(Array.from(h.posts.at(-1).params.roi),[.25,.25,.7,.7]);assert.equal(h.posts.at(-1).params.protect_roi,null);
 strip(h,'A','later').click();assert.deepEqual(ids(h),['B','A']);assert.equal(roi(h),null,'Moving the reference behind another frame changes the main');h.images.at(-1).onload();strip(h,'B','remove').click();assert.deepEqual(ids(h),['A']);assert.equal(roi(h),null);h.images.at(-1).onload();assert.equal(h.node('#compose-btn').disabled,true);strip(h,'A','remove').click();assert.deepEqual(ids(h),[]);assert.equal(h.api.snapshot().image,null);assert.equal(h.node('#compose-btn').disabled,true);assert.equal(h.node('#center-roi').disabled,true);

 // Actual POST acknowledgment unlocks the next draft even when the following GET is slow.
 const busy=harness();busy.api.choose(['A','B']);busy.images[0].onload();busy.api.region([.2,.2,.7,.8]);const originalButton=strip(busy,'B','main');let finishPOST,finishGET;busy.sendWith(()=>new Promise(resolve=>finishPOST=resolve));busy.gateFetch(()=>new Promise(resolve=>finishGET=resolve));
 const preview=busy.api.compose(true);assert.equal(busy.api.snapshot().submitting,true);assert.equal(strip(busy,'B','main').disabled,true);originalButton.disabled=false;originalButton.onclick();assert.deepEqual(ids(busy),['A','B'],'A stale handler cannot bypass the pending POST guard');busy.node('#roi-canvas').onpointerdown({pointerId:99,clientX:0,clientY:0});assert.equal(busy.api.snapshot().drag,null);assert.equal(busy.api.choose(['B','A']),false);assert.deepEqual(Array.from(busy.posts[0].params.ids),['A','B']);
 finishPOST({id:'preview-1'});await flush();assert.equal(busy.api.snapshot().submitting,false);assert.equal(busy.api.snapshot().sync,true);assert.equal(strip(busy,'B','main').disabled,false);strip(busy,'B','main').click();busy.images.at(-1).onload();busy.api.region([.3,.3,.8,.8]);assert.deepEqual(ids(busy),['B','A']);await assert.rejects(busy.api.compose(false),/确认处理任务状态/);assert.equal(busy.posts.length,1);
 busy.reply.jobs=[{id:'preview-1',preview:true,status:'running'}];finishGET();await preview;assert.equal(busy.api.snapshot().sync,false);assert.equal(strip(busy,'A','main').disabled,false);assert.match(busy.node('#studio-selection-note').textContent,/可以调整下一组草稿/);assert.match(busy.node('#preview-feedback').textContent,/参数已变化.*旧预览/);assert.equal(busy.node('#compose-btn').disabled,true);
 strip(busy,'A','main').click();busy.images.at(-1).onload();busy.api.region([.1,.1,.6,.6]);const nextDraft=busy.api.snapshot();busy.reply.jobs=[{id:'preview-1',preview:true,status:'done'}];busy.gateFetch(null);await busy.api.refresh();assert.deepEqual(ids(busy),Array.from(nextDraft.ids));assert.deepEqual(roi(busy),Array.from(nextDraft.roi));assert.match(busy.node('#preview-feedback').textContent,/当前选片和参数已有预览/,'Inactive long-exposure ROI does not change the original effective request');assert.deepEqual(Array.from(busy.posts[0].params.ids),['A','B']);
 // Failed state synchronization clears its guard while service readiness blocks another submit.
 busy.sendWith(async()=>({id:'preview-2'}));busy.failFetch(true);await busy.api.compose(true); // readiness remains from prior successful state until this explicit request fails to sync
 assert.equal(busy.api.snapshot().sync,false);assert.equal(busy.api.snapshot().submitting,false);assert.equal(strip(busy,'B','main').disabled,false);assert.equal(busy.node('#compose-btn').disabled,true);await assert.rejects(busy.api.compose(false),/服务连接/);
 console.log('Studio selection UI passed: actionable strip, same-main ROI/cache, main/drag epochs, identity focus, gallery order, missing inputs, exact payloads, ACK edit boundary and immutable old preview');
})().catch(error=>{console.error(error);process.exitCode=1;});
