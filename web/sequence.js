// Time composite: options, the subjects a preview found, which to keep, smears and moments,
// or, photo by photo, which subjects and brushed areas go into the image.
// SequencePlan is pure logic (no DOM); SequenceView draws it. The server re-validates everything.
(function(global){
 'use strict';
 const MIN_FRAMES=5,MAX_FRAMES=60,MAX_KEPT=8,MAX_STROKES=8,MAX_POINTS=512,MAX_PAINT=64,BRUSH=.012;
 const WARNINGS={plate_holes:'背景里可能留有停留过的主体，请检查主体经过的位置；补拍一张空场照片可以避免。',
  moments_overlap:'瞬间之间有重叠，后面的盖住了前面的一部分；可以减少瞬间数量。',
  empty_unusable:'空场照片与连拍的画面或曝光对不上，这次没有使用。'};
 const same=(a,b)=>a.length===b.length&&a.every((value,index)=>value===b[index]);
 const sorted=values=>[...values].sort((a,b)=>a-b);
 // Points of a drag inside the photo, rounded, long drags thinned evenly (the server takes at most MAX_POINTS).
 const cleanPoints=points=>{
  const kept=points.filter(p=>Array.isArray(p)&&p.length===2&&p.every(n=>Number.isFinite(n))).map(p=>p.map(n=>Math.round(Math.max(0,Math.min(1,n))*1e4)/1e4));
  const step=Math.ceil(kept.length/MAX_POINTS);return kept.filter((_,index)=>index%step===0||index===kept.length-1);
 };
 class SequencePlan{
  constructor(){this.count=5;this.shadows=true;this.order='later';this.emptyLast=false;this.strokes=[];this.strokeIds=null;this.pending=null;this.clearAnalysis();}
  clearAnalysis(){this.ids=null;this.job=null;this.subjects=[];this.kept=[];this.checked=new Set();this.auto=[];this.requested=null;this.moments=null;this.sent={keep:null,moments:null};this.warnings=[];this.found=0;this.size=null;this.picks=null;this.paint=[];}
  // The burst, without the empty-scene photo when the last selected photo is one.
  frames(selected){return this.emptyLast&&selected.length>1?selected.slice(0,-1):[...selected];}
  empty(selected){return this.emptyLast&&selected.length>1?selected[selected.length-1]:null;}
  matches(ids){return Array.isArray(this.ids)&&same(this.ids,ids);}
  // Subjects, moments and smears are tied to this exact ordered burst.
  sync(selected){
   const ids=this.frames(selected);let changed=false;
   if(this.ids&&!this.matches(ids)){this.clearAnalysis();changed=true;}
   if(this.strokeIds&&!same(this.strokeIds,ids)){this.strokes=[];this.strokeIds=null;changed=true;}
   return changed;
  }
  setOption(name,value){
   if(name==='count'){if(!Number.isInteger(value)||value<2||value>MAX_FRAMES)return false;this.count=value;this.moments=null;}
   else if(name==='shadows'||name==='emptyLast'){if(typeof value!=='boolean')return false;this[name]=value;}
   else if(name==='order'){if(value!=='later'&&value!=='earlier')return false;this.order=value;}
   else return false;
   return true;
  }
  addStroke(selected,frame,points,radius=BRUSH){
   const ids=this.frames(selected);
   if(!Number.isInteger(frame)||frame<0||frame>=ids.length)return '请先选好连拍，再在其中一张上涂抹。';
   if(this.strokeIds&&!same(this.strokeIds,ids)){this.strokes=[];}
   if(this.strokes.length>=MAX_STROKES)return '最多涂抹 '+MAX_STROKES+' 处，请先撤销不需要的。';
   const thin=cleanPoints(points);if(!thin.length)return '没有画到照片上。';
   this.strokes.push({frame,points:thin,radius});this.strokeIds=ids;return '';
  }
  undoStroke(){return !!this.strokes.pop();}
  // Remember what a preview was asked for; its recipe is adopted when the job is done.
  remember(id,params){
   const sequence=params.sequence||{};
   this.pending={id,ids:[...params.ids],keep:sequence.keep||null,moments:sequence.moments||null};
   if(sequence.picks||sequence.paint){this.pending.picks=sequence.picks||[];this.pending.paint=(sequence.paint||[]).map(s=>({...s,points:s.points.map(p=>p.slice())}));}
  }
  adopt(id,recipe){
   const pending=this.pending,report=recipe?.fusion_report;
   if(!pending||pending.id!==id||!report||!Array.isArray(report.subjects)||!Array.isArray(report.kept)||!Array.isArray(report.moments?.frames))return false;
   this.clearAnalysis();
   this.ids=pending.ids;this.job=id;this.sent={keep:pending.keep,moments:pending.moments};this.pending=null;
   this.subjects=report.subjects.filter(s=>Number.isInteger(s?.id)&&Array.isArray(s.frames)&&Number.isInteger(s.anchor?.frame)&&Array.isArray(s.anchor?.point));
   this.kept=report.kept.filter(id=>this.subjects.some(s=>s.id===id));this.checked=new Set(this.kept);
   this.auto=sorted(report.moments.frames);this.requested=report.moments.requested??null;
   // A preview made from hand-picked moments keeps them as hand-picked.
   this.moments=pending.moments?new Set(this.auto):null;
   this.warnings=Array.isArray(report.warnings)?report.warnings.filter(code=>typeof code==='string'):[];
   this.found=Number.isInteger(report.subjects_found)?report.subjects_found:this.subjects.length;
   this.size=Number.isFinite(recipe.width)&&Number.isFinite(recipe.height)?[recipe.width,recipe.height]:null;
   // A preview made photo by photo keeps those choices, as the server applied them.
   if(pending.picks){
    this.picks=new Map();
    for(const piece of Array.isArray(report.pieces)?report.pieces:[]){
     const ids=(piece?.subjects||[]).filter(id=>this.subjects.some(s=>s.id===id));
     if(Number.isInteger(piece.frame)&&ids.length)this.picks.set(piece.frame,new Set(ids));
    }
    this.paint=pending.paint;
   }
   return true;
  }
  // Photo by photo: which subjects and brushed areas each photo puts into the image.
  byPhoto(){return this.picks!==null||this.paint.length>0;}
  seenIn(id,frame){return !!this.subjects.find(s=>s.id===id)?.boxes?.[String(frame)];}
  // Until something is chosen photo by photo, the kept subjects on each chosen moment.
  automaticPicks(){
   const picks=new Map();
   for(const frame of this.current()||[]){const ids=this.subjects.filter(s=>this.checked.has(s.id)&&this.seenIn(s.id,frame)).map(s=>s.id);if(ids.length)picks.set(frame,new Set(ids));}
   return picks;
  }
  photoSubjects(frame){const picks=this.picks||this.automaticPicks();return sorted(picks.get(frame)||[]);}
  pieceFrames(){
   const frames=new Set((this.picks||this.automaticPicks()).keys());
   for(const stroke of this.paint)if(!stroke.erase)frames.add(stroke.frame);
   return sorted(frames);
  }
  usedSubjects(){const used=new Set();for(const ids of (this.picks||this.automaticPicks()).values())for(const id of ids)used.add(id);return used;}
  startByPhoto(){if(!this.picks)this.picks=this.automaticPicks();}
  togglePiece(frame,id){
   if(!this.ids)return '先看预览：识别出主体后，才能逐张挑选。';
   if(!this.seenIn(id,frame))return '这一张里没有主体 '+id+'。';
   this.startByPhoto();const ids=this.picks.get(frame)||new Set();
   if(ids.has(id))ids.delete(id);else ids.add(id);
   if(ids.size)this.picks.set(frame,ids);else this.picks.delete(frame);
   return '';
  }
  addPaint(frame,points,erase,radius=BRUSH){
   if(!this.ids)return '先看预览：识别出主体后，才能逐张涂抹。';
   if(!Number.isInteger(frame)||frame<0||frame>=this.ids.length)return '这一张不在连拍里。';
   if(this.paint.length>=MAX_PAINT)return '逐张涂抹最多 '+MAX_PAINT+' 笔，请先撤销不需要的。';
   const thin=cleanPoints(points);if(!thin.length)return '没有画到照片上。';
   this.startByPhoto();this.paint.push({frame,points:thin,radius,erase:!!erase});return '';
  }
  undoPaint(){return !!this.paint.pop();}
  resetByPhoto(){this.picks=null;this.paint=[];}
  keptChanged(){return !same(sorted(this.checked),sorted(this.kept));}
  toggle(id){
   if(!this.subjects.some(s=>s.id===id))return '这个主体不在当前预览里。';
   if(this.byPhoto()){
    // Photo by photo, a subject is added to or taken out of every photo already chosen.
    this.startByPhoto();
    if(this.usedSubjects().has(id)){for(const [frame,ids] of this.picks){ids.delete(id);if(!ids.size)this.picks.delete(frame);}return '';}
    const frames=this.pieceFrames().filter(frame=>this.seenIn(id,frame));
    if(!frames.length)return '已选的照片里都没有主体 '+id+'；翻到有它的那一张，点它的框加进来。';
    for(const frame of frames)this.picks.set(frame,new Set([...(this.picks.get(frame)||[]),id]));
    return '';
   }
   if(this.checked.has(id)){if(this.checked.size===1)return '至少保留一个主体。';this.checked.delete(id);}
   else{if(this.checked.size>=MAX_KEPT)return '一次最多保留 '+MAX_KEPT+' 个主体。';this.checked.add(id);}
   this.moments=null;return '';
  }
  // Frames that can be a moment: where the first kept subject is seen.
  available(){const first=this.subjects.find(s=>this.checked.has(s.id));return first?first.frames:[];}
  // The moments the final image will use, or null when the server will choose again.
  current(){return this.moments?sorted(this.moments):this.ids&&!this.keptChanged()?this.auto:null;}
  isKept(id){return this.byPhoto()?this.usedSubjects().has(id):this.checked.has(id);}
  toggleMoment(frame){
   if(this.byPhoto()){
    // Photo by photo, a number adds the whole photo with the subjects in use, or leaves it out.
    if(!this.ids||!Number.isInteger(frame)||frame<0||frame>=this.ids.length)return '这一张不在连拍里。';
    this.startByPhoto();
    if(this.pieceFrames().includes(frame)){this.picks.delete(frame);this.paint=this.paint.filter(s=>s.frame!==frame);return '';}
    const used=this.usedSubjects(),ids=this.subjects.filter(s=>(used.size?used.has(s.id):this.checked.has(s.id))&&this.seenIn(s.id,frame)).map(s=>s.id);
    if(!ids.length)return '这一张里没有已选的主体；可以翻到这张，点框或涂抹加入。';
    this.picks.set(frame,new Set(ids));return '';
   }
   if(!this.available().includes(frame))return '这一张里没有要保留的主体。';
   const next=new Set(this.current()||[]);
   if(next.has(frame))next.delete(frame);else if(next.size>=MAX_FRAMES)return '瞬间太多了。';else next.add(frame);
   // Back to exactly what was chosen automatically is the automatic choice again.
   this.moments=!this.sent.moments&&!this.keptChanged()&&same(sorted(next),this.auto)?null:next;return '';
  }
  resetMoments(){this.moments=null;}
  payload(selected){
   const ids=this.frames(selected),out={count:this.count,shadows:this.shadows,order:this.order,empty:this.empty(selected)};
   if(this.strokes.length&&this.strokeIds&&same(this.strokeIds,ids))out.strokes=this.strokes.map(s=>({frame:s.frame,points:s.points.map(p=>p.slice()),radius:s.radius}));
   if(this.matches(ids)&&this.byPhoto()){
    const frames=new Map();
    for(const [frame,subjects] of this.picks||[])for(const id of subjects){if(!frames.has(id))frames.set(id,[]);frames.get(id).push(frame);}
    out.picks=[...frames].sort((a,b)=>a[0]-b[0]).map(([id,list])=>{const anchor=this.subjects.find(s=>s.id===id).anchor;return {subject:{frame:anchor.frame,point:anchor.point.slice()},frames:sorted(list)};});
    if(this.paint.length)out.paint=this.paint.map(s=>({frame:s.frame,points:s.points.map(p=>p.slice()),radius:s.radius,erase:s.erase}));
   }else if(this.matches(ids)){
    // Unchanged choices are sent exactly as the preview had them, so the preview stays the preview of this request.
    if(this.keptChanged())out.keep=this.subjects.filter(s=>this.checked.has(s.id)).map(s=>({frame:s.anchor.frame,point:s.anchor.point.slice()}));
    else if(this.sent.keep)out.keep=this.sent.keep;
    if(this.moments)out.moments=sorted(this.moments);
   }
   return out;
  }
  problem(selected){
   const ids=this.frames(selected),tail=this.emptyLast&&selected.length>1?'（最后一张是空场照片，不计入）':'';
   if(ids.length<MIN_FRAMES)return '时间合成需要 '+MIN_FRAMES+'–'+MAX_FRAMES+' 张固定机位的连拍，现在是 '+ids.length+' 张'+tail+'。';
   if(ids.length>MAX_FRAMES)return '时间合成一次最多 '+MAX_FRAMES+' 张连拍，现在是 '+ids.length+' 张'+tail+'，请减少选片。';
   if(this.matches(ids)&&this.byPhoto()&&!this.pieceFrames().length)return '逐张挑选时请至少在一张照片里挑选要拼进成图的部分，或恢复自动挑选。';
   if(!this.byPhoto()&&this.moments&&this.moments.size<2)return '请至少选 2 个瞬间，或恢复自动选择。';
   return '';
  }
  // Capture order: time first, then file name (burst frames often share a second).
  static chronological(ids,assets){
   const rows=new Map(assets.map(a=>[a.id,a])),key=id=>{const a=rows.get(id);return a?[String(a.captured||''),String(a.name||'')]:null;};
   if(ids.some(id=>!key(id)))return null;
   return [...ids].sort((a,b)=>{const [ta,na]=key(a),[tb,nb]=key(b);return ta<tb?-1:ta>tb?1:na.localeCompare(nb,'en',{numeric:true});});
  }
  outOfOrder(selected,assets){const ids=this.frames(selected),right=SequencePlan.chronological(ids,assets);return !!right&&!same(right,ids);}
  summary(){
   if(!this.ids)return '';
   const moments=this.current(),list=moments?'第 '+moments.map(f=>f+1).join('、')+' 张':'';
   let text='识别到 '+this.found+' 个运动主体，';
   if(this.byPhoto()){
    const frames=this.pieceFrames();
    text+='正在逐张挑选：'+(frames.length?'第 '+frames.map(f=>f+1).join('、')+' 张会拼进成图。':'还没有挑选任何部分。');
    for(const code of this.warnings)if(WARNINGS[code])text+=WARNINGS[code];
    return text;
   }
   text+='保留 '+this.checked.size+' 个。';
   if(this.keptChanged())text+='保留的主体已改动，瞬间会在下次预览或成片时重新挑选。';
   else if(this.moments)text+='你选了 '+moments.length+' 个瞬间：'+list+'。';
   else{text+='自动选了 '+moments.length+' 个瞬间：'+list+'。';if(Number.isInteger(this.requested)&&moments.length<this.requested)text+='想要 '+this.requested+' 个，但互不遮挡只放得下 '+moments.length+' 个。';}
   for(const code of this.warnings)if(WARNINGS[code])text+=WARNINGS[code];
   return text;
  }
  snapshot(){return {count:this.count,shadows:this.shadows,order:this.order,empty_last:this.emptyLast};}
  restore(value){
   this.clearAnalysis();this.strokes=[];this.strokeIds=null;this.pending=null;
   const v=value&&typeof value==='object'?value:{};
   this.count=Number.isInteger(v.count)&&v.count>=2&&v.count<=MAX_FRAMES?v.count:5;this.shadows=v.shadows!==false;
   this.order=v.order==='earlier'?'earlier':'later';this.emptyLast=v.empty_last===true;
  }
 }
 // Crop of one frame's thumbnail around a subject, as style properties for a fixed-width box.
 // They are set through the element's style object: the page's content policy forbids style attributes.
 function thumbStyle(box,size,width=56){
  const pad=.15,w=box[2]-box[0],h=box[3]-box[1];
  const x0=Math.max(0,box[0]-w*pad),y0=Math.max(0,box[1]-h*pad),x1=Math.min(1,box[2]+w*pad),y1=Math.min(1,box[3]+h*pad);
  const bw=Math.max(.01,x1-x0),bh=Math.max(.01,y1-y0),aspect=size?bh*size[1]/(bw*size[0]):bh/bw,height=Math.max(28,Math.min(96,Math.round(width*aspect)));
  const at=(start,length)=>length>=1?0:Math.round(1000*start/(1-length))/10;
  return {width:width+'px',height:height+'px',backgroundSize:Math.round(1000/bw)/10+'% '+Math.round(1000/bh)/10+'%',backgroundPosition:at(x0,bw)+'% '+at(y0,bh)+'%'};
 }
 class SequenceView{
  // hooks: selected(), assets(), jobs(), mode(), busy(), select(ids), changed(), recipe(id), toast(text,error)
  constructor(doc,plan,hooks){
   this.doc=doc;this.plan=plan;this.hooks=hooks;this.$=s=>doc.querySelector(s);this.frame=0;this.image=null;this.imageId=null;this.epoch=0;this.tool=null;this.drag=null;this.loading=null;this.refused=null;
   const on=(id,event,handler)=>{const el=this.$(id);if(el)el[event]=handler;};
   on('#sequence-count','onchange',()=>{const input=this.$('#sequence-count');if(!plan.setOption('count',Number(input.value)))input.value=plan.count;this.changed();});
   on('#sequence-shadows','onchange',()=>{plan.setOption('shadows',this.$('#sequence-shadows').checked);this.changed();});
   on('#sequence-order','onchange',()=>{plan.setOption('order',this.$('#sequence-order').value);this.changed();});
   on('#sequence-empty-last','onchange',()=>{plan.setOption('emptyLast',this.$('#sequence-empty-last').checked);plan.sync(hooks.selected());this.changed();});
   on('#sequence-sort','onclick',()=>{const selected=hooks.selected(),ids=plan.frames(selected),right=SequencePlan.chronological(ids,hooks.assets());if(right)hooks.select([...right,...selected.slice(ids.length)]);});
   on('#sequence-frame','oninput',()=>{this.frame=Number(this.$('#sequence-frame').value)-1;this.render();});
   // Before a preview a smear points out a subject for the whole burst; after it, a brush adds to or erases from one photo.
   on('#sequence-brush-add','onclick',()=>{this.tool=this.tool==='add'?null:'add';this.render();});
   on('#sequence-brush-erase','onclick',()=>{this.tool=this.tool==='erase'?null:'erase';this.render();});
   on('#sequence-smear-undo','onclick',()=>{if(plan.ids&&plan.paint.length?plan.undoPaint():plan.undoStroke())this.changed();});
   on('#sequence-pieces-reset','onclick',()=>{plan.resetByPhoto();this.tool=null;this.changed();});
   on('#sequence-moments-reset','onclick',()=>{plan.resetMoments();this.changed();});
   const canvas=this.$('#sequence-canvas');
   if(canvas){
    const at=e=>{const r=canvas.getBoundingClientRect();return [(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height];};
    canvas.onpointerdown=e=>{
     if(hooks.busy()||!this.image)return;
     if(!this.tool){
      // Without a brush, a click on a subject's frame adds it to this photo or takes it out.
      const id=this.subjectAt(at(e));if(id===null)return;
      const problem=plan.togglePiece(this.frame,id);if(problem)hooks.toast(problem,true);this.changed();return;
     }
     this.drag=[at(e)];canvas.setPointerCapture?.(e.pointerId);this.draw();
    };
    canvas.onpointermove=e=>{if(!this.drag)return;this.drag.push(at(e));this.draw();};
    const finish=()=>{
     if(!this.drag)return;const points=this.drag;this.drag=null;
     const problem=plan.ids?plan.addPaint(this.frame,points,this.tool==='erase'):plan.addStroke(hooks.selected(),this.frame,points);
     if(problem)hooks.toast(problem,true);this.changed();
    };
    canvas.onpointerup=finish;canvas.onpointercancel=()=>{this.drag=null;this.draw();};
   }
   // The job list is refreshed by the page; this only notices when the awaited preview is done.
   const timer=global.setInterval?.(()=>this.observe(),1000);timer?.unref?.();
  }
  changed(){this.render();this.hooks.changed();}
  // The smallest box of a subject seen in this photo that holds the point, or null.
  subjectAt(point){
   let best=null,area=Infinity;
   for(const s of this.plan.subjects){
    const box=s.boxes?.[String(this.frame)];if(!box||point[0]<box[0]||point[0]>box[2]||point[1]<box[1]||point[1]>box[3])continue;
    const size=(box[2]-box[0])*(box[3]-box[1]);if(size<area){best=s.id;area=size;}
   }
   return best;
  }
  active(){return this.hooks.mode()==='sequence';}
  // Called whenever the studio controls are refreshed.
  sync(){
   const view=this.$('#studio-view');if(view)view.setAttribute('data-studio-mode',this.hooks.mode());
   if(this.plan.sync(this.hooks.selected()))this.refused=null;
   this.render();
  }
  async observe(){
   const pending=this.plan.pending;if(!pending||this.loading===pending.id)return;
   const job=(this.hooks.jobs()||[]).find(j=>j.id===pending.id);if(!job)return;
   if(job.status==='done'){
    this.loading=pending.id;
    try{
     const recipe=await this.hooks.recipe(pending.id);
     if(this.plan.pending?.id!==pending.id)return;
     // The subjects belong to the burst the preview was made from; a different selection starts over.
     if(same(pending.ids,this.plan.frames(this.hooks.selected()))&&this.plan.adopt(pending.id,recipe)){this.refused=null;this.changed();}
     else this.plan.pending=null;
    }
    catch(e){this.hooks.toast('预览的主体列表没有读到：'+e.message,true);this.plan.pending=null;}
    finally{this.loading=null;}
   }else if(job.status==='error'||job.status==='cancelled'||job.status==='interrupted'){
    this.plan.pending=null;this.refused=job.status==='error'?{code:job.refusal||'',text:job.error||''}:null;this.render();
   }
  }
  render(){
   if(!this.$('#sequence-field'))return;
   const plan=this.plan,selected=this.hooks.selected(),ids=plan.frames(selected),assets=this.hooks.assets()||[],busy=this.hooks.busy(),$=this.$;
   const set=(id,key,value)=>{const el=$(id);if(el&&el[key]!==value)el[key]=value;};
   set('#sequence-count','value',String(plan.count));set('#sequence-shadows','checked',plan.shadows);set('#sequence-order','value',plan.order);set('#sequence-empty-last','checked',plan.emptyLast);
   for(const id of ['#sequence-count','#sequence-shadows','#sequence-order','#sequence-empty-last'])set(id,'disabled',busy);
   const emptyName=plan.empty(selected)?assets.find(a=>a.id===plan.empty(selected))?.name||'最后一张':'';
   set('#sequence-empty-note','textContent',emptyName?'空场照片：'+emptyName+'。它只用来做背景，不算进连拍。':'原地动作（跳跃、挥拍）需要一张同机位、没有主体的空场照片：把它选在最后，再勾选这一项。');
   const disorder=plan.outOfOrder(selected,assets);
   set('#sequence-order-note','hidden',!disorder);set('#sequence-sort','hidden',!disorder);
   if(!this.active())return;
   this.frame=Math.max(0,Math.min(this.frame,ids.length-1));
   const slider=$('#sequence-frame');if(slider){slider.max=String(Math.max(1,ids.length));slider.value=String(this.frame+1);slider.disabled=ids.length<2;}
   const name=assets.find(a=>a.id===ids[this.frame])?.name||'';
   let here='';
   if(plan.ids){
    const subjects=plan.photoSubjects(this.frame),painted=plan.paint.filter(s=>s.frame===this.frame),added=painted.filter(s=>!s.erase).length,erased=painted.length-added;
    const parts=[...(subjects.length?['主体 '+subjects.join('、')]:[]),...(added?['涂抹加入 '+added+' 笔']:[]),...(erased?['擦除 '+erased+' 笔']:[])];
    here=subjects.length||added?' · 拼进成图：'+parts.join('，'):' · 这张不用'+(erased?'（擦除 '+erased+' 笔）':'');
   }
   set('#sequence-frame-label','textContent',ids.length?'第 '+(this.frame+1)+' / '+ids.length+' 张'+(name?' · '+name:'')+here:'尚未选片');
   if(!plan.ids&&this.tool==='erase')this.tool=null;
   const add=$('#sequence-brush-add'),erase=$('#sequence-brush-erase');
   if(add){add.setAttribute('aria-pressed',String(this.tool==='add'));add.textContent=this.tool==='add'?'完成涂抹':plan.ids?'涂抹加入这张':'涂抹指出主体';add.disabled=busy||!ids.length;}
   if(erase){erase.setAttribute('aria-pressed',String(this.tool==='erase'));erase.textContent=this.tool==='erase'?'完成擦除':'涂抹擦除这张';erase.disabled=busy||!plan.ids;}
   set('#sequence-smear-undo','disabled',busy||!(plan.ids&&plan.paint.length||plan.strokes.length));
   set('#sequence-pieces-reset','hidden',!plan.byPhoto());
   let note;
   if(!plan.ids)note=plan.strokes.length?'已涂抹 '+plan.strokes.length+' 处（第 '+[...new Set(plan.strokes.map(s=>s.frame+1))].join('、')+' 张）。重新预览后，涂到的物体会列为主体并保留。':this.tool==='add'?'在这一张上沿着要保留的物体粗略画一笔，不需要画准。':'主体没有被列出来时，可以翻到它清楚的一张，涂抹指给程序看。';
   else if(this.tool==='add')note='在这一张上粗略涂过想要的部分：涂到的物体整个加进来，涂到的背景也照原样贴上。只影响这一张。';
   else if(this.tool==='erase')note='在这一张上涂掉不想要的部分，只影响这一张。';
   else note='逐张挑选：翻到任意一张，点主体的框把它加进这张或去掉；也可以用涂抹加入或擦除。实线框是这张会拼进成图的主体。';
   set('#sequence-smear-note','textContent',note);
   let status=plan.summary();
   if(!status)status=this.refused?.text?'上次预览没有完成：'+this.refused.text:plan.pending?'正在生成预览，完成后这里会列出识别到的主体。':'先点“先看预览”：程序会找出画面里移动的主体，列在这里让你选择保留哪些。';
   set('#sequence-status','textContent',status);
   const subjects=$('#sequence-subjects');
   if(subjects){
    const html=plan.subjects.map(s=>{
     const frame=s.anchor.frame,box=s.boxes?.[String(frame)],id=ids[frame];
     const thumb='<span class="sequence-thumb"'+(box&&id?' data-sequence-thumb="'+s.id+'"':'')+'></span>';
     return '<label class="sequence-subject"><input type="checkbox" data-sequence-subject="'+s.id+'"'+(plan.isKept(s.id)?' checked':'')+(busy?' disabled':'')+'>'+thumb+'<span><b>主体 '+s.id+'</b><small>出现在 '+s.frames.length+' 张里'+(s.default?' · 最显著':'')+(s.merged_frames?.length?' · '+s.merged_frames.length+' 张与别的物体贴在一起':'')+'</small></span></label>';
    }).join('');
    if(subjects.innerHTML!==html){
     subjects.innerHTML=html;
     for(const box of subjects.querySelectorAll('[data-sequence-subject]'))box.onchange=()=>{const problem=plan.toggle(Number(box.dataset.sequenceSubject));if(problem)this.hooks.toast(problem,true);this.changed();};
     for(const thumb of subjects.querySelectorAll('[data-sequence-thumb]')){
      const s=plan.subjects.find(s=>s.id===Number(thumb.dataset.sequenceThumb)),frame=s.anchor.frame;
      Object.assign(thumb.style,thumbStyle(s.boxes[String(frame)],plan.size),{backgroundImage:'url("/preview/'+encodeURIComponent(ids[frame])+'")'});
     }
    }
   }
   const strip=$('#sequence-moments');
   if(strip){
    const byPhoto=plan.byPhoto(),available=new Set(byPhoto?ids.map((_,frame)=>frame):plan.available()),current=new Set((byPhoto?plan.pieceFrames():plan.current())||[]);
    const html=plan.ids?ids.map((_,frame)=>'<button type="button" class="sequence-moment" data-sequence-moment="'+frame+'" aria-pressed="'+current.has(frame)+'" aria-label="第 '+(frame+1)+' 张'+(current.has(frame)?'，已选为瞬间':'')+'"'+(available.has(frame)&&!busy?'':' disabled')+'>'+(frame+1)+'</button>').join(''):'';
    if(strip.innerHTML!==html){strip.innerHTML=html;for(const button of strip.querySelectorAll('[data-sequence-moment]'))button.onclick=()=>{const frame=Number(button.dataset.sequenceMoment),problem=plan.toggleMoment(frame);if(problem)this.hooks.toast(problem,true);else this.frame=frame;this.changed();};}
    set('#sequence-moments-note','textContent',!plan.ids?'':byPhoto?'高亮的照片会拼进成图。点数字整张加入或去掉；各张里具体贴哪些部分，在上面的照片上调整。':plan.keptChanged()?'保留的主体改了，瞬间会重新挑选；也可以直接点数字自己选。':plan.moments?'这是你自己选的瞬间。':'高亮的是自动挑选的瞬间；点数字可以增减，灰色的那几张里没有这个主体。');
    set('#sequence-moments-reset','hidden',byPhoto||!plan.moments);
   }
   this.load(ids[this.frame]);
  }
  load(id){
   if(!id){this.image=null;this.imageId=null;this.draw();return;}
   if(this.imageId===id){this.draw();return;}
   const epoch=++this.epoch,Picture=global.Image;if(!Picture)return;
   const image=new Picture();this.imageId=id;this.image=null;
   image.onload=()=>{if(epoch===this.epoch){this.image=image;this.draw();}};
   image.onerror=()=>{if(epoch===this.epoch){this.image=null;this.draw();}};
   image.src='/preview/'+encodeURIComponent(id);this.draw();
  }
  draw(){
   const canvas=this.$('#sequence-canvas'),context=canvas?.getContext?.('2d');if(!context)return;
   const image=this.image,width=image?.naturalWidth||image?.width||640,height=image?.naturalHeight||image?.height||427;
   if(canvas.width!==width)canvas.width=width;if(canvas.height!==height)canvas.height=height;
   context.clearRect(0,0,width,height);
   if(image)context.drawImage(image,0,0,width,height);
   canvas.classList.toggle('sequence-smearing',!!this.tool);
   const plan=this.plan,line=Math.max(2,width/320);
   context.lineWidth=line;context.font=Math.round(line*7)+'px sans-serif';
   for(const s of plan.subjects){
    const box=s.boxes?.[String(this.frame)];if(!box)continue;
    const kept=plan.ids?plan.photoSubjects(this.frame).includes(s.id):plan.checked.has(s.id);context.strokeStyle=kept?'#f2b632':'rgba(255,255,255,.75)';context.setLineDash(kept?[]:[line*3,line*3]);
    context.strokeRect(box[0]*width,box[1]*height,(box[2]-box[0])*width,(box[3]-box[1])*height);
    context.setLineDash([]);context.fillStyle=context.strokeStyle;context.fillText(String(s.id),box[0]*width+line,Math.max(line*7,box[1]*height-line*2));
   }
   // Smears that point out a subject in orange, strokes that add to this photo in green, erasing in red.
   const strokes=[...plan.strokes.filter(s=>s.frame===this.frame).map(s=>[s.points,'rgba(240,150,40,.8)']),
    ...plan.paint.filter(s=>s.frame===this.frame).map(s=>[s.points,s.erase?'rgba(230,60,60,.75)':'rgba(70,200,110,.7)'])];
   if(this.drag)strokes.push([this.drag,this.tool==='erase'?'rgba(230,60,60,.75)':plan.ids?'rgba(70,200,110,.7)':'rgba(240,150,40,.8)']);
   context.lineWidth=2*BRUSH*Math.max(width,height);context.lineCap='round';context.lineJoin='round';
   for(const [points,colour] of strokes){context.strokeStyle=colour;context.beginPath();points.forEach((p,index)=>index?context.lineTo(p[0]*width,p[1]*height):context.moveTo(p[0]*width,p[1]*height));if(points.length===1)context.lineTo(points[0][0]*width+.01,points[0][1]*height);context.stroke();}
  }
 }
 const api={SequencePlan,SequenceView,thumbStyle,MIN_FRAMES,MAX_FRAMES,WARNINGS};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 // One plan per page, shared by the studio controls, drafts and submission.
 else{api.plan=new SequencePlan();global.PhotoDockSequence=api;}
})(typeof window!=='undefined'?window:globalThis);
