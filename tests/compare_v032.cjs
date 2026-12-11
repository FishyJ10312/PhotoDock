const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../web/app.js'),'utf8');
const controller=source.split('/* PhotoDock comparison controller begin */')[1].split('/* PhotoDock comparison controller end */')[0];
const context={module:{exports:{}}};vm.runInNewContext(controller,context);
const {layout,ComparisonViewer,reviewMessage}=context.module.exports;
const manualReview=reviewMessage({remove_brush:{version:1},preserve_motion:true});
assert.match(manualReview,/逐帧手工涂选，未自动追踪/);assert.match(manualReview,/流水保留实际可见时段/);
const trackedReview=reviewMessage({remove_brush:{version:1,tracking:{id:'a'.repeat(32),seed_sha256:'b'.repeat(64)}},preserve_motion:true});
const rescueReview=reviewMessage({replacements:[{},{}],fusion_report:{replacements:[{person:0,review:[]},{person:2,review:['seam','global_alignment_failed']}]}});
assert.match(rescueReview,/替换 2 处/);assert.match(rescueReview,/第 3 人：接缝与周围差异较大、整张对齐失败/);assert.doesNotMatch(rescueReview,/第 1 人/);
assert.match(reviewMessage({replacements:[{}],fusion_report:{replacements:[{review:[]}]}}),/发际、领口/);
const exposureReview=reviewMessage({fusion:'smooth',match_exposure:true,fusion_report:{exposure_match:{frames_adjusted:7,frames_excluded:[9],frames_left_unchanged:[4]}},alignment:[{},{},{},{},{exposure_match:{applied:false}},{},{},{},{},{exposure_match:{applied:false,excluded:true,ev:3.42}}]});
assert.match(exposureReview,/第 10 张.*\+3\.4 EV.*暗 2 EV 以内、亮 1 EV 以内.*未参与合成.*亮度居中的主图/);assert.match(exposureReview,/第 5 张.*未做曝光匹配/);
assert.equal(reviewMessage({fusion:'smooth',match_exposure:true,fusion_report:{exposure_match:{frames_adjusted:3,frames_excluded:[],frames_left_unchanged:[]}}}),'');
assert.match(trackedReview,/已追踪到其他来源照片/);assert.match(trackedReview,/仍可能漏选或误选/);assert.doesNotMatch(trackedReview,/未自动追踪/);assert.match(trackedReview,/背景始终被遮住时会保留原采样/);

// Both orientations must include all four corners at fit and retain export pixels at 100%.
for(const [w,h] of [[1800,900],[900,1800]]){
 const fit=layout(w,h,800,600,'fit');
 assert.ok(fit.width<=800&&fit.height<=600);
 assert.equal(fit.width/fit.height,w/h);
 const native=layout(w,h,800,600,'100');
 assert.equal(native.width,w);assert.equal(native.height,h);assert.equal(native.scale,1);
}
assert.throws(()=>layout(0,900,800,600,'fit'),/尺寸/);

