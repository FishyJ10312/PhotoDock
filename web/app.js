'use strict';
/* PhotoDock comparison controller begin */
'use strict';
(function(global){
 function trapDialogFocus(root){
  root.addEventListener('keydown',event=>{
   if(event.key!=='Tab'||event.altKey||event.ctrlKey||event.metaKey||!root.open)return;
   const controls=Array.from(root.querySelectorAll('button,a[href],input,select,textarea,[tabindex]'))
    .filter(el=>!el.matches(':disabled')&&el.tabIndex>=0&&el.getClientRects().length>0);
   const index=controls.indexOf(root.ownerDocument.activeElement);
   if(!controls.length){event.preventDefault();root.focus();}
   else if(event.shiftKey&&(index<=0)){event.preventDefault();controls.at(-1).focus();}
   else if(!event.shiftKey&&(index<0||index===controls.length-1)){event.preventDefault();controls[0].focus();}
  });
 }
 function layout(width,height,availableWidth,availableHeight,mode){
  if(![width,height,availableWidth,availableHeight].every(n=>Number.isFinite(n)&&n>0))throw Error('图像尺寸无效');
  const scale=mode==='100'?1:Math.min(1,availableWidth/width,availableHeight/height);
  return {scale,width:width*scale,height:height*scale};
 }
 function inspectionGrid(width,height,availableWidth,availableHeight){
  layout(width,height,availableWidth,availableHeight,'100');
  const axis=(length,visible)=>{
   const end=Math.max(0,length-visible),steps=Math.ceil(end/Math.max(1,visible*.85));
   return Array.from({length:steps+1},(_,i)=>steps?end*i/steps:0);
  };
  const xs=axis(width,availableWidth),ys=axis(height,availableHeight);
  return ys.flatMap((y,row)=>xs.map((x,column)=>({x,y,row:row+1,column:column+1})));
 }
 function reviewMessage(recipe){
  if(Array.isArray(recipe.replacements)&&recipe.replacements.length){
   const reports=recipe.fusion_report?.replacements||[],flagged=reports.map((r,i)=>({r,i})).filter(x=>x.r.review?.length);
   const reasons={seam:'接缝与周围差异较大',low_shift_confidence:'局部对齐把握不足',global_alignment_failed:'整张对齐失败，只做了局部对齐'};
   return '已用其他照片的真实像素替换 '+reports.length+' 处。'+(flagged.length?flagged.map(({r,i})=>(Number.isInteger(r.person)?'第 '+(r.person+1)+' 人':'区域 '+(i+1))+'：'+r.review.map(k=>reasons[k]||k).join('、')).join('；')+'。请放大到 100% 检查这些位置，必要时换一张来源。':'请放大到 100% 检查发际、领口和背景是否有重影。');
  }
  if(recipe.remove_brush)return '已按确认的画笔选区，从其他照片恢复真实背景。'+(recipe.remove_brush.tracking?'主图选区已追踪到其他来源照片，并叠加各帧手工修正；追踪仍可能漏选或误选，请检查轮架、腿脚与阴影。':'本次使用逐帧手工涂选，未自动追踪；请检查未涂选照片中的同一主体。')+(recipe.preserve_motion?'流水保留实际可见时段的平均。':'')+'背景始终被遮住时会保留原采样，请检查残影。';
  const match=recipe.fusion_report?.exposure_match,frames=Array.isArray(recipe.alignment)?recipe.alignment:[];
  const ev=i=>{const v=frames[i]?.exposure_match?.ev;return Number.isFinite(v)?'（'+(v>0?'+':'')+v.toFixed(1)+' EV）':'';};
  const excluded=(match?.frames_excluded||[]).map(i=>'第 '+(i+1)+' 张'+ev(i)).join('、'),unmatched=(match?.frames_left_unchanged||[]).map(i=>'第 '+(i+1)+' 张').join('、');
  const exposure=(excluded?excluded+'与主图曝光相差太大（自动匹配范围是比主图暗 2 EV 以内、亮 1 EV 以内），未参与合成；如果光线一直在变，可换一张亮度居中的主图，或关闭曝光匹配按原样平均。':'')+(unmatched?unmatched+'缺少可比较的稳定背景，未做曝光匹配，请检查亮度是否一致。':'');
  return exposure+(recipe.fusion==='deghost'?'人物按主图姿态保留，背景利用一致的帧降噪；未露出的背景不会凭空补出。运动处可能保留主图噪点或拍摄模糊。':recipe.remove_people?'人物从其他帧中移除；背景始终被遮住或模型漏识别时仍可能留下残影。'+(recipe.preserve_motion?'流水由可见背景采样连续叠加；遮挡处有效曝光时间较短。':'')+(recipe.clean_roi?'选区外保留连续拖影。':'')+(recipe.fusion_report?.person_model?.small_people?.boxes_over_limit>0?'人群密集，部分目标未进行额外细化。':'')+'请检查人物边缘、阴影和背景细节。':recipe.fusion==='clean'?'请检查残影：人物若在多数帧遮住同一背景，仍可能留下轮廓或双腿。异常采样比例低也可能有残影，先逐区查看。':'');
 }
 class ComparisonViewer{
  constructor(root){
   this.root=root;this.job=null;this.side='split';this.mode='fit';this.epoch=0;
   trapDialogFocus(root);
   this.viewport=root.querySelector('#compare-viewport');this.surface=root.querySelector('#compare-surface');
   this.result=root.querySelector('#compare-result');this.reference=root.querySelector('#compare-reference');
   this.status=root.querySelector('#compare-status');this.note=root.querySelector('#compare-note');
   this.title=root.querySelector('#compare-title');this.range=root.querySelector('#compare-range');this.value=root.querySelector('#compare-value');this.info=root.querySelector('#compare-info');this.split=50;
   this.review=root.querySelector('#compare-review');
   this.inspector={start:root.querySelector('#inspect-start'),previous:root.querySelector('#inspect-previous'),next:root.querySelector('#inspect-next'),status:root.querySelector('#inspect-status')};
   this.inspection=null;
   if(this.inspector.start){
    this.inspector.start.onclick=()=>{this.inspection=null;this.show('result');this.inspect(0);};
    this.inspector.previous.onclick=()=>this.inspect(-1);this.inspector.next.onclick=()=>this.inspect(1);
    this.viewport.addEventListener('scroll',()=>{
     const p=this.inspection?.points[this.inspection.index];
     if(p&&(Math.abs(this.viewport.scrollLeft-p.x)>2||Math.abs(this.viewport.scrollTop-p.y)>2))this.resetInspection('已自由移动；可重新开始逐区查看。');
    });
   }
   this.range.oninput=()=>{this.split=Number(this.range.value);this.side='split';this.show('split');};
   this.buttons={reference:root.querySelector('#compare-show-reference'),result:root.querySelector('#compare-show-result'),fit:root.querySelector('#compare-fit'),native:root.querySelector('#compare-zoom')};
   this.buttons.reference.onclick=()=>this.show('reference');this.buttons.result.onclick=()=>this.show('result');
   this.buttons.fit.onclick=()=>this.zoom('fit');this.buttons.native.onclick=()=>this.zoom('100');
   // Double-click: 100% at that point, again to fit.
   this.viewport.ondblclick=event=>{
    if(!this.width)return;
    if(this.mode==='100'){this.zoom('fit');return;}
    const rect=this.surface.getBoundingClientRect(),px=(event.clientX-rect.left)/this.scale,py=(event.clientY-rect.top)/this.scale;
    this.mode='100';this.resetInspection();this.resize();
    const aw=Math.max(1,this.viewport.clientWidth-32),ah=Math.max(1,this.viewport.clientHeight-32);
    this.viewport.scrollLeft=Math.max(0,px*this.scale-aw/2);this.viewport.scrollTop=Math.max(0,py*this.scale-ah/2);
   };
   root.querySelector('#compare-close').onclick=()=>root.close();
   root.addEventListener('close',()=>this.clear());
   root.addEventListener('keydown',event=>{
    if(event.altKey||event.ctrlKey||event.metaKey||event.shiftKey)return;
    if(event.target===this.range)return;
    const key=event.key.toLowerCase();
    if(key==='arrowleft'){event.preventDefault();this.show('reference');}
    else if(key==='arrowright'){event.preventDefault();this.show('result');}
    else if(key==='f'){event.preventDefault();this.zoom('fit');}
    else if(key==='1'){event.preventDefault();this.zoom('100');}
   });
   if(global.addEventListener)global.addEventListener('resize',()=>{if(root.open&&this.width)this.resize();});
   if(global.ResizeObserver)new global.ResizeObserver(()=>{if(root.open&&this.width)this.resize();}).observe(this.viewport);
  }
  async open(job){
   if(this.root.open&&this.job?.id===job.id)return;
   const epoch=++this.epoch;
   this.returnFocus=this.root.ownerDocument?.activeElement;
   this.returnControl=this.returnFocus?.getAttribute?.('data-compare')===job.id?'data-compare':'data-view-result';
   this.returnContainer=this.returnFocus?.closest?.('#jobs,#history-jobs')?.id||'jobs';
   this.job=job;this.side='split';this.split=50;this.range.value=50;this.mode='fit';this.width=0;this.scale=1;this.info.textContent='正在读取合成信息…';
   this.resetInspection();if(this.review){this.review.textContent='';this.review.hidden=true;}
   this.surface.classList.add('hidden');this.status.textContent='正在加载图像…';this.note.textContent='';
   this.title.textContent=(job.preview?'预览':'成片')+'对照 · '+job.id.slice(0,6);
   for(const button of Object.values(this.buttons))button.disabled=true;
   if(!this.root.open)this.root.showModal();
   this.result.src='/export/'+encodeURIComponent(job.id)+'?file=display';
   if(job.can_compare)this.reference.src='/export/'+encodeURIComponent(job.id)+'?file=reference';else this.reference.removeAttribute('src');
   try{
    await Promise.all([this.result.decode(),...(job.can_compare?[this.reference.decode()]:[])]);
    if(epoch!==this.epoch||!this.root.open)return;
    this.width=this.result.naturalWidth;this.height=this.result.naturalHeight;
    if(!this.width||!this.height)throw Error('图像尺寸无效');
    if(job.reference_fullres&&(this.reference.naturalWidth!==this.width||this.reference.naturalHeight!==this.height))throw Error('主图与成片尺寸不一致，无法可靠对照');
    this.note.textContent=!job.can_compare?'此旧任务没有主图对照文件。':!job.reference_fullres?'旧任务主图为 JPEG，可能为低分辨率缩略图；100% 不用于验收主图细节。':'100% 按成片像素显示；主图与成片使用相同尺寸和坐标。';
    if(job.preview&&job.draftNotice)this.note.textContent+=' '+job.draftNotice;
    this.surface.classList.remove('hidden');for(const button of Object.values(this.buttons))button.disabled=false;
    this.buttons.reference.disabled=!job.can_compare;
    this.viewport.scrollLeft=this.viewport.scrollTop=0;this.resize();this.show(job.can_compare?'split':'result');this.viewport.focus();this.readRecipe(job.id,epoch);
   }catch(error){if(epoch===this.epoch){this.status.textContent='图像加载未完成：'+error.message;this.surface.classList.add('hidden');}}
  }
  resize(){
   if(!this.width)return;
   const availableWidth=Math.max(1,this.viewport.clientWidth-32),availableHeight=Math.max(1,this.viewport.clientHeight-32);
   const size=layout(this.width,this.height,availableWidth,availableHeight,this.mode);
   this.scale=size.scale;this.surface.classList.toggle('pixel-view',this.mode==='100');this.surface.style.width=size.width+'px';this.surface.style.height=size.height+'px';
   if(this.inspection&&(this.inspection.width!==availableWidth||this.inspection.height!==availableHeight))this.resetInspection('窗口大小已变化；请重新开始逐区查看。');
   if(this.inspector.start)this.inspector.start.disabled=false;
   this.buttons.fit.setAttribute('aria-pressed',String(this.mode==='fit'));this.buttons.native.setAttribute('aria-pressed',String(this.mode==='100'));
   this.describe();
  }
  zoom(mode){
   if(!this.width)return;
   this.resetInspection();
   const aw=Math.max(1,this.viewport.clientWidth-32),ah=Math.max(1,this.viewport.clientHeight-32);
   const cx=this.width*this.scale<=aw?this.width/2:(this.viewport.scrollLeft+aw/2)/this.scale;
   const cy=this.height*this.scale<=ah?this.height/2:(this.viewport.scrollTop+ah/2)/this.scale;
   this.mode=mode;this.resize();
   this.viewport.scrollLeft=mode==='fit'?0:Math.max(0,cx*this.scale-aw/2);
   this.viewport.scrollTop=mode==='fit'?0:Math.max(0,cy*this.scale-ah/2);
  }
  resetInspection(message='按 100% 逐区查看。'){
   this.inspection=null;
   if(!this.inspector.start)return;
   this.inspector.start.disabled=!this.width;this.inspector.previous.disabled=this.inspector.next.disabled=true;
   this.inspector.status.textContent=message;
  }
  inspect(direction){
   if(!this.width||!this.inspector.start)return;
   this.mode='100';this.resize();
   const width=Math.max(1,this.viewport.clientWidth-32),height=Math.max(1,this.viewport.clientHeight-32);
   if(!this.inspection)this.inspection={points:inspectionGrid(this.width,this.height,width,height),index:0,width,height};
   else this.inspection.index=Math.max(0,Math.min(this.inspection.points.length-1,this.inspection.index+direction));
   const state=this.inspection,p=state.points[state.index];
   this.viewport.scrollLeft=p.x;this.viewport.scrollTop=p.y;
   this.inspector.previous.disabled=state.index===0;this.inspector.next.disabled=state.index===state.points.length-1;
   this.inspector.status.textContent=`区域 ${state.index+1} / ${state.points.length} · 第 ${p.row} 行，第 ${p.column} 列${state.index===state.points.length-1?' · 已到最后区域，效果请自行判断':''}`;
  }
  show(side){
   if(!this.width||(side==='reference'&&!this.job.can_compare))return;
   this.side=side;if(side==='reference')this.split=0;else if(side==='result')this.split=100;
   this.range.value=this.split;this.range.disabled=!this.job.can_compare;this.value.textContent=this.split+'%';
   this.result.classList.toggle('hidden',this.split===0);this.reference.classList.toggle('hidden',!this.job.can_compare);
   this.result.style.clipPath=`inset(0 ${100-this.split}% 0 0)`;this.surface.style.setProperty('--split',this.split+'%');
   this.buttons.reference.setAttribute('aria-pressed',String(this.split===0));this.buttons.result.setAttribute('aria-pressed',String(this.split===100));this.describe();
  }
  describe(){this.status.textContent=(this.side==='reference'?'主图':this.side==='result'?'成片':'成片 '+this.split+'% / 主图')+' · '+this.width+' × '+this.height+' · '+Math.round(this.scale*100)+'%';}
  async readRecipe(id,epoch){
   try{const response=await global.fetch('/export/'+encodeURIComponent(id)+'?file=recipe');if(!response.ok)throw Error('参数未能读取');const recipe=await response.json();if(epoch!==this.epoch)return;
    const reports=(recipe.alignment||[]).filter(x=>x.inliers),minimum=reports.length?Math.min(...reports.map(x=>x.inliers)):null;
    this.info.textContent=`${recipe.width} × ${recipe.height} · ${recipe.ids.length} 张 · ${recipe.fusion==='clean'?'清除偶发物体':recipe.fusion==='deghost'?'人物去重影 · 保留主图姿态':'线性光融合'}${recipe.remove_people?' · 本机人像清除':''}${recipe.small_people?' · 小人物增强':''}${recipe.preserve_motion?' · 保留流水拖影':''}${recipe.clean_roi?' · 局部清除，框外连续拖影':''}${recipe.shadow_cleanup?(recipe.preserve_motion?' · 人物附着阴影清理':' · 暗部残影优先（可能保留更多噪点）'):''}${minimum!==null?' · 每帧至少 '+minimum+' 个背景匹配点':''}${recipe.fusion_report?.rejected_fraction!==undefined?' · 剔除 '+(recipe.fusion_report.rejected_fraction*100).toFixed(1)+'% 异常采样':''}${recipe.fusion_report?.fallback_pixels>0?' · '+recipe.fusion_report.fallback_pixels+' 个像素缺少一致采样，保留主图，请检查残影':''}。`;
    if(this.review){this.review.textContent=reviewMessage(recipe);this.review.hidden=!this.review.textContent;}
   }catch(error){if(epoch===this.epoch)this.info.textContent='参数暂时无法读取，图像仍可对照。';}
  }
  clear(){
   const id=this.job?.id;
   ++this.epoch;this.job=null;this.width=0;this.result.removeAttribute('src');this.reference.removeAttribute('src');
   this.resetInspection();if(this.review){this.review.textContent='';this.review.hidden=true;}
   this.surface.classList.add('hidden');
   if(this.returnFocus?.isConnected)this.returnFocus.focus();
   else{
    const doc=this.root.ownerDocument,container=doc?.querySelector?.('#'+this.returnContainer);
    const replacement=Array.from(container?.querySelectorAll('['+this.returnControl+']')||[]).find(el=>el.getAttribute(this.returnControl)===id);
    const fallback=doc?.querySelector?.(this.returnContainer==='history-jobs'?'#history-close':'#job-history-open');
    (replacement||fallback)?.focus();
   }
  }
 }
 const api={layout,inspectionGrid,reviewMessage,ComparisonViewer,trapDialogFocus};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 else global.PhotoDockCompare=api;
})(globalThis);

