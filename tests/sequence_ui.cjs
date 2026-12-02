/* Time composite in the studio: the plan's own rules, the real app.js readiness and payload code, drafts, and the view on a small fake page. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const sequence=require('../web/sequence.js'),{SequencePlan,SequenceView,thumbStyle}=sequence;
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const burst=n=>Array.from({length:n},(_,i)=>'f'+String(i).padStart(2,'0'));
const boxes=(frames,x)=>Object.fromEntries(frames.map(f=>[String(f),[x,.3,x+.1,.6]]));
const recipe=(extra={})=>({width:1600,height:1067,fusion_report:{subjects_found:2,kept:[1],warnings:[],
 subjects:[{id:1,default:true,frames:[0,1,2,3,4,5,6,7],merged_frames:[],anchor:{frame:4,point:[.41,.63]},boxes:boxes([0,1,2,3,4,5,6,7],.4)},
  {id:2,default:false,frames:[2,3,4,5],merged_frames:[3],anchor:{frame:5,point:[.8,.2]},boxes:boxes([2,3,4,5],.75)}],
 moments:{requested:5,frames:[0,2,4,7],largest_overlap:0},...extra}});
const previewed=(plan,ids,extra)=>{const params={ids:plan.frames(ids),sequence:plan.payload(ids)};plan.remember('job1',params);assert.equal(plan.adopt('job1',recipe(extra)),true);return params;};

function planRules(){
 const plan=new SequencePlan(),ids=burst(8);
 assert.deepEqual(plan.payload(ids),{count:5,shadows:true,order:'later',empty:null});
 assert.match(plan.problem(burst(4)),/5–60.*现在是 4 张/);assert.equal(plan.problem(burst(5)),'');assert.equal(plan.problem(burst(60)),'');assert.match(plan.problem(burst(61)),/最多 60/);
 // The empty-scene photo is the last selected one and does not count as a frame.
 plan.setOption('emptyLast',true);
 assert.deepEqual(plan.frames(ids),ids.slice(0,7));assert.equal(plan.empty(ids),'f07');assert.equal(plan.payload(ids).empty,'f07');
 assert.equal(plan.problem(burst(61)),'');assert.match(plan.problem(burst(5)),/现在是 4 张（最后一张是空场照片/);
 plan.setOption('emptyLast',false);
 assert.equal(plan.setOption('count',1),false);assert.equal(plan.setOption('count',61),false);assert.equal(plan.setOption('count',2.5),false);assert.equal(plan.setOption('order','random'),false);
 assert.equal(plan.setOption('count',3),true);assert.equal(plan.setOption('order','earlier'),true);assert.equal(plan.setOption('shadows',false),true);
 assert.deepEqual(plan.payload(ids),{count:3,shadows:false,order:'earlier',empty:null});
 // Drafts keep the options only.
 const saved=plan.snapshot();assert.deepEqual(saved,{count:3,shadows:false,order:'earlier',empty_last:false});
 const other=new SequencePlan();other.restore(saved);assert.deepEqual(other.payload(ids),plan.payload(ids));
 other.restore({count:99,order:'x'});assert.deepEqual(other.snapshot(),{count:5,shadows:true,order:'later',empty_last:false});
 other.restore(null);assert.deepEqual(other.snapshot(),{count:5,shadows:true,order:'later',empty_last:false});
}
function subjectsAndMoments(){
 const plan=new SequencePlan(),ids=burst(8);
 const sent=previewed(plan,ids);
 // Nothing changed after the preview: the final image is asked for exactly what the preview was.
 assert.deepEqual(plan.payload(ids),sent.sequence);
 assert.deepEqual([...plan.checked],[1]);assert.deepEqual(plan.current(),[0,2,4,7]);
 assert.match(plan.summary(),/识别到 2 个运动主体，保留 1 个。自动选了 4 个瞬间：第 1、3、5、8 张。想要 5 个，但互不遮挡只放得下 4 个。/);
 // Keeping another subject names it by its anchor, never by its number.
 assert.equal(plan.toggle(2),'');assert.deepEqual(plan.payload(ids).keep,[{frame:4,point:[.41,.63]},{frame:5,point:[.8,.2]}]);
 assert.equal(plan.toggle(1),'');assert.deepEqual(plan.payload(ids).keep,[{frame:5,point:[.8,.2]}]);
 assert.match(plan.toggle(2),/至少保留一个/);assert.match(plan.toggle(9),/不在当前预览/);
 assert.equal(plan.current(),null);assert.match(plan.summary(),/重新挑选/);assert.deepEqual(plan.available(),[2,3,4,5]);
 assert.match(plan.toggleMoment(0),/没有要保留的主体/);
 // Back to what the preview kept: no keep is sent again.
 plan.toggle(1);plan.toggle(2);assert.equal('keep' in plan.payload(ids),false);
 // Hand-picked moments.
 assert.equal(plan.toggleMoment(4),'');assert.deepEqual(plan.payload(ids).moments,[0,2,7]);assert.match(plan.summary(),/你选了 3 个瞬间/);
 assert.equal(plan.toggleMoment(4),'');assert.equal('moments' in plan.payload(ids),false,'the automatic set again');
 plan.toggleMoment(0);plan.toggleMoment(2);plan.toggleMoment(4);assert.match(plan.problem(ids),/至少选 2 个瞬间/);
 plan.resetMoments();assert.equal(plan.problem(ids),'');
 // A preview made with a kept subject and chosen moments stays stable after it is adopted.
 plan.toggle(2);plan.toggleMoment(2);plan.toggleMoment(5);
 const asked={ids,sequence:plan.payload(ids)};assert.deepEqual(asked.sequence.moments,[2,5]);
 plan.remember('job2',asked);
 assert.equal(plan.adopt('job2',recipe({kept:[1,2],moments:{requested:null,frames:[2,5],largest_overlap:0}})),true);
 assert.deepEqual(plan.payload(ids),asked.sequence);assert.match(plan.summary(),/你选了 2 个瞬间/);
 plan.resetMoments();assert.equal('moments' in plan.payload(ids),false);
 // Changing the count asks for a new automatic choice.
 plan.toggleMoment(3);plan.setOption('count',4);assert.equal('moments' in plan.payload(ids),false);
 // Warnings are spelled out.
 previewed(plan,ids,{warnings:['plate_holes','moments_overlap','unknown']});
 assert.match(plan.summary(),/空场照片可以避免/);assert.match(plan.summary(),/减少瞬间数量/);
 // Another selection forgets the subjects; an answer for another job or a broken recipe is ignored.
 assert.equal(plan.sync(ids),false);assert.equal(plan.sync(ids.slice(1)),true);assert.equal(plan.ids,null);assert.equal(plan.summary(),'');
 plan.remember('job3',{ids,sequence:{}});assert.equal(plan.adopt('other',recipe()),false);assert.equal(plan.adopt('job3',{fusion_report:{}}),false);assert.equal(plan.adopt('job3',null),false);
}
function smearsAndOrder(){
 const plan=new SequencePlan(),ids=burst(6);
 assert.match(plan.addStroke(ids,6,[[.1,.1]]),/先选好连拍/);assert.match(plan.addStroke(ids,0,[]),/没有画到/);
 assert.equal(plan.addStroke(ids,2,[[-.2,.5],[.5,1.4],[.25,.75]]),'');
 assert.deepEqual(plan.payload(ids).strokes,[{frame:2,points:[[0,.5],[.5,1],[.25,.75]],radius:.012}]);
 const long=Array.from({length:3000},(_,i)=>[i/3000,.5]);
 assert.equal(plan.addStroke(ids,3,long),'');
 const thin=plan.payload(ids).strokes[1].points;assert.ok(thin.length<=513&&thin.length>400);assert.deepEqual(thin[0],[0,.5]);assert.deepEqual(thin.at(-1),[Math.round(2999/3000*1e4)/1e4,.5]);
 for(let i=0;i<6;i++)plan.addStroke(ids,0,[[.5,.5]]);
 assert.match(plan.addStroke(ids,0,[[.5,.5]]),/最多涂抹 8 处/);
 assert.equal(plan.undoStroke(),true);assert.equal(plan.strokes.length,7);
 // Smears belong to the burst they were drawn on.
 assert.equal(plan.sync([...ids].reverse()),true);assert.equal(plan.strokes.length,0);assert.equal('strokes' in plan.payload(ids),false);assert.equal(plan.undoStroke(),false);
 // Capture order: time, then name with numbers compared as numbers.
 const assets=[{id:'a',name:'DSC_10.JPG',captured:'2026-01-01T10:00:00'},{id:'b',name:'DSC_9.JPG',captured:'2026-01-01T10:00:00'},{id:'c',name:'DSC_1.JPG',captured:'2026-01-01T09:59:59'}];
 assert.deepEqual(SequencePlan.chronological(['a','b','c'],assets),['c','b','a']);
 assert.equal(plan.outOfOrder(['a','b','c'],assets),true);assert.equal(plan.outOfOrder(['c','b','a'],assets),false);
 assert.equal(SequencePlan.chronological(['a','zz'],assets),null);assert.equal(plan.outOfOrder(['a','zz'],assets),false);
 // Thumbnail crop: a box a fifth of the frame wide, padded, shown 56 px wide at the frame's own proportions.
 assert.deepEqual(thumbStyle([.4,.3,.6,.7],[1600,1067]),{width:'56px',height:'75px',backgroundSize:'384.6% 192.3%',backgroundPosition:'50% 50%'});
 assert.equal(thumbStyle([0,0,1,1],null).backgroundPosition,'0% 0%');
}

// The real readiness, payload and submit code of app.js, as tests/studio_readiness.cjs runs it.
function studio(){
 const nodes={},calls=[];let currentMode='long';
 function node(s){return nodes[s]??=(function(){const classes=new Set();return {textContent:'',innerHTML:'',value:'',disabled:false,checked:false,classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)},setAttribute(){},getContext:()=>({drawImage(){},fillRect(){},strokeRect(){}}),focus(){},querySelectorAll:()=>[],getBoundingClientRect:()=>({left:0,top:0,width:640,height:480}),setPointerCapture(){}};})();}
 const modeInputs=[node('long'),node('portrait'),node('sequence')];
 const state={version:'0.4.62',imaging:true,jobs:[],assets:Array.from({length:70},(_,i)=>({id:'f'+String(i).padStart(2,'0'),name:`photo-${i}.${i===69?'MOV':'JPG'}`,preview:true})),running:true,clients:0,pending_count:0,counts:{total:70,bytes:0},config:{nas:'',library:'/test'},events:[]};
 node('#fusion-mode').value='smooth';node('#export-format').value='png';node('#feather-input').value='8';node('#align-check').checked=true;
 const plan=new SequencePlan();
 const context={$:s=>s==='input[name="mode"]:checked'?{value:currentMode}:node(s),document:{querySelectorAll:()=>modeInputs,querySelector:s=>s==='meta[name="photodock-version"]'?{content:'0.4.62'}:null},Image:class{},esc:String,bytes:String,api:async(...args)=>{calls.push(JSON.parse(JSON.stringify(args)));return {id:'job'+calls.length};},toast(){},renderRecentBatches(){},renderAssets(){},renderJobs(){},syncConnection(){},fetch:async()=>({ok:true,json:async()=>state}),PhotoDockSequence:{...sequence,plan}};
 vm.createContext(context);
 const globals=source.match(/^let state = .*$/m)[0];
 const refresh=source.slice(source.indexOf('async function refresh()'),source.indexOf("$('#receiver-toggle').onclick"));
 const studioCode=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
 const events=source.slice(source.indexOf("for(const input of document.querySelectorAll('input[name=\"mode\"]'))"),source.indexOf("if(globalThis.PhotoDockSequence?.SequenceView"));
 assert.ok(events.length>100,'studio event code not found');
 vm.runInContext(globals+`\nlet lastAssets='',lastJobs='';\n`+refresh+'\n'+studioCode+'\n'+events+`\nglobalThis.fixture={
  init(s){state=s;serviceOnline=true;selected=[];},select(ids){selected=ids;roi=null;updateComposeControls();},problem:composeProblem,params:composeParams,compose,key:composeDraftKey,capture:captureStudioDraft};`,context);
 const api=context.fixture;api.init(state);
 const mode=value=>{currentMode=value;modeInputs[['long','portrait','sequence'].indexOf(value)].onchange();};
 const blocked=pattern=>{assert.equal(nodes['#preview-btn'].disabled,true);assert.equal(nodes['#compose-btn'].disabled,true);assert.match(nodes['#compose-feedback'].textContent,pattern);};
 const ready=()=>{assert.equal(nodes['#preview-btn'].disabled,false,nodes['#compose-feedback'].textContent);assert.equal(nodes['#compose-btn'].disabled,false);};
 return {api,nodes,calls,plan,mode,blocked,ready,context};
}
async function studioReadiness(){
 const {api,nodes,calls,plan,mode,blocked,ready}=studio();
 mode('sequence');
 api.select(burst(4));blocked(/5–60 张固定机位的连拍，现在是 4 张/);await assert.rejects(api.compose(true),/5–60/);
 api.select(burst(5));ready();
 api.select(burst(31));ready();api.select(burst(60));ready();
 api.select(burst(61));blocked(/最多 60 张/);
 plan.setOption('emptyLast',true);api.select(burst(61));ready();
 assert.equal(api.params(true).ids.length,60);assert.equal(api.params(true).sequence.empty,'f60');
 plan.setOption('emptyLast',false);
 // Videos and missing photos are refused as in the other modes.
 api.select([...burst(5),'f69']);blocked(/JPEG、PNG、TIFF、HEIF 和 Sony ARW/);
 api.select([...burst(5),'gone']);blocked(/不在当前列表/);
 // 16-bit TIFF is allowed for a time composite; in the other modes the old rules still hold.
 api.select(burst(6));nodes['#export-format'].value='tiff16';nodes['#fusion-mode'].onchange();ready();
 mode('long');api.select(burst(31));blocked(/最多.*30/);
 nodes['#fusion-mode'].value='clean';nodes['#fusion-mode'].onchange();api.select(burst(6));blocked(/16 位 TIFF 目前只用于/);
 nodes['#fusion-mode'].value='smooth';nodes['#export-format'].value='png';nodes['#fusion-mode'].onchange();ready();
 const long=api.params(false);assert.equal('sequence' in long,false);assert.equal(long.fusion,'smooth');assert.equal('sequence' in api.capture(),false);
 // The time composite payload carries nothing of the long-exposure options.
 mode('sequence');plan.setOption('count',4);nodes['#align-check'].checked=false;
 await api.compose(true);
 assert.deepEqual(calls[0],['/api/compose',{mode:'sequence',ids:burst(6),align:false,preview:true,format:'png',sequence:{count:4,shadows:true,order:'later',empty:null}}]);
 assert.deepEqual(plan.pending,{id:'job1',ids:burst(6),keep:null,moments:null});
 // The preview's subjects come back; an unchanged choice keeps the preview current, a changed one does not.
 const before=api.key();
 assert.equal(plan.adopt('job1',recipe({subjects_found:2})),true);assert.equal(api.key(),before);
 plan.toggle(2);assert.notEqual(api.key(),before);
 await api.compose(false);
 assert.deepEqual(calls[1][1].sequence.keep,[{frame:4,point:[.41,.63]},{frame:5,point:[.8,.2]}]);assert.equal(calls[1][1].preview,false);
 assert.deepEqual(plan.pending,null,'only a preview is remembered');
 // Drafts keep the options.
 assert.deepEqual(api.capture().sequence,{count:4,shadows:true,order:'later',empty_last:false});assert.equal(api.capture().options.mode,'sequence');
}

// Captured drafts, printed for the server-side validator.
function drafts(){
 const start=source.indexOf('const draftCheckboxes='),end=source.indexOf("if(typeof PhotoDockDrafts!=='undefined')");
 const checkboxIds=[...source.slice(start,end).matchAll(/'([a-z-]+-check)'/g)].map(m=>m[1]);
 const nodes={},radios=['long','portrait','sequence'].map(value=>({value,checked:value==='sequence'}));
 const node=selector=>nodes[selector]??={checked:false,value:'',textContent:'',classList:{toggle(){}},onchange(){}};
 for(const id of checkboxIds)node('#'+id);
 node('#align-check').checked=true;node('#fusion-mode').value='smooth';node('#export-format').value='tiff16';node('#feather-input').value='8';
 const plan=new SequencePlan();
 const context={document:{querySelectorAll:s=>s==='input[name="mode"]'?radios:[]},$:s=>s==='input[name="mode"]:checked'?radios.find(r=>r.checked):node(s),
  refresh:async()=>{},changeSelection:value=>{context.fixture.select(value);},showView(){},renderAssets(){},drawCanvas(){},renderFaceRescue(){},updateComposeControls(){},toast(){},api:async()=>({}),
  PhotoDockSequence:{...sequence,plan}};
 vm.createContext(context);
 vm.runInContext(`let state={assets:[],face_analysis:false},selected=[],roi=null,brushEditor=null,libraryBrowser=null,brushWasEnabled=false,lastPreviewRequest=null;\n`+
  source.slice(start,end)+`\nglobalThis.fixture={capture:captureStudioDraft,restore:restoreStudioDraft,select(value){selected=[...value];}};`,context);
 const api=context.fixture,hex=n=>Array.from({length:n},(_,i)=>i.toString(16).padStart(32,'0'));
 api.select(hex(61));plan.setOption('count',7);plan.setOption('emptyLast',true);plan.setOption('order','earlier');
 const full=JSON.parse(JSON.stringify(api.capture()));
 assert.deepEqual(full.sequence,{count:7,shadows:true,order:'earlier',empty_last:true});assert.equal(full.ids.length,61);
 // Restoring puts the options back and drops anything tied to an old preview.
 plan.restore(null);previewedFor(plan,hex(60));
 return api.restore({draft:full,assets:[]}).then(()=>{
  assert.deepEqual(plan.snapshot(),full.sequence);assert.equal(plan.ids,null);assert.equal(radios.find(r=>r.checked).value,'sequence');
  radios.forEach(r=>r.checked=r.value==='long');
  const long=JSON.parse(JSON.stringify(api.capture()));assert.equal('sequence' in long,false);
  console.log(JSON.stringify({full,long}));
 });
}
function previewedFor(plan,ids){plan.remember('j',{ids,sequence:{}});plan.adopt('j',recipe());}

// The view on a page made of plain objects: enough to check what it writes and that its controls act on the plan.
function page(){
 const elements={};
 const element=id=>elements[id]??={id,textContent:'',value:'',checked:false,disabled:false,hidden:false,max:'',_html:'',children:[],attributes:{},classList:{toggle(){}},
  setAttribute(name,value){this.attributes[name]=value;},getContext:()=>null,
  get innerHTML(){return this._html;},
  set innerHTML(html){this._html=html;this.children=[...html.matchAll(/<(input|button|span)[^>]*data-sequence-(subject|moment|thumb)="(\d+)"[^>]*>/g)].map(m=>({tag:m[1],kind:m[2],style:{},dataset:{['sequence'+m[2][0].toUpperCase()+m[2].slice(1)]:m[3]},checked:/ checked/.test(m[0]),disabled:/ disabled/.test(m[0]),pressed:/aria-pressed="true"/.test(m[0])}));},
  querySelectorAll(selector){const kind=selector.match(/data-sequence-(\w+)/)[1];return this.children.filter(child=>child.kind===kind);}};
 return {elements,doc:{querySelector:s=>s.startsWith('#')?element(s.slice(1)):null}};
}
async function view(){
 const {elements,doc}=page(),plan=new SequencePlan(),toasts=[];
 let selected=burst(8),jobs=[],mode='sequence',changes=0,recipes=0;
 const assets=selected.map((id,i)=>({id,name:'DSC_'+(10+i)+'.JPG',captured:'2026-01-01T10:00:0'+i}));
 const ui=new SequenceView(doc,plan,{selected:()=>selected,assets:()=>assets,jobs:()=>jobs,mode:()=>mode,busy:()=>false,select:ids=>{selected=ids;},changed:()=>{changes++;},toast:(text,error)=>toasts.push([text,!!error]),
  recipe:async id=>{recipes++;assert.equal(id,'job1');return recipe();}});
 ui.sync();
 assert.equal(elements['studio-view'].attributes['data-studio-mode'],'sequence');
 assert.match(elements['sequence-status'].textContent,/先点“先看预览”/);assert.equal(elements['sequence-frame'].max,'8');assert.match(elements['sequence-frame-label'].textContent,/第 1 \/ 8 张 · DSC_10.JPG/);
 assert.equal(elements['sequence-order-note'].hidden,true);assert.equal(elements['sequence-subjects'].innerHTML,'');
 // Options act on the plan.
 elements['sequence-count'].value='7';elements['sequence-count'].onchange();assert.equal(plan.count,7);
 elements['sequence-count'].value='99';elements['sequence-count'].onchange();assert.equal(plan.count,7);assert.equal(elements['sequence-count'].value,'7');
 elements['sequence-shadows'].checked=false;elements['sequence-shadows'].onchange();assert.equal(plan.shadows,false);
 elements['sequence-order'].value='earlier';elements['sequence-order'].onchange();assert.equal(plan.order,'earlier');assert.equal(changes,4);
 // A preview is running, then done: its subjects are listed with a crop of the right frame.
 plan.remember('job1',{ids:selected,sequence:plan.payload(selected)});jobs=[{id:'job1',status:'running',mode:'sequence'}];
 await ui.observe();ui.render();assert.match(elements['sequence-status'].textContent,/正在生成预览/);assert.equal(recipes,0);
 jobs=[{id:'job1',status:'done',mode:'sequence'}];await ui.observe();assert.equal(recipes,1);
 assert.match(elements['sequence-status'].textContent,/识别到 2 个运动主体，保留 1 个/);
 const html=elements['sequence-subjects'].innerHTML;
 assert.match(html,/data-sequence-subject="1" checked/);assert.match(html,/data-sequence-subject="2">/);assert.match(html,/1 张与别的物体贴在一起/);
 assert.doesNotMatch(html,/style=/,'the page forbids style attributes');
 const thumbs=elements['sequence-subjects'].querySelectorAll('[data-sequence-thumb]');
 assert.deepEqual(thumbs.map(t=>t.style.backgroundImage),['url("/preview/f04")','url("/preview/f05")']);assert.equal(thumbs[0].style.width,'56px');
 const subjectBoxes=()=>elements['sequence-subjects'].querySelectorAll('[data-sequence-subject]');
 const moments=elements['sequence-moments'].children;assert.equal(moments.length,8);
 assert.deepEqual(moments.filter(m=>m.pressed).map(m=>m.dataset.sequenceMoment),['0','2','4','7']);assert.equal(moments.some(m=>m.disabled),false);
 await ui.observe();assert.equal(recipes,1,'a recipe is read once');
 // Ticking the second subject, then picking moments by hand.
 subjectBoxes()[1].onchange();
 assert.deepEqual([...plan.checked],[1,2]);assert.match(elements['sequence-moments-note'].textContent,/重新挑选/);
 subjectBoxes()[1].onchange();
 elements['sequence-moments'].children[1].onclick();assert.deepEqual(plan.current(),[0,1,2,4,7]);assert.equal(ui.frame,1);assert.equal(elements['sequence-moments-reset'].hidden,false);
 elements['sequence-moments-reset'].onclick();assert.equal(plan.moments,null);assert.equal(elements['sequence-moments-reset'].hidden,true);
 // Unticking the only kept subject is refused with a message.
 subjectBoxes()[0].onchange();assert.deepEqual(toasts.at(-1),['至少保留一个主体。',true]);
 // Out of order selection offers to sort; the empty-scene photo stays last.
 selected=[...burst(8)].reverse();ui.sync();assert.equal(elements['sequence-order-note'].hidden,false);assert.equal(plan.ids,null);assert.equal(elements['sequence-subjects'].innerHTML,'');
 plan.setOption('emptyLast',true);selected=['f03','f01','f02','f00','f05','f04','f07'];ui.sync();
 elements['sequence-sort'].onclick();assert.deepEqual(selected,['f00','f01','f02','f03','f04','f05','f07']);ui.sync();assert.equal(elements['sequence-order-note'].hidden,true);
 assert.match(elements['sequence-empty-note'].textContent,/空场照片：DSC_17.JPG/);
 // A refused preview shows the reason the job gave.
 plan.setOption('emptyLast',false);selected=burst(8);ui.sync();
 plan.remember('job9',{ids:selected,sequence:{}});jobs=[{id:'job9',status:'error',mode:'sequence',refusal:'little_motion',error:'主体几乎没有移动'}];await ui.observe();
 assert.equal(plan.pending,null);assert.match(elements['sequence-status'].textContent,/上次预览没有完成：主体几乎没有移动/);
 // A preview for a selection that has since changed is dropped.
 plan.remember('job1',{ids:burst(7),sequence:{}});jobs=[{id:'job1',status:'done'}];await ui.observe();assert.equal(plan.ids,null);assert.equal(plan.pending,null);
 // In another mode only the mode marker is kept up to date.
 mode='long';ui.sync();assert.equal(elements['studio-view'].attributes['data-studio-mode'],'long');
}
// Photo by photo: which subjects and brushed areas each photo puts into the image.
function photoByPhoto(){
 const plan=new SequencePlan(),ids=burst(8);
 assert.match(plan.togglePiece(2,1),/先看预览/);assert.match(plan.addPaint(2,[[.5,.5]],false),/先看预览/);
 previewed(plan,ids);
 // Before anything is chosen photo by photo, each chosen moment shows the kept subjects.
 assert.equal(plan.byPhoto(),false);assert.deepEqual(plan.pieceFrames(),[0,2,4,7]);assert.deepEqual(plan.photoSubjects(4),[1]);assert.deepEqual(plan.photoSubjects(3),[]);
 // Adding subject 2 to photo 4 only.
 assert.equal(plan.togglePiece(4,2),'');assert.equal(plan.byPhoto(),true);
 assert.deepEqual(plan.photoSubjects(4),[1,2]);assert.deepEqual(plan.photoSubjects(2),[1]);
 assert.deepEqual(plan.payload(ids),{count:5,shadows:true,order:'later',empty:null,picks:[
  {subject:{frame:4,point:[.41,.63]},frames:[0,2,4,7]},{subject:{frame:5,point:[.8,.2]},frames:[4]}]});
 assert.match(plan.summary(),/正在逐张挑选：第 1、3、5、8 张会拼进成图/);
 assert.match(plan.togglePiece(7,2),/这一张里没有主体 2/);
 // Taking subject 1 out of photo 0 leaves the photo out.
 assert.equal(plan.togglePiece(0,1),'');assert.deepEqual(plan.pieceFrames(),[2,4,7]);
 // A brushed area adds a photo; erasing does not.
 assert.equal(plan.addPaint(6,[[.1,.1],[1.3,.2]],false),'');assert.equal(plan.addPaint(3,[[.5,.5]],true),'');
 assert.deepEqual(plan.pieceFrames(),[2,4,6,7]);
 assert.deepEqual(plan.payload(ids).paint,[{frame:6,points:[[.1,.1],[1,.2]],radius:.012,erase:false},{frame:3,points:[[.5,.5]],radius:.012,erase:true}]);
 assert.equal(plan.undoPaint(),true);assert.equal(plan.paint.length,1);
 // A number adds the whole photo with the subjects in use, or leaves it out with its strokes.
 assert.equal(plan.toggleMoment(3),'');assert.deepEqual(plan.photoSubjects(3),[1,2]);
 assert.equal(plan.toggleMoment(6),'');assert.deepEqual(plan.paint,[]);assert.deepEqual(plan.pieceFrames(),[2,3,4,7]);
 // A subject box ticked for all photos chosen, or taken out of all of them.
 assert.equal(plan.toggle(2),'');assert.deepEqual(plan.photoSubjects(4),[1]);assert.equal(plan.isKept(2),false);
 assert.equal(plan.toggle(2),'');assert.deepEqual([2,3,4,7].map(f=>plan.photoSubjects(f)),[[1,2],[1,2],[1,2],[1]]);
 assert.equal(plan.toggle(1),'');assert.equal(plan.toggle(2),'');
 assert.match(plan.problem(ids),/至少在一张照片里挑选/);assert.match(plan.summary(),/还没有挑选任何部分/);
 assert.match(plan.toggle(2),/都没有主体 2/);
 // Going back to the automatic choice.
 plan.resetByPhoto();assert.equal(plan.byPhoto(),false);assert.equal(plan.problem(ids),'');assert.equal('picks' in plan.payload(ids),false);
 // A preview made photo by photo keeps the choices as the server applied them.
 plan.togglePiece(5,2);plan.addPaint(1,[[.2,.2]],false);
 const asked={ids,sequence:plan.payload(ids)};plan.remember('job5',asked);
 assert.deepEqual(plan.pending.paint,asked.sequence.paint);
 assert.equal(plan.adopt('job5',recipe({kept:[1,2],moments:{requested:null,frames:[0,1,2,4,5,7],largest_overlap:0},
  pieces:[{frame:0,subjects:[1]},{frame:1,subjects:[],painted:1},{frame:2,subjects:[1]},{frame:4,subjects:[1]},{frame:5,subjects:[2]},{frame:7,subjects:[1]}]})),true);
 assert.deepEqual(plan.payload(ids),asked.sequence);assert.deepEqual(plan.pieceFrames(),[0,1,2,4,5,7]);
 // Another burst forgets them.
 plan.sync(ids.slice(1));assert.equal(plan.byPhoto(),false);
 // Strokes are limited.
 previewed(plan,ids);for(let i=0;i<64;i++)plan.addPaint(0,[[.5,.5]],true);assert.match(plan.addPaint(0,[[.5,.5]],true),/最多 64 笔/);
}
async function photoByPhotoView(){
 const {elements,doc}=page(),plan=new SequencePlan(),toasts=[];
 let selected=burst(8),changes=0;
 const ui=new SequenceView(doc,plan,{selected:()=>selected,assets:()=>[],jobs:()=>[],mode:()=>'sequence',busy:()=>false,select(){},changed:()=>{changes++;},toast:(text,error)=>toasts.push([text,!!error]),recipe:async()=>recipe()});
 const canvas=elements['sequence-canvas'];canvas.getBoundingClientRect=()=>({left:0,top:0,width:100,height:100});canvas.classList={toggle(){}};
 ui.sync();
 assert.equal(elements['sequence-brush-erase'].disabled,true);assert.equal(elements['sequence-brush-add'].textContent,'涂抹指出主体');
 // Before a preview, the brush points out a subject for the whole burst.
 ui.image={width:100,height:100};elements['sequence-brush-add'].onclick();
 canvas.onpointerdown({clientX:10,clientY:10});canvas.onpointerup();assert.equal(plan.strokes.length,1);assert.equal(plan.paint.length,0);
 elements['sequence-smear-undo'].onclick();assert.equal(plan.strokes.length,0);elements['sequence-brush-add'].onclick();
 previewedFor(plan,selected);ui.render();
 assert.equal(elements['sequence-brush-add'].textContent,'涂抹加入这张');assert.equal(elements['sequence-brush-erase'].disabled,false);
 assert.match(elements['sequence-frame-label'].textContent,/第 1 \/ 8 张 · 拼进成图：主体 1/);assert.equal(elements['sequence-pieces-reset'].hidden,true);
 // A click inside subject 2's box on photo 4 adds it there.
 ui.frame=4;ui.image={width:100,height:100};canvas.onpointerdown({clientX:80,clientY:40});
 assert.deepEqual(plan.photoSubjects(4),[1,2]);assert.match(elements['sequence-frame-label'].textContent,/第 5 \/ 8 张 · 拼进成图：主体 1、2/);
 assert.equal(elements['sequence-pieces-reset'].hidden,false);assert.match(elements['sequence-status'].textContent,/正在逐张挑选/);
 // Outside any box nothing happens.
 const before=changes;canvas.onpointerdown({clientX:5,clientY:95});assert.equal(changes,before);
 // Erasing on photo 3, which is not used.
 ui.frame=3;elements['sequence-brush-erase'].onclick();assert.match(elements['sequence-smear-note'].textContent,/涂掉不想要的部分/);
 canvas.onpointerdown({clientX:50,clientY:50});canvas.onpointermove({clientX:60,clientY:50});canvas.onpointerup();
 assert.deepEqual(plan.paint,[{frame:3,points:[[.5,.5],[.6,.5]],radius:.012,erase:true}]);assert.match(elements['sequence-frame-label'].textContent,/这张不用（擦除 1 笔）/);
 // Adding on photo 3 brings it in.
 elements['sequence-brush-add'].onclick();canvas.onpointerdown({clientX:20,clientY:20});canvas.onpointerup();
 assert.match(elements['sequence-frame-label'].textContent,/拼进成图：涂抹加入 1 笔，擦除 1 笔/);
 // Every photo can be added by its number while choosing photo by photo.
 const strip=elements['sequence-moments'].children;assert.equal(strip.some(b=>b.disabled),false);
 assert.deepEqual(strip.filter(b=>b.pressed).map(b=>b.dataset.sequenceMoment),['0','2','3','4','7']);
 assert.match(elements['sequence-moments-note'].textContent,/高亮的照片会拼进成图/);assert.equal(elements['sequence-moments-reset'].hidden,true);
 elements['sequence-smear-undo'].onclick();elements['sequence-smear-undo'].onclick();assert.equal(plan.paint.length,0);
 // Back to the automatic choice.
 elements['sequence-pieces-reset'].onclick();assert.equal(plan.byPhoto(),false);assert.equal(ui.tool,null);assert.equal(elements['sequence-pieces-reset'].hidden,true);
 assert.deepEqual(toasts,[]);
}
// Shift+click in the library adds the whole run between two clicks, as shown.
function rangeSelection(){
 const code=source.slice(source.indexOf('function selectionAfterClick('),source.indexOf('function studioSelectionAction('));
 assert.ok(code.length>50,'selection code not found');
 const context={};vm.createContext(context);
 vm.runInContext(`let selected=[],libraryBrowser={rows:['p9','p8','p7','p6','p5','p4'].map(id=>({id}))},state={assets:[]};\n`+code+`\nglobalThis.pick=(id,shift)=>{selected=selectionAfterClick(id,shift);return JSON.stringify(selected);};`,context);
 context.click=(id,shift)=>JSON.parse(context.pick(id,shift));
 assert.deepEqual(context.click('p8',true),['p8'],'nothing clicked before: a plain click');
 assert.deepEqual(context.click('p5',true),['p8','p7','p6','p5']);
 assert.deepEqual(context.click('p9',true),['p8','p7','p6','p5','p9'],'backwards, already selected ones stay where they were');
 assert.deepEqual(context.click('p6',false),['p8','p7','p5','p9']);
 assert.deepEqual(context.click('p6',true),['p8','p7','p5','p9','p6'],'the same photo twice is a plain click');
 assert.deepEqual(context.click('gone',true),['p8','p7','p5','p9','p6','gone']);
 assert.deepEqual(context.click('p4',true),['p8','p7','p5','p9','p6','gone','p4'],'the last click is not shown any more');
}
const cases={range:rangeSelection,plan:planRules,subjects:subjectsAndMoments,smears:smearsAndOrder,studio:studioReadiness,drafts,view,pieces:photoByPhoto,'pieces-view':photoByPhotoView};
const run=cases[process.argv[2]];
if(!run)throw Error('unknown case');
Promise.resolve(run()).then(()=>{if(process.argv[2]!=='drafts')console.log('ok');},error=>{console.error(error);process.exit(1);});