function element(){
 const attrs={},classes=new Set();
 return {style:{setProperty(k,v){this[k]=v;}},textContent:'',disabled:false,clientWidth:832,clientHeight:632,scrollLeft:0,scrollTop:0,
  naturalWidth:1800,naturalHeight:900,src:'',isConnected:true,
  classList:{add:s=>classes.add(s),remove:s=>classes.delete(s),toggle:(s,on)=>on?classes.add(s):classes.delete(s),contains:s=>classes.has(s)},
  setAttribute:(k,v)=>attrs[k]=v,getAttribute:k=>attrs[k],removeAttribute(k){if(k==='src')this.src='';delete attrs[k];},
  decode:()=>Promise.resolve(),focus(){this.focused=true;}};
}
async function run(){
 const nodes={},events={};
 for(const id of ['viewport','surface','result','reference','status','note','title','show-reference','show-result','fit','zoom','close','range','value','info'])nodes['#compare-'+id]=element();
 const focus=element();
 const root={open:false,ownerDocument:{activeElement:focus},querySelector:s=>nodes[s],
  addEventListener:(n,fn)=>events[n]=fn,showModal(){this.open=true;},close(){this.open=false;events.close();}};
 const viewer=new ComparisonViewer(root);
 await viewer.open({id:'a'.repeat(32),can_compare:true,reference_fullres:true});
 // The main photo is its own file, not a second query string on the display image.
 assert.equal(nodes['#compare-reference'].src,'/export/'+'a'.repeat(32)+'?file=reference');
 assert.equal(viewer.width,1800);assert.equal(nodes['#compare-surface'].style.width,'800px');
 context.fetch=async()=>({ok:true,json:async()=>({width:1800,height:900,ids:['a','b','c','d','e'],fusion:'clean',shadow_cleanup:true,fusion_report:{rejected_fraction:.2,fallback_pixels:1280}})});
 await viewer.readRecipe('a',viewer.epoch);
 assert.match(nodes['#compare-info'].textContent,/暗部残影优先（可能保留更多噪点）/);
 assert.match(nodes['#compare-info'].textContent,/1280 个像素缺少一致采样，保留主图，请检查残影/);
 context.fetch=async()=>({ok:true,json:async()=>({width:1800,height:900,ids:['a','b'],fusion:'smooth'})});
 await viewer.readRecipe('a',viewer.epoch);
 assert.doesNotMatch(nodes['#compare-info'].textContent,/缺少一致采样|暗部残影优先/);
 viewer.zoom('100');nodes['#compare-viewport'].scrollLeft=640;nodes['#compare-viewport'].scrollTop=110;
 viewer.show('reference');
 assert.equal(viewer.mode,'100');assert.equal(nodes['#compare-viewport'].scrollLeft,640);assert.equal(nodes['#compare-viewport'].scrollTop,110);
 assert.equal(nodes['#compare-reference'].classList.contains('hidden'),false);
 // A refreshed job object with the same identity must preserve the comparison and pan.
 await viewer.open({id:'a'.repeat(32),can_compare:true,reference_fullres:true,progress:1});
 assert.equal(viewer.side,'reference');assert.equal(viewer.mode,'100');assert.equal(nodes['#compare-viewport'].scrollLeft,640);
 let prevented=false;events.keydown({key:'ArrowRight',preventDefault:()=>prevented=true});
 assert.ok(prevented);assert.equal(viewer.side,'result');assert.equal(nodes['#compare-viewport'].scrollLeft,640);
 viewer.show('split');viewer.split=50;viewer.range.value='50';viewer.range.oninput();
 prevented=false;events.keydown({key:'ArrowLeft',target:viewer.range,preventDefault:()=>prevented=true});
 assert.equal(prevented,false,'Range ArrowLeft must retain the browser default action');
 assert.equal(viewer.split,50,'The dialog shortcut must not jump a focused slider to zero');
 // Emulate the unprevented native one-step change and the resulting input event.
 viewer.range.value='49';viewer.range.oninput();assert.equal(viewer.split,49);assert.equal(viewer.side,'split');
 prevented=false;events.keydown({key:'ArrowLeft',target:viewer.viewport,preventDefault:()=>prevented=true});
 assert.ok(prevented);assert.equal(viewer.side,'reference');assert.equal(viewer.split,0);
 events.keydown({key:'f',preventDefault(){}});assert.equal(viewer.mode,'fit');assert.equal(nodes['#compare-viewport'].scrollLeft,0);
 root.close();assert.equal(nodes['#compare-result'].src,'');assert.equal(nodes['#compare-reference'].src,'');assert.ok(focus.focused);
 const disconnected=element(),replacement=element(),historyEntry=element();
 disconnected.setAttribute('data-compare','f'.repeat(32));disconnected.closest=()=>({id:'jobs'});
 replacement.setAttribute('data-compare','f'.repeat(32));
 root.ownerDocument.activeElement=disconnected;
 root.ownerDocument.querySelector=s=>s==='#jobs'?{querySelectorAll:()=>[replacement]}:s==='#job-history-open'?historyEntry:null;
 await viewer.open({id:'f'.repeat(32),can_compare:true,reference_fullres:true});
 disconnected.isConnected=false;root.close();assert.ok(replacement.focused,'Refresh must restore focus to the same job in the new list');
 root.ownerDocument.querySelector=s=>s==='#jobs'?{querySelectorAll:()=>[]}:s==='#job-history-open'?historyEntry:null;
 await viewer.open({id:'e'.repeat(32),can_compare:true,reference_fullres:true});root.close();
 assert.ok(historyEntry.focused,'An absent job must fall back to the stable history entry');
 await viewer.open({id:'b'.repeat(32),can_compare:true,reference_fullres:false});assert.match(nodes['#compare-note'].textContent,/低分辨率/);assert.equal(viewer.split,50);
 root.close();nodes['#compare-reference'].naturalWidth=1400;
 await viewer.open({id:'c'.repeat(32),can_compare:true,reference_fullres:true});assert.match(nodes['#compare-status'].textContent,/尺寸不一致/);
 assert.ok(nodes['#compare-surface'].classList.contains('hidden'));
 root.close();
 console.log('Comparison contracts passed: landscape/portrait fit, export 100%, shared pan, keyboard, focused slider 50-to-49, viewport left-to-reference, refresh, release, legacy, mismatch');
}
run().catch(e=>{console.error(e);process.exitCode=1;});
