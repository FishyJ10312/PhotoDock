/* Real brush state and component events; generated geometry only. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {PhotoDockBrush,BrushDraft,LIMITS,pointOnImage,imageLayout}=require('../web/brush.js');
const html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
const ids=['a','b','c','d','e'].map(s=>s.repeat(32)),clone=x=>JSON.parse(JSON.stringify(x));
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-12,`${a} != ${b}`);
const stroke=(x=.2,y=.3,extra={})=>({mode:'add',radius:.02,points:[[x,y]],...extra});
function fixture(options={}){
 const nodes={},images=[],paints=[],changes=[],confirmed=[];
 const ctx={globalCompositeOperation:'source-over',beginPath(){},arc(...args){paints.push({kind:'arc',args,mode:this.globalCompositeOperation});},fill(){},moveTo(){},lineTo(){},stroke(){paints.push({kind:'line',width:this.lineWidth,mode:this.globalCompositeOperation});},clearRect(){paints.push({kind:'clear'});},drawImage(...args){paints.push({kind:'base',args});}};
 const doc={querySelector:s=>nodes[s],createElement:()=>new Element()};
 class Element{
  constructor(id){this.id=id;this.ownerDocument=doc;this.style={};this.value='';this.disabled=false;this.checked=false;this.hidden=false;this.textContent='';this.innerHTML='';this.listeners={};this.attrs={};this.children=[];this.clientWidth=600;this.clientHeight=400;this.scrollLeft=this.scrollTop=0;this.captured=new Set();this.classes=new Set();this.classList={toggle:(k,v)=>v?this.classes.add(k):this.classes.delete(k)};}
  addEventListener(k,fn){this.listeners[k]=fn;}
  setAttribute(k,v){this.attrs[k]=v;}
  focus(){doc.activeElement=this;}
  replaceChildren(...children){this.children=children;}
  showModal(){this.open=true;}
  close(){this.open=false;this.listeners.close?.();}
  getContext(){return ctx;}
  getBoundingClientRect(){
   if(this.id==='brush-canvas'){const width=parseFloat(nodes['#brush-stage'].style.width)||1,height=parseFloat(nodes['#brush-stage'].style.height)||1;return {left:12-Math.max(0,nodes['#brush-viewport'].scrollLeft),top:12-Math.max(0,nodes['#brush-viewport'].scrollTop),width,height};}
   return {left:0,top:0,width:this.clientWidth,height:this.clientHeight};
  }
  setPointerCapture(id){this.captured.add(id);}
  hasPointerCapture(id){return this.captured.has(id);}
  releasePointerCapture(id){this.captured.delete(id);this.onlostpointercapture?.({pointerId:id});}
 }
 for(const m of html.matchAll(/id="(brush-[^"]+)"/g))nodes['#'+m[1]]=new Element(m[1]);
 nodes['#brush-overlay'].checked=true;nodes['#brush-zoom'].value='fit';
 const createImage=()=>{const image={naturalWidth:2000,naturalHeight:1000,src:'',load(){this.loaded=true;this.onload?.();},fail(){this.onerror?.();}};images.push(image);return image;};
 const editor=new PhotoDockBrush(nodes['#brush-dialog'],{previewUrl:id=>'/brush-preview/'+id,createImage,onChange:()=>changes.push(editor?.draftKey()),onConfirm:value=>confirmed.push(value),...options});
 editor.setSelection(ids,ids.map((id,i)=>({id,name:i===1?'<img onerror=1>.JPG':'PHOTO_'+i+'.JPG'})));
 function event(u,v,extra={}){const r=editor.canvas.getBoundingClientRect();return {clientX:r.left+u*r.width,clientY:r.top+v*r.height,pointerId:7,button:0,target:editor.canvas,preventDefault(){this.prevented=true;},...extra};}
 function paint(u=.2,v=.3,end){editor.pointerDown(event(u,v));if(end)editor.pointerMove(event(...end));editor.pointerUp(event(...(end||[u,v])));}
 function loaded(){editor.open();images.at(-1).load();}
 function loadAll(){for(let i=0;i<images.length;i++)if(!images[i].loaded)images[i].load();}
 return {editor,nodes,images,paints,changes,confirmed,event,paint,loaded,loadAll,doc};
}
function draftContracts(){
 const d=new BrushDraft();d.setSelection(ids);d.setEnabled(true);d.add(ids[0],stroke());assert.equal(d.payload().confirmed,false);assert.equal(d.confirm(),true);const snapshot=d.payload();snapshot.frames[0].strokes[0].points[0][0]=.9;near(d.payload().frames[0].strokes[0].points[0][0],.2);
 d.add(ids[1],stroke(.7));assert.equal(d.confirmed,false);d.confirm();d.setSelection([ids[0],ids[2],ids[1],ids[3],ids[4]]);assert.equal(d.confirmed,false);assert.equal(d.payload().frames.length,2);assert.deepEqual(d.payload().selection_ids,[ids[0],ids[2],ids[1],ids[3],ids[4]]);
 d.confirm();d.setSelection([ids[0],ids[2],ids[3],ids[4]]);assert.equal(d.payload().frames.length,1);assert.equal(d.payload().frames[0].id,ids[0]);d.setSelection([ids[2],ids[0],ids[3],ids[4]]);assert.equal(d.payload(),null,'Changing main must discard old mask intent');
 d.add(ids[2],stroke());d.add(ids[2],stroke(.3,.4,{mode:'erase'}));assert.equal(d.strokes(ids[2]).length,2);d.undo(ids[2]);assert.equal(d.strokes(ids[2]).length,1);d.redo(ids[2]);assert.equal(d.strokes(ids[2]).length,2);d.clear(ids[2]);assert.equal(d.payload(),null);d.undo(ids[2]);assert.equal(d.strokes(ids[2]).length,2);
 d.confirm();const before=JSON.stringify(d.payload());d.locked=true;assert.equal(d.add(ids[2],stroke()),false);assert.equal(d.clearAll(),false);assert.equal(d.setSelection([ids[0]]),false);assert.equal(d.setEnabled(false),false);assert.equal(JSON.stringify(d.payload()),before);d.locked=false;d.setEnabled(false);assert.equal(d.payload(),null);d.setEnabled(true);assert.equal(d.confirmed,false);
 for(const bad of [stroke(.2,.2,{radius:0}),stroke(.2,.2,{radius:NaN}),stroke(.2,.2,{radius:.251}),stroke(.2,.2,{mode:'protect'}),stroke(.2,.2,{points:[[false,.3]]}),stroke(.2,.2,{points:[[.2,Infinity]]}),stroke(.2,.2,{points:[[-.1,.2]]}),stroke(.2,.2,{points:[]}),stroke(.2,.2,{points:Array.from({length:2001},()=>[.2,.2])})])assert.throws(()=>d.add(ids[2],bad));
 const capped=new BrushDraft();capped.setSelection(ids);capped.setEnabled(true);for(let i=0;i<400;i++)capped.add(ids[0],stroke());assert.throws(()=>capped.add(ids[0],stroke()),/上限/);assert.equal(capped.totals().strokes,400);capped.clearAll();for(let i=0;i<6;i++)capped.add(ids[0],stroke(.2,.2,{points:Array.from({length:2000},()=>[.2,.2])}));assert.throws(()=>capped.add(ids[1],stroke()),/上限/);assert.equal(capped.totals().points,12000);
}
function componentContracts(){
 const h=fixture(),e=h.editor,n=h.nodes;assert.equal(e.enabled,false);assert.equal(e.payload(),null);assert.equal(h.images.length,0,'Initialization must not load photos');h.loaded();assert.equal(e.enabled,true);assert.equal(h.images[0].src,'/brush-preview/'+ids[0]);assert.match(e.problem(),/涂选/);assert.equal(n['#brush-confirm'].disabled,true);assert.ok(!n['#brush-frame'].innerHTML.includes('<img onerror'));
 h.paint(.1,.2,[.8,.6]);const s=e.payload().frames[0].strokes[0];near(s.points[0][0],.1);near(s.points[0][1],.2);near(s.points.at(-1)[0],.8);near(s.radius,.02);assert.equal(e.payload().confirmed,false);assert.match(e.problem(),/确认/);
 const firstArc=h.paints.find(p=>p.kind==='arc');near(firstArc.args[2],20);assert.ok(h.paints.some(p=>p.kind==='line'&&p.width===40));
 e.setZoom('400');assert.equal(parseFloat(e.stage.style.width),8000);h.paint(.25,.75);near(e.payload().frames[0].strokes[1].points[0][0],.25);near(e.payload().frames[0].strokes[1].points[0][1],.75);assert.equal(h.paints.filter(p=>p.kind==='arc').at(-1).args[2],20,'Zoom must not resize the normalized footprint');
 e.tool='erase';h.paint(.3,.4);assert.equal(e.payload().frames[0].strokes.at(-1).mode,'erase');assert.equal(h.paints.filter(p=>p.kind==='arc').at(-1).mode,'destination-out');n['#brush-undo'].onclick();assert.equal(e.payload().frames[0].strokes.length,2);n['#brush-redo'].onclick();assert.equal(e.payload().frames[0].strokes.length,3);
 assert.equal(e.confirm(),true);assert.equal(h.confirmed.length,1);assert.equal(h.confirmed[0].confirmed,true);assert.equal(e.problem(),'');assert.equal(e.image,null,'Closed editor releases current image');assert.equal(e.canvas.width,1,'Closed editor releases mask bitmap');h.confirmed[0].frames[0].strokes[0].points[0][0]=.9;near(e.payload().frames[0].strokes[0].points[0][0],.1);
 h.loaded();e.tool='add';e.pointerDown(h.event(.4,.4));assert.match(e.problem(),/结束/);e.pointerCancel(h.event(.4,.4));assert.equal(e.payload().confirmed,true,'Cancelled stroke must not alter confirmed intent');h.paint(.4,.4);assert.equal(e.payload().confirmed,false);
 e.chooseFrame(ids[1]);h.images.at(-1).load();h.paint(.7,.3);assert.equal(e.payload().frames.length,2);assert.equal(e.payload().frames[1].id,ids[1]);assert.equal(e.payload().frames[0].strokes.length,4,'Switching source must not move old strokes');
 const changeCount=h.changes.length;e.setLocked(false);e.setSelection(ids,[]);assert.equal(h.changes.length,changeCount,'Identical selection/lock updates may not recurse into app');
 e.setLocked(true);const payload=clone(e.payload());h.paint(.9,.9);n['#brush-undo'].onclick();assert.deepEqual(e.payload(),payload);e.setLocked(false);
 e.tool='pan';const left=e.viewport.scrollLeft;e.pointerDown(h.event(.2,.2));e.pointerMove(h.event(.1,.2));e.pointerUp(h.event(.1,.2));assert.ok(e.viewport.scrollLeft>left);assert.deepEqual(e.payload(),payload,'Pan must not create strokes');
 e.tool='add';e.pointerDown(h.event(.2,.2));e.setSelection([ids[0],ids[2],ids[3],ids[4]],[]);assert.equal(e.active,null);assert.ok(!e.payload().frames.some(f=>f.id===ids[1]));assert.equal(e.payload().confirmed,false);
}
function loadingAndGeometry(){
 const quick=fixture();quick.loaded();quick.editor.pointerDown(quick.event(.1,.2));quick.editor.pointerUp(quick.event(.6,.7));const last=quick.editor.payload().frames[0].strokes[0].points.at(-1);near(last[0],.6);near(last[1],.7);quick.editor.close();
 const h=fixture(),e=h.editor; e.open();const old=h.images[0],lateLoad=old.onload,lateError=old.onerror;e.chooseFrame(ids[1]);const current=h.images.at(-1);lateLoad();lateError();assert.equal(e.image,null);current.load();assert.equal(e.image,current);assert.equal(e.frameId,ids[1]);assert.equal(e.error,'');e.close();current.onload?.();assert.equal(e.image,null);
 e.open();const failed=h.images.at(-1);failed.fail();assert.match(e.error,/未能加载/);assert.equal(h.nodes['#brush-confirm'].disabled,true);e.chooseFrame(ids[0]);h.images.at(-1).load();assert.equal(e.error,'');
 const rect={left:50,top:80,width:800,height:400};assert.deepEqual(pointOnImage({clientX:250,clientY:180},rect),[.25,.25]);assert.deepEqual(pointOnImage({clientX:-1,clientY:900},rect),[0,1]);assert.equal(pointOnImage({clientX:1,clientY:1},{width:0,height:1}),null);
 assert.deepEqual(imageLayout(4000,2000,1000,600,'fit'),{scale:.25,width:1000,height:500});assert.deepEqual(imageLayout(4000,2000,1000,600,'100'),{scale:1,width:4000,height:2000});assert.throws(()=>imageLayout(0,2000,1,1,'fit'));assert.throws(()=>imageLayout(20,20,1,1,'500'));
 assert.match(html,/src="\/brush\.js"/);assert.ok(html.indexOf('/brush.js')<html.indexOf('/app.js'));assert.match(html,/href="\/brush\.css"/);assert.match(html,/编辑预览最长边 4000px/);assert.match(html,/主图涂一次后可自动追踪到其他帧/);assert.match(html,/确认选区并预览移除/);assert.match(html,/id="brush-canvas"[^>]*tabindex="0"/);assert.ok(!/<select[^>]*id="brush-(frame|zoom)"/.test(html),'Source and zoom use filmstrip and segmented buttons, not native dropdowns');
}
if(require.main===module){const selected=process.argv[2]||'all';if(selected==='draft'||selected==='all')draftContracts();if(selected==='component'||selected==='all')componentContracts();if(selected==='loading'||selected==='all')loadingAndGeometry();console.log('Brush editor contracts passed: '+selected);}
module.exports={fixture,ids,stroke,clone,near};
