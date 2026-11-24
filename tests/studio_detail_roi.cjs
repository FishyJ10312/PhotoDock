const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8'),html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const decode=s=>s.replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&');
function harness(legacy=false){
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
 const node=s=>legacy&&['#detail-check','#detail-field'].includes(s)?null:nodes[s]??=(new Element(s.startsWith('#')?s.slice(1):s));doc.body=new Element('body');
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
  key:composeDraftKey,notice:previewDraftFeedback,problem:composeProblem,params:composeParams,
  snapshot(){return {ids:[...selected],roi:roi?.slice()||null,main:canvasMainId,image:canvasImage,loading:canvasLoadingId,epoch:canvasLoadEpoch,drag:dragStart,pointer:dragPointerId,error:canvasLoadError,submitting:composeSubmitting,sync:composeSyncPending,params:composeParams(false)};}
 };`,context);context.fixture.init(reply);
 return {api:context.fixture,nodes,node,doc,images,posts,reply,released,draws,focusCalls,A,B,C,mode(value){mode=value;radios[value==='long'?0:1].onchange();},sendWith(fn){send=fn;},gateFetch(fn){fetchGate=fn;},failFetch(value){fetchFailure=value;}};
}
const flush=async()=>{for(let i=0;i<10;i++)await Promise.resolve();};
const ids=h=>Array.from(h.api.snapshot().ids),roi=h=>h.api.snapshot().roi&&Array.from(h.api.snapshot().roi);
const strip=(h,id,action)=>h.node('#selected-strip').querySelectorAll('[data-studio-action]').find(b=>b.dataset.studioId===id&&b.dataset.studioAction===action);
const gallery=(h,id)=>h.node('#library-grid').querySelectorAll('.photo').find(b=>b.dataset.id===id);

function readyDetail(legacy=false){
 const h=harness(legacy);h.reply.assets.push({...h.A,id:'D',name:'D.JPG'},{...h.A,id:'E',name:'E.JPG'});
 h.api.choose(['A','B','C','D','E']);h.images[0].onload();
 h.node('#fusion-mode').value='clean';h.node('#fusion-mode').onchange();
 h.node('#people-check').checked=true;h.node('#preserve-motion-check').checked=true;h.node('#preserve-motion-check').onchange();
 return h;
}
const detail=h=>{h.node('#detail-check').checked=true;h.node('#detail-check').onchange();};
const plain=value=>JSON.parse(JSON.stringify(value));
async function run(name){
 if(name==='eligibility'){
  const h=harness();assert.match(html,/id="detail-check"[^>]*disabled/);assert.doesNotMatch(html,/id="detail-check"[^>]* checked/);
  assert.match(html,/至少 3 张有效采样/);assert.match(html,/最多占画面四分之一/);assert.match(html,/预览较小时可能保留原效果.*原尺寸成片.*未通过本区校验时保留原融合/);
  assert.equal(h.api.params(false).detail_roi,null);assert.equal(h.node('#detail-check').disabled,true);
  const active=readyDetail();assert.equal(active.node('#detail-check').disabled,false);assert.equal(active.api.params(false).detail_roi,null);
  for(const id of ['people-check','preserve-motion-check','align-check']){
   detail(active);active.node('#roi-canvas').onpointerdown({clientX:100,clientY:100,pointerId:19});active.node('#'+id).checked=false;active.api.update();assert.equal(active.api.snapshot().drag,null);assert.equal(active.api.snapshot().pointer,null);
   assert.equal(active.node('#detail-check').disabled,true);assert.equal(active.node('#detail-check').checked,false);assert.equal(active.api.params(false).detail_roi,null);
   active.node('#'+id).checked=true;active.api.update();assert.equal(active.node('#detail-check').checked,false,'Incompatible option changes must not silently restore an old detail selection');
  }
  detail(active);active.node('#fusion-mode').value='smooth';active.node('#fusion-mode').onchange();assert.equal(active.api.params(false).detail_roi,null);assert.equal(active.node('#detail-check').checked,false);
  active.node('#fusion-mode').value='clean';active.node('#fusion-mode').onchange();detail(active);active.mode('portrait');assert.equal(active.api.params(false).detail_roi,null);assert.equal(active.node('#detail-check').checked,false);
  const legacy=readyDetail(true);assert.equal(legacy.api.params(false).detail_roi,null);legacy.api.update();
 }else if(name==='purpose'){
  const h=readyDetail();h.api.region([.2,.2,.6,.6]);const oldROI=roi(h),oldImage=h.api.snapshot().image;
  for(const id of ['protect-check','clean-region-check','shadow-check'])h.node('#'+id).checked=true;
  h.node('#roi-canvas').onpointerdown({clientX:100,clientY:100,pointerId:8});detail(h);
  for(const id of ['protect-check','clean-region-check','shadow-check'])assert.equal(h.node('#'+id).checked,false);
  assert.equal(h.api.snapshot().drag,null);assert.deepEqual(h.released,[8]);assert.deepEqual(roi(h),oldROI);assert.equal(h.api.snapshot().image,oldImage);assert.match(h.node('#roi-caption').textContent,/车轮.*流水/);assert.match(h.node('#roi-canvas').attrs['aria-label'],/静态细节选区/);
  for(const id of ['protect-check','clean-region-check','shadow-check']){detail(h);h.node('#'+id).checked=true;h.node('#'+id).onchange();assert.equal(h.node('#detail-check').checked,false);assert.equal(h.api.params(false).detail_roi,null);h.node('#'+id).checked=false;h.node('#'+id).onchange();}
  detail(h);h.node('#shadow-check').checked=true;assert.match(h.api.problem(),/只选择一种用途/);await assert.rejects(h.api.compose(false),/只选择一种用途/);assert.equal(h.posts.length,0);
 }else if(name==='region_limits'){
  const h=readyDetail();detail(h);assert.match(h.api.problem(),/框选车架.*避开流水/);assert.equal(h.node('#compose-btn').disabled,true);
  h.node('#center-roi').onclick();assert.deepEqual(roi(h),[.3,.2,.7,.8]);assert.equal(h.api.problem(),'');
  h.api.region([.1,.1,.60001,.6]);assert.match(h.api.problem(),/四分之一/);await assert.rejects(h.api.compose(false),/四分之一/);
  h.api.region([.1,.1,.6,.6]);assert.equal(h.api.problem(),'');
  h.node('#roi-canvas').onkeydown({key:'=',preventDefault(){}});assert.match(h.api.problem(),/四分之一/);
  h.node('#roi-canvas').onkeydown({key:'-',preventDefault(){}});assert.equal(h.api.problem(),'');
  for(const invalid of [[0,0,NaN,.4],[0,0,Infinity,.4],[-.01,0,.2,.2],[.2,.2,.201,.4],[.6,.6,.2,.2]]){h.api.region(invalid);assert.match(h.api.problem(),/选区太小/);await assert.rejects(h.api.compose(false));}
  assert.equal(h.posts.length,0);
 }else if(name==='main_and_order'){
  const h=readyDetail();detail(h);h.api.region([.2,.2,.6,.6]);const image=h.api.snapshot().image,key=h.api.key();
  h.api.act('E','earlier');assert.deepEqual(ids(h),['A','B','C','E','D']);assert.deepEqual(roi(h),[.2,.2,.6,.6]);assert.equal(h.api.snapshot().image,image);assert.notEqual(h.api.key(),key);assert.deepEqual(plain(h.api.params(false).detail_roi),[.2,.2,.6,.6]);
  h.api.act('D','remove');assert.deepEqual(roi(h),[.2,.2,.6,.6]);h.api.choose(['A','B','C','E','D']);
  h.api.act('B','main');assert.equal(h.api.snapshot().roi,null);assert.equal(h.api.params(false).detail_roi,null);assert.equal(h.node('#detail-check').checked,true);assert.match(h.api.problem(),/主图.*加载/);
  h.images.at(-1).onload();assert.match(h.api.problem(),/框选车架/);h.api.region([.1,.1,.4,.4]);assert.equal(h.api.problem(),'');h.images[0].onload();assert.equal(h.api.snapshot().main,'B');assert.deepEqual(roi(h),[.1,.1,.4,.4]);
 }else if(name==='snapshot_preview'){
  const h=readyDetail();detail(h);h.api.region([.2,.2,.6,.6]);const submittedROI=roi(h),key=h.api.key();let finish;h.sendWith(()=>new Promise(resolve=>finish=resolve));
  const pending=h.api.compose(true);assert.equal(h.node('#detail-check').disabled,true);assert.match(h.api.problem(),/正在提交/);assert.equal(h.posts.length,1);
  assert.deepEqual(plain(h.posts[0].params.detail_roi),submittedROI);assert.equal(h.posts[0].params.shadow_cleanup,false);assert.equal(h.posts[0].params.clean_roi,null);assert.equal(h.posts[0].params.protect_roi,null);
  h.node('#roi-canvas').onkeydown({key:'ArrowRight',preventDefault(){throw Error('Should not edit while pending');}});assert.deepEqual(roi(h),submittedROI);finish({id:'preview-detail'});await pending;
  h.reply.jobs=[{id:'preview-detail',preview:true,status:'done'}];assert.equal(h.api.key(),key);assert.match(h.api.notice(),/当前选片和参数已有预览/);
  h.api.region([.21,.2,.61,.6]);assert.deepEqual(plain(h.posts[0].params.detail_roi),submittedROI,'Submitted ROI must remain independent of next draft');assert.match(h.api.notice(),/旧预览.*先前设置/);
  h.node('#detail-check').checked=false;h.node('#detail-check').onchange();assert.equal(h.api.params(false).detail_roi,null);assert.match(h.api.notice(),/已变化/);
 }else throw Error('Unknown detail ROI contract');
 console.log('Detail ROI UI contract passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