/* PhotoDock comparison controller end */
/* PhotoDock job history begin */
(function(global){
 class JobCancellation{
  constructor({post,onChange,announce}){
   this.post=post;this.onChange=onChange;this.announce=announce;
   this.pending=new Set();this.requested=new Set();this.tracked=new Set();this.messages=new Map();this.terminals=new Map();
  }
  isPending(id){return this.pending.has(id);}
  message(id){return this.messages.get(id)||'';}
  terminalMessage(job){return job.status==='cancelled'?'已停止处理，原片、草稿和已完成成片保留。'+(job.error?' '+job.error:''):job.status==='done'?'处理已完成，成片保留。':'任务未完成：'+(job.error||'请查看处理记录。');}
  observe(jobs){
   for(const job of jobs){
    if(!this.tracked.has(job.id)||!['cancelled','done','error','interrupted'].includes(job.status))continue;
    const previous=this.terminals.get(job.id),changed=previous?.status!==job.status||previous?.error!==job.error;
    this.terminals.set(job.id,{...job,can_cancel:false,phase:job.status});this.requested.delete(job.id);
    const text=this.terminalMessage(job);this.messages.set(job.id,text);
    if(changed)this.announce(text);
   }
  }
  view(job){
   if(this.terminals.has(job.id))return {...job,...this.terminals.get(job.id),can_cancel:false};
   return this.requested.has(job.id)?{...job,status:'cancelling',phase:'cancelling',can_cancel:false}:job;
  }
  async request(id){
   if(typeof id!=='string'||!/^[0-9a-f]{32}$/.test(id)){this.announce('停止任务编号无效，请刷新处理记录。');return;}
   if(this.pending.has(id))return;
   this.pending.add(id);this.tracked.add(id);this.messages.set(id,'正在请求停止…');this.onChange();
   try{
    const result=await this.post('/api/jobs/'+encodeURIComponent(id)+'/cancel',{});
    if(!result||result.id!==id||typeof result.accepted!=='boolean'||!['queued','running','cancelling','cancelled','done','error','interrupted'].includes(result.status)
       ||(result.accepted&&!['cancelling','cancelled'].includes(result.status)))throw Error('停止回复不完整');
    if(result.accepted&&result.status==='cancelling')this.requested.add(id);
    if(result.status==='cancelled')this.terminals.set(id,{id,status:'cancelled',phase:'cancelled',can_cancel:false});
    const terminal=this.terminals.get(id);
    const text=terminal?this.terminalMessage(terminal):result.accepted?'正在停止，等待当前步骤结束并释放资源。':result.reason||'处理已完成，请查看结果。';
    this.messages.set(id,text);this.announce(text);
   }catch(error){
    const terminal=this.terminals.get(id);
    const text=terminal?this.terminalMessage(terminal):'停止请求尚未确认，任务可能继续处理；可刷新状态或重试。';
    this.messages.set(id,text);this.announce(text);
   }finally{this.pending.delete(id);this.onChange();}
  }
 }
 class JobHistory{
  constructor(root,render){
   this.root=root;this.render=render;this.epoch=0;this.index=0;this.cursors=[null];this.next=null;this.loading=false;this.jobs=[];
   global.PhotoDockCompare?.trapDialogFocus(root);
   this.status=root.querySelector('#history-status');
   this.newer=root.querySelector('#history-newer');this.older=root.querySelector('#history-older');this.retry=root.querySelector('#history-refresh');
   this.newer.onclick=()=>{if(!this.loading&&this.index>0)return this.load(this.cursors[this.index-1],this.index-1);};
   this.older.onclick=()=>{if(!this.loading&&this.next)return this.load(this.next,this.index+1);};
   this.retry.onclick=()=>{if(!this.loading)return this.load(this.cursors[this.index],this.index);};
   root.querySelector('#history-close').onclick=()=>root.close();
   root.addEventListener('close',()=>{++this.epoch;this.loading=false;this.render([]);root.ownerDocument?.querySelector('#job-history-open')?.focus();});
  }
  open(){if(this.root.open)return;this.index=0;this.cursors=[null];this.next=null;this.render([]);this.root.showModal();return this.load(null,0);}
  async load(cursor,index){
   const doc=this.root.ownerDocument;
   const pageFocus=[this.newer,this.older,this.retry].includes(doc?.activeElement)?doc.activeElement:null;
   const epoch=++this.epoch;this.loading=true;this.newer.disabled=this.older.disabled=this.retry.disabled=true;this.status.textContent='正在读取历史记录…';
   try{
    const response=await global.fetch('/api/jobs'+(cursor===null?'':'?before='+encodeURIComponent(cursor)));
    const data=await response.json();
    if(!response.ok)throw Error(response.status===404?'历史功能尚未加载，请正常重启新版后再试':data.error||'无法读取历史记录，请确认服务已更新后重试');
    if(!Array.isArray(data.jobs))throw Error('历史记录格式无效，请重试');
    if(epoch!==this.epoch||!this.root.open)return;
    this.cursors=this.cursors.slice(0,index);this.cursors[index]=cursor;this.index=index;this.next=data.next_cursor;
    this.jobs=data.jobs;this.render(data.jobs);this.status.textContent='第 '+(index+1)+' 页 · '+data.jobs.length+' 条记录 · 含成片、预览和未完成任务';
   }catch(error){if(epoch===this.epoch&&this.root.open)this.status.textContent=error.message;}
   finally{if(epoch===this.epoch){
    this.loading=false;this.newer.disabled=this.index===0;this.older.disabled=!this.next;this.retry.disabled=false;
    if(pageFocus&&this.root.open&&(doc.activeElement===doc.body||doc.activeElement===this.root)){
     [pageFocus,this.newer,this.older,this.retry].find(button=>!button.disabled)?.focus();
    }
   }}
  }
 }
 const api={JobHistory,JobCancellation};if(typeof module!=='undefined'&&module.exports)module.exports=api;else global.PhotoDockJobs=api;
})(globalThis);
/* PhotoDock job history end */
const $ = (s) => document.querySelector(s);
let token = $('meta[name="photodock-token"]').content;
let sessionRenewal=null;
// faceFocus: person being looked at in the face board, outlined on the main photo.
let faceFocus = null; const faceBoardOpen = new Set(), faceGroupsShown = new Set();
let state = null, pageVersion = (typeof document!=='undefined'&&document.querySelector?.('meta[name="photodock-version"]')?.content)||null, libraryBrowser = null, recentAssets = [], view = 'inbox', selected = [], roi = null, canvasImage = null, dragStart = null, dragPointerId = null, canvasLoadEpoch = 0, canvasMainId = null, canvasLoadingId = null, canvasLoadError = false, serviceOnline = false, composeSubmitting = false, composeSyncPending = false, lastPreviewRequest = null, selectedNames = new Map(), brushEditor = null, brushWasEnabled = false, reviewViewer = null, draftManager = null, reviewFromLibrary = false, reviewRatingsChanged = false, batchRatings = null, autoXmp = null;
const LABEL_NAMES={red:'红',yellow:'黄',green:'绿',blue:'蓝',purple:'紫'};
let lastAssets = '', lastJobs = '', credentials = null, toastTimer;
const comparison = new PhotoDockCompare.ComparisonViewer($('#compare-dialog'));
const jobHistory = new PhotoDockJobs.JobHistory($('#job-history-dialog'),jobs=>renderJobList(jobs,$('#history-jobs'),'暂无处理记录。'));
$('#job-history-open').onclick=()=>jobHistory.open();
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const bytes = n => n >= 1024**3 ? (n/1024**3).toFixed(2)+' GB' : n >= 1024**2 ? (n/1024**2).toFixed(1)+' MB' : Math.round(n/1024)+' KB';
function toast(msg, error=false){const el=$('#toast'); el.textContent=msg; el.className='toast'+(error?' error':''); clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.classList.add('hidden'),6000);}
const jobCancellation=new PhotoDockJobs.JobCancellation({
 post:(path,body)=>api(path,body),
 onChange:()=>{if(state)renderJobs();if(jobHistory.root.open)renderJobList(jobHistory.jobs,$('#history-jobs'),'暂无处理记录。');},
 announce:message=>{if(jobHistory.root.open){const feedback=$('#history-job-action-status');if(feedback)feedback.textContent=message;}else toast(message);}
});
async function renewLocalSession(){
 if(!sessionRenewal)sessionRenewal=(async()=>{
  const response=await fetch('/',{cache:'no-store'});if(!response.ok)throw Error('本地服务尚未就绪，请稍后重试；本页编辑保留');
  const html=await response.text(),fresh=new DOMParser().parseFromString(html,'text/html').querySelector('meta[name="photodock-token"]')?.content;
  if(!fresh||!/^[A-Za-z0-9_-]{32,}$/.test(fresh))throw Error('本地会话未能恢复，请重新打开 Photo Quay；本页编辑保留');
  token=fresh;$('meta[name="photodock-token"]').content=fresh;
 })().finally(()=>{sessionRenewal=null;});
 return sessionRenewal;
}
async function api(path,data){
 try{
 // Serialize once: renewing the local session must not widen a captured selection.
 const body=JSON.stringify(data||{}),send=()=>fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':token},body});
 let response=await send(),result=await response.json();
 // The server rejects this request before any business mutation. Never replay a
 // lost/uncertain response, only this explicit pre-admission authentication failure.
 if(response.status===403&&result.error==='Invalid local session'){await renewLocalSession();response=await send();result=await response.json();}
 if(!response.ok)throw Error(result.error||'操作未完成');return result;
 }finally{if(path==='/api/review/rating')autoXmp?.observeIntent([data?.id]);else if(path==='/api/review/ratings')autoXmp?.observeIntent((data?.items||[]).map(a=>a.id));}
}
const guarded = fn => async (...args) => {try {await fn(...args);}catch(e){toast(e.message,true);}};
autoXmp=typeof PhotoDockAutoXmp!=='undefined'?new PhotoDockAutoXmp.AutoXmpStatus(document,api):null;
const xmpSync=typeof PhotoDockXmp!=='undefined'?new PhotoDockXmp.XmpSync(document,api):null;
$('#batch-xmp-sync').onclick=()=>{if(batchRatings&&!batchRatings.busy&&batchRatings.selected.size)xmpSync?.open([...batchRatings.selected.values()]);};
const assetDetails=typeof PhotoDockAssetDetails!=='undefined'?new PhotoDockAssetDetails.AssetDetails(document,api):null;
if(typeof PhotoDockLibrary!=='undefined')libraryBrowser=new PhotoDockLibrary.LibraryBrowser(document,api,()=>{if(state){state.assets=libraryBrowser.merge(recentAssets);renderAssets();}});
function applyFlags(saved){
 const update=rows=>rows.map(a=>a.id===saved.id?{...a,...saved}:a);
 recentAssets=update(recentAssets);if(state)state.assets=update(state.assets);
 if(libraryBrowser){libraryBrowser.rows=update(libraryBrowser.rows);if(libraryBrowser.selected.has(saved.id))libraryBrowser.selected.set(saved.id,{...libraryBrowser.selected.get(saved.id),...saved});}
 renderAssets();
 if(reviewViewer?.root.open)reviewRatingsChanged=true;
 else{const f=libraryBrowser?.display?.filters;if(f&&(f.flag_filter||f.label_filter))libraryBrowser.load(f);}
}
if(typeof PhotoDockReview!=='undefined')reviewViewer=new PhotoDockReview.ReviewViewer(document,api,{
 onXmpStatus:()=>{autoXmp?.paint();autoXmp?.soon();},
 onXmp:asset=>xmpSync?.open([asset]),
 onFlag:saved=>applyFlags(saved),
 loadImage:(id,asset)=>PhotoDockReview.loadReviewImage(fetch,id,token,asset),
 canPage:delta=>reviewFromLibrary&&!!libraryBrowser?.display&&!libraryBrowser.loading&&(delta>0?!!libraryBrowser.display.next:libraryBrowser.display.index>0),
 page:async delta=>{const previous=libraryBrowser.display;await libraryBrowser.navigate(delta);if(libraryBrowser.display===previous)throw Error('下一页未能读取，请重试');return libraryBrowser.rows;},
 onRating:saved=>{
  batchRatings?.acceptSaved([saved]);
  reviewRatingsChanged=true;const update=rows=>rows.map(a=>a.id===saved.id?{...a,...saved}:a);
  recentAssets=update(recentAssets);if(state)state.assets=update(state.assets);
  if(libraryBrowser){libraryBrowser.rows=update(libraryBrowser.rows);if(libraryBrowser.selected.has(saved.id))libraryBrowser.selected.set(saved.id,{...libraryBrowser.selected.get(saved.id),...saved});}
  renderAssets();
  if(!reviewViewer.root.open){
   // Closing the viewer does not cancel its save. A newer filter/page request
   // must stay authoritative, and its pre-save snapshot must be invalidated.
   const pending=libraryBrowser?.loading?libraryBrowser.retry:null;
   const filters=pending?.[0]||libraryBrowser?.display?.filters;
   if(filters?.rating_filter&&filters.rating_filter!=='all')libraryBrowser.load(filters);
   else if(pending)libraryBrowser.load(...pending);
   reviewRatingsChanged=false;
  }
 },
 onClose:()=>{if(reviewRatingsChanged&&['rating_filter','flag_filter','label_filter'].some(k=>libraryBrowser?.display?.filters[k]))libraryBrowser.load(libraryBrowser.display.filters);reviewRatingsChanged=false;}
});
function applyBatchRatings(rows){
 const byId=new Map(rows.map(a=>[a.id,a])),update=list=>list.map(a=>byId.has(a.id)?{...a,...byId.get(a.id)}:a);
 recentAssets=update(recentAssets);if(state)state.assets=update(state.assets);
 if(libraryBrowser){libraryBrowser.rows=update(libraryBrowser.rows);for(const a of rows)if(libraryBrowser.selected.has(a.id))libraryBrowser.selected.set(a.id,{...libraryBrowser.selected.get(a.id),...a});}
 renderAssets();
 // A save may finish while the photographer is already loading another filter
 // or page. Refresh that accepted request, not the last displayed snapshot.
 // This also invalidates any pre-save list still in flight via load's epoch.
 const pending=libraryBrowser?.loading?libraryBrowser.retry:null;
 const filters=pending?.[0]||libraryBrowser?.display?.filters;
 if(filters?.rating_filter&&filters.rating_filter!=='all')libraryBrowser.load(filters);
 else if(pending)libraryBrowser.load(...pending);
}
if(typeof PhotoDockBatch!=='undefined')batchRatings=new PhotoDockBatch.BatchRatings(document,api,{rows:()=>libraryBrowser?.rows||[],render:renderAssets,onSaved:applyBatchRatings});
function showView(name){document.dispatchEvent(new CustomEvent("photodock:viewchange",{detail:{name}}));view=name; for(const el of document.querySelectorAll('.view'))el.classList.toggle('hidden',el.id!==name+'-view'); for(const el of document.querySelectorAll('.nav')){el.classList.toggle('active',el.dataset.view===name);if(el.dataset.view===name)el.setAttribute('aria-current','page');else el.removeAttribute('aria-current');} $('#breadcrumb').innerHTML='工作空间 <em>/</em> '+({inbox:'无线收件箱',library:'照片库',studio:'计算暗房',settings:'存储与连接',imports:'拷卡导入'}[name]); importControls?.setVisible(name==='imports'); libraryBrowser?.setVisible(name==='library'); if(name==='settings')fillSettings(); if(name==='studio')renderCanvas(); window.scrollTo({top:0});}
document.querySelectorAll('[data-view]').forEach(el=>el.onclick=()=>showView(el.dataset.view));
document.querySelectorAll('[data-go]').forEach(el=>el.onclick=()=>showView(el.dataset.go));
$('#help-btn').onclick=$('#connection-btn').onclick=()=>showView('settings');
$('#open-studio').onclick=()=>showView('studio');
$('#clear-selection').onclick=()=>changeSelection([]);
function photo(a, selectable=false){const index=selected.indexOf(a.id);return `<article class="asset-card">${selectable&&batchRatings?.enabled?`<label class="batch-card-check"><input type="checkbox" data-batch-id="${esc(a.id)}" aria-label="${esc('批量标记选择：'+a.name)}" ${batchRatings.selected.has(a.id)?'checked':''}><span>批选</span></label>`:''}<button class="photo${index>=0?' selected':''}" data-id="${a.id}" ${selectable?'data-select="true"':''} title="${esc(a.name)}"><div>${a.preview?`<img src="/preview/${a.id}" alt="${esc(a.name)}" loading="lazy">`:`<div class="photo-placeholder">${esc(a.kind.toUpperCase())}</div>`}</div>${index>=0?`<span class="select-badge">${index+1}</span>`:''}<div class="photo-meta"><b class="photo-name">${esc(a.name)}</b><div class="photo-sub"><span>${bytes(a.bytes)}</span><span>${a.backup==='done'?'原片副本 ✓':a.backup==='pending'?'副本待复制':a.backup==='error'?'副本待重试':a.kind==='raw'&&!a.preview?'暂无缩略图 · 可尝试放大':'已归档'}</span></div></div></button><div class="asset-card-actions"><button type="button" class="asset-review-trigger" data-review-id="${esc(a.id)}" aria-label="${esc('放大查看：'+a.name)}" aria-haspopup="dialog">放大查看</button><span class="asset-rating" aria-label="${a.rating? a.rating+' 星':'未评级'}">${a.flag?`<i class="asset-flag asset-flag-${esc(a.flag)}" title="${a.flag==='pick'?'已选中':'已拒绝'}">${a.flag==='pick'?'⚑':'✕'}</i>`:''}${a.label?`<i class="asset-label asset-label-${esc(a.label)}" title="${esc(LABEL_NAMES[a.label]||'')}色标"></i>`:''}${a.rating?'★'.repeat(a.rating):'未评级'}</span><button type="button" class="asset-details-trigger" data-asset-info="${esc(a.id)}" aria-label="${esc('查看文件详情：'+a.name)}" aria-haspopup="dialog">文件详情</button></div>${a.kind==='raw'?`<span class="asset-xmp-state" data-xmp-asset="${esc(a.id)}" data-xmp-rating="${a.rating||0}">评级后自动保存 XMP</span>`:''}</article>`;}
function studioSelectionBusy(){return composeSubmitting;}
function changeSelection(next){
 if(studioSelectionBusy()||!Array.isArray(next)||next.some(id=>typeof id!=='string'))return false;
 next=[...new Set(next)];if(next.length===selected.length&&next.every((id,index)=>id===selected[index]))return false;
 const mainChanged=selected[0]!==next[0];
 if(typeof stopCanvasDrag==='function')stopCanvasDrag();else dragStart=null;
 libraryBrowser?.capture(next,state?.assets||[]);
 selected=next;
 if(globalThis.PhotoDockGroupRescue?.plan?.sync(selected)&&typeof renderFaceRescue==='function')renderFaceRescue();
 brushEditor?.setSelection(selected,state?.assets||[]);
 for(const id of selectedNames.keys())if(!selected.includes(id))selectedNames.delete(id);
 if(mainChanged){roi=null;canvasImage=null;canvasMainId=null;canvasLoadingId=null;canvasLoadError=false;++canvasLoadEpoch;}
 renderAssets();
 if(typeof renderCanvas==='function'&&view==='studio')renderCanvas();
 return true;
}
function studioSelectionAction(id,action){
 if(studioSelectionBusy())return false;
 const index=selected.indexOf(id);if(index<0)return false;
 const next=[...selected],present=!!state?.assets.find(asset=>asset.id===id);
 if(action==='remove')next.splice(index,1);
 else if(!present)return false;
 else if(action==='main'){if(index===0)return false;next.splice(index,1);next.unshift(id);}
 else if(action==='earlier'&&index>0)[next[index-1],next[index]]=[next[index],next[index-1]];
 else if(action==='later'&&index<next.length-1)[next[index+1],next[index]]=[next[index],next[index+1]];
 else return false;
 return changeSelection(next);
}
function renderSelectedStrip(){
 const strip=$('#selected-strip');if(!strip)return;
 const focused=document.activeElement?.closest?.('[data-studio-action]'),focusId=focused?.dataset.studioId,focusAction=focused?.dataset.studioAction;
 strip.innerHTML=selected.map((id,index)=>{
  const asset=state?.assets.find(a=>a.id===id);if(typeof asset?.name==='string')selectedNames.set(id,asset.name);
  const name=selectedNames.get(id)||'照片未在当前列表',missing=!asset;
  const button=(action,label,blocked)=>`<button type="button" class="text-btn" data-studio-id="${esc(id)}" data-studio-action="${action}" data-studio-blocked="${blocked?'true':'false'}" aria-label="${esc(label+'：'+name)}"${blocked||studioSelectionBusy()?' disabled':''}>${label}</button>`;
  return `<article class="studio-frame${index===0?' studio-main-frame':''}" data-studio-frame="${esc(id)}"><div class="studio-frame-thumb">${asset?.preview?`<img src="/preview/${encodeURIComponent(id)}" alt="" loading="lazy">`:'<span aria-hidden="true">▱</span>'}</div><div class="studio-frame-info"><b>${index+1}. ${esc(name)}</b><small>${index===0?'主图 · 姿态与选区参考':'来源图'}${missing?' · 未在当前列表':''}</small><div class="studio-frame-actions">${button('main',index===0?'当前主图':'设为主图',index===0||missing)}${button('earlier','前移',index===0||missing)}${button('later','后移',index===selected.length-1||missing)}${button('remove','移除',false)}</div></div></article>`;
 }).join('')||'<p class="field-note studio-selection-empty">尚未选片。请从照片库选择照片。</p>';
 for(const button of strip.querySelectorAll?.('[data-studio-action]')||[])button.onclick=()=>{if(!button.disabled)return studioSelectionAction(button.dataset.studioId,button.dataset.studioAction);};
 if(focusId&&view==='studio'){
  const buttons=[...(strip.querySelectorAll?.('[data-studio-action]')||[])];
  const target=buttons.find(button=>button.dataset.studioId===focusId&&button.dataset.studioAction===focusAction&&!button.disabled)||buttons.find(button=>button.dataset.studioId===focusId&&!button.disabled);
  (target||strip).focus({preventScroll:true});
 }
}
function updateSelectionControls(){
 const busy=studioSelectionBusy();
 for(const button of $('#selected-strip')?.querySelectorAll?.('[data-studio-action]')||[])button.disabled=busy||button.dataset.studioBlocked==='true';
 for(const button of document.querySelectorAll('.photo'))if(button.dataset.select)button.disabled=busy||!!libraryBrowser?.loading;
 if($('#clear-selection'))$('#clear-selection').disabled=busy||!selected.length;
 const note=$('#studio-selection-note');if(note)note.textContent=busy?'正在提交，选片暂时锁定；请求确认后可以继续调整下一组草稿。':(state?.jobs||[]).some(job=>job.status==='queued'||job.status==='running'||job.status==='cancelling')?'已有任务正在处理，可以调整下一组草稿；正在处理的任务仍使用提交时的选片和参数。':'可设为主图、调整顺序或移除。';
}
function renderRecentBatches(){
 const days=state.receipt_days||[];
 $('#recent-grid').classList.add('recent-batches');
 $('#recent-grid').innerHTML=days.map(group=>{
  const covers=recentAssets.filter(a=>String(a.created||'').slice(0,10)===group.day&&a.preview).slice(0,3);
  return '<button type="button" class="recent-batch" data-receipt-day="'+esc(group.day)+'"><span class="batch-covers" aria-hidden="true">'+(covers.length?covers.map(a=>'<img src="/preview/'+esc(a.id)+'" alt="" width="68" height="48">').join(''):'<svg class="pd-icon"><use href="/ui-icons.svg#folder"></use></svg>')+'</span><span class="batch-caption"><b>'+esc(group.day)+'</b><small>'+group.total+' 条接收记录 · '+group.done+' 已归档'+(group.duplicates?' · '+group.duplicates+' 重复跳过':'')+'</small></span><span class="batch-state">'+(group.errors?group.errors+' 需重试':group.pending?group.pending+' 处理中':'查看这一天')+'</span><svg class="pd-icon" aria-hidden="true"><use href="/ui-icons.svg#chevron-right"></use></svg></button>';
 }).join('');
 for(const button of $('#recent-grid').querySelectorAll('[data-receipt-day]'))button.onclick=()=>document.dispatchEvent(new CustomEvent('photodock:receiptday',{detail:{day:button.dataset.receiptDay}}));
}
function renderAssets(){
 if(!state)return;
 const grid=$('#library-grid'),focusId=document.activeElement?.closest?.('#library-grid .photo')?.dataset.id;
 grid.setAttribute('tabindex','-1');
 renderRecentBatches(); $('#dropzone').classList.toggle('hidden',state.assets.length>0); $('#library-grid').innerHTML=(libraryBrowser?libraryBrowser.rows:state.assets).map(a=>photo(a,true)).join(''); $('#library-empty').classList.toggle('hidden',libraryBrowser?libraryBrowser.rows.length>0||libraryBrowser.loading||!libraryBrowser.display:state.assets.length>0); $('#selection-label').textContent=selected.length?`已选择 ${selected.length} 张 · 第 1 张为主图`:'尚未选择照片'; document.querySelectorAll('.photo').forEach(el=>el.onclick=()=>{if(!el.dataset.select){showView('library');return;}if(batchRatings?.enabled){const a=libraryBrowser?.rows.find(a=>a.id===el.dataset.id);if(a)batchRatings.toggle(a);return;}if(studioSelectionBusy())return;const id=el.dataset.id;changeSelection(selected.includes(id)?selected.filter(x=>x!==id):[...selected,id]);});renderSelectedStrip();updateSelectionControls();updateComposeControls();
 for(const box of document.querySelectorAll('[data-batch-id]'))box.onchange=()=>{const a=libraryBrowser?.rows.find(a=>a.id===box.dataset.batchId);if(a)batchRatings?.toggle(a);};
 if(typeof batchRatings!=='undefined')batchRatings?.paint();
 for(const button of document.querySelectorAll('[data-review-id]'))button.onclick=()=>{if(typeof reviewViewer==='undefined'||!reviewViewer)return;reviewFromLibrary=!!button.closest('#library-grid');reviewViewer.open(button.dataset.reviewId,reviewFromLibrary?libraryBrowser?.rows||state.assets:(libraryBrowser?recentAssets:state.assets).slice(0,4),button);};
 for(const button of document.querySelectorAll('[data-asset-info]'))button.onclick=()=>assetDetails?.open(button.dataset.assetInfo,button);
 if(focusId&&view==='library'){
  const replacement=Array.from(grid.querySelectorAll('.photo')).find(el=>el.dataset.id===focusId);
  (replacement||grid).focus({preventScroll:true});
 }
}
function renderJobList(jobs,container,empty='先生成预览，确认选区后再导出成片。'){
 const names={long:'计算长曝光',portrait:'合照区域救片'},labels={queued:'排队中',running:'处理中',cancelling:'正在停止',cancelled:'已停止',done:'已生成',error:'未完成',interrupted:'已中断'};
 const phases={preparing:'读取照片',aligning:'对齐背景',detecting:'识别人像',merging:'合成画面',saving:'最终保存'};
 const doc=container.ownerDocument,previous=doc?.activeElement;
 const focusedRow=container.contains(previous)?previous.closest('[data-job-row]')?.dataset.jobRow:null;
 const focusKind=focusedRow?['data-cancel-job','data-compare','data-view-result'].find(attr=>previous.hasAttribute(attr)):null;
 jobCancellation.observe(jobs);
 const rows=jobs.map(j=>jobCancellation.view(j));
 container.innerHTML=rows.length?rows.map(j=>{
  const title=(j.preview?'预览 · ':'')+(names[j.mode]||j.mode)+' · '+(labels[j.status]||j.status)+(j.status==='running'&&phases[j.phase]?' · '+phases[j.phase]:'')+(j.status==='running'&&j.phase!=='saving'?' '+Math.round(j.progress*100)+'%':'');
  const pending=jobCancellation.isPending(j.id),message=jobCancellation.message(j.id);
  const stop=j.can_cancel?'<button type="button" class="button secondary" data-cancel-job="'+esc(j.id)+'" aria-label="停止处理：这次'+(j.preview?'预览':'成片')+'"'+(pending?' disabled aria-busy="true"':'')+'>'+(pending?'正在请求…':'停止处理')+'</button>':'';
  const actions=j.status==='done'?'<button type="button" class="button secondary" data-view-result="'+esc(j.id)+'">查看'+(j.preview?'预览':'成片')+' ↗</button><a class="text-btn" href="/export/'+esc(j.id)+'" download="PhotoQuay-'+esc(j.mode)+'-'+esc(j.id.slice(0,6))+'.'+esc(j.format||'jpg')+'">下载图像</a><a class="text-btn" href="/export/'+esc(j.id)+'?file=recipe" download="PhotoQuay-'+esc(j.id.slice(0,6))+'.json">下载参数</a>'+(j.can_compare?'<button type="button" class="text-btn" data-compare="'+esc(j.id)+'" aria-haspopup="dialog">对比主图</button>':''):stop;
  const failed=Array.isArray(j.alignment_failures)&&j.alignment_failures.length?j.alignment_failures:null;
  const sameSelection=failed&&Array.isArray(j.ids)&&j.ids.length===selected.length&&j.ids.every((id,i)=>id===selected[i]);
  const failedList=failed?'<ul class="job-failures">'+failed.map(f=>'<li><span>第 '+(f.index+1)+' 张 · '+esc(f.name||f.id)+'</span><button type="button" class="text-btn" data-review-failed="'+esc(j.id)+'" data-failed-id="'+esc(f.id)+'">100% 查看</button></li>').join('')+'</ul>'+(j.alignment_can_exclude?(sameSelection?'<button type="button" class="button secondary" data-exclude-failed="'+esc(j.id)+'">从选片中排除这 '+failed.length+' 张</button>':'<p class="subtle">当前选片已变化，如需排除请回到这组照片。</p>'):''):'';
  return '<div class="job card" data-job-row="'+esc(j.id)+'">'+(j.status==='done'?'<img class="job-thumb" data-result="'+esc(j.id)+'" src="/export/'+esc(j.id)+'?file=display" alt="合成结果">':'')+'<div class="job-info"><h4 tabindex="-1">'+esc(title)+'</h4><p>'+esc(message||j.error||(j.status==='cancelling'?'等待当前步骤结束并释放资源，选片和草稿保留。':String(j.created||'').replace('T',' ')))+'</p>'+failedList+'</div>'+(actions?'<div class="job-actions">'+actions+'</div>':'')+'</div>';
 }).join(''):'<div class="empty"><p>'+esc(empty)+'</p></div>';
 for(const button of container.querySelectorAll('[data-compare],[data-view-result]'))button.onclick=()=>{const id=button.dataset.compare||button.dataset.viewResult;const job=rows.find(j=>j.id===id);if(job)comparison.open({...job,draftNotice:job.preview?previewDraftNotice(job):''});};
 for(const button of container.querySelectorAll('[data-review-failed]'))button.onclick=()=>{const job=rows.find(j=>j.id===button.dataset.reviewFailed);if(!job||typeof reviewViewer==='undefined'||!reviewViewer)return;const known=[...(libraryBrowser?.rows||[]),...(state?.assets||[])];const asset=id=>known.find(a=>a.id===id)||{id,name:(job.alignment_failures.find(f=>f.id===id)||{}).name||id,kind:'photo'};reviewFromLibrary=false;reviewViewer.open(button.dataset.failedId,[job.ids[0],...job.alignment_failures.map(f=>f.id)].map(asset),button);};
 for(const button of container.querySelectorAll('[data-exclude-failed]'))button.onclick=()=>{const job=rows.find(j=>j.id===button.dataset.excludeFailed);if(!job)return;const drop=new Set(job.alignment_failures.map(f=>f.id));if(changeSelection(selected.filter(id=>!drop.has(id))))toast('已从选片中排除 '+drop.size+' 张。确认后点击生成预览重新计算，其余设置和草稿保留。');};
 for(const button of container.querySelectorAll('[data-cancel-job]'))button.onclick=()=>{if(!button.disabled)return jobCancellation.request(button.dataset.cancelJob);};
 if(focusedRow&&(doc.activeElement===doc.body||doc.activeElement===doc.querySelector('dialog[open]'))){
  const row=Array.from(container.querySelectorAll('[data-job-row]')).find(el=>el.dataset.jobRow===focusedRow);
  const target=(focusKind&&row?.querySelector('['+focusKind+']'))||row?.querySelector('h4');
  (target&&!target.disabled?target:row?.querySelector('h4'))?.focus({preventScroll:true});
 }
}
// A preview or export started here opens in the viewer as soon as it is ready.
let awaitedJob=null;
function renderJobs(){
 renderJobList(state.jobs,$('#jobs'));
 const job=awaitedJob&&state.jobs.find(j=>j.id===awaitedJob);
 if(job&&job.status!=='queued'&&job.status!=='running'&&job.status!=='cancelling'){awaitedJob=null;if(job.status==='done'&&view==='studio')comparison.open({...job,draftNotice:job.preview?previewDraftNotice(job):''});}
}
async function refresh(){try{const r=await fetch('/api/state');if(!r.ok)throw Error('本地服务不可用');const nextState=await r.json();if(!state&&nextState.people_model===false)$('#people-check').checked=false;state=nextState;recentAssets=state.assets;renderRecentBatches();if(libraryBrowser){state.assets=libraryBrowser.merge(recentAssets);libraryBrowser.observeTotal(state.counts.total);}serviceOnline=true;syncConnection();$('#receive-dot').classList.toggle('live',state.running);$('#receive-label').textContent=state.running?'接收服务运行中':'接收服务未开启';$('#receiver-title').textContent=state.running?(state.clients?'相机已连接':'等待相机连接'):'无线接收已关闭';$('#receiver-description').innerHTML=state.running?'相机和电脑需在同一网络。':'开启后，在相机中设置 FTP，照片会自动传到这里。';$('#receiver-toggle').innerHTML=state.running?'暂停接收 <span>Ⅱ</span>':'开启无线接收';$('#client-status').textContent=state.clients?`${state.clients} 个相机连接`:'尚无相机连接';$('#nav-count').textContent=state.counts.total;$('#count-total').textContent=state.counts.total;$('#count-size').textContent=bytes(state.counts.bytes);$('#count-backup').textContent=state.config.nas?(state.counts.backed_up||0):'—';$('#backup-caption').textContent=state.config.nas?`原片已校验 · XMP ${(state.xmp_backups?.done||0)+(state.xmp_backups?.versioned||0)} 份${state.xmp_backups?.versioned?` · ${state.xmp_backups.versioned} 另存版本`:''}`:'尚未设置副本目录';$('#count-pending').textContent=state.pending_count;$('#path-label').textContent=state.config.library;$('#path-label').title=state.config.library;$('#path-label').classList.add('route-path');$('#nas-label').textContent=state.config.nas||'连接已挂载的共享文件夹';$('#nas-label').title=state.config.nas||'';$('#nas-label').classList.toggle('route-path',!!state.config.nas);$('#nas-tag').textContent=state.config.nas?'已设置':'未设置';$('#events').innerHTML=state.events.length?state.events.slice(0,6).map(e=>`<div class="event ${esc(e.level)}"><time>${esc(e.at.slice(11))}</time><span>${esc(e.message)}</span></div>`).join(''):'<div class="event"><span class="subtle">尚无活动。开启接收或导入照片后，这里会记录实际结果。</span></div>';const ah=JSON.stringify(state.assets);if(ah!==lastAssets){lastAssets=ah;renderAssets();}const jh=JSON.stringify(state.jobs);if(jh!==lastJobs){lastJobs=jh;renderJobs();}updateComposeControls();if(state.config.nas&&!state.config.nas_identity){$('#nas-tag').textContent='需确认目录';$('#backup-caption').textContent='请核对 NAS 目录并保存设置';}if(state.storage_error){$('#receive-dot').classList.remove('live');$('#receive-label').textContent='收件存储故障，已拒绝新上传';$('#receiver-title').textContent='收件已暂停：存储不可写';$('#receiver-description').textContent='已收到的文件保留。释放空间后点击重试。'+state.storage_error;}}catch(e){serviceOnline=false;updateComposeControls();$('#receive-label').textContent='与本地服务断开';$('#receive-dot').classList.remove('live');}}
$('#receiver-toggle').onclick=guarded(async()=>{const btn=$('#receiver-toggle');btn.disabled=true;try{await api('/api/receiver',{start:!state.running});await refresh();}finally{btn.disabled=false;}});
$('#retry-btn').onclick=guarded(async()=>{await api('/api/retry');toast('已安排重试，离线目录恢复后会继续处理');await refresh();});
async function importFiles(files){let n=0; for(const file of files){toast(`正在上传 ${n+1}/${files.length}：${file.name}`);const r=await fetch('/api/import?name='+encodeURIComponent(file.name),{method:'POST',headers:{'X-PhotoDock-Token':token},body:file});const j=await r.json();if(!r.ok)throw Error(j.error);n++;}toast(`${n} 个文件已上传，正在校验与归档`);await refresh();}
document.querySelectorAll('.import-trigger').forEach(b=>b.onclick=()=>$('#file-input').click());document.querySelectorAll('[data-go-import]').forEach(b=>b.onclick=()=>showView('imports'));$('#file-input').onchange=guarded(async e=>{await importFiles(Array.from(e.target.files));e.target.value='';});
$('#dropzone').onclick=()=>$('#file-input').click();$('#dropzone').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('#file-input').click();}};
for(const event of ['dragenter','dragover'])document.body.addEventListener(event,e=>{e.preventDefault();$('#dropzone').classList.add('over');});
document.body.addEventListener('dragleave',()=>$('#dropzone').classList.remove('over'));
document.body.addEventListener('drop',guarded(async e=>{e.preventDefault();$('#dropzone').classList.remove('over');if(e.dataTransfer.files.length)await importFiles(Array.from(e.dataTransfer.files));}));
function fillSettings(){if(!state)return;storageSettings?.load(state.config);$('#ftp-port').value=state.config.ftp_port;syncConnection();renderBrand(state.config.brand);}
/* Model capabilities live separately from connection credentials. */
const brandProfiles=typeof PhotoDockCameras==='object'?PhotoDockCameras:null;
function renderBrand(brand){
 if(!brandProfiles){$('#brand-guide').textContent='相机指南尚未加载，请正常关闭旧启动窗口后重启新版。';return;}
 document.querySelectorAll('[data-brand]').forEach(el=>{el.classList.toggle('active',el.dataset.brand===brand);el.setAttribute('aria-pressed',String(el.dataset.brand===brand));});
 const p=brandProfiles[brand]||brandProfiles.sony;
 const sections=(p.sections||[]).map(section=>`<details class="camera-section"><summary>${esc(section.title)}</summary><ul>${section.items.map(item=>`<li>${esc(item)}</li>`).join('')}</ul></details>`).join('');
 const sources=p.sources||[{label:'该机型官方说明',url:p.url}];
 $('#brand-guide').innerHTML=`<div class="camera-model">${esc(p.model)}</div><span class="camera-status">${esc(p.status)}</span><div class="camera-limit">${esc(p.limit)}</div><h4 class="camera-start">首次连接</h4><ol>${p.steps.map(s=>`<li>${esc(s)}</li>`).join('')}</ol>${sections}<div class="camera-sources">${sources.map(source=>`<a class="text-btn camera-docs" href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${esc(source.label)} ↗</a>`).join('')}</div>${p.reviewed?`<small>资料核对：${esc(p.reviewed)} · 菜单以机身固件为准</small>`:''}`;
}
// Browsing another camera's guide must not rewrite a user's camera settings.
document.querySelectorAll('[data-brand]').forEach(el=>el.onclick=()=>renderBrand(el.dataset.brand));
function syncConnection(){
 if(!state)return;
 $('#server-address').textContent=state.addresses[0]||'未找到局域网地址';$('#server-port').textContent='FTP / '+state.config.ftp_port;$('#server-user').textContent=state.config.username;$('#server-passive').textContent=`开启 · ${state.config.passive_start}–${state.config.passive_end}`;
 $('#ftp-port').disabled=state.running||connectionSaving;$('#port-save').disabled=state.running||connectionSaving;
 $('#port-inbox').hidden=!state.running;
 $('#port-hint').textContent=state.running?'正在接收，端口已锁定。需要修改时，先在收件箱暂停接收。':'通常无需修改。保存后请同步修改相机中的端口，再开启接收。';
}
let connectionSaving=false;
$('#connection-form').onsubmit=async e=>{
 e.preventDefault();if(connectionSaving)return;connectionSaving=true;syncConnection();
 $('#connection-feedback').textContent='正在保存…';
 try{
  await api('/api/settings',{ftp_port:Number($('#ftp-port').value)});await refresh();
  $('#ftp-port').value=state.config.ftp_port;syncConnection();
  $('#connection-feedback').textContent='端口已保存。请同步修改相机端口，再开启接收。';
 }catch(error){$('#connection-feedback').textContent=error.message;}
 finally{connectionSaving=false;syncConnection();}
};
async function importsApi(path,data){
 const r=await fetch(path,data===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':token},body:JSON.stringify(data)});
 const j=await r.json();if(!r.ok){const e=Error(j.error||'操作未完成');e.details=j.details;throw e;}return j;
}
const importControls=typeof PhotoDockImports==='function'&&document.querySelector('#imports-view')?new PhotoDockImports(document,importsApi,error=>toast(error.message,true),()=>showView('settings')):null;
const storageSettings=typeof PhotoDockStorage==='function'?new PhotoDockStorage(document,api,async()=>{await refresh();storageSettings?.load(state.config);toast('存储设置已保存');},error=>toast(error.message,true)):null;
if(!storageSettings){
 $('#settings-feedback').textContent='存储界面尚未加载，请等待传输结束，正常关闭旧启动窗口后重启新版。';
 for(const control of $('#settings-form').querySelectorAll('input,button,select'))control.disabled=true;
 $('#settings-form').onsubmit=e=>{e.preventDefault();toast('请正常关闭旧启动窗口后重启新版，再修改存储设置',true);};
}
$('#regenerate-password').onclick=guarded(async()=>{const b=$('#regenerate-password');if(b.dataset.confirm!=='1'){b.dataset.confirm='1';b.textContent='确认更换';toast('更换后相机需填写新密码；再点一次「确认更换」。');setTimeout(()=>{if(b.dataset.confirm==='1'){b.dataset.confirm='';b.textContent='更换';}},6000);return;}b.dataset.confirm='';b.textContent='更换';credentials=await api('/api/credentials/regenerate');$('#server-password').textContent=credentials.password;$('#show-password').textContent='隐藏';toast('FTP 密码已更换，请在相机上填写新密码。');});
$('#show-password').onclick=guarded(async()=>{if(credentials){credentials=null;$('#server-password').textContent='••••••••••••';$('#show-password').textContent='显示';}else{credentials=await api('/api/credentials');$('#server-password').textContent=credentials.password;$('#show-password').textContent='隐藏';}});
$('#copy-address').onclick=guarded(async()=>{await navigator.clipboard.writeText($('#server-address').textContent);toast('服务器地址已复制');});
function renderCanvas(){
 if(!state)return;
 brushEditor?.setSelection(selected,state.assets);
 $('#studio-count').textContent=selected.length+' 张';
 if(typeof renderSelectedStrip==='function')renderSelectedStrip();
 else $('#selected-strip').innerHTML=selected.map((id,i)=>`<span>${i+1}. ${esc(state.assets.find(a=>a.id===id)?.name||'照片')}</span>`).join('');
 if(canvasReady()){updateComposeControls();return;}
 if(canvasLoadingId===selected[0]&&canvasLoadingId!==null&&!canvasLoadError){updateComposeControls();return;}
 const epoch=++canvasLoadEpoch;
 canvasImage=null;canvasMainId=null;canvasLoadingId=null;canvasLoadError=false;stopCanvasDrag();
 const a=state.assets.find(a=>a.id===selected[0]),has=!!a?.preview;
 $('#canvas-empty').textContent=has?'主图正在加载，完成后可框选':a?'主图暂无缩略图，请在照片库重新定位原片后重试':'在照片库选择至少两张照片，第一张作为主图';
 $('#canvas-empty').classList.remove('hidden');$('#roi-canvas').classList.add('hidden');
 $('#roi-canvas').setAttribute('aria-disabled','true');$('#center-roi').disabled=true;
 updateComposeControls();
 if(!has)return;
 const mainId=a.id,img=new Image();
 canvasLoadingId=mainId;
 img.onload=()=>{
  if(epoch!==canvasLoadEpoch||selected[0]!==mainId)return;
  canvasImage=img;canvasMainId=mainId;canvasLoadingId=null;
  $('#canvas-empty').classList.add('hidden');$('#roi-canvas').classList.remove('hidden');
  $('#roi-canvas').setAttribute('aria-disabled','false');$('#center-roi').disabled=false;drawCanvas();
 };
 img.onerror=()=>{if(epoch===canvasLoadEpoch&&selected[0]===mainId){canvasLoadingId=null;canvasLoadError=true;$('#canvas-empty').textContent='主图未能加载，请重新进入计算暗房重试';updateComposeControls();}};
 img.src='/preview/'+mainId;
}
function canvasReady(){return !!canvasImage&&canvasMainId===selected[0];}
function canvasEditable(){return canvasReady()&&!composeSubmitting&&!brushEditor?.enabled;}
function stopCanvasDrag(){
 const canvas=$('#roi-canvas');
 if(dragPointerId!==null){try{if(!canvas?.hasPointerCapture||canvas.hasPointerCapture(dragPointerId))canvas?.releasePointerCapture?.(dragPointerId);}catch(_){} }
 dragStart=null;dragPointerId=null;
}
function detailRegionAvailable(){
 return $('input[name="mode"]:checked').value==='long'&&$('#fusion-mode').value==='clean'&&$('#people-check').checked&&$('#preserve-motion-check').checked&&$('#align-check').checked;
}
function detailRegionActive(){return detailRegionAvailable()&&!!$('#detail-check')?.checked;}
function switchRegionPurpose(purpose){
 if(composeSubmitting)return;
 stopCanvasDrag();
 const detail=$('#detail-check');
 if(purpose==='detail'&&detail?.checked){
  if(!detailRegionAvailable())detail.checked=false;
  else for(const id of ['protect-check','clean-region-check','shadow-check'])$('#'+id).checked=false;
 }else if(purpose==='protect'&&$('#protect-check').checked){$('#clean-region-check').checked=false;if(detail)detail.checked=false;}
 else if(purpose==='clean'&&$('#clean-region-check').checked){$('#protect-check').checked=false;if(detail)detail.checked=false;}
 else if(purpose==='shadow'&&$('#shadow-check').checked&&detail)detail.checked=false;
 drawCanvas();
}
// This exact payload is used for submission and draft identity, including future mode options.
function composeParams(preview){
 const mode=$('input[name="mode"]:checked').value;
 const replacements=mode==='portrait'?globalThis.PhotoDockGroupRescue?.plan?.replacements(selected)||null:null;
 const brush=mode==='long'&&$('#fusion-mode').value==='clean'?brushEditor?.payload():null;
 return {mode,preserve_motion:mode==='long'&&$('#fusion-mode').value==='clean'&&($('#people-check').checked||!!brush)&&$('#preserve-motion-check').checked,small_people:mode==='long'&&$('#fusion-mode').value==='clean'&&$('#people-check').checked&&$('#small-people-check').checked,remove_people:mode==='long'&&$('#fusion-mode').value==='clean'&&$('#people-check').checked,clean_roi:mode==='long'&&$('#fusion-mode').value==='clean'&&$('#clean-region-check').checked?roi?.slice()||null:null,shadow_cleanup:mode==='long'&&$('#fusion-mode').value==='clean'&&$('#shadow-check').checked,detail_roi:detailRegionActive()?roi?.slice()||null:null,fusion:mode==='long'?$('#fusion-mode').value:'smooth',ids:[...selected],roi:mode==='portrait'&&!replacements?roi?.slice()||null:null,protect_roi:mode==='long'&&$('#protect-check').checked?roi?.slice()||null:null,align:$('#align-check').checked,match_exposure:mode==='long'&&$('#fusion-mode').value==='smooth'&&!!$('#match-exposure-check')?.checked,preview,format:$('#export-format').value,feather:Number($('#feather-input').value)/100,...(brush?{remove_brush:brush}:{}),...(replacements?{replacements}:{})};
}
function composeDraftKey(){return JSON.stringify(composeParams(false));}
function previewDraftNotice(job){
 if(job.id!==lastPreviewRequest?.id)return '历史预览尚未与当前选片和参数核对；建议重新预览。';
 return lastPreviewRequest.key===composeDraftKey()?'当前选片和参数已有预览；成片会按输出尺寸重算。':'当前选片或参数已变化，旧预览对应先前设置；建议重新预览。';
}
function previewDraftFeedback(){
 const latest=state?.jobs?.find(job=>job.preview);
 if(!latest)return '尚未生成当前设置的预览。';
 if(latest.id!==lastPreviewRequest?.id)return previewDraftNotice(latest);
 if(lastPreviewRequest.key!==composeDraftKey())return previewDraftNotice(latest);
 if(latest.status==='cancelling')return '正在停止这次预览，释放资源后可重新生成。';
 if(latest.status==='cancelled')return '这次预览已停止，选片和编辑设置保留。';
 if(latest.status==='queued'||latest.status==='running')return '正在生成提交时设置的预览。';
 if(latest.status!=='done')return '最近预览未完成，请检查处理记录后重试。';
 return previewDraftNotice(latest);
}
// One readiness rule drives both buttons and the final submission check.
function composeProblem(){
 if(!state||!serviceOnline)return '正在等待本地服务连接，请稍候。';
 if(pageVersion&&state.version!==pageVersion)return '本地服务版本 v'+state.version+' 与页面不一致，请重启 Photo Quay 后刷新页面。';
 if(!state.imaging)return '图像处理依赖尚未安装，请先完成安装。';
 if(composeSubmitting)return '正在提交，请稍候。';
 if(composeSyncPending)return '正在确认处理任务状态，请稍候。';
 if(state.jobs.some(j=>j.status==='queued'||j.status==='running'||j.status==='cancelling'))return '已有处理任务，请等它完成或停止后再开始。';
 const mode=$('input[name="mode"]:checked').value;
 const rescueProblem=mode==='portrait'?globalThis.PhotoDockGroupRescue?.plan?.problem(selected)??null:null;
 if(rescueProblem)return rescueProblem;
 if(mode==='portrait'&&rescueProblem===null&&selected.length!==2)return '合照救片需要恰好 2 张：先选主图，再选来源图。多张连拍请先检测闭眼，或把框选加入替换列表。';
 if(mode==='long'&&$('#fusion-mode').value==='clean'&&selected.length<5)return '清除偶发物体至少需要 5 张，建议选择 8–15 张。';
 if(selected.length<2)return '请先选择至少 2 张照片，第一张作为主图。';
 if(selected.length>30)return '一次最多处理 30 张，请减少选片。';
 if(mode==='long'&&$('#fusion-mode').value==='clean'&&state.people_model===false&&$('#people-check').checked)return '此草稿启用了自动人像识别。请取消该选项，使用框选或画笔继续。';
 const assets=selected.map(id=>state.assets.find(a=>a.id===id));
 if(assets.some(a=>!a))return '部分选片不在当前列表，请回照片库重新选择。';
 if(assets.some(a=>! /\.(jpe?g|png|tiff?|heic|heif|hif|arw)$/i.test(a.name)))return '合成支持 JPEG、PNG、TIFF、HEIF 和 Sony ARW；请取消选中的视频或其他 RAW。';
 if($('#export-format').value==='tiff16'&&(mode!=='long'||$('#fusion-mode').value!=='smooth'))return '原尺寸 16 位 TIFF 目前只用于计算长曝光的连续拖影；请改用 JPEG/PNG，或切换到连续拖影。';
 if(assets.some(a=>/\.arw$/i.test(a.name))&&!assets.every(a=>/\.arw$/i.test(a.name)))return 'ARW 请单独成组合成，不要和 JPEG、PNG、TIFF、HEIF 混选，否则色调不一致。';
 if(brushEditor?.enabled){
  if(mode!=='long'||$('#fusion-mode').value!=='clean')return '画笔移除需要计算长曝光的清除模式，或先关闭画笔选择。';
  if($('#protect-check').checked||$('#clean-region-check').checked||$('#detail-check')?.checked)return '画笔移除与矩形选区分别使用，请关闭其他选区用途。';
  if($('#shadow-check').checked&&!$('#people-check').checked)return '自动暗部残影检查需要开启识别人像；也可以直接涂选阴影。';
  const brushProblem=brushEditor.problem();if(brushProblem)return brushProblem;
 }
 const localClean=mode==='long'&&$('#fusion-mode').value==='clean'&&$('#clean-region-check').checked;
 const localDetail=detailRegionActive();
 if(localDetail&&($('#protect-check').checked||localClean||$('#shadow-check').checked))return '静态细节选区与保护、局部清除、暗部残影清理分别使用，请只选择一种用途。';
 const needsRegion=(mode==='portrait'&&rescueProblem===null)||(mode==='long'&&$('#protect-check').checked)||localClean||localDetail;
 if(needsRegion){
  if(!canvasReady())return canvasLoadError?'主图未能加载，请重新进入计算暗房重试。':'请等待主图加载完成后框选区域。';
  if(!roi)return mode==='portrait'?'请在主图上框选要替换的区域。':localDetail?'请框选车架、建筑等静态细节，避开流水和移动人物。':localClean?'请框选路人的完整移动范围，框外保留流水拖影。':'请在主图上框选要保护的区域。';
  if(roi.length!==4||!roi.every(n=>Number.isFinite(n)&&n>=0&&n<=1)||roi[2]-roi[0]<.02||roi[3]-roi[1]<.02)return '选区太小，请扩大框选范围。';
  if(localDetail&&(roi[2]-roi[0])*(roi[3]-roi[1])>.25)return '静态细节选区最多占画面四分之一，请缩小选区并避开流水。';
 }
 return '';
}
function updateComposeControls(){
 if(typeof updateSelectionControls==='function')updateSelectionControls();
 if(typeof updateFaceRescueControls==='function')updateFaceRescueControls();
 if(brushEditor){
  // Freeze only until the POST is acknowledged. A running job owns its saved
  // snapshot; the photographer may prepare a different draft meanwhile.
  brushEditor.setLocked(composeSubmitting);
  const open=$('#brush-open');if(open)open.disabled=composeSubmitting||!serviceOnline||selected.length<5||selected.length>30||selected.some(id=>!state?.assets.some(a=>a.id===id&&/\.(jpe?g|png|tiff?)$/i.test(a.name)));
 }
 const brushActive=!!brushEditor?.enabled;
 $('#feather-input').disabled=brushActive;
 const featherPurpose=$('#feather-purpose');
 if(featherPurpose)featherPurpose.textContent=brushActive?'矩形选区羽化（画笔模式暂停）':'矩形选区羽化';
 $('#fusion-hint').textContent=$('#fusion-mode').value==='deghost'?'把想保留的人物姿态放在第 1 张，其他照片中的叠影会被去掉。':$('#fusion-mode').value==='clean'?(brushActive?'在主图上涂选，追踪到整组后检查并预览。':'建议间隔拍摄 8–15 张，让路人离开原来的位置。'):'保留运动轨迹，背景降噪。';
 const editable=canvasEditable();$('#roi-canvas').setAttribute('aria-disabled',String(!editable));$('#center-roi').disabled=!editable;
 if(composeSubmitting)stopCanvasDrag();
 const shadowAvailable=$('input[name="mode"]:checked').value==='long'&&$('#fusion-mode').value==='clean';
 const peopleAvailable=state?.people_model!==false;
 const peopleCheck=$('#people-check');
 $('#people-field').classList.toggle('hidden',!shadowAvailable);
 peopleCheck.disabled=!shadowAvailable||(!peopleAvailable&&!peopleCheck.checked);
 $('#small-people-check').disabled=!shadowAvailable||!peopleAvailable||!peopleCheck.checked;
 if(!peopleAvailable&&shadowAvailable)$('#fusion-hint').textContent='此版本提供框选和画笔清除。建议间隔拍摄 8–15 张，让背景在其他照片中露出。';
 const peopleHint=$('#people-hint');
 if(peopleHint&&!peopleAvailable)peopleHint.textContent='此版本未随包提供自动识别模型。框选、逐帧画笔和手动画笔追踪仍可使用。';
 $('#clean-region-check').disabled=!shadowAvailable||brushActive;
 $('#shadow-field').classList.toggle('hidden',!shadowAvailable);$('#preserve-motion-check').disabled=!shadowAvailable||(!$('#people-check').checked&&!brushActive);
 $('#shadow-check').disabled=!shadowAvailable||(brushActive&&!$('#people-check').checked);
 $('#protect-check').disabled=$('input[name="mode"]:checked').value==='portrait'||brushActive;
 const detail=$('#detail-check'),detailAvailable=detailRegionAvailable();
 if(detail){if(!detailAvailable&&detail.checked){detail.checked=false;stopCanvasDrag();}detail.disabled=!detailAvailable||composeSubmitting||brushActive;}
 $('#detail-field')?.classList.toggle('hidden',!shadowAvailable);
 const detailActive=detailRegionActive(),purpose=$('input[name="mode"]:checked').value==='portrait'?'合照替换':detailActive?'静态细节':$('#clean-region-check').checked&&shadowAvailable?'局部清除':$('#protect-check').checked?'保护主体':'照片';
 $('#roi-canvas').setAttribute('aria-label',purpose+'选区：可拖动框选，或用方向键移动中央选区');
 const caption=$('#roi-caption');if(caption)caption.textContent=brushActive?'当前使用画笔选区。已保存的矩形选区可在退出画笔模式后继续使用。':detailActive?'框选车轮、建筑等静止物体，不超过画面的四分之一。':'拖动框选区域，或用方向键移动选区。';
 const problem=composeProblem(),message=problem||'';
 $('#preview-btn').disabled=$('#compose-btn').disabled=!!problem;
 const feedback=$('#compose-feedback');
 if(feedback.textContent!==message)feedback.textContent=message;
 const previewFeedback=$('#preview-feedback'),previewMessage=previewDraftFeedback();
 if(previewFeedback.textContent!==previewMessage)previewFeedback.textContent=previewMessage;
 $('#compose-btn').textContent=composeSubmitting?'正在提交…':'导出';
 if(typeof draftManager!=='undefined')draftManager?.observe();
}
function drawCanvas(){updateComposeControls();if(!canvasReady())return;const c=$('#roi-canvas');c.width=canvasImage.width;c.height=canvasImage.height;const x=c.getContext('2d');x.drawImage(canvasImage,0,0);if(roi&&!brushEditor?.enabled){x.fillStyle='#88bb5540';x.strokeStyle='#ccff88';x.lineWidth=2;x.fillRect(roi[0]*c.width,roi[1]*c.height,(roi[2]-roi[0])*c.width,(roi[3]-roi[1])*c.height);x.strokeRect(roi[0]*c.width,roi[1]*c.height,(roi[2]-roi[0])*c.width,(roi[3]-roi[1])*c.height);}if(typeof drawFaceOverlay==='function')drawFaceOverlay(x,c);}
// Face boxes from the closed-eye check, numbered like the list beside the canvas.
function drawFaceOverlay(x,c){
 const groupRescue=globalThis.PhotoDockGroupRescue?.plan;
 if($('input[name="mode"]:checked')?.value!=='portrait'||!groupRescue?.matches(selected))return;
 const colours={replace:'#ff6655',no_open_source:'#ff6655',uncertain:'#ffcc33',ok:'#88dd77',unknown:'#bbbbbb'};
 x.lineWidth=Math.max(2,c.width/400);x.font=Math.round(Math.max(14,c.width/50))+'px sans-serif';
 for(const p of groupRescue.people){if(p.status==='ok'&&p.person!==faceFocus)continue;const [bx,by,bw,bh]=p.box;x.strokeStyle=x.fillStyle=colours[p.status]||'#bbbbbb';x.strokeRect(bx*c.width,by*c.height,bw*c.width,bh*c.height);x.fillText(String(p.person+1),bx*c.width,Math.max(14,by*c.height-4));}
 const focused=groupRescue.people.find(p=>p.person===faceFocus);
 if(focused){const [bx,by,bw,bh]=focused.box,pad=Math.max(bw,bh)*.6;x.lineWidth=Math.max(3,c.width/250);x.strokeStyle='#ffffff';x.strokeRect((bx-pad)*c.width,(by-pad)*c.height,(bw+2*pad)*c.width,(bh+2*pad)*c.height);}
 x.setLineDash([6,4]);x.strokeStyle='#ffffff';
 for(const r of groupRescue.replacements(selected)||[])x.strokeRect(r.roi[0]*c.width,r.roi[1]*c.height,(r.roi[2]-r.roi[0])*c.width,(r.roi[3]-r.roi[1])*c.height);
 x.setLineDash([]);
}
function updateFaceRescueControls(){
 if(!globalThis.PhotoDockGroupRescue?.plan)return;
 const field=$('#face-rescue-field');if(!field)return;
 const portrait=$('input[name="mode"]:checked')?.value==='portrait';field.classList.toggle('hidden',!portrait);
 $('#studio-view')?.classList.toggle('rescue-mode',portrait);
 const detect=$('#face-detect-btn');
 if(detect&&!detect.dataset?.busy){detect.hidden=!state?.face_analysis;detect.textContent=globalThis.PhotoDockGroupRescue.plan.analysed&&globalThis.PhotoDockGroupRescue.plan.matches(selected)?'重新检测':'检测闭眼并推荐替换';detect.disabled=composeSubmitting||!serviceOnline||selected.length<2||selected.length>10;}
 const source=$('#face-add-source');
 // Rebuild only when the frame count changes, so an open menu keeps its focus.
 if(source?.options&&source.options.length!==Math.max(0,selected.length-1)){const keep=source.value;source.innerHTML=selected.slice(1).map((id,i)=>`<option value="${i+1}">来源：第 ${i+2} 张</option>`).join('');if([...source.options].some(o=>o.value===keep))source.value=keep;}
 const add=$('#face-add-roi');if(add)add.disabled=composeSubmitting||selected.length<2||selected.length>10||!roi||!canvasReady();
}
// Face crops arrive as base64 JPEG; the page policy allows blob: images, not data:.
let faceThumbs={people:null,urls:new Map()};
function faceThumbUrl(people,data){
 if(typeof data!=='string'||!data.startsWith('data:image/jpeg;base64,'))return '';
 if(faceThumbs.people!==people){for(const url of faceThumbs.urls.values())URL.revokeObjectURL(url);faceThumbs={people,urls:new Map()};}
 let url=faceThumbs.urls.get(data);
 if(!url){const bin=atob(data.slice(23)),bytes=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)bytes[i]=bin.charCodeAt(i);url=URL.createObjectURL(new Blob([bytes],{type:'image/jpeg'}));faceThumbs.urls.set(data,url);}
 return url;
}
function renderFaceRescue(){
 const groupRescue=globalThis.PhotoDockGroupRescue?.plan;
 if(!groupRescue)return;
 updateFaceRescueControls();
 const list=$('#face-results'),board=$('#face-board');if(!list)return;
 const active=groupRescue?.matches(selected),portrait=$('input[name="mode"]:checked')?.value==='portrait';
 const manual=active?groupRescue.manual.map((m,i)=>`<li class="face-row"><span>手动区域 ${i+1} · 第 ${m.source+1} 张</span><button type="button" class="text-btn" data-face-remove="${i}">移除</button></li>`):[];
 const summary=active?groupRescue.summary():'';
 const ps=active?groupRescue.people:[],closed=ps.filter(p=>p.main_eyes_closed).length,unsure=ps.filter(p=>p.status==='uncertain').length,picked=groupRescue.choices?.size||0;
 const headline=active&&groupRescue.analysed&&ps.length?`<div class="rescue-summary"><b>${closed}</b><span>人闭眼</span><small>已选 ${picked} 处替换${unsure?' · '+unsure+' 人待确认':''} · 共 ${ps.length} 人</small></div>`:(summary?`<p class="field-note">${esc(summary)}</p>`:'');
 list.innerHTML=headline+(manual.length?`<ul class="face-list">${manual.join('')}</ul>`:'');
 for(const b of list.querySelectorAll('[data-face-remove]'))b.onclick=()=>{groupRescue.removeManual(Number(b.dataset.faceRemove));renderFaceRescue();drawCanvas();};
 if(!board)return;
 const people=active&&portrait?groupRescue.people:[];
 board.hidden=!people.length;if(!people.length){board.innerHTML='';return;}
 const groups=[
  {key:'closed',title:'闭眼',test:p=>p.status==='replace'||p.status==='no_open_source',open:true},
  {key:'unsure',title:'待确认',test:p=>p.status==='uncertain'||p.status==='unknown',open:false},
  {key:'open',title:'睁眼',test:p=>p.status==='ok',open:false}];
 const thumb=(p,frame)=>faceThumbUrl(groupRescue.people,p.thumbs?.[String(frame)]);
 const img=(src,alt)=>src?`<img src="${esc(src)}" alt="${esc(alt)}" loading="lazy">`:`<span class="face-missing">无图</span>`;
 const card=p=>{
  const chosen=groupRescue.choices.get(p.person)||0,expanded=faceBoardOpen.has(p.person)||p.status!=='ok';
  const states=new Map((p.candidates||[]).map(c=>[c.frame,c]));
  const options=[`<button type="button" class="face-pick${chosen?'':' chosen'}" data-face="${p.person}" data-frame="0" aria-pressed="${!chosen}">${img(thumb(p,0),'第 '+(p.person+1)+' 人 · 主图')}<span>原图</span></button>`,
   ...p.frames.filter(f=>f>0).map(f=>{const c=states.get(f),bad=c&&!c.usable;
    return `<button type="button" class="face-pick${f===chosen?' chosen':''}${bad?' dim':''}" data-face="${p.person}" data-frame="${f}" aria-pressed="${f===chosen}">${img(thumb(p,f),'第 '+(p.person+1)+' 人 · 第 '+(f+1)+' 张')}<span>第 ${f+1} 张${f===p.recommended_frame?' · 推荐':''}</span></button>`;})];
  return `<div class="face-card${faceFocus===p.person?' focus':''}" data-face-card="${p.person}"><button type="button" class="face-name" data-face-focus="${p.person}">第 ${p.person+1} 人</button>${expanded?`<div class="face-picks">${options.join('')}</div>`:`<button type="button" class="face-pick solo" data-face-expand="${p.person}">${img(thumb(p,0),'第 '+(p.person+1)+' 人')}</button>`}</div>`;
 };
 board.innerHTML=groups.map(g=>{const ps=people.filter(g.test);if(!ps.length)return '';
  const body=`<div class="face-cards${g.key==='open'?' compact':''}">${ps.map(card).join('')}</div>`;
  return g.open?`<section class="face-group face-group-${g.key}"><h4>${g.title} <span>${ps.length}</span></h4>${body}</section>`:
   `<details class="face-group face-group-${g.key}" data-group="${g.key}"${faceGroupsShown.has(g.key)?' open':''}><summary>${g.title} <span>${ps.length}</span></summary>${body}</details>`;}).join('');
 for(const d of board.querySelectorAll('details[data-group]'))d.ontoggle=()=>{if(d.open)faceGroupsShown.add(d.dataset.group);else faceGroupsShown.delete(d.dataset.group);};
 for(const b of board.querySelectorAll('[data-frame]'))b.onclick=()=>{groupRescue.choose(Number(b.dataset.face),Number(b.dataset.frame));faceFocus=Number(b.dataset.face);renderFaceRescue();drawCanvas();updateComposeControls();};
 for(const b of board.querySelectorAll('[data-face-expand]'))b.onclick=()=>{const n=Number(b.dataset.faceExpand);faceBoardOpen.add(n);faceFocus=n;renderFaceRescue();drawCanvas();};
 for(const b of board.querySelectorAll('[data-face-focus]'))b.onclick=()=>{const n=Number(b.dataset.faceFocus);faceFocus=faceFocus===n?null:n;renderFaceRescue();drawCanvas();};
}
function point(e){const r=$('#roi-canvas').getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))];}
$('#roi-canvas').onpointerdown=e=>{if(!canvasEditable())return;stopCanvasDrag();dragStart=point(e);dragPointerId=e.pointerId;$('#roi-canvas').setPointerCapture(e.pointerId);};
$('#roi-canvas').onpointermove=e=>{if(!dragStart||!canvasEditable()||(e.pointerId!==undefined&&e.pointerId!==dragPointerId))return;const p=point(e);roi=[Math.min(p[0],dragStart[0]),Math.min(p[1],dragStart[1]),Math.max(p[0],dragStart[0]),Math.max(p[1],dragStart[1])];drawCanvas();};
$('#roi-canvas').onpointerup=stopCanvasDrag;
$('#roi-canvas').onpointercancel=stopCanvasDrag;
$('#roi-canvas').onlostpointercapture=()=>{dragStart=null;dragPointerId=null;};
$('#center-roi').onclick=()=>{if(!canvasEditable())return;stopCanvasDrag();roi=[.3,.2,.7,.8];drawCanvas();$('#roi-canvas').focus();};
$('#roi-canvas').onkeydown=e=>{if(!roi||!canvasEditable())return;const moves={ArrowLeft:[-.01,0],ArrowRight:[.01,0],ArrowUp:[0,-.01],ArrowDown:[0,.01]};if(moves[e.key]){e.preventDefault();let [dx,dy]=moves[e.key];dx=Math.max(-roi[0],Math.min(1-roi[2],dx));dy=Math.max(-roi[1],Math.min(1-roi[3],dy));roi=[roi[0]+dx,roi[1]+dy,roi[2]+dx,roi[3]+dy];}else if(['+','=','-'].includes(e.key)){e.preventDefault();const delta=e.key==='-'?.01:-.01;const next=[Math.max(0,roi[0]+delta),Math.max(0,roi[1]+delta),Math.min(1,roi[2]-delta),Math.min(1,roi[3]-delta)];if(next[2]-next[0]>.03&&next[3]-next[1]>.03)roi=next;}drawCanvas();};
async function compose(preview){
 const problem=composeProblem();if(problem)throw Error(problem);
 const params=composeParams(preview),draftKey=JSON.stringify({...params,preview:false});
 composeSubmitting=true;updateComposeControls();
 try{
  const reply=await api('/api/compose',params);
  if(preview&&typeof reply?.id==='string')lastPreviewRequest={id:reply.id,key:draftKey};
  if(typeof reply?.id==='string')awaitedJob=reply.id;
  toast(preview?'预览开始，完成后可对比主图':'成片开始，完成后可下载图像与参数');
 }finally{
  composeSubmitting=false;composeSyncPending=true;updateComposeControls();
  try{await refresh();}finally{composeSyncPending=false;updateComposeControls();}
 }
}
$('#compose-btn').onclick=guarded(()=>compose(false));
$('#preview-btn').onclick=guarded(()=>compose(true));
$('#feather-input').oninput=()=>{$('#feather-label').textContent=$('#feather-input').value+'%';updateComposeControls();};
for(const id of ['align-check','match-exposure-check','export-format','small-people-check'])if($('#'+id))$('#'+id).onchange=updateComposeControls;
for(const input of document.querySelectorAll('input[name="mode"]'))input.onchange=()=>{const portrait=$('input[name="mode"]:checked').value==='portrait';$('#protect-check').disabled=portrait;$('#fusion-field').classList.toggle('hidden',portrait);$('#fusion-hint').classList.toggle('hidden',portrait);if(typeof renderFaceRescue==='function')renderFaceRescue();updateComposeControls();if(typeof drawCanvas==='function')drawCanvas();};
if($('#face-detect-btn'))$('#face-detect-btn').onclick=async()=>{
 const groupRescue=globalThis.PhotoDockGroupRescue?.plan,ids=[...selected],button=$('#face-detect-btn');if(!groupRescue)return;
 button.dataset.busy='1';button.disabled=true;button.textContent='正在检测…';
 try{const result=await api('/api/faces',{ids});if(ids.length===selected.length&&ids.every((id,i)=>id===selected[i])){groupRescue.setAnalysis(ids,result);toast(groupRescue.summary()||'检测完成');}}
 catch(e){toast(e.message,true);}
 finally{delete button.dataset.busy;renderFaceRescue();updateComposeControls();drawCanvas();}
};
if($('#face-add-roi'))$('#face-add-roi').onclick=()=>{const groupRescue=globalThis.PhotoDockGroupRescue?.plan;if(!groupRescue)return;const source=Number($('#face-add-source').value),warning=groupRescue.sourceWarning(roi,source),problem=groupRescue.addManual(selected,roi,source);if(problem){toast(problem,true);return;}if(warning)toast(warning,true);roi=null;renderFaceRescue();updateComposeControls();drawCanvas();};
$('#fusion-mode').onchange=updateComposeControls;
$('#protect-check').onchange=()=>switchRegionPurpose('protect');
$('#clean-region-check').onchange=()=>switchRegionPurpose('clean');
$('#shadow-check').onchange=()=>switchRegionPurpose('shadow');
if($('#detail-check'))$('#detail-check').onchange=()=>switchRegionPurpose('detail');
$('#preserve-motion-check').onchange=updateComposeControls;
$('#people-check').onchange=updateComposeControls;
if(typeof PhotoDockBrush==='function'&&document.querySelector?.('#brush-dialog')){
 brushEditor=new PhotoDockBrush(document,{
  previewUrl:id=>'/brush-preview/'+encodeURIComponent(id),
  request:async(path,data)=>{if(data!==undefined)return api(path,data);const response=await fetch(path,{cache:'no-store'}),result=await response.json();if(!response.ok)throw Error(result.error||'追踪状态暂时不可用');return result;},
  onChange:()=>{
   const enabled=!!brushEditor?.enabled;
   if(enabled&&!brushWasEnabled){
    const long=document.querySelector('input[name="mode"][value="long"]');if(long)long.checked=true;
    $('#fusion-mode').value='clean';
    for(const id of ['protect-check','clean-region-check','detail-check','shadow-check','people-check','small-people-check']){const control=$('#'+id);if(control)control.checked=false;}
    $('#preserve-motion-check').checked=true;
    $('#fusion-field').classList.remove('hidden');$('#fusion-hint').classList.remove('hidden');
    stopCanvasDrag();
   }
   const modeChanged=enabled!==brushWasEnabled;
   brushWasEnabled=enabled;
   if(modeChanged)drawCanvas();else updateComposeControls();
  },
  onConfirm:async()=>{try{await compose(true);}catch(error){toast(error.message,true);}}
 });
}else if(document.querySelector?.('#brush-open')){
 $('#brush-open').disabled=true;$('#brush-summary').textContent='画笔组件尚未加载，请重新启动新版后刷新。';
}
const draftCheckboxes={align:'align-check',protect:'protect-check',people:'people-check',small_people:'small-people-check',preserve_motion:'preserve-motion-check',clean_region:'clean-region-check',shadow:'shadow-check',detail:'detail-check',match_exposure:'match-exposure-check'};
// Added after draft version 1: older drafts lack the key and get the default.
const draftLaterDefaults={match_exposure:true};
function captureStudioDraft(){
 const options={mode:$('input[name="mode"]:checked').value,fusion:$('#fusion-mode').value,format:$('#export-format').value,feather:Number($('#feather-input').value)};
 for(const [key,id] of Object.entries(draftCheckboxes))options[key]=!!$('#'+id)?.checked;
 return {version:1,ids:[...selected],options,roi:roi?.slice()||null,brush:brushEditor?.snapshot()||{enabled:false,frames:[],tracking:null,reviewed:[]},
  rescue:globalThis.PhotoDockGroupRescue?.plan?.snapshot(selected)||null};
}
// Person choices are tied to face boxes; detect again (read-only, deterministic)
// to show them, or keep each saved choice as a manual region if that fails.
async function restoreFaceChoices(ids){
 const plan=globalThis.PhotoDockGroupRescue.plan,current=()=>!!plan.pending&&plan.matches(ids)&&plan.matches(selected);
 let message='';
 try{
  if(!state?.face_analysis)throw Error('');
  const result=await api('/api/faces',{ids});
  if(!current())return;
  const r=plan.applyPending(ids,result);
  message='已恢复草稿里的逐人替换'+(r.converted?'；'+r.converted+' 处人脸没有再识别到，改为同一位置的手动区域':'')+(r.unmatched?'；新识别到 '+r.unmatched+' 人，没有自动替换':'')+'。';
 }catch(e){
  if(!current())return;
  const n=plan.pendingToManual();
  message=(e.message?'重新检测人脸失败：'+e.message+'。':'这台电脑没有闭眼检测组件。')+(n?'已把 '+n+' 处逐人替换恢复为同一位置的手动区域。':'');
 }finally{renderFaceRescue();updateComposeControls();drawCanvas();}
 if(message)toast(message);
}
async function restoreStudioDraft(result){
 if(!state){await refresh();if(!state)throw Error('本地服务尚未连接');}
 const draft=result.draft;
 if(draft.brush.enabled&&!brushEditor)throw Error('画笔组件未加载，请刷新后恢复');
 state.assets=[...new Map([...state.assets,...result.assets].map(a=>[a.id,a])).values()];
 if(libraryBrowser)libraryBrowser.capture(draft.ids,state.assets);
 changeSelection(draft.ids);
 for(const input of document.querySelectorAll('input[name="mode"]'))input.checked=input.value===draft.options.mode;
 $('#fusion-mode').value=draft.options.fusion;$('#export-format').value=draft.options.format;$('#feather-input').value=draft.options.feather;$('#feather-label').textContent=draft.options.feather+'%';
 for(const [key,id] of Object.entries(draftCheckboxes))$('#'+id).checked=draft.options[key]??draftLaterDefaults[key];
 roi=draft.roi?.slice()||null;
 const rescuePlan=globalThis.PhotoDockGroupRescue?.plan;
 if(rescuePlan?.restoreSnapshot(draft.ids,draft.rescue||null))restoreFaceChoices(draft.ids);
 brushEditor?.restoreSnapshot(draft.brush,draft.ids,state.assets,result.tracking_record,result.tracking_seed);brushWasEnabled=!!draft.brush.enabled;
 lastPreviewRequest=null;
 const portrait=draft.options.mode==='portrait';$('#fusion-field').classList.toggle('hidden',portrait);$('#fusion-hint').classList.toggle('hidden',portrait);$('#fusion-mode').onchange();
 showView('studio');renderAssets();drawCanvas();
}
if(typeof PhotoDockDrafts!=='undefined'){
 draftManager=new PhotoDockDrafts.DraftAutosave(document,api,{named:true,capture:captureStudioDraft,restore:restoreStudioDraft,canSave:()=>!composeSubmitting&&!dragStart&&!brushEditor?.active&&!brushEditor?.trackingBusy});
 draftManager.start();
}
updateComposeControls();refresh();setInterval(refresh,2000);

const relinkControls=typeof PhotoDockRelink!=='undefined'?new PhotoDockRelink(document,api,{
 selectedIds:()=>batchRatings?.enabled?[...batchRatings.selected.keys()]:[...selected],pick:(button,callback)=>storageSettings.open('relink',button,{onChoose:callback}),
 onApplied:async()=>{lastAssets='';await refresh();if(libraryBrowser?.visible)await libraryBrowser.load(libraryBrowser.display?.filters||{});if(reviewViewer?.root.open){reviewViewer.status('原片位置已更新，可继续翻片或放大检查。');for(const [side,pane] of Object.entries(reviewViewer.sides))if(pane.failed&&pane.asset)reviewViewer.request(side,pane.asset);}}
}):null;
if(relinkControls){
 $('#library-relink').onclick=e=>relinkControls.open(null,e.currentTarget);
 $('#review-relink').onclick=e=>{const id=reviewViewer?.sides[reviewViewer.active]?.asset?.id;if(id)relinkControls.open([id],e.currentTarget);};
}
