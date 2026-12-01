const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
function harness(){
 const nodes={},images=[],calls=[];let currentMode='long',reply,fetchError=false,send=async()=>({id:'job'});
 function node(s){return nodes[s]??=(function(){const classes=new Set();return {textContent:'',innerHTML:'',value:'',disabled:false,checked:false,classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)},setAttribute(){},getContext:()=>({drawImage(){},fillRect(){},strokeRect(){}}),focus(){},querySelectorAll:()=>[],getBoundingClientRect:()=>({left:0,top:0,width:640,height:480}),setPointerCapture(){}};})();}
 const modeInputs=[node('long'),node('portrait')];
 const defaults=()=>({version:'0.4.62',imaging:true,jobs:[],assets:Array.from({length:35},(_,i)=>({id:String(i),name:`photo-${i}.JPG`,preview:true})),running:true,clients:0,pending_count:0,counts:{total:35,bytes:0},config:{nas:'',library:'/test'},events:[]});
 reply=defaults();node('#fusion-mode').value='smooth';node('#export-format').value='png';node('#feather-input').value='8';
 const context={$:s=>s==='input[name="mode"]:checked'?{value:currentMode}:node(s),document:{querySelectorAll:()=>modeInputs,querySelector:s=>s==='meta[name="photodock-version"]'?{content:'0.4.62'}:null},Image:class{constructor(){this.width=640;this.height=480;images.push(this);}},esc:String,bytes:String,api:async(...args)=>{calls.push(args);return send();},toast(){},renderRecentBatches(){},renderAssets(){},renderJobs(){},syncConnection(){},fetch:async()=>{if(fetchError)throw Error('offline');return {ok:true,json:async()=>reply};}};
 vm.createContext(context);
 const globals=source.match(/^let state = .*$/m)[0];
 const refresh=source.slice(source.indexOf('async function refresh()'),source.indexOf("$('#receiver-toggle').onclick"));
 const studio=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
 const events=source.slice(source.indexOf("for(const input of document.querySelectorAll('input[name=\"mode\"]'))"),source.indexOf('updateComposeControls();refresh();setInterval'));
 vm.runInContext(globals+`\nlet lastAssets='',lastJobs='';\n`+refresh+'\n'+studio+'\n'+events+`\nglobalThis.fixture={
  init(s){state=s;serviceOnline=true;selected=['0','1'];},select(ids){selected=ids;roi=null;updateComposeControls();},
  region(r){roi=r;drawCanvas();},render:renderCanvas,problem:composeProblem,update:updateComposeControls,compose,refresh,
  selected(){return [...selected];}};`,context);
 context.fixture.init(reply);context.fixture.update();
 return {nodes,images,calls,api:context.fixture,context,node,mode(value){currentMode=value;modeInputs[value==='long'?0:1].onchange();},setReply(value){reply=value;},reply,offline(value){fetchError=value;},sendWith(fn){send=fn;}};
}
async function run(name){
 const h=harness(),{api,nodes}=h;
 const blocked=pattern=>{assert.equal(nodes['#preview-btn'].disabled,true);assert.equal(nodes['#compose-btn'].disabled,true);assert.match(nodes['#compose-feedback'].textContent,pattern);};
 const ready=()=>{assert.equal(nodes['#preview-btn'].disabled,false);assert.equal(nodes['#compose-btn'].disabled,false);};
 if(name==='counts'){
  for(const ids of [[],['0']]){api.select(ids);blocked(/至少 2/);await assert.rejects(api.compose(false),/至少 2/);}
  api.select(Array.from({length:31},(_,i)=>String(i)));blocked(/最多.*30/);
  api.select(['0','1']);ready();h.mode('portrait');blocked(/主图.*加载/);
  api.select(['0','1','2']);blocked(/恰好 2/);
  h.mode('long');nodes['#fusion-mode'].value='clean';nodes['#fusion-mode'].onchange();blocked(/至少需要 5/);
  api.select(['0','1','2','3','4']);ready();assert.equal(h.calls.length,0);
  assert.equal(nodes['#shadow-check'].disabled,false);assert.equal(nodes['#shadow-check'].checked,false);
  nodes['#shadow-check'].checked=true;await api.compose(false);assert.equal(h.calls[0][1].shadow_cleanup,true);
  nodes['#fusion-mode'].value='smooth';nodes['#fusion-mode'].onchange();assert.equal(nodes['#shadow-check'].disabled,true);
  await api.compose(false);assert.equal(h.calls[1][1].shadow_cleanup,false);
  nodes['#fusion-mode'].value='deghost';nodes['#fusion-mode'].onchange();api.select(['0','1']);ready();
  assert.match(nodes['#fusion-hint'].textContent,/主图|第 1 张/);assert.equal(nodes['#shadow-check'].disabled,true);
  await api.compose(false);assert.equal(h.calls[2][1].fusion,'deghost');assert.equal(h.calls[2][1].shadow_cleanup,false);
  h.mode('portrait');assert.equal(nodes['#shadow-check'].disabled,true);
 }else if(name==='people'){
  nodes['#fusion-mode'].value='clean';nodes['#fusion-mode'].onchange();api.select(['0','1','2','3','4']);
  nodes['#people-check'].checked=true;nodes['#small-people-check'].checked=true;api.update();assert.equal(nodes['#small-people-check'].disabled,false);await api.compose(false);assert.equal(h.calls[0][1].remove_people,true);assert.equal(h.calls[0][1].small_people,true);
  assert.equal(nodes['#preserve-motion-check'].checked,false);
  nodes['#shadow-check'].checked=true;nodes['#preserve-motion-check'].checked=true;nodes['#preserve-motion-check'].onchange();
  assert.equal(nodes['#shadow-check'].checked,true);assert.equal(nodes['#shadow-check'].disabled,false);
  nodes['#clean-region-check'].checked=true;nodes['#clean-region-check'].onchange();api.render();h.images.at(-1).onload();blocked(/完整移动范围/);
  api.region([.2,.2,.7,.6]);ready();await api.compose(false);assert.deepEqual(Array.from(h.calls[1][1].clean_roi),[.2,.2,.7,.6]);assert.equal(h.calls[1][1].protect_roi,null);assert.equal(h.calls[1][1].preserve_motion,true);assert.equal(h.calls[1][1].shadow_cleanup,true);
  nodes['#protect-check'].checked=true;nodes['#protect-check'].onchange();assert.equal(nodes['#clean-region-check'].checked,false);
  nodes['#protect-check'].checked=false;nodes['#clean-region-check'].checked=true;nodes['#clean-region-check'].onchange();assert.equal(nodes['#protect-check'].checked,false);
  nodes['#fusion-mode'].value='smooth';nodes['#fusion-mode'].onchange();await api.compose(false);assert.equal(h.calls[2][1].remove_people,false);assert.equal(h.calls[2][1].small_people,false);assert.equal(h.calls[2][1].preserve_motion,false);assert.equal(nodes['#preserve-motion-check'].disabled,true);assert.equal(h.calls[2][1].clean_roi,null);assert.equal(nodes['#people-check'].disabled,true);
 }else if(name==='formats'){
  for(const ext of ['MP4','CR3','NEF']){h.reply.assets[1].name='other.'+ext;api.update();blocked(/JPEG.*ARW/);await assert.rejects(api.compose(false));}
  h.reply.assets[1].name='other.ARW';api.update();blocked(/ARW 请单独成组/);await assert.rejects(api.compose(false));
  for(const ext of ['jpg','JPEG','PNG','TIF','tiff','HEIC','heif','HIF']){h.reply.assets[1].name='other.'+ext;api.update();ready();}
  api.select(['0','missing']);blocked(/不在当前列表/);assert.equal(h.calls.length,0);
 }else if(name==='regions'){
  h.mode('portrait');api.render();blocked(/主图.*加载/);h.images[0].onerror();blocked(/未能加载/);
  api.render();h.images[1].onload();blocked(/框选.*替换/);
  api.region([.2,.2,.205,.5]);blocked(/太小/);api.region([.2,.2,.6,.6]);ready();
  h.mode('long');nodes['#protect-check'].checked=true;nodes['#protect-check'].onchange();ready();
  api.region(null);blocked(/框选.*保护/);
  nodes['#protect-check'].checked=false;nodes['#protect-check'].onchange();ready();
  await api.compose(false);assert.equal(h.calls.length,1);assert.equal(h.calls[0][1].roi,null);assert.equal(h.calls[0][1].protect_roi,null);
 }else if(name==='poll_and_busy'){
  api.select([]);await api.refresh();blocked(/至少 2/);
  api.select(['0','1']);h.reply.jobs=[{status:'running'}];await api.refresh();blocked(/已有处理任务/);
  h.reply.jobs=[];await api.refresh();ready();
  h.offline(true);await api.refresh();blocked(/服务连接/);await assert.rejects(api.compose(false));
  h.offline(false);await api.refresh();ready();
  h.reply.version='0.4.4';await api.refresh();blocked(/v0\.4\.4 与页面不一致，请重启/);
  h.reply.version='0.4.62';h.reply.imaging=false;await api.refresh();blocked(/依赖/);
  h.reply.imaging=true;await api.refresh();ready();
 }else if(name==='submit_race'){
  let finish;h.sendWith(()=>new Promise(resolve=>finish=resolve));
  const first=api.compose(false);blocked(/正在提交/);
  await api.refresh();blocked(/正在提交/);
  await assert.rejects(api.compose(true),/正在提交/);assert.equal(h.calls.length,1);
  finish();await first;ready();
  h.sendWith(async()=>{throw Error('request failed');});await assert.rejects(api.compose(false),/request failed/);ready();
 }else if(name==='group_rescue'){
  const {GroupRescuePlan}=require('../web/group_rescue.js'),plan=new GroupRescuePlan();h.context.PhotoDockGroupRescue={plan};
  h.mode('portrait');api.select(['0','1','2']);blocked(/恰好 2.*检测闭眼/);
  plan.setAnalysis(['0','1','2'],{people:[{person:0,box:[.1,.1,.1,.1],main_eyes_closed:true,frames:[0,2],recommended_frame:2,status:'replace'}]});
  api.update();ready();await api.compose(false);
  const params=h.calls[0][1];assert.equal(params.roi,null);assert.equal(params.replacements.length,1);assert.equal(params.replacements[0].source,2);
  // A different order invalidates the plan: indices would point at other photos.
  api.select(['0','2','1']);blocked(/恰好 2/);
  api.select(Array.from({length:11},(_,i)=>String(i)));plan.addManual(api.selected(),[.1,.1,.3,.3],1);api.update();blocked(/2–10/);
 }else throw Error('Unknown contract');
 console.log('Readiness contract passed: '+name);
}
run(process.argv[2]).catch(e=>{console.error(e);process.exitCode=1;});
