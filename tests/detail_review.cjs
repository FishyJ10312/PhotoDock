'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const context={module:{exports:{}},fetch:async()=>({ok:true,json:async()=>({width:4000,height:3000,ids:['a','b','c','d','e'],fusion:'clean',fusion_report:{fallback_pixels:0,rejected_fraction:.02}})})};
vm.runInNewContext(source.split('/* PhotoDock comparison controller begin */')[1].split('/* PhotoDock comparison controller end */')[0],context);
const {inspectionGrid,reviewMessage,ComparisonViewer}=context.module.exports;

// Require complete geometric coverage, including thin final strips and portraits.
for(const [w,h,aw,ah] of [[4000,3000,800,430],[3000,4000,330,180],[1400,933,1399,932],[10,5,800,600],[4000,3008,967.5,317.25]]){
 const points=inspectionGrid(w,h,aw,ah);
 assert.ok(points.length>0);
 const intervals=(axis,visible,end)=>{
  let covered=0;
  for(const start of [...new Set(points.map(p=>p[axis]))].sort((a,b)=>a-b)){
   assert.ok(start<=covered+1e-8,'No uncovered gaps');assert.ok(start>=0&&start<=Math.max(0,end-visible));covered=Math.max(covered,start+visible);
  }
  assert.ok(covered>=end-1e-8,'Final edge must be covered');
 };
 intervals('x',aw,w);intervals('y',ah,h);
}
assert.throws(()=>inspectionGrid(4000,3000,0,180),/尺寸/);
assert.match(reviewMessage({fusion:'clean',fusion_report:{fallback_pixels:0,rejected_fraction:0}}),/比例低也可能有残影/,'Zero fallback is not proof of a clean scene');
assert.match(reviewMessage({fusion:'clean',shadow_cleanup:true}),/多数帧/);
assert.equal(reviewMessage({fusion:'smooth'}),'','Do not label desired water trails as failure');

function fixture(){
 const nodes={},events={},scroll={};
 for(const id of ['viewport','surface','result','reference','status','note','title','show-reference','show-result','fit','zoom','close','range','value','info','review','inspect-start','inspect-previous','inspect-next','inspect-status']){
  const attrs={},classes=new Set();
  nodes[id.startsWith('inspect-')?'#'+id:'#compare-'+id]={textContent:'',hidden:false,disabled:false,style:{setProperty(k,v){this[k]=v;}},
   clientWidth:832,clientHeight:632,scrollLeft:0,scrollTop:0,naturalWidth:4000,naturalHeight:3000,
   addEventListener:(event,fn)=>scroll[event]=fn,decode:()=>Promise.resolve(),focus(){},
   setAttribute:(k,v)=>attrs[k]=v,getAttribute:k=>attrs[k],removeAttribute(k){delete this[k];},
   classList:{add:s=>classes.add(s),remove:s=>classes.delete(s),toggle:(s,on)=>on?classes.add(s):classes.delete(s)}};
 }
 const root={open:false,ownerDocument:{activeElement:null},querySelector:s=>nodes[s],addEventListener:(name,fn)=>events[name]=fn,
  showModal(){this.open=true;},close(){this.open=false;events.close();}};
 return {nodes,root,scroll};
}
async function run(){
 const {nodes,root,scroll}=fixture(),v=new ComparisonViewer(root);
 await v.open({id:'a'.repeat(32),can_compare:true,reference_fullres:true});
 await v.readRecipe('a',v.epoch);
 assert.equal(nodes['#compare-review'].hidden,false);assert.match(nodes['#compare-review'].textContent,/请检查残影/);
 nodes['#inspect-start'].onclick();assert.equal(v.mode,'100');assert.equal(v.side,'result');
 assert.equal(v.inspection.index,0);assert.equal(nodes['#inspect-previous'].disabled,true);
 const total=v.inspection.points.length;
 for(let i=1;i<total;i++){
  nodes['#inspect-next'].onclick();const p=v.inspection.points[i];
  assert.equal(nodes['#compare-viewport'].scrollLeft,p.x);assert.equal(nodes['#compare-viewport'].scrollTop,p.y);
  v.show('reference');assert.equal(v.inspection.index,i);assert.equal(nodes['#compare-viewport'].scrollLeft,p.x);
  v.show('result');scroll.scroll();assert.notEqual(v.inspection,null,'Programmatic scrolling must not cancel inspection');
 }
 assert.equal(nodes['#inspect-next'].disabled,true);assert.match(nodes['#inspect-status'].textContent,/效果请自行判断/);
 assert.doesNotMatch(nodes['#inspect-status'].textContent,/质量合格|无残影|验收通过/);
 nodes['#inspect-previous'].onclick();assert.equal(v.inspection.index,total-2);
 await v.open({id:'a'.repeat(32),can_compare:true,reference_fullres:true});assert.equal(v.inspection.index,total-2,'Refresh preserves position');
 nodes['#compare-viewport'].scrollLeft+=25;scroll.scroll();assert.equal(v.inspection,null);assert.match(nodes['#inspect-status'].textContent,/自由移动/);
 nodes['#inspect-start'].onclick();nodes['#compare-viewport'].clientWidth=500;v.resize();assert.equal(v.inspection,null);assert.match(nodes['#inspect-status'].textContent,/窗口大小/);
 nodes['#inspect-start'].onclick();v.zoom('fit');assert.equal(v.inspection,null);
 const epoch=v.epoch;let reply;context.fetch=()=>new Promise(resolve=>reply=resolve);
 const pending=v.readRecipe('a',epoch);root.close();
 reply({ok:true,json:async()=>({width:4000,height:3000,ids:['a'],fusion:'clean'})});await pending;
 assert.equal(nodes['#compare-review'].hidden,true,'Late response must not restore a closed warning');assert.equal(nodes['#inspect-start'].disabled,true);
 context.fetch=async()=>({ok:true,json:async()=>({width:4000,height:3000,ids:['a','b'],fusion:'smooth'})});
 await v.open({id:'b'.repeat(32),can_compare:false,reference_fullres:false});await v.readRecipe('b',v.epoch);
 assert.equal(nodes['#compare-review'].hidden,true);nodes['#inspect-start'].onclick();assert.equal(v.side,'result');
 assert.equal(nodes['#compare-show-reference'].disabled,true,'Missing old reference cannot become enabled');root.close();
 const start=performance.now();let maxRegions=0;
 for(let i=0;i<1000;i++)maxRegions=Math.max(maxRegions,inspectionGrid(4000,3000,330,180).length);
 console.log(JSON.stringify({contracts:'coverage, zero-fallback warning, mode separation, full navigation, shared pan, refresh, resize, manual scroll, late response and legacy',gridBuilds:1000,maxRegions,milliseconds:performance.now()-start}));
}
run().catch(error=>{console.error(error);process.exitCode=1;});
