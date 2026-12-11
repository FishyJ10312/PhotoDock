/* Ratings are durable before this client polls; this UI never creates write jobs. */
(function(global){
 'use strict';
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const valid=id=>typeof id==='string'&&/^[0-9a-f]{32}$/.test(id);
 const text=row=>!row?'评级后自动保存 XMP':row.status==='saved'?`XMP 已保存 · ${row.rating} ★`:['pending','writing'].includes(row.status)?'XMP 保存中…':row.status==='error'?'XMP 保存失败 · 可重试':row.status==='unsupported'?'仅存 Photo Quay · 此格式不使用旁车':'正在核对 XMP 状态…';
 class AutoXmpStatus{
  constructor(doc,api){
   this.doc=doc;this.api=api;this.cache=new Map();this.tracked=new Set();this.waiting=new Set();this.summary={};this.failures=[];this.busy=false;this.retrying=false;this.timer=null;this.again=false;this.lastFailures='';this.version=0;this.disposed=false;
   this.connectionError='';this.$=s=>doc.querySelector(s);
   this.$('#xmp-auto-retry').onclick=()=>this.retry(this.failures.map(a=>a.asset_id));
   this.$('#xmp-auto-refresh').onclick=()=>this.refresh();
   doc.addEventListener('close',()=>this.paint(),true);
   doc.addEventListener('click',e=>{const button=e.target.closest?.('[data-xmp-auto-retry]');if(button&&valid(button.dataset.xmpAutoRetry))this.retry([button.dataset.xmpAutoRetry]);});
   if(typeof global.MutationObserver==='function')new global.MutationObserver(()=>{this.paint();this.soon();}).observe(this.$('#library-grid'),{childList:true});
   this.soon();
  }
  observeIntent(ids){
   this.version++;
   for(const id of ids)if(valid(id)){this.tracked.delete(id);this.tracked.add(id);this.waiting.add(id);}
   while(this.tracked.size>500)this.tracked.delete(this.tracked.values().next().value);
   this.paint();this.soon();
  }
  ids(){return [...new Set([...this.doc.querySelectorAll('[data-xmp-asset]')].map(e=>e.dataset.xmpAsset).filter(valid).concat([...this.tracked].reverse()))].slice(0,500);}
  dispose(){this.disposed=true;clearTimeout(this.timer);}
  soon(){if(this.disposed)return;clearTimeout(this.timer);this.timer=setTimeout(()=>this.refresh(),100);}
  async refresh(){
   if(this.busy){this.again=true;return;}
   clearTimeout(this.timer);this.timer=null;this.busy=true;const ids=this.ids(),version=this.version;
   try{
    const result=await this.api('/api/xmp-auto/status',{ids});
    if(version!==this.version){this.again=true;return;}
    if(!result||!Array.isArray(result.assets)||!Array.isArray(result.failures)||!result.summary)throw Error('保存状态响应不完整');
    for(const id of ids){this.cache.delete(id);this.waiting.delete(id);}
    for(const row of result.assets)this.cache.set(row.asset_id,row);
    this.connectionError='';this.summary=result.summary;this.failures=result.failures;this.paint();
   }catch(e){this.connectionError='无法确认 XMP 保存状态，请连接服务后检查。'+(e.message||'');this.paint();}
   finally{
    this.busy=false;
    const delay=this.again?100:(this.summary.pending||this.summary.writing)?650:3000;this.again=false;
    if(!this.disposed)this.timer=setTimeout(()=>this.refresh(),this.doc.hidden?10000:delay);
   }
  }
  paint(){
   const dialogs=[...this.doc.querySelectorAll('dialog[open]')],modal=this.doc.activeElement?.closest?.('dialog[open]')||dialogs[dialogs.length-1];
   for(const element of this.doc.querySelectorAll('[data-xmp-asset]')){
    const id=element.dataset.xmpAsset,row=this.cache.get(id),label=this.connectionError||(this.waiting.has(id)?'正在核对 XMP 保存状态…':!row&&Number(element.dataset.xmpRating)>0?'尚无自动保存记录 · 再点星级可核对':text(row));
    if(!(modal&&element.getAttribute?.('role')==='status'&&!modal.contains(element))&&element.textContent!==label)element.textContent=label;
    element.dataset.xmpState=this.connectionError?'unknown':this.waiting.has(id)?'pending':row?.status||'none';
   }
   for(const button of this.doc.querySelectorAll('[data-xmp-auto-retry]')){
    button.hidden=this.cache.get(button.dataset.xmpAutoRetry)?.status!=='error';button.disabled=this.retrying;
   }
   const s=this.summary,pending=(s.pending||0)+(s.writing||0),failed=s.error||0;
   const message='RAW 打星后自动保存 XMP'+(pending?` · ${pending} 个保存中`:'')+(s.saved?` · ${s.saved} 个已保存`:'')+(failed?` · ${failed} 个失败，请重试`:'')+(s.unsupported?` · ${s.unsupported} 个仅存 Photo Quay`:'');
   const status=this.$('#xmp-auto-status'),notice=this.connectionError||message;if(!modal&&status.textContent!==notice)status.textContent=notice;
   status.classList.toggle('imports-error',failed>0||!!this.connectionError);
   const retry=this.$('#xmp-auto-retry');retry.hidden=!this.failures.length;retry.disabled=this.retrying;retry.textContent='重试这 '+this.failures.length+' 个失败文件';
   const signature=JSON.stringify(this.failures);
   if(signature!==this.lastFailures){this.lastFailures=signature;this.$('#xmp-auto-failures').innerHTML=this.failures.map(a=>`<li><b>${esc(a.name||a.asset_id)}</b><p>评级保留于 Photo Quay；XMP 未保存。${esc(a.message)}</p><button type="button" class="text-btn" data-xmp-auto-retry="${esc(a.asset_id)}">重试此文件</button></li>`).join('');}
   this.$('#xmp-auto-errors').hidden=!this.failures.length;
  }
  async retry(ids){
   if(this.retrying||!ids.length)return;const scope=[...new Set(ids.filter(valid))].slice(0,500);if(!scope.length)return;
   this.retrying=true;this.paint();
   try{await this.api('/api/xmp-auto/retry',{ids:scope});this.observeIntent(scope);}
   catch(e){this.connectionError='重试未确认，请检查保存状态。'+(e.message||'');}
   finally{this.retrying=false;this.paint();this.soon();}
  }
 }
 const out={AutoXmpStatus,text};if(typeof module!=='undefined'&&module.exports)module.exports=out;else global.PhotoDockAutoXmp=out;
})(globalThis);
