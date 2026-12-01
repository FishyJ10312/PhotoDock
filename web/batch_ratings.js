/* Batch marking owns a separate explicit selection, never the darkroom order. */
(function(global){
 'use strict';
 class BatchRatings{
  constructor(doc,api,options){this.doc=doc;this.api=api;this.options=options;this.$=s=>doc.querySelector(s);this.selected=new Map();this.enabled=false;this.busy=false;
   this.$('#batch-toggle').onclick=()=>{if(this.busy)return;this.enabled=!this.enabled;this.options.render();this.paint();};
   this.$('#batch-page').onclick=()=>this.selectPage();this.$('#batch-clear').onclick=()=>{if(!this.busy){this.selected.clear();this.paint();}};
   const report=this.$('#batch-report');if(report)report.onclick=()=>{if(this.selected.size)doc.dispatchEvent(new doc.defaultView.CustomEvent('photodock:report',{detail:{scope:{scope:'assets',ids:[...this.selected.keys()]},opener:report}}));};
   for(const b of doc.querySelectorAll('[data-batch-rating]'))b.onclick=()=>this.rate(Number(b.dataset.batchRating));
  }
  message(text,error=false){this.$('#batch-status').textContent=text;this.$('#batch-status').classList.toggle('imports-error',error);}
  toggle(asset){if(this.busy)return;if(this.selected.has(asset.id))this.selected.delete(asset.id);else if(this.selected.size<500)this.selected.set(asset.id,{...asset});else this.message('每批最多500个文件，请先标记当前批次。',true);this.paint();}
  selectPage(){if(this.busy)return;const rows=this.options.rows();const extra=rows.filter(a=>!this.selected.has(a.id));if(extra.length+this.selected.size>500){this.message('加入本页会超过500个，请先标记当前批次。',true);return;}for(const a of extra)this.selected.set(a.id,{...a});this.paint();}
  // Only confirmed local writes advance selected notes. A background refresh must
  // not silently accept another window's edits or expand the photographer's batch.
  acceptSaved(rows){for(const a of rows){const selected=this.selected.get(a.id);if(selected&&Number.isInteger(a.rating_revision)&&a.rating_revision>=(selected.rating_revision||0))this.selected.set(a.id,{...selected,...a});}}
  paint(){this.$('#batch-panel').hidden=!this.enabled;this.$('#batch-toggle').setAttribute('aria-pressed',String(this.enabled));this.$('#batch-toggle').textContent=this.enabled?'结束批量标记':'批量标记星级';
   const pageIds=new Set(this.options.rows().map(a=>a.id));const here=[...this.selected.keys()].filter(id=>pageIds.has(id)).length;
   this.$('#batch-count').textContent='已勾选 '+this.selected.size+' 个 · 本页 '+here+' 个'+(this.selected.size>here?' · 其他页 '+(this.selected.size-here)+' 个':'');
   if(this.$('#batch-xmp-sync'))this.$('#batch-xmp-sync').disabled=this.busy||!this.selected.size;
   this.$('#batch-toggle').disabled=this.busy;this.$('#batch-page').disabled=this.busy||!pageIds.size;this.$('#batch-clear').disabled=this.busy||!this.selected.size;if(this.$('#batch-report'))this.$('#batch-report').disabled=!this.selected.size;
   for(const b of this.doc.querySelectorAll('[data-batch-rating]'))b.disabled=this.busy||!this.selected.size;
   for(const b of this.doc.querySelectorAll('[data-batch-id]')){b.checked=this.selected.has(b.dataset.batchId);b.disabled=this.busy;}
  }
  async rate(rating){if(this.busy||!this.selected.size)return;const items=[...this.selected.values()].map(a=>({id:a.id,revision:a.rating_revision||0}));this.busy=true;this.paint();this.message('正在标记 '+items.length+' 个文件…');
   try{const result=await this.api('/api/review/ratings',{items,rating});
    const retry='标记结果尚未确认，批选已保留；请再次点击同一星级核对。';
    if(!Array.isArray(result?.assets)||result.assets.length!==items.length)throw Error(retry);
    // Validate the whole acknowledgement before advancing any selected revision.
    // Missing versions must not turn a committed but uncertain write into success.
    const pending=new Map(items.map(a=>[a.id,a.revision]));
    for(const a of result.assets){
     if(!a||!pending.has(a.id)||a.rating!==rating||!Number.isSafeInteger(a.rating_revision)||a.rating_revision<pending.get(a.id))throw Error(retry);
     pending.delete(a.id);
    }
    if(pending.size)throw Error(retry);
    this.acceptSaved(result.assets);this.options.onSaved(result.assets);this.message('已为 '+items.length+' 个文件'+(rating?'标记 '+rating+' 星':'清除星级')+(result.assets.some(a=>a.kind==='raw')?' · RAW 旁车自动保存':'')+'，原片未改动');
   }catch(e){this.message(e.message||'整批标记未完成，请重试',true);}finally{this.busy=false;this.paint();}
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={BatchRatings};else global.PhotoDockBatch={BatchRatings};
})(globalThis);
