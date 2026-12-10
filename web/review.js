/* Original-size browsing is independent from darkroom selection. */
(function(global){
 'use strict';
 const scaleFor=(w,h,vw,vh,zoom)=>zoom==='100'?1:Math.min(1,Math.max(1,vw)/w,Math.max(1,vh)/h);
 async function loadReviewImage(fetcher,id,token,asset={}){
  const response=await fetcher('/api/review/image',{method:'POST',headers:{'Content-Type':'application/json','X-PhotoDock-Token':token},body:JSON.stringify({id})});
  if(response.ok)return {blob:await response.blob(),info:JSON.parse(response.headers.get('X-PhotoDock-Image'))};
  const error=await response.json();
  if(asset.preview&&response.status!==403){
   const cached=await fetcher('/preview/'+encodeURIComponent(id));
   if(cached.ok)return {blob:await cached.blob(),info:{kind:'cached'}};
  }
  throw Error(error.error||'大图未能读取；请连接原片所在磁盘，或重新定位原片');
 }
 class ReviewViewer{
  constructor(doc,api,options={}){
   this.doc=doc;this.api=api;this.options=options;this.$=s=>doc.querySelector(s);this.root=this.$('#review-dialog');
   this.rows=[];this.index=0;this.active='right';this.zoom='fit';this.comparing=false;this.queue={};this.serial=0;this.running=false;this.ratingPending=new Set();this.pageBusy=false;
   this.sides={};
   for(const side of ['left','right']){
    const pane=this.$('#review-'+side),viewport=pane.querySelector('.review-viewport');
    this.sides[side]={pane,viewport,slot:pane.querySelector('.review-image-slot'),name:pane.querySelector('.review-name'),note:pane.querySelector('.review-note'),seq:0,asset:null,image:null,url:null,center:[.5,.5]};
    pane.onclick=()=>{this.active=side;this.controls();};
    viewport.onscroll=()=>this.scrolled(side);
    viewport.onpointerdown=e=>{if(e.button!==0)return;this.active=side;this.controls();this.drag={side,x:e.clientX,y:e.clientY,left:viewport.scrollLeft,top:viewport.scrollTop,id:e.pointerId};viewport.setPointerCapture(e.pointerId);e.preventDefault();};
    viewport.onpointermove=e=>{if(this.drag?.side!==side||this.drag.id!==e.pointerId)return;viewport.scrollLeft=this.drag.left+this.drag.x-e.clientX;viewport.scrollTop=this.drag.top+this.drag.y-e.clientY;};
    const end=()=>{this.drag=null;};viewport.onpointerup=end;viewport.onpointercancel=end;viewport.onlostpointercapture=end;
    if(typeof global.ResizeObserver==='function')new global.ResizeObserver(()=>{if(this.root.open)this.layout(side);}).observe(viewport);
   }
   this.$('#review-close').onclick=()=>this.root.close();
   if(this.$('#review-xmp-sync'))this.$('#review-xmp-sync').onclick=()=>{const s=this.sides[this.active];if(s.asset&&s.infoReady&&!this.ratingPending.has(s.asset.id))this.options.onXmp?.(s.asset);};
   this.$('#review-prev').onclick=()=>this.move(-1);this.$('#review-next').onclick=()=>this.move(1);
   this.$('#review-fit').onclick=()=>this.setZoom('fit');this.$('#review-100').onclick=()=>this.setZoom('100');
   this.$('#review-pin').onclick=()=>this.pin();this.$('#review-single').onclick=()=>this.single();
   this.$('#review-retry').onclick=()=>{const a=this.sides[this.active].asset;if(a)this.request(this.active,a);};
   for(const button of this.root.querySelectorAll('[data-review-rating]'))button.onclick=()=>this.rate(Number(button.dataset.reviewRating));
   for(const button of this.root.querySelectorAll('[data-review-flag]'))button.onclick=()=>this.mark({flag:button.dataset.reviewFlag});
   for(const button of this.root.querySelectorAll('[data-review-label]'))button.onclick=()=>this.mark({label:button.dataset.reviewLabel});
   this.root.addEventListener('keydown',e=>this.key(e));
   this.root.addEventListener('close',()=>{this.serial++;this.queue={};for(const side of ['left','right'])this.release(side);this.options.onClose?.();const opener=this.opener?.isConnected?this.opener:doc.querySelector('[data-review-id="'+this.returnId+'"]');opener?.focus({preventScroll:true});});
  }
  status(s,error=false){const n=this.$('#review-status');n.textContent=s;n.classList.toggle('imports-error',error);}
  open(id,rows,opener){
   this.opener=opener;this.returnId=id;this.rows=[...rows];this.index=this.rows.findIndex(a=>a.id===id);if(this.index<0)return;
   if(this.$('#review-relink'))this.$('#review-relink').hidden=true;this.status('← → 翻片 · 0–5 标记星级 · Z 切换100% · C 固定参考图');this.serial++;this.queue={};this.zoom='fit';this.comparing=false;this.active='right';this.root.classList.remove('review-comparing');
   for(const side of ['left','right'])this.release(side);
   if(!this.root.open)this.root.showModal();this.request('right',this.rows[this.index]);this.controls();
  }
  release(side){const s=this.sides[side];s.seq++;if(s.url)global.URL.revokeObjectURL(s.url);s.url=null;s.image=null;s.slot.replaceChildren();s.asset=null;s.failed=false;}
  request(side,asset){
   this.release(side);const s=this.sides[side];s.asset={...asset};s.infoReady=false;s.center=[.5,.5];s.name.textContent=asset.name;s.note.textContent='正在读取原尺寸图像…';
   this.queue[side]={asset:{...asset},seq:s.seq,serial:this.serial};this.controls();this.drain();
  }
  async drain(){
   if(this.running)return;this.running=true;
   try{while(this.root.open&&(this.queue.left||this.queue.right)){
    const side=this.queue.left?'left':'right',job=this.queue[side];delete this.queue[side];const s=this.sides[side];
    const current=()=>this.root.open&&job.serial===this.serial&&s.seq===job.seq;
    try{
     const a=await this.api('/api/review/info',{id:job.asset.id});if(!current())continue;s.asset=(s.asset.rating_revision||0)>(a.rating_revision||0)?{...a,rating:s.asset.rating,rating_revision:s.asset.rating_revision}:a;s.infoReady=true;this.controls();
     const result=await this.options.loadImage(a.id,a);if(!current())continue;
     const url=global.URL.createObjectURL(result.blob),img=new global.Image();img.alt=a.name;img.draggable=false;img.src=url;
     try{await img.decode();}catch(e){global.URL.revokeObjectURL(url);throw Error('大图解码失败，请重试');}
     if(!current()){global.URL.revokeObjectURL(url);continue;}
     s.url=url;s.image=img;s.kind=result.info.kind;s.failed=s.kind==='cached';s.slot.replaceChildren(img);this.layout(side);
     s.note.textContent=img.naturalWidth+' × '+img.naturalHeight+' · '+(s.kind==='cached'?'仅缓存缩略图，原片未能读取；100%按缓存像素，可重新定位原片':s.kind==='embedded'?'RAW 内嵌预览；100%按此预览像素':s.kind==='converted'?'原尺寸显示转换 · 8 位 sRGB':'原图分辨率 · 保留原文件显示信息');
    }catch(e){if(current()){s.failed=true;s.note.textContent=e.message||'大图读取失败';this.status('无法显示「'+job.asset.name+'」；可重试或继续翻片、标记星级。',true);}}
    if(current())this.controls();
   }}finally{this.running=false;}
  }
  async move(delta){
   if(this.pageBusy)return;const next=this.index+delta;
   if(next>=0&&next<this.rows.length)this.index=next;
   else{
    if(!this.options.page||!this.options.canPage?.(delta))return;
    this.pageBusy=true;const serial=this.serial;this.controls();
    try{const rows=await this.options.page(delta);if(!this.root.open||serial!==this.serial)return;if(!rows?.length)throw Error('没有更多照片');this.rows=rows;this.index=delta>0?0:rows.length-1;}
    catch(e){this.status(e.message||'下一页未能读取，请重试',true);return;}
    finally{this.pageBusy=false;this.controls();}
   }
   this.active='right';if(this.$('#review-relink'))this.$('#review-relink').hidden=true;this.status('← → 翻片 · 0–5 标记星级 · Z 切换100% · C 固定参考图');this.request('right',this.rows[this.index]);
  }
  pin(){const a=this.sides.right.asset;if(!a)return;this.comparing=true;this.root.classList.add('review-comparing');this.request('left',a);this.active='right';this.layout('right');this.move(1);this.controls();}
  single(){this.comparing=false;delete this.queue.left;this.release('left');this.root.classList.remove('review-comparing');this.active='right';this.layout('right');this.controls();}
  setZoom(mode){this.zoom=mode;for(const side of ['left','right'])this.layout(side);this.controls();}
  layout(side){
   const s=this.sides[side];if(!s.image||!this.root.open)return;
   const scale=scaleFor(s.image.naturalWidth,s.image.naturalHeight,s.viewport.clientWidth,s.viewport.clientHeight,this.zoom);
   s.image.style.width=s.image.naturalWidth*scale+'px';s.image.style.height=s.image.naturalHeight*scale+'px';
   s.slot.style.width=Math.max(s.viewport.clientWidth,s.image.naturalWidth*scale)+'px';s.slot.style.height=Math.max(s.viewport.clientHeight,s.image.naturalHeight*scale)+'px';
   this.centerAt(side,s.center);
  }
  centerAt(side,center){const s=this.sides[side];s.center=[...center];if(!s.image)return;
   const w=parseFloat(s.image.style.width),h=parseFloat(s.image.style.height),v=s.viewport;
   const x=Math.max(0,(v.scrollWidth-w)/2+center[0]*w-v.clientWidth/2),y=Math.max(0,(v.scrollHeight-h)/2+center[1]*h-v.clientHeight/2);
   if(Math.abs(v.scrollLeft-x)>.75)v.scrollLeft=x;if(Math.abs(v.scrollTop-y)>.75)v.scrollTop=y;
  }
  scrolled(side){const s=this.sides[side];if(!s.image||side!==this.active)return;const v=s.viewport,w=parseFloat(s.image.style.width),h=parseFloat(s.image.style.height);
   s.center=[Math.max(0,Math.min(1,(v.scrollLeft+v.clientWidth/2-(v.scrollWidth-w)/2)/w)),Math.max(0,Math.min(1,(v.scrollTop+v.clientHeight/2-(v.scrollHeight-h)/2)/h))];
   if(this.comparing&&this.$('#review-sync').checked)this.centerAt(side==='left'?'right':'left',s.center);
  }
  async rate(rating){
   const a=this.sides[this.active].asset;if(!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id))return;this.ratingPending.add(a.id);this.controls();
   try{const saved=await this.api('/api/review/rating',{id:a.id,rating,revision:a.rating_revision||0});
    for(const s of Object.values(this.sides))if(s.asset?.id===a.id)s.asset={...s.asset,...saved};
    this.rows=this.rows.map(row=>row.id===a.id?{...row,...saved}:row);this.options.onRating?.(saved);
    if(this.root.open)this.status('「'+a.name+'」'+(rating?'已标记 '+rating+' 星':'已清除星级')+(a.kind==='raw'?' · RAW 旁车自动保存，状态见下方提示':' · 星级保存在 Photo Quay'));
   }catch(e){if(this.root.open)this.status(e.message||'星级未保存，请重试',true);}
   finally{this.ratingPending.delete(a.id);this.controls();}
  }
  async mark(change){
   const a=this.sides[this.active].asset;if(!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id))return;
   if('label' in change&&change.label===(a.label||''))change={label:''};
   this.ratingPending.add(a.id);this.controls();
   try{const saved=await this.api('/api/review/flag',{id:a.id,...change,revision:a.flag_revision||0});
    for(const s of Object.values(this.sides))if(s.asset?.id===a.id)s.asset={...s.asset,...saved};
    this.rows=this.rows.map(row=>row.id===a.id?{...row,...saved}:row);this.options.onFlag?.(saved);
    const names={pick:'已选中',reject:'已拒绝','':'已取消旗标'},labels={red:'红色',yellow:'黄色',green:'绿色',blue:'蓝色',purple:'紫色'};
    if(this.root.open)this.status('「'+a.name+'」'+('flag' in change?names[saved.flag]:saved.label?'已标'+labels[saved.label]+'色标':'已清除色标')+' · 旗标与色标保存在 Photo Quay，不写入 XMP');
   }catch(e){if(this.root.open)this.status(e.message||'标记未保存，请重试',true);}
   finally{this.ratingPending.delete(a.id);this.controls();}
  }
  controls(){
   const a=this.sides[this.active].asset;
   for(const button of this.root.querySelectorAll('[data-review-flag]')){button.setAttribute('aria-pressed',String((a?.flag||'')===button.dataset.reviewFlag));button.disabled=!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id);}
   for(const button of this.root.querySelectorAll('[data-review-label]')){button.setAttribute('aria-pressed',String((a?.label||'')===button.dataset.reviewLabel));button.disabled=!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id);}
   if(this.$('#review-auto-xmp')){this.$('#review-auto-xmp').dataset.xmpAsset=a?.id||'';this.$('#review-auto-xmp').dataset.xmpRating=String(a?.rating||0);this.$('#review-auto-retry').dataset.xmpAutoRetry=a?.id||'';this.options.onXmpStatus?.();}
   if(this.$('#review-relink'))this.$('#review-relink').hidden=!this.sides[this.active].failed;
   this.$('#review-title').textContent=this.comparing?'双图对比':'大图浏览';
   this.$('#review-position').textContent=(this.index+1)+' / '+this.rows.length+' · 当前页';
   this.$('#review-rating-label').textContent=a?'标记：'+a.name:'请选择照片';
   for(const button of this.root.querySelectorAll('[data-review-rating]')){const n=Number(button.dataset.reviewRating);button.setAttribute('aria-pressed',String((a?.rating||0)===n));button.disabled=!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id);}
   for(const side of ['left','right'])this.sides[side].pane.classList.toggle('review-active',side===this.active);
   this.$('#review-left').hidden=!this.comparing;this.$('#review-single').hidden=!this.comparing;this.$('#review-sync-label').hidden=!this.comparing;
   this.$('#review-prev').disabled=this.pageBusy||(this.index===0&&!this.options.canPage?.(-1));this.$('#review-next').disabled=this.pageBusy||(this.index>=this.rows.length-1&&!this.options.canPage?.(1));
   this.$('#review-fit').setAttribute('aria-pressed',String(this.zoom==='fit'));this.$('#review-100').setAttribute('aria-pressed',String(this.zoom==='100'));
   this.$('#review-pin').disabled=!this.sides.right.asset;
   if(this.$('#review-xmp-sync'))this.$('#review-xmp-sync').disabled=!a||!this.sides[this.active].infoReady||this.ratingPending.has(a.id);
  }
  key(e){
   const target=e.target;
   // Checkbox focus remains part of browsing; actual editors retain their keys.
   const editing=target?.isContentEditable||['TEXTAREA','SELECT'].includes(target?.tagName)||(target?.tagName==='INPUT'&&target.type!=='checkbox');
   if(e.altKey||e.ctrlKey||e.metaKey||editing)return;
   if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();this.move(e.key==='ArrowLeft'?-1:1);}
   else if(/^[0-5]$/.test(e.key)){e.preventDefault();this.rate(Number(e.key));}
   else if(/^[6-9]$/.test(e.key)){e.preventDefault();this.mark({label:['red','yellow','green','blue'][Number(e.key)-6]});}
   else if(['p','x','u'].includes(e.key.toLowerCase())){e.preventDefault();this.mark({flag:{p:'pick',x:'reject',u:''}[e.key.toLowerCase()]});}
   else if(e.key.toLowerCase()==='z'){e.preventDefault();this.setZoom(this.zoom==='100'?'fit':'100');}
   else if(e.key.toLowerCase()==='c'){e.preventDefault();this.pin();}
  }
 }
 const out={ReviewViewer,scaleFor,loadReviewImage};if(typeof module!=='undefined'&&module.exports)module.exports=out;else global.PhotoDockReview=out;
})(globalThis);
