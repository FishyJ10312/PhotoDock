/* Source-bound brush intent, immutable tracking bases, and per-frame corrections. */
(function(global){
 'use strict';
 const LIMITS=Object.freeze({strokes:400,points:12000,pointsPerStroke:2000,minRadius:.0005,maxRadius:.25});
 const copy=value=>JSON.parse(JSON.stringify(value));
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const same=(a,b)=>a.length===b.length&&a.every((id,i)=>id===b[i]);
 function pointOnImage(event,rect){
  if(!(rect.width>0&&rect.height>0))return null;
  return [Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))];
 }
 function imageLayout(width,height,availableWidth,availableHeight,mode){
  if(![width,height,availableWidth,availableHeight].every(n=>Number.isFinite(n)&&n>0))throw Error('编辑图像尺寸无效');
  const scale=mode==='fit'?Math.min(1,availableWidth/width,availableHeight/height):Number(mode)/100;
  if(!Number.isFinite(scale)||scale<=0||scale>4)throw Error('缩放比例无效');
  return {scale,width:width*scale,height:height*scale};
 }
 class BrushDraft{
  constructor(){this.ids=[];this.frames=new Map();this.enabled=false;this.locked=false;this.revision=0;this.confirmedRevision=-1;this.tracking=null;this.seedSnapshot=null;this.reviewed=new Set();}
  invalidate(){this.revision++;this.confirmedRevision=-1;}
  setSelection(ids){
   ids=[...ids];if(same(ids,this.ids))return false;if(this.locked)return false;
   if(this.tracking){const seed=this.seedSnapshot;this.tracking=null;this.seedSnapshot=null;this.frames.clear();this.reviewed.clear();if(this.ids[0]===ids[0]&&seed)this.restoreSeed(seed);}
   if(this.ids[0]!==ids[0])this.frames.clear();
   else for(const id of this.frames.keys())if(!ids.includes(id))this.frames.delete(id);
   this.ids=ids;this.invalidate();return true;
  }
  setEnabled(value){value=!!value;if(value===this.enabled||this.locked)return false;this.enabled=value;this.invalidate();return true;}
  entry(id){if(!this.ids.includes(id))throw Error('这张照片已不在选片中');if(!this.frames.has(id))this.frames.set(id,{events:[],cursor:0});return this.frames.get(id);}
  strokes(id){const e=this.frames.get(id);if(!e)return [];let result=[];for(const event of e.events.slice(0,e.cursor)){if(event.clear)result=[];else result.push(event.stroke);}return result;}
  totals(includeHistory=false){let strokes=0,points=0;for(const id of this.ids){const e=this.frames.get(id);const values=includeHistory?(e?.events||[]).filter(v=>v.stroke).map(v=>v.stroke):this.strokes(id);for(const s of values){strokes++;points+=s.points.length;}}return {strokes,points};}
  add(id,stroke){
   if(this.locked||!this.enabled)return false;
   if(!stroke||!['add','erase'].includes(stroke.mode)||!Number.isFinite(stroke.radius)||stroke.radius<LIMITS.minRadius||stroke.radius>LIMITS.maxRadius||!Array.isArray(stroke.points)||!stroke.points.length||stroke.points.length>LIMITS.pointsPerStroke||stroke.points.some(p=>!Array.isArray(p)||p.length!==2||p.some(n=>!Number.isFinite(n)||n<0||n>1)))throw Error('画笔笔划无效，请重新涂选');
   const entry=this.entry(id),future=entry.events.slice(entry.cursor);const total=this.totals(true);
   const dropped=future.filter(e=>e.stroke);const strokes=total.strokes-dropped.length+1,points=total.points-dropped.reduce((n,e)=>n+e.stroke.points.length,0)+stroke.points.length;
   if(strokes>LIMITS.strokes||points>LIMITS.points)throw Error('画笔记录已达上限，请清除不需要的笔划或分组处理');
   entry.events=entry.events.slice(0,entry.cursor);entry.events.push({stroke:copy(stroke)});entry.cursor++;this.invalidate();return true;
  }
  undo(id){if(this.locked||!this.enabled)return false;const e=this.frames.get(id);if(!e?.cursor)return false;e.cursor--;this.invalidate();return true;}
  redo(id){if(this.locked||!this.enabled)return false;const e=this.frames.get(id);if(!e||e.cursor>=e.events.length)return false;e.cursor++;this.invalidate();return true;}
  clear(id){if(this.locked||!this.enabled||!this.strokes(id).length)return false;const e=this.entry(id);e.events=e.events.slice(0,e.cursor);e.events.push({clear:true});e.cursor++;this.invalidate();return true;}
  clearAll(){if(this.locked||!this.enabled||(!this.frames.size&&!this.tracking))return false;this.frames.clear();this.tracking=null;this.seedSnapshot=null;this.reviewed.clear();this.invalidate();return true;}
  restoreSeed(seed){for(const frame of seed.frames||[]){if(frame.id!==this.ids[0])continue;this.frames.set(frame.id,{events:frame.strokes.map(stroke=>({stroke:copy(stroke)})),cursor:frame.strokes.length});}}
  seedPayload(){if(this.tracking||!this.strokes(this.ids[0]).some(s=>s.mode==='add'))return null;return copy({version:1,confirmed:true,reference_id:this.ids[0],selection_ids:[...this.ids],frames:[{id:this.ids[0],strokes:this.strokes(this.ids[0])}]});}
  acceptTracking(record,seed){
   if(this.locked||!this.enabled||record?.status!=='done'||!same(record.selection_ids||[],this.ids)||record.reference_id!==this.ids[0]||!record.id||!record.seed_sha256||!Array.isArray(record.frames)||record.frames.length!==this.ids.length||record.frames.some((f,i)=>f.id!==this.ids[i]))return false;
   if(JSON.stringify(this.seedPayload())!==JSON.stringify(seed))return false;
   this.tracking=copy(record);this.seedSnapshot=copy(seed);this.frames.clear();this.reviewed.clear();this.reviewed.add(this.ids[0]);this.invalidate();return true;
  }
  resetTracking(){if(this.locked||!this.tracking)return false;const seed=this.seedSnapshot;this.frames.clear();this.tracking=null;this.seedSnapshot=null;this.reviewed.clear();if(seed)this.restoreSeed(seed);this.invalidate();return true;}
  markReviewed(id){if(this.tracking&&this.ids.includes(id)){this.reviewed.add(id);return true;}return false;}
  hasMarks(){return !!this.tracking?.frames.some(f=>f.selected_pixels>0)||this.ids.some(id=>this.strokes(id).some(s=>s.mode==='add'));}
  confirm(){if(this.locked||!this.enabled||!this.hasMarks())return false;this.confirmedRevision=this.revision;return true;}
  get confirmed(){return this.enabled&&this.confirmedRevision===this.revision&&this.hasMarks();}
  payload(){
   if(!this.enabled||!this.hasMarks())return null;
   return copy({version:1,confirmed:this.confirmed,reference_id:this.ids[0],selection_ids:[...this.ids],frames:this.ids.map(id=>({id,strokes:this.strokes(id)})).filter(e=>e.strokes.length),...(this.tracking?{tracking:{id:this.tracking.id,seed_sha256:this.tracking.seed_sha256}}:{})});
  }
 }
 class PhotoDockBrush{
  constructor(root,options={}){
   this.document=root.ownerDocument||root;this.root=root.id==='brush-dialog'?root:this.document.querySelector('#brush-dialog');
   if(!this.root)throw Error('画笔界面尚未加载');this.options=options;this.draft=new BrushDraft();this.assets=[];this.frameId=null;this.image=null;this.pendingImage=null;this.pendingMasks=[];this.baseImage=null;this.epoch=0;this.tool='add';this.space=false;this.active=null;this.pan=null;this.loading=false;this.error='';this.radius=.02;this.zoom='fit';this.visibleMask=true;this.trackEpoch=0;this.trackRequest=null;this.trackStatus=null;this.trackTimer=null;this.resetAction=null;
   const node=id=>this.document.querySelector('#brush-'+id);this.nodes={};for(const id of ['open','disable','summary','close','frame','frames','frame-name','frame-position','frame-status','previous','next','add','erase','pan','size','size-label','overlay','undo','redo','clear','clear-all','zoom','zoom-fit','zoom-100','zoom-200','zoom-400','viewport','stage','image-slot','uncertainty','canvas','cursor','empty','status','confirm','track','track-cancel','track-description','track-progress','track-progress-fill','track-progress-label','review','reset-track','reset-panel','reset-message','reset-yes','reset-no','step-seed','step-track','step-review'])this.nodes[id]=node(id);
   this.canvas=this.nodes.canvas;this.viewport=this.nodes.viewport;this.stage=this.nodes.stage;this.ctx=this.canvas.getContext('2d');
   this.nodes.open.onclick=()=>this.open();this.nodes.disable.onclick=()=>{if(this.draft.locked)return;this.setEnabled(false);this.close();};this.nodes.close.onclick=()=>this.close();
   this.nodes.frame.onchange=()=>this.chooseFrame(this.nodes.frame.value);
   this.nodes.frames.onclick=event=>{const button=event.target.closest?.('[data-brush-frame]');if(button){this.chooseFrame(button.getAttribute('data-brush-frame'));this.focusFrame();}};
   this.nodes.frames.onkeydown=event=>this.frameKey(event);
   this.nodes.previous.onclick=()=>this.adjacentFrame(-1);this.nodes.next.onclick=()=>this.adjacentFrame(1);
   for(const tool of ['add','erase','pan'])this.nodes[tool].onclick=()=>{if(tool==='pan'||!this.draft.locked){this.cancelActive();this.tool=tool;this.renderControls();}};
   this.nodes.size.oninput=()=>{if(this.draft.locked)return;this.radius=Math.max(LIMITS.minRadius,Math.min(LIMITS.maxRadius,Number(this.nodes.size.value)/1000));this.renderControls();};
   this.nodes.overlay.onchange=()=>{this.visibleMask=this.nodes.overlay.checked;this.drawMask();this.renderControls();};
   this.nodes.undo.onclick=()=>this.edit(()=>this.draft.undo(this.frameId));this.nodes.redo.onclick=()=>this.edit(()=>this.draft.redo(this.frameId));this.nodes.clear.onclick=()=>this.edit(()=>this.draft.clear(this.frameId));this.nodes['clear-all'].onclick=()=>this.requestReset('clear');
   this.nodes.zoom.onchange=()=>this.setZoom(this.nodes.zoom.value);
   for(const mode of ['fit','100','200','400'])this.nodes['zoom-'+mode].onclick=()=>this.setZoom(mode);
   this.nodes.track.onclick=()=>this.track();this.nodes['track-cancel'].onclick=()=>this.cancelTracking(true);this.nodes['reset-track'].onclick=()=>this.requestReset('tracking');
   this.nodes.review.onclick=()=>{this.draft.markReviewed(this.frameId);this.renderFrames();this.renderControls();};
   this.nodes['reset-no'].onclick=()=>this.dismissReset();this.nodes['reset-yes'].onclick=()=>this.commitReset();
   this.nodes.confirm.onclick=()=>this.confirm();this.viewport.onpointerdown=e=>this.pointerDown(e);this.viewport.onpointermove=e=>this.pointerMove(e);this.viewport.onpointerup=e=>this.pointerUp(e);this.viewport.onpointercancel=e=>this.pointerCancel(e);this.viewport.onlostpointercapture=e=>{if(this.active?.pointerId===e.pointerId||this.pan?.pointerId===e.pointerId)this.cancelActive();};
   this.viewport.onpointerleave=()=>{if(!this.active)this.nodes.cursor.hidden=true;};
   this.root.addEventListener('keydown',e=>this.keyDown(e));this.root.addEventListener('keyup',e=>{if(e.key===' '){this.space=false;this.renderControls();}});
   this.root.addEventListener('cancel',()=>this.releaseView());this.root.addEventListener('close',()=>this.releaseView());
   if(typeof global.ResizeObserver==='function'){this.observer=new global.ResizeObserver(()=>{if(this.root.open&&this.image)this.resize();});this.observer.observe(this.viewport);}
   this.renderControls();
  }
  snapshot(){const d=this.draft;return {enabled:d.enabled,frames:d.ids.map(id=>({id,strokes:copy(d.strokes(id))})).filter(f=>f.strokes.length),tracking:d.tracking?{id:d.tracking.id,seed_sha256:d.tracking.seed_sha256}:null,reviewed:[...d.reviewed]};}
  restoreSnapshot(snapshot,ids,assets,tracking=null,seed=null){
   if(this.trackingBusy||this.draft.locked)throw Error('追踪或提交进行中，暂不能恢复草稿');
   this.cancelActive();if(this.root.open)this.close();
   const draft=new BrushDraft();draft.ids=[...ids];draft.enabled=snapshot.enabled;
   for(const f of snapshot.frames)draft.frames.set(f.id,{events:f.strokes.map(stroke=>({stroke:copy(stroke)})),cursor:f.strokes.length});
   draft.tracking=tracking?copy(tracking):null;draft.seedSnapshot=seed?copy(seed):null;draft.reviewed=new Set(snapshot.reviewed);draft.invalidate();
   this.draft=draft;this.assets=assets;this.frameId=ids[0]||null;this.error='';this.renderControls();
  }
  get enabled(){return this.draft.enabled;}
  get trackingBusy(){return !!this.trackRequest;}
  notify(){this.renderControls();this.options.onChange?.(this);}
  setSelection(ids,assets=[]){
   const mainChanged=this.draft.ids[0]!==ids[0];if(!same(ids,this.draft.ids)&&!this.draft.locked)this.cancelTracking(false);const changed=this.draft.setSelection(ids);this.assets=assets;
   if(changed){this.cancelActive();if(mainChanged||!ids.includes(this.frameId))this.frameId=ids[0]||null;if(this.root.open)this.loadFrame(this.frameId);}
   this.renderFrames();this.renderControls();return changed;
  }
  setEnabled(value){const changed=this.draft.setEnabled(value);if(changed){if(!value)this.cancelTracking(false);this.cancelActive();this.notify();}else this.renderControls();return changed;}
  setLocked(value){value=!!value;if(value===this.draft.locked)return;this.cancelActive();this.draft.locked=value;this.renderControls();}
  payload(){return this.draft.payload();}
  problem(){if(!this.draft.enabled)return '';if(this.trackingBusy)return '正在追踪其他照片，请完成或取消追踪后确认移除';if(this.active)return '请先结束当前笔划，再确认选区';if(!this.draft.hasMarks())return '请打开画笔，涂选要从照片中移除的部分';if(!this.draft.confirmed)return '画笔选区尚未确认，请打开画笔并确认后再移除';return '';}
  draftKey(){return JSON.stringify(this.payload());}
  open(){
   if(!this.draft.ids.length){this.error='请先选择一组照片';this.notify();return false;}
   if(!this.draft.enabled&&!this.setEnabled(true))return false;
   if(!this.root.open)this.root.showModal();this.frameId=this.draft.ids.includes(this.frameId)?this.frameId:this.draft.ids[0];this.zoom='fit';this.nodes.zoom.value='fit';this.renderFrames();this.loadFrame(this.frameId);this.nodes.close.focus();return true;
  }
  close(){this.cancelActive();if(this.root.open)this.root.close();else this.releaseView();this.nodes.open.focus();}
  releaseView(){this.cancelActive();this.epoch++;this.releaseImages();this.image=null;this.loading=false;this.nodes['image-slot'].replaceChildren();this.canvas.width=this.canvas.height=1;this.nodes.cursor.hidden=true;this.space=false;this.dismissReset();this.renderControls();}
  chooseFrame(id){if(this.draft.locked||!this.draft.ids.includes(id))return false;this.cancelActive();this.frameId=id;this.zoom='fit';this.nodes.zoom.value='fit';this.loadFrame(id);this.renderFrames();return true;}
  focusFrame(){this.nodes.frames.querySelector?.('[data-brush-frame="'+this.frameId+'"]')?.focus({preventScroll:true});}
  adjacentFrame(direction){const index=this.draft.ids.indexOf(this.frameId);const id=this.draft.ids[index+direction];if(!id)return false;const changed=this.chooseFrame(id);this.nodes.frames.querySelector?.('[data-brush-frame="'+id+'"]')?.scrollIntoView?.({block:'nearest',inline:'nearest'});return changed;}
  frameKey(event){
   if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const index=this.draft.ids.indexOf(this.frameId),next=event.key==='Home'?0:event.key==='End'?this.draft.ids.length-1:Math.max(0,Math.min(this.draft.ids.length-1,index+(event.key==='ArrowLeft'?-1:1)));this.chooseFrame(this.draft.ids[next]);this.focusFrame();this.nodes.frames.querySelector?.('[data-brush-frame="'+this.frameId+'"]')?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  }
  frameState(id){const entry=this.draft.tracking?.frames.find(f=>f.id===id);if(this.draft.tracking){if(this.draft.strokes(id).length)return '已修正';if(this.draft.reviewed.has(id))return '已检查';return entry?.review_required?'建议检查':'已追踪';}return this.draft.strokes(id).length?'已涂选':id===this.draft.ids[0]?'从这里开始':'未涂选';}
  renderFrames(){
   const renderKey=JSON.stringify([this.draft.ids,this.frameId,this.draft.locked,this.draft.ids.map(id=>[this.assets.find(a=>a.id===id)?.name||'照片',this.frameState(id),!!this.draft.tracking?.frames.find(f=>f.id===id)?.review_required&&!this.draft.reviewed.has(id)])]);
   if(renderKey===this.lastFrameRenderKey)return;this.lastFrameRenderKey=renderKey;const focusedFrame=this.document.activeElement?.closest?.('[data-brush-frame]')?.getAttribute('data-brush-frame'),scrollLeft=this.nodes.frames.scrollLeft;
   this.nodes.frame.value=this.frameId||this.draft.ids[0]||'';
   this.nodes.frames.innerHTML=this.draft.ids.map((id,i)=>{const a=this.assets.find(a=>a.id===id),active=id===this.frameId,status=this.frameState(id),entry=this.draft.tracking?.frames.find(f=>f.id===id);return '<button type="button" class="brush-film-frame'+(active?' is-current':'')+'" data-brush-frame="'+escape(id)+'" aria-current="'+(active?'true':'false')+'" aria-label="'+escape((i+1)+'. '+(a?.name||'照片')+(i===0?'，主图':'')+'，'+status)+'" tabindex="'+(active?'0':'-1')+'"'+(this.draft.locked?' disabled':'')+'><span class="brush-film-image"><img src="/preview/'+encodeURIComponent(id)+'" alt="" loading="lazy" draggable="false"><b>'+(i===0?'主图':String(i+1).padStart(2,'0'))+'</b>'+(entry?.review_required&&!this.draft.reviewed.has(id)?'<i aria-hidden="true"></i>':'')+'</span><span class="brush-film-name">'+escape(a?.name||'照片')+'</span><small>'+status+'</small></button>';}).join('');
   this.nodes.frames.scrollLeft=scrollLeft;if(focusedFrame)this.nodes.frames.querySelector?.('[data-brush-frame="'+focusedFrame+'"]')?.focus({preventScroll:true});
   const asset=this.assets.find(a=>a.id===this.frameId),index=this.draft.ids.indexOf(this.frameId);this.nodes['frame-name'].textContent=asset?.name||'请选择照片';this.nodes['frame-name'].title=asset?.name||'';this.nodes['frame-position'].textContent=index<0?'0 / 0':(index+1)+' / '+this.draft.ids.length;this.nodes['frame-status'].textContent=this.frameId===this.draft.ids[0]?'主图 · '+this.frameState(this.frameId):this.frameState(this.frameId);
  }
  releaseImages(){if(this.pendingImage){this.pendingImage.onload=this.pendingImage.onerror=null;this.pendingImage.src='';this.pendingImage=null;}for(const img of this.pendingMasks){img.onload=img.onerror=null;img.src='';}this.pendingMasks=[];this.baseImage=null;this.nodes.uncertainty.hidden=true;this.nodes.uncertainty.replaceChildren();}
  loadFrame(id){
   const epoch=++this.epoch;this.releaseImages();
   this.pendingImage=null;this.image=null;this.loading=!!id;this.error='';this.nodes['image-slot'].replaceChildren();this.canvas.width=this.canvas.height=1;this.stage.hidden=true;this.nodes.empty.hidden=false;this.nodes.empty.textContent=id?'正在加载编辑预览…':'请先选择照片';this.renderControls();if(!id)return;
   const img=this.options.createImage?this.options.createImage():new global.Image();this.pendingImage=img;
   img.onload=()=>{
    if(epoch!==this.epoch||this.frameId!==id||!this.root.open)return;
    this.pendingImage=null;this.image=img;const width=img.naturalWidth||img.width,height=img.naturalHeight||img.height;
    if(!(width>0&&height>0)){this.failLoad('编辑预览尺寸无效');return;}
    img.alt='当前来源照片的编辑预览';img.draggable=false;this.nodes['image-slot'].replaceChildren(img);this.canvas.width=width;this.canvas.height=height;this.loadMasks(id,epoch,()=>{this.loading=false;this.stage.hidden=false;this.nodes.empty.hidden=true;this.resize();this.drawMask();this.renderControls();});
   };
   img.onerror=()=>{if(epoch===this.epoch&&this.frameId===id&&this.root.open)this.failLoad('这张照片的编辑预览未能加载，请切换照片后重试');};
   const preview=this.options.previewUrl||((value)=>'/brush-preview/'+value);img.src=typeof preview==='function'?preview(id):preview+id;
  }
  loadMasks(id,epoch,ready){
   const frame=this.draft.tracking?.frames.find(f=>f.id===id);if(!frame){ready();return;}
   const urls=[['mask',frame.mask_url],...(frame.uncertain_url?[['uncertain',frame.uncertain_url]]:[])];let failed=false;
   const loadNext=index=>{
    if(failed||epoch!==this.epoch||this.frameId!==id||!this.root.open)return;
    if(index===urls.length){this.pendingMasks=[];ready();return;}
    const [kind,url]=urls[index];if(typeof url!=='string'||!/^\/brush-track-mask\//.test(url)){failed=true;this.failLoad('追踪选区地址无效，请重新追踪');return;}
    const img=this.options.createImage?this.options.createImage():new global.Image();this.pendingMasks.push(img);
    img.onload=()=>{if(failed||epoch!==this.epoch||this.frameId!==id||!this.root.open)return;if(kind==='mask')this.baseImage=img;else{img.alt='';img.draggable=false;this.nodes.uncertainty.replaceChildren(img);this.nodes.uncertainty.hidden=!this.visibleMask;}loadNext(index+1);};
    img.onerror=()=>{if(epoch!==this.epoch||failed||!this.root.open)return;failed=true;this.failLoad('追踪选区未能加载，未提交移除。请切换照片重试。');};img.src=url;
   };loadNext(0);
  }
  failLoad(message){this.pendingImage=null;this.image=null;this.loading=false;this.error=message;this.stage.hidden=true;this.nodes.empty.hidden=false;this.nodes.empty.textContent=message;this.renderControls();}
  resize(anchor){
   if(!this.image)return;const w=this.canvas.width,h=this.canvas.height,aw=Math.max(1,this.viewport.clientWidth-24),ah=Math.max(1,this.viewport.clientHeight-24);const size=imageLayout(w,h,aw,ah,this.zoom);this.scale=size.scale;this.stage.style.width=size.width+'px';this.stage.style.height=size.height+'px';
   if(anchor){this.viewport.scrollLeft=Math.max(0,anchor.x*size.width-anchor.viewportX);this.viewport.scrollTop=Math.max(0,anchor.y*size.height-anchor.viewportY);}else if(this.zoom==='fit'){this.viewport.scrollLeft=this.viewport.scrollTop=0;}
   this.nodes.cursor.hidden=true;this.renderControls();
  }
  setZoom(mode){if(!['fit','100','200','400'].includes(mode))return;this.cancelActive();let anchor=null;if(this.image){const box=this.canvas.getBoundingClientRect(),vp=this.viewport.getBoundingClientRect(),cx=vp.left+this.viewport.clientWidth/2,cy=vp.top+this.viewport.clientHeight/2;anchor={x:Math.max(0,Math.min(1,(cx-box.left)/box.width)),y:Math.max(0,Math.min(1,(cy-box.top)/box.height)),viewportX:this.viewport.clientWidth/2,viewportY:this.viewport.clientHeight/2};}this.zoom=mode;this.nodes.zoom.value=mode;this.resize(mode==='fit'?null:anchor);}
  paint(stroke,from=0){
   const points=stroke.points;if(!points.length)return;const ctx=this.ctx,w=this.canvas.width,h=this.canvas.height,r=stroke.radius*Math.min(w,h);ctx.globalCompositeOperation=stroke.mode==='erase'?'destination-out':'source-over';ctx.fillStyle=ctx.strokeStyle='#f04e53';ctx.lineWidth=2*r;ctx.lineCap=ctx.lineJoin='round';
   if(from===0){ctx.beginPath();ctx.arc(points[0][0]*w,points[0][1]*h,r,0,Math.PI*2);ctx.fill();}
   for(let i=Math.max(1,from);i<points.length;i++){ctx.beginPath();ctx.moveTo(points[i-1][0]*w,points[i-1][1]*h);ctx.lineTo(points[i][0]*w,points[i][1]*h);ctx.stroke();}
   ctx.globalCompositeOperation='source-over';
  }
  drawMask(){this.ctx.clearRect(0,0,this.canvas.width,this.canvas.height);if(this.baseImage){this.ctx.globalCompositeOperation='source-over';this.ctx.imageSmoothingEnabled=false;this.ctx.drawImage(this.baseImage,0,0,this.canvas.width,this.canvas.height);}for(const stroke of this.draft.strokes(this.frameId))this.paint(stroke);if(this.active)this.paint(this.active.stroke);this.canvas.style.opacity=this.visibleMask?'.56':'0';this.nodes.uncertainty.hidden=!this.visibleMask||!this.draft.tracking?.frames.find(f=>f.id===this.frameId)?.uncertain_url;}
  cursor(event){if(!this.image||this.tool==='pan'||this.space||this.draft.locked||this.trackingBusy){this.nodes.cursor.hidden=true;return;}const rect=this.canvas.getBoundingClientRect();const p=pointOnImage(event,rect);const inside=event.clientX>=rect.left&&event.clientX<=rect.left+rect.width&&event.clientY>=rect.top&&event.clientY<=rect.top+rect.height;if(!inside||!p){this.nodes.cursor.hidden=true;return;}const circle=this.nodes.cursor;circle.hidden=false;circle.style.left=p[0]*rect.width+'px';circle.style.top=p[1]*rect.height+'px';circle.style.width=circle.style.height=(2*this.radius*Math.min(rect.width,rect.height))+'px';}
  pointerDown(event){
   if(!this.image||this.loading||this.active||this.pan||(event.button!==undefined&&event.button!==0))return;
   if(this.tool==='pan'||this.space){this.pan={pointerId:event.pointerId,x:event.clientX,y:event.clientY,left:this.viewport.scrollLeft,top:this.viewport.scrollTop};this.viewport.setPointerCapture?.(event.pointerId);event.preventDefault?.();this.renderControls();return;}
   if(this.draft.locked||this.trackingBusy||!this.draft.enabled||event.target!==this.canvas)return;
   const point=pointOnImage(event,this.canvas.getBoundingClientRect());if(!point)return;
   this.error='';this.active={pointerId:event.pointerId,frameId:this.frameId,stroke:{mode:this.tool,radius:this.radius,points:[point]}};this.paint(this.active.stroke);this.viewport.setPointerCapture?.(event.pointerId);event.preventDefault?.();this.notify();
  }
  pointerMove(event){
   this.cursor(event);if(this.pan){if(event.pointerId!==this.pan.pointerId)return;this.viewport.scrollLeft=this.pan.left-(event.clientX-this.pan.x);this.viewport.scrollTop=this.pan.top-(event.clientY-this.pan.y);event.preventDefault?.();return;}
   if(!this.active||event.pointerId!==this.active.pointerId||this.draft.locked||this.trackingBusy)return;
   const events=event.getCoalescedEvents?.()||[event];for(const e of events){const p=pointOnImage(e,this.canvas.getBoundingClientRect());if(!p)continue;const points=this.active.stroke.points,last=points.at(-1);if(Math.hypot((p[0]-last[0])*this.canvas.width,(p[1]-last[1])*this.canvas.height)<.4)continue;
    if(points.length>=LIMITS.pointsPerStroke){this.cancelActive();this.error='本笔划太长，请分成较短的笔划涂选';this.notify();return;}points.push(p);this.paint(this.active.stroke,points.length-1);
   }event.preventDefault?.();
  }
  releasePointer(id){try{if(this.viewport.hasPointerCapture?.(id))this.viewport.releasePointerCapture(id);}catch(_){} }
  pointerUp(event){
   if(this.pan?.pointerId===event.pointerId){const id=this.pan.pointerId;this.pan=null;this.releasePointer(id);this.renderControls();return;}
   if(!this.active||event.pointerId!==this.active.pointerId)return;this.pointerMove(event);if(!this.active)return;const active=this.active;this.active=null;this.releasePointer(active.pointerId);
   try{if(active.frameId===this.frameId)this.draft.add(active.frameId,active.stroke);}catch(error){this.error=error.message;}this.drawMask();this.renderFrames();this.notify();
  }
  pointerCancel(event){if(this.active?.pointerId===event.pointerId||this.pan?.pointerId===event.pointerId){this.cancelActive();this.notify();}}
  cancelActive(){const id=this.active?.pointerId??this.pan?.pointerId;this.active=this.pan=null;if(id!==undefined)this.releasePointer(id);if(this.image)this.drawMask();this.nodes.cursor.hidden=true;}
  edit(fn){if(this.draft.locked||this.trackingBusy)return;this.cancelActive();try{if(fn()){this.error='';this.drawMask();this.renderFrames();this.notify();}}catch(error){this.error=error.message;this.notify();}}
  async request(path,body){
   if(this.options.request)return this.options.request(path,body);
   const token=this.document.querySelector('meta[name="photodock-token"]')?.content||'';
   const response=await global.fetch(path,{method:body===undefined?'GET':'POST',cache:'no-store',...(body===undefined?{}:{headers:{'Content-Type':'application/json','X-PhotoDock-Token':token},body:JSON.stringify(body)})});
   const data=await response.json();if(!response.ok)throw Error(data.error||'追踪请求未能完成，请重试');return data;
  }
  cancelRemote(id){if(typeof id==='string'&&/^[a-f0-9]{32}$/.test(id))this.request('/api/brush-tracks/'+id+'/cancel',{}).catch(()=>{});}
  cancelTracking(showMessage=false){
   const request=this.trackRequest;this.trackEpoch++;if(this.trackTimer!==null){global.clearTimeout(this.trackTimer);this.trackTimer=null;}this.trackRequest=null;this.trackStatus=null;if(request?.id)this.cancelRemote(request.id);if(request&&showMessage)this.error='已取消追踪，原有涂选保留。';this.renderControls();if(showMessage)this.options.onChange?.(this);return !!request;
  }
  async track(allowOtherMarks=false){
   if(this.draft.locked||this.trackingBusy||this.active||this.loading||!this.image||this.draft.tracking)return false;
   const seed=this.draft.seedPayload();if(!seed){this.error='请先在主图上涂选完整主体，再追踪到其他照片';this.notify();return false;}
   if(!allowOtherMarks&&this.draft.ids.slice(1).some(id=>this.draft.strokes(id).length)){this.requestReset('track');return false;}
   this.cancelActive();this.dismissReset();this.error='';this.draft.invalidate();const epoch=++this.trackEpoch;this.trackRequest={epoch,seed:copy(seed),ids:[...this.draft.ids],id:null,failures:0,started:Date.now()};this.trackStatus={status:'queued',progress:0};this.notify();
   try{
    const result=await this.request('/api/brush-tracks',{ids:[...this.draft.ids],remove_brush:seed});
    if(epoch!==this.trackEpoch||!this.trackRequest){this.cancelRemote(result?.id);return false;}
    if(!/^[a-f0-9]{32}$/.test(result?.id||''))throw Error('追踪任务返回无效，请重试');this.trackRequest.id=result.id;this.trackStatus=result;
    if(result.status==='done')return this.finishTracking(result,epoch);this.schedulePoll(epoch,0);this.notify();return true;
   }catch(error){if(epoch!==this.trackEpoch)return false;this.trackRequest=null;this.trackStatus=null;this.error=error.message||'追踪请求未能完成';this.notify();return false;}
  }
  schedulePoll(epoch,delay=900){if(epoch!==this.trackEpoch||!this.trackRequest)return;if(this.trackTimer!==null)global.clearTimeout(this.trackTimer);this.trackTimer=global.setTimeout(()=>{this.trackTimer=null;this.pollTracking(epoch);},delay);this.trackTimer?.unref?.();}
  async pollTracking(epoch=this.trackEpoch){
   const request=this.trackRequest;if(!request||epoch!==this.trackEpoch||!request.id)return false;
   try{
    const result=await this.request('/api/brush-tracks/'+request.id);
    if(epoch!==this.trackEpoch||this.trackRequest!==request)return false;
    if(result.id!==request.id)throw Error('追踪任务身份不匹配，请重试');request.failures=0;this.trackStatus=result;
    if(result.status==='done')return this.finishTracking(result,epoch);
    if(['error','cancelled'].includes(result.status))throw Error(result.error||(result.status==='cancelled'?'追踪已取消，涂选仍保留':'追踪未能完成，涂选仍保留'));
    if(!['queued','running'].includes(result.status))throw Error('追踪状态无效，请重试');this.schedulePoll(epoch);this.renderControls();return true;
   }catch(error){
    if(epoch!==this.trackEpoch||this.trackRequest!==request)return false;
    if(!['error','cancelled'].includes(this.trackStatus?.status)&&++request.failures<3){this.error='追踪状态暂时不可用，正在重试…';this.schedulePoll(epoch,1500);this.renderControls();return false;}
    this.cancelRemote(request.id);this.trackRequest=null;this.trackStatus=null;this.error=error.message||'无法读取追踪状态，请重试';this.notify();return false;
   }
  }
  finishTracking(result,epoch){
   const request=this.trackRequest;if(!request||epoch!==this.trackEpoch)return false;
   if(!this.draft.acceptTracking(result,request.seed)){this.cancelRemote(result.id);this.trackRequest=null;this.trackStatus=null;this.error='选片或主图涂选已变化，本次追踪未应用，请重新追踪';this.notify();return false;}
   if(this.trackTimer!==null){global.clearTimeout(this.trackTimer);this.trackTimer=null;}this.trackRequest=null;this.trackStatus=null;this.error='';this.renderFrames();if(this.root.open)this.loadFrame(this.frameId);this.notify();return true;
  }
  requestReset(action){
   if(this.draft.locked||this.trackingBusy)return false;if(!this.draft.hasMarks()&&!this.draft.frames.size)return false;this.cancelActive();this.resetAction=action;
   this.nodes['reset-message'].textContent=action==='tracking'?'各帧修正将被放弃，恢复最初的主图涂选。调整主图后可重新追踪。':action==='track'?'追踪成功后，将替换其他来源照片已有的手工选区。主图涂选保留。':'清除整组照片的追踪与手工选区？原片不会改变。';
   this.nodes['reset-yes'].textContent=action==='tracking'?'恢复主图涂选':action==='track'?'继续追踪':'清除选区';this.nodes['reset-panel'].hidden=false;this.nodes['reset-no'].focus();this.renderControls();return true;
  }
  dismissReset(){this.resetAction=null;this.nodes['reset-panel'].hidden=true;}
  commitReset(){
   if(this.draft.locked||this.trackingBusy)return false;const action=this.resetAction;this.dismissReset();if(action==='track'){this.track(true);return true;}
   this.edit(()=>action==='tracking'?this.draft.resetTracking():action==='clear'?this.draft.clearAll():false);if(action==='tracking'||action==='clear')this.chooseFrame(this.draft.ids[0]);return true;
  }
  confirm(){
   if(this.draft.locked||this.trackingBusy||this.resetAction||this.active||this.loading||!this.image||!this.draft.hasMarks()){this.renderControls();return false;}
   if(!this.draft.confirm())return false;this.error='';const snapshot=this.payload();this.notify();this.close();try{const reply=this.options.onConfirm?.(snapshot);reply?.catch?.(error=>{this.error=error.message;this.notify();});}catch(error){this.error=error.message;this.notify();}return true;
  }
  keyDown(event){
   const target=event.target,tag=target?.tagName?.toLowerCase();if(['input','select','textarea'].includes(tag))return;
   if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='z'){event.preventDefault();this.edit(()=>event.shiftKey?this.draft.redo(this.frameId):this.draft.undo(this.frameId));return;}
   if(event.key===' '&&(target===this.viewport||target===this.canvas)){event.preventDefault();this.space=true;this.renderControls();return;}
   if(event.metaKey||event.ctrlKey||event.altKey)return;
   const key=event.key.toLowerCase();if(['b','e','h'].includes(key)){event.preventDefault();const tool={b:'add',e:'erase',h:'pan'}[key];if(tool==='pan'||!this.draft.locked){this.cancelActive();this.tool=tool;this.renderControls();}}
   else if(event.key==='['||event.key===']'){if(this.draft.locked||this.trackingBusy)return;event.preventDefault();this.radius=Math.max(LIMITS.minRadius,Math.min(LIMITS.maxRadius,this.radius*(event.key==='['?.8:1.25)));this.nodes.size.value=String(this.radius*1000);this.renderControls();}
  }
  renderControls(){
   const locked=this.draft.locked,busy=this.trackingBusy,editingLocked=locked||busy,ready=!!this.image&&!this.loading;
   const entry=this.draft.frames.get(this.frameId),total=this.draft.totals(),frameStrokes=this.draft.strokes(this.frameId),tracked=!!this.draft.tracking,index=this.draft.ids.indexOf(this.frameId);
   this.nodes.disable.hidden=!this.draft.enabled;this.nodes.disable.disabled=locked;this.nodes.open.disabled=locked||!this.draft.ids.length;
   for(const tool of ['add','erase','pan']){this.nodes[tool].setAttribute('aria-pressed',String(this.tool===tool));this.nodes[tool].disabled=tool!=='pan'&&(editingLocked||!ready);}
   this.nodes.frame.disabled=locked||!this.draft.ids.length;this.nodes.previous.disabled=locked||index<=0;this.nodes.next.disabled=locked||index<0||index>=this.draft.ids.length-1;
   for(const button of this.nodes.frames.querySelectorAll?.('[data-brush-frame]')||[])button.disabled=locked;
   this.nodes.size.disabled=editingLocked||!ready;this.nodes.undo.disabled=editingLocked||!entry?.cursor;this.nodes.redo.disabled=editingLocked||!entry||entry.cursor>=entry.events.length;
   this.nodes.clear.disabled=editingLocked||!frameStrokes.length;this.nodes.clear.textContent=tracked?'重置本张修正':'清空本张';this.nodes.clear.title=tracked?'撤销本张的手工补涂与擦除，保留自动追踪选区':'清除本张手工涂选';this.nodes['clear-all'].disabled=editingLocked||(!this.draft.frames.size&&!tracked);
   this.nodes.zoom.disabled=!ready;this.nodes.overlay.disabled=!ready;
   for(const mode of ['fit','100','200','400']){this.nodes['zoom-'+mode].setAttribute('aria-pressed',String(this.zoom===mode));this.nodes['zoom-'+mode].disabled=!ready;}
   this.nodes.confirm.disabled=editingLocked||!ready||!!this.active||!!this.resetAction||!this.draft.hasMarks();
   this.nodes.track.disabled=editingLocked||!ready||!!this.active||tracked||!this.draft.seedPayload();this.nodes.track.hidden=tracked;
   this.nodes.track.textContent=busy?'正在追踪…':'追踪到其他 '+Math.max(0,this.draft.ids.length-1)+' 张';this.nodes['track-cancel'].hidden=!busy;this.nodes['track-cancel'].disabled=!busy;
   this.nodes['reset-track'].hidden=!tracked;this.nodes['reset-track'].disabled=editingLocked;this.nodes.review.hidden=!tracked;this.nodes.review.disabled=editingLocked||!ready||this.draft.reviewed.has(this.frameId);
   this.nodes.review.textContent=this.draft.reviewed.has(this.frameId)?'本张已检查':'标记本张已检查';this.nodes['reset-yes'].disabled=editingLocked;
   let progress=Number(this.trackStatus?.progress);if(!Number.isFinite(progress))progress=0;if(progress>1)progress/=100;progress=Math.max(0,Math.min(1,progress));
   this.nodes['track-progress'].hidden=!busy;this.nodes['track-progress'].setAttribute('aria-valuenow',String(Math.round(progress*100)));this.nodes['track-progress-fill'].style.width=Math.round(progress*100)+'%';
   this.nodes['track-progress-label'].textContent=busy?(this.trackStatus?.status==='queued'?'准备追踪':'追踪中')+' · '+Math.round(progress*100)+'%':'';
   this.nodes['track-description'].textContent=busy?'追踪期间可切换和放大查看。取消后保留原有涂选。':tracked?'已生成整组建议选区。逐张查看，补涂漏选、擦除误选；琥珀色区域建议重点检查。':'在主图涂完整主体，包括腿脚、轮架与阴影，再让选区随主体移动。';
   this.nodes['step-seed'].setAttribute('data-active',String(!tracked&&!busy));this.nodes['step-track'].setAttribute('data-active',String(busy));this.nodes['step-review'].setAttribute('data-active',String(tracked));
   this.viewport.classList.toggle('brush-panning',this.tool==='pan'||this.space||!!this.pan);this.canvas.setAttribute('aria-disabled',String(editingLocked||!ready));
   const pixels=this.image?Math.round(2*this.radius*Math.min(this.canvas.width,this.canvas.height)):null;this.nodes['size-label'].textContent=pixels?pixels+' px':Math.round(this.radius*2000)/10+'% 短边';
   const marked=this.draft.ids.filter(id=>this.draft.strokes(id).some(s=>s.mode==='add')).length;
   this.nodes.summary.textContent=!this.draft.enabled?'主图涂选一次，追踪整组；可放大修正漏选。':busy?'正在追踪其他来源照片…':this.draft.confirmed?'已确认选区；可查看预览或导出。':tracked?'已追踪 '+this.draft.ids.length+' 张 · '+this.draft.reviewed.size+' 张标记已检查 · 修改尚未确认。':total.strokes?'已涂选 '+marked+' 张 · 可从主图自动追踪，或逐张涂选。':'先在主图涂选，再追踪并检查。';
   this.nodes.status.textContent=this.error||(this.loading?'正在加载照片与选区…':locked?'正在提交，选区暂时锁定。':busy?'正在追踪，完成后可修正各帧选区。':this.active?'松开鼠标结束本笔划。':this.draft.confirmed?'选区已确认。继续修改后需重新确认。':tracked?'请检查腿脚、轮架与阴影，红色区域将在合成中被排除。':'先涂选主图中的完整主体，停放车辆与流水留在选区外。');
  }
 }
 const api={PhotoDockBrush,BrushDraft,LIMITS,pointOnImage,imageLayout};if(typeof module!=='undefined'&&module.exports)module.exports=api;else global.PhotoDockBrush=PhotoDockBrush;
})(globalThis);
