const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const globals=source.match(/^let state = .*$/m)[0];
// The real clear button now uses the shared selection mutation. Load both
// functions it calls; canvas/pointer cleanup remains the real studio code.
const selection=source.slice(source.indexOf('function studioSelectionBusy()'),source.indexOf('function studioSelectionAction('));
const studio=source.slice(source.indexOf('function renderCanvas()'),source.indexOf("$('#compose-btn').onclick"));
const clear=source.match(/^\$\('#clear-selection'\)\.onclick=.*$/m)[0];
const version=source.match(/state\.version!=='([^']+)'/)[1];

function element(){
 const classes=new Set(),attrs={};
 return {textContent:'',innerHTML:'',disabled:false,checked:false,value:'0',width:960,height:640,captures:0,
  classList:{add:s=>classes.add(s),remove:s=>classes.delete(s),toggle:(s,on)=>on?classes.add(s):classes.delete(s),contains:s=>classes.has(s)},
  setAttribute:(k,v)=>attrs[k]=v,getAttribute:k=>attrs[k],focus(){},setPointerCapture(){this.captures++;},
  getBoundingClientRect:()=>({left:0,top:0,width:960,height:640}),
  getContext(){return {drawImage:image=>{this.drawnSrc=image.src;},fillRect(){},strokeRect(){}};}};
}
function harness(){
 const nodes={},images=[],calls=[];
 for(const id of ['studio-count','selected-strip','canvas-empty','roi-canvas','center-roi','clear-selection','protect-check','fusion-mode','fusion-hint','preview-btn','compose-btn','export-format','align-check','feather-input','compose-feedback','preview-feedback','shadow-field','shadow-check','people-field','people-check','small-people-check','preserve-motion-check','clean-region-check'])nodes['#'+id]=element();
 nodes['#export-format'].value='png';nodes['#feather-input'].value='10';
 class ControlledImage{
  constructor(){this.width=960;this.height=640;images.push(this);}
  load(){this.onload();}
  fail(){if(this.onerror)this.onerror();}
 }
 const mode={value:'portrait'};
 const context={Image:ControlledImage,$:s=>s==='input[name="mode"]:checked'?mode:nodes[s],esc:s=>s,
  renderAssets(){},api:async(...args)=>calls.push(args),toast(){},refresh:async()=>{}};
 vm.createContext(context);
 vm.runInContext(globals+'\n'+selection+'\n'+studio+'\n'+clear+`\n globalThis.fixture={
  select(ids){state={version:${JSON.stringify(version)},imaging:true,jobs:[],assets:['A','B','S'].map(id=>({id,name:id+'.jpg',preview:true}))};serviceOnline=true;view='studio';selected=ids;roi=null;},
  render:renderCanvas,
  current(){return {selected:selected[0],ids:[...selected],src:canvasImage?.src||null,roi,dragStart,epoch:canvasLoadEpoch,loading:canvasLoadingId,error:canvasLoadError};},
  setROI(value){roi=value;},compose};`,context);
 return {nodes,images,calls,api:context.fixture};
}

async function run(name){
 const {nodes,images,calls,api}=harness(),canvas=nodes['#roi-canvas'],center=nodes['#center-roi'];
 if(name==='out_of_order'){
  api.select(['A','S']);api.render();const a=images[0];
  api.select(['B','S']);api.render();const b=images[1];
  b.load();a.load();
  assert.equal(api.current().selected,'B');
  assert.equal(api.current().src,'/preview/B','Late A must not replace the canvas for selected main B');
  assert.equal(canvas.drawnSrc,'/preview/B');assert.equal(center.disabled,false);
 }else if(name==='clear_callback'){
  api.select(['A','S']);api.render();const a=images[0];
  const epoch=api.current().epoch;
  nodes['#clear-selection'].onclick();a.load();a.fail();
  assert.equal(api.current().selected,undefined);
  assert.deepEqual(Array.from(api.current().ids),[]);
  assert.ok(api.current().epoch>epoch,'Real selection clear must invalidate the pending image epoch');
  assert.equal(api.current().loading,null);assert.equal(api.current().roi,null);assert.equal(api.current().dragStart,null);
  assert.equal(api.current().error,false,'The old error callback must not mark a cleared canvas as failed');
  assert.equal(api.current().src,null,'An old load callback must not restore a cleared main image');
  assert.ok(canvas.classList.contains('hidden'));assert.equal(center.disabled,true);
 }else if(name==='pending_controls'){
  api.select(['A','S']);api.render();images[0].load();
  api.select(['B','S']);api.render();
  assert.equal(api.current().src,null,'The previous canvas must be cleared while B is pending');
  assert.ok(canvas.classList.contains('hidden'));assert.equal(center.disabled,true);
  center.onclick();canvas.onpointerdown({clientX:100,clientY:100,pointerId:1});
  canvas.onpointermove({clientX:300,clientY:300});
  assert.equal(api.current().roi,null);assert.equal(canvas.captures,0);
  api.setROI([.3,.2,.7,.8]);canvas.onkeydown({key:'ArrowRight',preventDefault(){throw Error('Pending canvas intercepted keyboard');}});
  assert.deepEqual(Array.from(api.current().roi),[.3,.2,.7,.8]);
  await assert.rejects(api.compose(false),/主图.*加载/);assert.equal(calls.length,0);
  images[1].fail();assert.equal(api.current().src,null);assert.equal(center.disabled,true);
  assert.match(nodes['#canvas-empty'].textContent,/未能加载/);
  api.select(['B','S']);api.render();const newer=images[2];newer.load();images[1].fail();
  assert.equal(api.current().src,'/preview/B');assert.equal(center.disabled,false);
  center.onclick();assert.deepEqual(Array.from(api.current().roi),[.3,.2,.7,.8]);
  await api.compose(false);assert.equal(calls.length,1);
 }else throw Error('Unknown contract: '+name);
 console.log('Studio UI contract passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
