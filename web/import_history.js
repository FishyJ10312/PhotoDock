/* History is read on user action. Task controls keep their original safety rules. */
(function(global){
 'use strict';
 const FILTERS={all:'全部任务',unfinished:'未完成',completed:'已完成',cancelled:'已取消'};
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const count=value=>Number.isSafeInteger(value)&&value>=0;
 class ImportHistory{
  constructor(doc,api,taskHTML,{busy=new Set(),refreshState=()=>{},details=null,safeError=error=>String(error?.message||'操作未完成')}={}){
   this.doc=doc;this.api=api;this.taskHTML=taskHTML;this.taskBusy=busy;this.refreshState=refreshState;this.details=details;this.safeError=safeError;
   this.$=selector=>doc.querySelector(selector);this.dialog=this.$('#import-history-dialog');this.rows=this.$('#import-history-tasks');this.opener=this.$('#import-history-open');
   this.epoch=0;this.session=0;this.loading=false;this.display=null;this.requested={filter:'all',page:0};
   this.$('#import-history-close').onclick=()=>this.dialog.close();
   this.$('#import-history-filter').onchange=()=>this.load(this.$('#import-history-filter').value,0);
   this.$('#import-history-refresh').onclick=()=>this.load(this.$('#import-history-filter').value,0);
   this.$('#import-history-retry').onclick=()=>this.load(this.requested.filter,this.requested.page);
   this.$('#import-history-prev').onclick=()=>this.load(this.display.filter,this.display.page-1);
   this.$('#import-history-next').onclick=()=>this.load(this.display.filter,this.display.page+1);
   this.dialog.addEventListener('close',()=>{
    ++this.epoch;++this.session;this.loading=false;
    const hidden=this.opener?.closest?.('.view')?.classList?.contains?.('hidden');
    if(this.opener&&this.opener.isConnected!==false&&!this.opener.disabled&&!hidden&&(!this.opener.getClientRects||this.opener.getClientRects().length))this.opener.focus();
   });
  }
  open(){
   ++this.epoch;++this.session;this.display=null;this.loading=false;this.requested={filter:'all',page:0};
   this.rows.innerHTML='<div class="card imports-tasks-empty">正在读取历史任务…</div>';
   this.$('#import-history-display').textContent='尚未读取任务';this.$('#import-history-page').textContent='—';this.$('#import-history-filter').value='all';
   if(!this.dialog.open)this.dialog.showModal();return this.load('all',0);
  }
  captureFocus(){
   const element=this.doc.activeElement,button=element?.closest?.('[data-import-action],[data-import-details]');
   if(!button||!this.rows.contains?.(button))return null;
   return {element,id:button.dataset.importTask||button.dataset.importDetails,action:button.dataset.importAction,details:!!button.dataset.importDetails};
  }
  restoreFocus(focus){
   if(!focus||!this.dialog.open||this.details?.dialog.open)return;
   if(this.doc.activeElement!==focus.element&&this.doc.activeElement!==this.doc.body)return;
   if(focus.element.isConnected!==false)return;
   const buttons=[...this.rows.querySelectorAll('[data-import-action],[data-import-details]')];
   const match=buttons.find(button=>(button.dataset.importTask||button.dataset.importDetails)===focus.id&&(focus.details?!!button.dataset.importDetails:button.dataset.importAction===focus.action))||buttons.find(button=>button.dataset.importTask===focus.id&&!button.disabled);
   if(match&&!match.disabled)match.focus();else if(!this.taskBusy.has(focus.id))this.rows.focus();
  }
  bindTasks(){
   for(const button of this.rows.querySelectorAll('[data-import-action]')){
    button.disabled=this.loading||this.display?.filter!==this.requested.filter||button.dataset.importResumeBlocked==='true'||this.taskBusy.has(button.dataset.importTask);
    button.onclick=()=>{if(!button.disabled)return this.control(button.dataset.importTask,button.dataset.importAction,button);};
   }
   for(const button of this.rows.querySelectorAll('[data-import-details]')){
    button.disabled=!this.details||this.loading||this.display?.filter!==this.requested.filter;
    button.onclick=()=>{if(button.disabled)return;const id=button.dataset.importDetails;this.dialog.close();const reading=this.details.open(id,this.opener);this.details.returnTask=null;return reading;};
   }
  }
  updateControls(){
   const mismatch=this.display?.filter!==this.requested.filter;
   this.$('#import-history-prev').disabled=this.loading||!this.display||mismatch||this.display.page<=0;
   this.$('#import-history-next').disabled=this.loading||!this.display||mismatch||this.display.page>=this.display.total_pages-1;
   this.$('#import-history-refresh').disabled=this.loading;this.$('#import-history-retry').disabled=this.loading;this.bindTasks();
  }
  async load(filter='all',page=0){
   if(!this.dialog.open||!Object.hasOwn(FILTERS,filter)||!count(page))return;
   const epoch=++this.epoch,focus=this.captureFocus();this.loading=true;this.requested={filter,page};
   this.$('#import-history-filter').value=filter;this.$('#import-history-retry').hidden=true;
   this.$('#import-history-status').textContent='正在读取「'+FILTERS[filter]+'」…';this.$('#import-history-status').classList.remove('imports-error');
   if(this.display)this.$('#import-history-display').textContent='仍显示「'+FILTERS[this.display.filter]+'」第 '+(this.display.page+1)+' 页的上次结果';
   this.updateControls();
   try{
    const revision=this.display?.filter===filter?this.display.revision:null;
    const result=await this.api('/api/imports/task_history',{page,page_size:20,filter,...(revision?{revision}:{})});
    if(epoch!==this.epoch||!this.dialog.open)return;
    const pages=count(result?.total)?Math.max(1,Math.ceil(result.total/20)):null;
    const revisionValid=typeof result?.revision==='string'&&/^(0|[1-9][0-9]{0,18})$/.test(result.revision);
    const reason=result?.reset_reason;
    const reset=result?.page_reset===true&&result.page===0&&result.page_requested===page&&(
     reason==='catalog_changed'&&revision&&result.revision!==revision||
     reason==='revision_required'&&page>0&&!revision||
     (reason==='page_out_of_range'||reason==null)&&page>0&&page>=pages);
    if(!result||!revisionValid||result.filter!==filter||result.page_size!==20||pages===null||result.total_pages!==pages||(!reset&&(result.page!==page||result.page_reset===true||revision&&result.revision!==revision))||!count(result.page)||result.page>=pages||!Array.isArray(result.tasks)||result.tasks.length!==Math.min(20,result.total-result.page*20)||result.tasks.some(task=>!task||typeof task!=='object'||typeof task.id!=='string'||!task.id)||new Set(result.tasks.map(task=>task.id)).size!==result.tasks.length)throw Error('历史任务返回不完整，请刷新后再查看。');
    this.display=result;this.requested={filter,page:result.page};
    this.rows.innerHTML=result.tasks.map(task=>'<section class="import-history-record"><p class="field-note import-history-created">开始于 '+escape(typeof task.created==='string'?task.created.replace('T',' '):'时间未记录')+'</p>'+this.taskHTML(task)+'</section>').join('')||'<div class="card imports-tasks-empty">此筛选下没有导入任务。</div>';
    this.$('#import-history-display').textContent='当前显示「'+FILTERS[filter]+'」 · '+result.total+' 项任务 · 本次读取的状态';
    this.$('#import-history-page').textContent=result.total?'第 '+(result.page*20+1)+'–'+(result.page*20+result.tasks.length)+' 项 / 共 '+result.total+' 项':'没有符合筛选的任务';
    this.$('#import-history-status').textContent=reset?'任务列表已变化，已更新第一页；请从这里重新翻页。':'任务已读取。刷新可查看新任务；列表变化会明确回到第一页，读取失败保留上次结果。';
   }catch(error){
    if(epoch!==this.epoch||!this.dialog.open)return;
    this.$('#import-history-status').textContent=this.safeError(error);this.$('#import-history-status').classList.add('imports-error');this.$('#import-history-retry').hidden=false;
   }finally{if(epoch===this.epoch){this.loading=false;this.updateControls();this.restoreFocus(focus);}}
  }
  async control(id,action,button){
   if(this.taskBusy.has(id)||!this.dialog.open||this.loading)return;
   const focus=this.captureFocus(),session=this.session;this.taskBusy.add(id);this.bindTasks();
   try{
    await this.api('/api/imports/control',{id,action});
    const target={...this.requested};
    await Promise.all([this.dialog.open&&session===this.session?this.load(target.filter,target.page):Promise.resolve(),this.refreshState()]);
   }catch(error){
    if(this.dialog.open&&session===this.session){this.$('#import-history-status').textContent=this.safeError(error);this.$('#import-history-status').classList.add('imports-error');}
   }finally{this.taskBusy.delete(id);this.bindTasks();if(session===this.session)this.restoreFocus(focus);}
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={ImportHistory};else global.PhotoDockImportHistory=ImportHistory;
})(globalThis);
