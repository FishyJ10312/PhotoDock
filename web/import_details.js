/* Task details read ledger records only, on an explicit user action. */
(function(global){
 'use strict';
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const text=value=>typeof value==='string'?value:'';
 const safeCount=value=>Number.isSafeInteger(value)&&value>=0?value:null;
 const countLabel=value=>safeCount(value)===null?'—':value.toLocaleString('zh-CN');
 const sizeLabel=value=>{if(safeCount(value)===null)return '大小不明';return value>=1073741824?(value/1073741824).toFixed(1)+' GB':value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';};
 const FILTERS={all:'全部记录',unfinished:'未完成',completed:'已完成',error:'需处理'};
 const STATUS={queued:'待导入',archiving:'等待归档',done:'已归档',duplicate:'已存在',error:'需处理',excluded:'不在当前范围'};
 function taskRange(task={}){
  const range=[];
  if(task.scope==='all')range.push('全部日期');else if(text(task.day))range.push('拍摄日期 '+task.day+'（已固定）');
  if(task.media)range.push({all:'照片和视频',photo:'仅照片 · 含 RAW',video:'仅视频'}[task.media]||'类型未记录');
  if(task.selection_mode==='fixed'){range.push('手选范围已固定');if(safeCount(task.excluded_count)>0)range.push('开始时排除 '+task.excluded_count+' 个');}
  else if(task.selection_mode==='all')range.push('按条件全选');
  return range.join(' / ')||'这项任务未记录日期与选片范围。';
 }
 function summaryHTML(summary={}){
  const excluded=summary.statuses&&typeof summary.statuses==='object'&&!Array.isArray(summary.statuses)?(summary.statuses.excluded??0):null;
  return [['记录总数',summary.row_total],['已归档',summary.done],['已存在',summary.duplicates],['未完成',summary.unfinished],['需处理',summary.error_count??summary.failed],['不在当前范围',excluded]].map(([label,value])=>'<div><b>'+countLabel(value)+'</b><span>'+label+'</span></div>').join('');
 }
 function summaryCaption(summary={},previous=false){return '本次任务 · 当前范围 '+countLabel(summary.selected_total??summary.total)+' 个文件 · '+(previous?'上次读取的状态':'刚刚读取的状态');}
 function entryRows(entries){
  return entries.slice(0,100).map(entry=>{
   const name=text(entry.name)||'文件名未记录',kind=entry.kind==='video'||entry.kind==='movie'?'视频':entry.kind==='raw'?'RAW':'照片';
   const marks=[kind,sizeLabel(entry.bytes)];if(Number.isInteger(entry.slot)&&entry.slot>0)marks.push('卡槽 '+entry.slot);
   const status=entry.status==='archiving'&&entry.receipt_status==='error'?'归档需处理':STATUS[entry.status]||'状态未记录';
   const error=text(entry.error)||text(entry.receipt_error),path=text(entry.archive_path),archivedName=text(entry.archive_name);
   const completed=entry.status==='done'||entry.status==='duplicate';
   const archive=completed&&path?(archivedName?'<b>'+escape(archivedName)+'</b>':'')+'<small title="'+escape(path)+'">'+escape(path)+'</small>':completed?'未找到可关联的归档记录':'尚无归档记录';
   return '<tr><td><b>'+escape(name)+'</b><small>'+escape(marks.join(' · '))+'</small></td><td>'+escape(text(entry.captured)||'日期不明')+'</td><td><span class="import-entry-status">'+escape(status)+'</span>'+(error?'<small class="imports-error">'+escape(error)+'</small>':'')+'</td><td>'+archive+'</td></tr>';
  }).join('')||'<tr><td colspan="4" class="import-details-empty">此筛选下没有文件记录。</td></tr>';
 }
 class ImportDetails{
  constructor(doc,api){
   this.doc=doc;this.api=api;this.$=selector=>doc.querySelector(selector);this.dialog=this.$('#import-details-dialog');
   this.epoch=0;this.loading=false;this.id=null;this.display=null;this.requested={filter:'all',page:0};
   this.$('#import-details-close').onclick=()=>this.dialog.close();
   const report=this.$('#import-details-report');
   if(report)report.onclick=()=>{if(this.id)doc.dispatchEvent(new global.CustomEvent('photodock:report',{detail:{scope:{scope:'import_task',task_id:this.id},opener:report}}));};
   this.$('#import-details-filter').onchange=()=>this.load(this.$('#import-details-filter').value,0);
   this.$('#import-details-refresh').onclick=()=>this.load(this.$('#import-details-filter').value,0);
   this.$('#import-details-retry').onclick=()=>this.load(this.requested.filter,this.requested.page);
   this.$('#import-details-prev').onclick=()=>this.load(this.display.filter,this.display.page-1);
   this.$('#import-details-next').onclick=()=>this.load(this.display.filter,this.display.page+1);
   this.dialog.addEventListener('close',()=>{
    ++this.epoch;this.loading=false;this.id=null;
    const candidates=[...doc.querySelectorAll('[data-import-details]')];
    const opener=candidates.find(button=>button.dataset.importDetails===this.returnTask)||this.returnFocus;
    const hidden=opener?.closest?.('.view')?.classList?.contains?.('hidden');
    if(opener&&opener.isConnected!==false&&!opener.disabled&&!hidden&&(!opener.getClientRects||opener.getClientRects().length))opener.focus();
   });
  }
  open(id,opener){
   if(typeof id!=='string'||!id)return;
   ++this.epoch;this.id=id;this.returnTask=id;this.returnFocus=opener;this.display=null;this.loading=false;
   this.$('#import-details-title').textContent='导入文件记录';this.$('#import-details-source').textContent='';this.$('#import-details-range').textContent='正在读取这项任务的日期与选片范围…';this.$('#import-details-destination').textContent='';this.$('#import-details-destination').title='';
   this.$('#import-details-summary').innerHTML=summaryHTML();this.$('#import-details-summary-caption').textContent='本次任务';
   this.$('#import-details-rows').innerHTML='<tr><td colspan="4" class="import-details-empty">正在读取文件记录…</td></tr>';
   this.$('#import-details-display').textContent='尚未读取记录';this.$('#import-details-page').textContent='—';
   this.$('#import-details-filter').value='all';
   if(!this.dialog.open)this.dialog.showModal();
   return this.load('all',0);
  }
  updateControls(){
   this.$('#import-details-prev').disabled=this.loading||!this.display||this.display.filter!==this.requested.filter||this.display.page<=0;
   this.$('#import-details-next').disabled=this.loading||!this.display||this.display.filter!==this.requested.filter||this.display.page>=this.display.total_pages-1;
   this.$('#import-details-refresh').disabled=this.loading;
   this.$('#import-details-retry').disabled=this.loading;
  }
  async load(filter='all',page=0){
   if(!this.id||!this.dialog.open||!Object.hasOwn(FILTERS,filter)||!Number.isInteger(page)||page<0)return;
   const id=this.id,epoch=++this.epoch;this.requested={filter,page};this.loading=true;
   this.$('#import-details-filter').value=filter;this.$('#import-details-retry').hidden=true;
   this.$('#import-details-status').textContent='正在读取「'+FILTERS[filter]+'」…';this.$('#import-details-status').classList.remove('imports-error');
   if(this.display){this.$('#import-details-display').textContent='仍显示「'+FILTERS[this.display.filter]+'」第 '+(this.display.page+1)+' 页的上次结果';this.$('#import-details-summary-caption').textContent=summaryCaption(this.display.summary||{},true);}
   this.updateControls();
   try{
    const result=await this.api('/api/imports/task_entries',{id,page,page_size:100,filter});
    if(epoch!==this.epoch||id!==this.id||!this.dialog.open)return;
    if(result.task?.id!==id||result.filter!==filter||result.page!==page||result.page_size!==100||safeCount(result.total)===null||result.total_pages!==Math.max(1,Math.ceil(result.total/100))||page>=result.total_pages||!Array.isArray(result.entries)||result.entries.length!==Math.min(100,result.total-page*100)||result.entries.some(entry=>!entry||typeof entry!=='object'||Array.isArray(entry)))throw Error('文件记录返回不完整，请刷新后再查看。');
    this.display={...result};
    this.$('#import-details-title').textContent=(result.task.backend==='sony'?'索尼相机':'快速拷卡')+' · 导入文件记录';
    this.$('#import-details-source').textContent='来源：'+(text(result.task.source_name)||text(result.task.source)||'未记录');
    this.$('#import-details-range').textContent=taskRange(result.task);
    this.$('#import-details-destination').textContent='本次导入位置（记录）：'+(text(result.task.destination)||'未记录');this.$('#import-details-destination').title=text(result.task.destination);
    this.$('#import-details-summary').innerHTML=summaryHTML(result.summary||{});this.$('#import-details-summary-caption').textContent=summaryCaption(result.summary||{});
    this.$('#import-details-rows').innerHTML=entryRows(result.entries);
    this.$('#import-details-display').textContent='当前显示「'+FILTERS[filter]+'」 · '+result.total+' 个记录';
    this.$('#import-details-page').textContent=result.total?'第 '+(page*100+1)+'–'+(page*100+result.entries.length)+' 个 / 共 '+result.total+' 个':'没有符合筛选的记录';
    this.$('#import-details-status').textContent='记录已读取。任务进行中时，点击刷新查看变化。';
   }catch(error){
    if(epoch!==this.epoch||id!==this.id||!this.dialog.open)return;
    this.$('#import-details-status').textContent=String(error?.message||'文件记录读取失败，请重试。');this.$('#import-details-status').classList.add('imports-error');this.$('#import-details-retry').hidden=false;
   }finally{if(epoch===this.epoch){this.loading=false;this.updateControls();}}
  }
 }
 const exports={ImportDetails,taskRange,summaryHTML,summaryCaption,entryRows,safeCount};
 if(typeof module!=='undefined'&&module.exports)module.exports=exports;else global.PhotoDockImportDetails=ImportDetails;
})(globalThis);
