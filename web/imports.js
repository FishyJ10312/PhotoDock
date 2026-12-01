/* Import controls never write to the selected source or save camera credentials. */
(function(global){
 'use strict';
 const escape=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const dayString=(date=new Date())=>date.getFullYear()+'-'+String(date.getMonth()+1).padStart(2,'0')+'-'+String(date.getDate()).padStart(2,'0');
 const bytes=n=>{n=Math.max(0,Number(n)||0);return n>=1073741824?(n/1073741824).toFixed(1)+' GB':n>=1048576?(n/1048576).toFixed(1)+' MB':n>=1024?Math.round(n/1024)+' KB':n+' B';};
 const available=value=>value===true||!!(value&&typeof value==='object'&&(value.available===true||value.ready===true||value.enabled===true));
 const ACTIVE=new Set(['queued','running','copying','scanning','waiting','waiting_source','waiting_reconnect','waiting_camera','retrying','paused','pausing']);
 const statusNames={queued:'等待开始',running:'正在导入',copying:'正在复制',scanning:'正在扫描',waiting:'等待来源重连',waiting_source:'等待存储卡重连',waiting_reconnect:'等待相机重连',waiting_camera:'等待相机重连',retrying:'正在重试',paused:'已暂停',pausing:'正在暂停',completed:'已完成',done:'已完成',cancelled:'已取消',canceled:'已取消',failed:'需要处理',error:'需要处理'};
 const isVideo=entry=>entry.kind==='video'||entry.kind==='movie';
 class ImportSelection{
  constructor(total,summary={}){
   if(!Number.isInteger(total)||total<0||total>100000)throw Error('扫描清单数量无效，请重新扫描。');
   this.total=total;this.bits=new Uint8Array(Math.ceil(total/8));this.base={photos:Number(summary.photos)||0,videos:Number(summary.videos)||0,bytes:Number(summary.bytes)||0};
   this.selectAll();
  }
  valid(index){return Number.isInteger(index)&&index>=0&&index<this.total;}
  has(index){return this.valid(index)&&!!(this.bits[index>>3]&(1<<(index%8)));}
  selectAll(){this.bits.fill(255);if(this.total%8)this.bits[this.bits.length-1]=(1<<(this.total%8))-1;this.count=this.total;this.fixed=false;this.stats={...this.base};}
  selectNone(){this.bits.fill(0);this.count=0;this.fixed=true;this.stats={photos:0,videos:0,bytes:0};}
  set(index,checked,entry){
   if(!this.valid(index))return false;
   const previous=this.has(index);this.fixed=true;if(previous===!!checked)return false;
   if(checked)this.bits[index>>3]|=1<<(index%8);else this.bits[index>>3]&=~(1<<(index%8));
   const delta=checked?1:-1;this.count+=delta;this.stats[isVideo(entry)?'videos':'photos']+=delta;this.stats.bytes+=delta*(Math.max(0,Number(entry?.bytes)||0));return true;
  }
  payload(){
   if(!this.fixed)return {mode:'all'};
   let binary='';for(let offset=0;offset<this.bits.length;offset+=4096)binary+=String.fromCharCode(...this.bits.subarray(offset,offset+4096));
   return {mode:'fixed',total:this.total,bits:global.btoa(binary)};
  }
 }
 function previewHTML(entries,selection){
  return entries.slice(0,100).map(entry=>{
   const marks=[isVideo(entry)?'视频':'照片 / RAW'];
   if(entry.slot!==null&&entry.slot!==undefined)marks.push('卡槽 '+entry.slot);
   if(entry.protected===true)marks.push('已保护');
   if(Number(entry.rating)>0)marks.push('★'.repeat(Math.min(5,Math.floor(Number(entry.rating)))));
   const index=entry.selection_index,selectable=selection?.valid(index)&&typeof entry.source_key==='string'&&entry.source_key.length>0;
   const check=selection?'<td class="imports-check-cell"><input type="checkbox" data-import-index="'+(Number.isInteger(index)?index:-1)+'" aria-label="导入 '+escape(entry.name)+(entry.slot!==null&&entry.slot!==undefined?'，卡槽 '+escape(entry.slot):'')+'"'+(selectable?(selection.has(index)?' checked':''):' disabled')+'></td>':'';
   return '<tr'+(selection&&!selection.has(index)?' class="imports-row-excluded"':'')+'>'+check+'<td><b>'+escape(entry.name)+'</b><small>'+bytes(entry.bytes)+'</small></td><td>'+escape(entry.captured||'日期不明')+'</td><td>'+escape(marks.join(' · '))+'</td></tr>';
  }).join('')||'<tr><td colspan="'+(selection?4:3)+'" class="imports-preview-empty">没有符合当前条件的作品。</td></tr>';
 }
 function taskHTML(task){
  const nonnegative=value=>{const number=Number(value);return Number.isFinite(number)?Math.max(0,number):0;};
  const total=nonnegative(task.total),done=nonnegative(task.done),duplicates=nonnegative(task.duplicates),failed=nonnegative(task.failed);
  const progress=total?Math.min(100,Math.round(100*(done+duplicates)/total)):0;
  const active=ACTIVE.has(task.status),paused=task.status==='paused'||task.status==='pausing';
  const stopping=paused&&(task.worker_active===true||task.status==='pausing'),cancelling=task.status==='cancelled'&&task.worker_active===true,needsAuth=paused&&task.needs_auth===true;
  const resumeBlocked=paused&&(stopping||needsAuth||task.can_resume===false);
  const status=cancelling?'正在取消':stopping?'正在暂停':task.status==='waiting'?(task.phase==='waiting_new'?'等待新作品':task.backend==='sony'?'等待相机重连':'等待存储卡重连'):(statusNames[task.status]||'状态待确认');
  const mainControl=needsAuth?'':'<button type="button" class="button secondary" data-import-action="'+(paused?'resume':'pause')+'" data-import-task="'+escape(task.id)+'"'+(resumeBlocked?' data-import-resume-blocked="true" disabled':'')+'>'+(paused?'继续导入':'暂停')+'</button>';
  const controls=active?mainControl+'<button type="button" class="text-btn" data-import-action="cancel" data-import-task="'+escape(task.id)+'">取消任务</button>':'';
  const detailsButton='<button type="button" class="text-btn" data-import-details="'+escape(task.id)+'" aria-haspopup="dialog" disabled>查看文件 →</button>';
  const attention=task.error_count===undefined?failed:nonnegative(task.error_count);
  const details=[];
  if(task.scope==='all')details.push('全部日期');else if(task.day)details.push('拍摄日期 '+task.day+'（已固定）');
  if(task.media)details.push({all:'照片和视频',photo:'仅照片 · 含 RAW',video:'仅视频'}[task.media]||'作品类型待确认');
  if(task.selection_mode)details.push(task.selection_mode==='fixed'?'固定手选'+(nonnegative(task.excluded_count)>0?' · 排除 '+nonnegative(task.excluded_count)+' 个':''):'全选符合条件');
  const note=needsAuth?'<p class="imports-error">需要重新输入相机认证信息并扫描；已归档原片保留。</p>':cancelling?'<p class="field-note">正在结束当前操作；已归档原片保留。</p>':stopping?'<p class="field-note">正在结束当前操作，请稍后继续。</p>':'';
  let current='';
  const phase=task.phase==='copying'&&task.backend==='sony'?'receiving':task.phase;
  const phaseLabels={copying:'正在复制',receiving:'正在接收',checking_existing:'正在核对已导入文件',verifying:'正在核对完整性',archiving:'正在归档',rescanning:'正在重新检查卡内作品',waiting_new:'等待符合条件的新作品',waiting_source:task.backend==='sony'?'等待相机重新连接':'等待存储卡重新连接'};
  if(active&&!paused&&phase==='preparing'){
   const preparation=task.preparation&&typeof task.preparation==='object'&&!Array.isArray(task.preparation)?task.preparation:{};
   const stage=['entries','scope'].includes(preparation.stage)?preparation.stage:null;
   const labels={entries:'正在核对导入清单',scope:'正在核对选片范围'};
   const countsValid=!!stage&&preparation.measurement==='ledger_entries_checked'&&Number.isSafeInteger(preparation.checked)&&preparation.checked>=0&&Number.isSafeInteger(preparation.total)&&preparation.total>=0&&preparation.checked<=preparation.total;
   const measured=countsValid&&Number.isFinite(preparation.progress)&&preparation.progress>=0&&preparation.progress<=1&&Math.abs(preparation.progress-preparation.checked/Math.max(1,preparation.total))<0.000001;
   const percent=measured&&preparation.total>0?Math.floor(preparation.checked/preparation.total*100):null;
   const detail=measured?'已核对 '+preparation.checked.toLocaleString('zh-CN')+' / '+preparation.total.toLocaleString('zh-CN')+' 项'+(percent!==null?' · '+percent+'%':''):'';
   const label=labels[stage]||'正在准备导入清单';
   current='<div class="imports-current-phase" data-import-phase="preparing"'+(stage?' data-import-preparation-stage="'+stage+'"':'')+'><b>'+label+'</b>'+(detail?'<span>'+detail+'</span>':'')+'<progress class="imports-preparation-progress imports-file-progress" max="100"'+(percent!==null?' value="'+percent+'"':'')+' aria-label="'+(stage==='scope'?'选片范围核对进度':'导入清单核对进度')+'">'+(percent!==null?percent+'%':'正在核对清单')+'</progress><small>这是清单核对进度，不代表照片或视频已完成导入。完整核对并归档后，才更新已归档或已存在数量。</small></div>';
  }else if(active&&!paused&&phaseLabels[phase]){
   const file=task.current_file&&typeof task.current_file==='object'?task.current_file:{};
   const named=['copying','receiving','checking_existing','verifying','archiving'].includes(phase)&&typeof file.name==='string'&&file.name;
   const checking=phase==='checking_existing';
   const checkStage=checking&&['source','archive'].includes(file.check_stage)?file.check_stage:null;
   const checkLabels={source:'正在读取卡内文件核对',archive:'正在读取电脑已归档原片核对'};
   const label=(checkLabels[checkStage]||phaseLabels[phase])+(named?' '+file.name:'');
   const measured=phase==='copying'&&task.backend==='card'&&file.measurement==='local_staged_bytes'&&Number.isFinite(file.bytes_done)&&file.bytes_done>=0;
   const sized=Number.isFinite(file.bytes_total)&&file.bytes_total>0;
   const observed=measured&&(!sized||file.bytes_done<=file.bytes_total);
   const fractional=observed&&sized&&Number.isFinite(file.progress)&&file.progress>=0&&file.progress<=1&&Math.abs(file.progress-file.bytes_done/file.bytes_total)<0.000001;
   const percent=fractional?Math.floor(file.progress*100):null;
   const readMeasurement={source:'source_sha_read_bytes',archive:'archive_sha_read_bytes'};
   const readMeasured=checking&&task.backend==='card'&&!!checkStage&&file.read_measurement===readMeasurement[checkStage];
   const readValid=readMeasured&&Number.isSafeInteger(file.read_bytes)&&file.read_bytes>=0&&Number.isSafeInteger(file.read_total)&&file.read_total>0&&file.read_bytes<=file.read_total&&Number.isFinite(file.read_progress)&&file.read_progress>=0&&file.read_progress<=1&&Math.abs(file.read_progress-file.read_bytes/file.read_total)<0.000001;
   const readPercent=readValid?Math.floor(file.read_bytes/file.read_total*100):null;
   const detail=[];
   if(named&&file.kind)detail.push(isVideo(file)?'视频':'照片 / RAW');
   if(named&&Number.isInteger(file.slot)&&file.slot>0)detail.push('卡槽 '+file.slot);
   if(readValid)detail.push('已读 '+bytes(file.read_bytes)+' / '+bytes(file.read_total));
   else if(phase==='copying'&&observed)detail.push(bytes(file.bytes_done)+(sized?' / '+bytes(file.bytes_total):' 已复制'));
   else if(named&&sized)detail.push(bytes(file.bytes_total));
   if(percent!==null)detail.push(percent+'%');
   if(readPercent!==null)detail.push(readPercent+'%');
   if(phase==='copying'&&observed&&Number.isFinite(file.speed_bps)&&file.speed_bps>0)detail.push(bytes(file.speed_bps)+'/s');
   const fileProgress=phase==='copying'&&task.backend==='card'&&file.measurement==='local_staged_bytes'?'<progress class="imports-file-progress" max="100"'+(percent!==null?' value="'+percent+'"':'')+' aria-label="当前文件复制进度">'+(percent!==null?percent+'%':'正在复制')+'</progress>':'';
   const checkProgress=checking?'<progress class="imports-check-progress imports-file-progress" max="100"'+(readPercent!==null?' value="'+readPercent+'"':'')+' aria-label="'+(checkStage==='source'?'卡内文件读取进度':checkStage==='archive'?'电脑原片读取进度':'文件核对读取进度')+'">'+(readPercent!==null?readPercent+'%':'正在核对')+'</progress>':'';
   const explanation=phase==='copying'?'复制到 100% 后仍需核对和归档，随后才计入已归档。':phase==='receiving'?'接收完整后会核对并归档，随后更新已归档数量。':checking?(checkStage?'读完后仍需确认卡内文件与电脑原片内容一致，随后才计入已存在。':'核对来源与已归档原片，确认内容一致后才计入已存在。'):phase==='waiting_new'?(total>0&&done+duplicates>=total&&!failed?'本次作品已归档，等待符合条件的新作品。':'等待本次日期与筛选范围内的新作品。'):phase==='waiting_source'?'重新连接后补齐未完成文件，已归档作品保留。':'';
   current='<div class="imports-current-phase" data-import-phase="'+escape(phase)+'"'+(checkStage?' data-import-check-stage="'+checkStage+'"':'')+'><b>'+escape(label)+'</b>'+(detail.length?'<span>'+escape(detail.join(' · '))+'</span>':'')+fileProgress+checkProgress+(explanation?'<small>'+escape(explanation)+'</small>':'')+'</div>';
  }
  return '<article class="card imports-task" data-import-status="'+escape(task.status)+'"><div class="imports-task-heading"><div><b>'+(task.backend==='sony'?'索尼相机导入':'快速拷卡')+'</b><small>'+escape(task.source_name||task.source||'本机导入任务')+'</small></div><span>'+escape(status)+'</span></div>'+(details.length?'<p class="field-note imports-task-scope">'+escape(details.join(' / '))+'</p>':'')+(task.destination?'<p class="field-note imports-task-destination" title="'+escape(task.destination)+'">导入到：'+escape(task.destination)+'</p>':'')+current+(current?'<span class="imports-overall-caption">整体归档进度</span>':'')+'<progress class="imports-overall-progress" max="100" value="'+progress+'" aria-label="整体归档进度">'+progress+'%</progress><div class="imports-task-foot"><p>'+done+' 已归档 · '+duplicates+' 已存在'+(attention?' · '+attention+(task.error_count===undefined?' 失败':' 需处理'):'')+' / '+total+' 个文件<span>'+bytes(nonnegative(task.bytes_done))+' 已归档 / 已存在</span></p><div>'+detailsButton+controls+'</div></div>'+note+(task.error?'<p class="imports-error">'+escape(task.error)+'</p>':'')+'</article>';
 }
 class PhotoDockImports{
  constructor(doc,api,onError=()=>{},onSettings=()=>{}){
   this.doc=doc;this.api=api;this.onError=onError;this.onSettings=onSettings;
   this.$=selector=>doc.querySelector(selector);this.backend='card';this.cardSource='';this.scanId=null;this.scanResult=null;
   this.epoch=0;this.stateEpoch=0;this.browseEpoch=0;this.discoveryEpoch=0;this.pageEpoch=0;this.busy=false;this.visible=false;this.controlBusy=new Set();
   this.selection=null;this.selectionScanId=null;this.pages=new Map();this.page=0;this.pageLoading=false;this.pageSize=100;this.starting=false;
   this.activeScan=null;this.scanRequest=null;this.scanCancel=null;this.stopTargetId=null;this.unreviewedScanId=null;this.discardedScans=new Set();this.finishedScans=new Set();
   this.state={available:{card:true,sony:false},tasks:[],scans:[]};this.dialog=this.$('#imports-source-dialog');
   this.details=typeof global.PhotoDockImportDetails==='function'&&doc.querySelector('#import-details-dialog')?new global.PhotoDockImportDetails(doc,api):null;
   const historyOpener=doc.querySelector('#import-history-open');
   this.history=typeof global.PhotoDockImportHistory==='function'&&doc.querySelector('#import-history-dialog')&&historyOpener?new global.PhotoDockImportHistory(doc,api,taskHTML,{busy:this.controlBusy,refreshState:()=>this.refresh(),details:this.details,safeError:error=>this.safeError(error)}):null;
   if(historyOpener){historyOpener.disabled=!this.history;historyOpener.onclick=()=>{if(!historyOpener.disabled)return this.history.open();};}
   this.$('#imports-day').value=dayString();
   for(const button of doc.querySelectorAll('[data-import-backend]'))button.onclick=()=>this.setBackend(button.dataset.importBackend);
   for(const input of doc.querySelectorAll('input[name="imports-scope"]'))input.onchange=()=>this.changed();
   for(const selector of ['#imports-day','#imports-media','#imports-protected','#imports-rating','#imports-sony-user','#imports-sony-fingerprint'])this.$(selector).onchange=()=>this.changed();
   this.$('#imports-sony-password').oninput=()=>this.changed();
   this.$('#imports-sony-ip').oninput=()=>{this.$('#imports-sony-device').value='';this.changed();};
   this.$('#imports-sony-device').onchange=()=>{this.$('#imports-sony-ip').value='';this.changed();};
   this.$('#imports-refresh').onclick=()=>this.refresh();
   this.$('#imports-settings').onclick=()=>this.onSettings();
   this.$('#imports-source-pick').onclick=()=>this.openSource();
   this.$('#imports-discover-card').onclick=()=>this.discover('card');
   this.$('#imports-discover-sony').onclick=()=>this.discover('sony');
   this.$('#imports-scan').onclick=()=>this.scan();
   this.$('#imports-scan-stop').onclick=()=>this.cancelScan(this.stopTargetId);
   this.$('#imports-start').onclick=()=>this.start();
   this.$('#imports-select-all').onclick=()=>this.selectAll();
   this.$('#imports-select-none').onclick=()=>this.selectNone();
   this.$('#imports-select-page').onclick=()=>this.selectPage();
   this.$('#imports-page-prev').onclick=()=>this.loadPage(this.page-1);
   this.$('#imports-page-next').onclick=()=>this.loadPage(this.page+1);
   this.$('#imports-page-retry').onclick=()=>this.loadPage(this.requestedPage??this.page,true);
   this.$('#imports-source-cancel').onclick=()=>this.dialog.close();
   this.$('#imports-source-up').onclick=()=>{if(this.sourceParent)this.browse(this.sourceParent);};
   this.$('#imports-source-use').onclick=()=>{if(this.sourceCurrent){this.chooseCard(this.sourceCurrent);this.dialog.close();}};
   this.dialog.addEventListener('close',()=>{++this.browseEpoch;this.sourceCurrent=null;this.$('#imports-source-pick').focus();});
   this.changed();
  }
  setVisible(visible){
   this.visible=!!visible;clearTimeout(this.timer);this.timer=null;
   if(this.visible)return this.refresh();
   if(this.scanBlocked()&&this.scanResult?.status!=='ready')this.invalidate();
   ++this.stateEpoch;++this.discoveryEpoch;++this.epoch;++this.pageEpoch;this.busy=false;this.pageLoading=false;
   this.$('#imports-sony-password').value='';
   if(this.dialog.open)this.dialog.close();
   this.updateControls();this.schedule();
  }
  load(state){return state?this.renderState(state):this.refresh();}
  invalidate(){
   if(this.scanId&&this.scanBlocked()&&this.scanResult?.status!=='ready')this.unreviewedScanId=this.scanId;
   ++this.epoch;++this.pageEpoch;this.scanId=null;this.scanResult=null;this.busy=false;this.selection=null;this.selectionScanId=null;this.pages.clear();this.page=0;this.pageLoading=false;
   this.$('#imports-watch').checked=false;
   this.$('#imports-scan-tag').textContent='尚未扫描';
   this.$('#imports-summary').innerHTML='<div><b>—</b><span>已选照片 · RAW</span></div><div><b>—</b><span>已选视频</span></div><div><b>—</b><span>已选文件大小</span></div>';
   this.$('#imports-preview').innerHTML='<tr><td colspan="4" class="imports-preview-empty">扫描只读取来源文件，不会开始复制。</td></tr>';
   this.$('#imports-selection-count').textContent='扫描后可排除不想导入的作品。';this.$('#imports-page-label').textContent='尚未扫描';this.$('#imports-page-retry').hidden=true;
   this.$('#imports-preview-caption').textContent='';this.$('#imports-warnings').replaceChildren();
  }
  changed(){
   this.invalidate();const scope=this.scope();
   this.$('#imports-date-field').hidden=scope!=='date';
   this.$('#imports-date-note').textContent=scope==='all'?'日期不明的文件也会导入，并按接收日期归档；这不是拍摄日期。':'按可读取的拍摄日期筛选。日期不明的文件会单独提示，不算作今天拍摄。';
   this.feedback('选择来源后，先检查文件数量与拍摄日期。');this.renderSelectionNote();this.updateControls();
  }
  setBackend(backend){
   if(!['card','sony'].includes(backend))return;
   this.backend=backend;++this.discoveryEpoch;
   this.$('#imports-sony-password').value='';this.changed();
   for(const button of this.doc.querySelectorAll('[data-import-backend]')){button.classList.toggle('active',button.dataset.importBackend===backend);button.setAttribute('aria-pressed',String(button.dataset.importBackend===backend));}
   this.$('#imports-card-source').hidden=backend!=='card';this.$('#imports-sony-source').hidden=backend!=='sony';this.$('#imports-sony-filter').hidden=backend!=='sony';
  }
  scope(){return this.doc.querySelector('input[name="imports-scope"]:checked')?.value||'today';}
  source(){const address=this.$('#imports-sony-ip').value.trim();return this.backend==='card'?this.cardSource:(address?'wifi:'+address:this.$('#imports-sony-device').value);}
  liveScan(scan){return !!scan&&!this.finishedScans.has(scan.scan_id)&&(scan.worker_active===true||scan.status==='scanning'||scan.status==='cancelling');}
  scanBlocked(){return !!(this.scanRequest||this.scanCancel||this.liveScan(this.activeScan)||Number(this.state?.activity?.scans)>0);}
  syncScanActivity(){
   const scans=this.state.scans||[];
   for(const scan of scans){
    if(scan.status==='cancelling'||scan.status==='cancelled')this.discardedScans.add(scan.scan_id);
    if(scan.worker_active===false&&['ready','cancelled','error','failed'].includes(scan.status))this.finishedScans.add(scan.scan_id);
   }
   if(this.scanId&&this.discardedScans.has(this.scanId))this.invalidate();
   if(this.scanCancel&&!this.scanCancel.pending){
    const cancelled=scans.find(scan=>scan.scan_id===this.scanCancel.scan_id);
    if(cancelled&&!this.liveScan(cancelled)&&['cancelled','error','failed'].includes(cancelled.status))this.scanCancel=null;
    else if(cancelled?.status==='ready'&&cancelled.worker_active===false&&cancelled.can_cancel===false){this.scanCancel=null;}
    else if(!cancelled&&!this.scanRequest&&this.state.activity?.scans===0)this.scanCancel=null;
   }
   this.activeScan=scans.find(scan=>this.liveScan(scan))||null;
   if(this.activeScan)this.stopTargetId=this.activeScan.scan_id;
   const unreviewed=scans.find(scan=>scan.scan_id===this.unreviewedScanId);
   if(unreviewed&&!this.scanId&&!this.scanBlocked()&&['ready','cancelled','error','failed'].includes(unreviewed.status)){
    const stopped=this.discardedScans.has(unreviewed.scan_id);
    this.$('#imports-scan-tag').textContent=stopped?'检查已停止':'需要重新检查';
    this.feedback(stopped?'检查已停止，未开始导入。可按当前条件重新检查。':'上一次检查已结束，请按当前条件重新检查。');
    this.unreviewedScanId=null;
   }
  }
  renderScanActivity(){
   const cancelling=this.scanCancel,scan=this.activeScan||cancelling?.record,request=this.scanRequest;
   const shown=!!(scan||cancelling||request||Number(this.state?.activity?.scans)>0);
   this.$('#imports-scan-activity').hidden=!shown;if(!shown)return;
   const exiting=cancelling||scan?.status==='cancelling'||scan?.status==='cancelled'||(!scan&&!request&&Number(this.state?.activity?.scans)>0);
   this.$('#imports-scan-activity-title').textContent=cancelling?.error?'停止检查尚未确认':exiting?'正在停止检查':scan?.status==='ready'?'检查即将结束':request&&!scan?'正在开始检查':'正在检查作品';
   const source=scan?.source||request?.source||'',backend=scan?.backend||request?.backend;
   this.$('#imports-scan-activity-source').textContent=backend==='sony'?'索尼相机':source;
   const note=cancelling?.error?cancelling.error+' 可再次点击「停止检查」。':exiting?'正在结束本次检查；结束前不能重新检查或开始导入。':scan&&scan.scan_id!==this.scanId?'上一次检查仍在后台进行，可停止后按新条件重新检查。':'检查仅读取文件信息，不会开始导入。';
   this.$('#imports-scan-activity-note').textContent=note;this.$('#imports-scan-activity-note').classList.toggle('imports-error',!!cancelling?.error);
   const id=cancelling?.scan_id||scan?.scan_id;if(id)this.stopTargetId=id;
   this.$('#imports-scan-stop').disabled=!id||this.starting||!!cancelling?.pending||(!cancelling?.error&&(!!cancelling||scan?.can_cancel===false||scan?.status==='cancelling'||scan?.status==='cancelled'));
   this.$('#imports-scan-stop').textContent=cancelling?.error?'重试停止检查':exiting?'正在停止…':'停止检查';
  }
  updateControls(){
   const scanning=this.scanBlocked();
   const sonyAvailable=available(this.state?.available?.sony),cardAvailable=this.state?.available?.card===undefined||available(this.state?.available?.card);
   this.$('#imports-scan').disabled=this.busy||this.starting||scanning||!this.source()||(this.backend==='sony'?!sonyAvailable:!cardAvailable);
   this.$('#imports-start').disabled=this.busy||this.starting||scanning||this.pageLoading||!this.scanResult||this.scanResult.status!=='ready'||!(this.selection?.count>0);
   this.$('#imports-start').textContent=this.selection?'导入 '+this.selection.count+' 个文件 →':'开始导入 →';
   this.$('#imports-watch').disabled=this.busy||scanning||!this.scanResult||this.scanResult.status!=='ready';
   this.$('#imports-protected').disabled=!sonyAvailable;this.$('#imports-rating').disabled=!sonyAvailable;
   this.$('#imports-discover-sony').disabled=this.busy||scanning||!sonyAvailable;
   this.$('#imports-discover-card').disabled=this.busy||scanning||!cardAvailable;
   const reviewing=!this.busy&&!this.starting&&!scanning&&!this.pageLoading&&this.scanResult?.status==='ready'&&!!this.selection;
   for(const selector of ['#imports-select-all','#imports-select-none'])this.$(selector).disabled=!reviewing||!this.selection?.total;
   this.$('#imports-select-page').disabled=!reviewing||!(this.pages.get(this.page)?.length);
   this.$('#imports-page-prev').disabled=!reviewing||this.page<=0;
   this.$('#imports-page-next').disabled=!reviewing||this.page>=Math.ceil((this.selection?.total||0)/this.pageSize)-1;
   const pageEntries=this.pages.get(this.page)||[];
   for(const checkbox of this.$('#imports-preview').querySelectorAll('[data-import-index]'))checkbox.disabled=!reviewing||!pageEntries.some(entry=>entry.selection_index===Number(checkbox.dataset.importIndex)&&this.validPageEntry(entry));
   this.renderScanActivity();
  }
  feedback(message,error=false){this.$('#imports-status').textContent=message;this.$('#imports-status').classList.toggle('imports-error',error);}
  safeError(error,secret=''){
   let message=String(error?.message||'操作未完成，请重试。');if(secret)message=message.split(secret).join('••••••');return message;
  }
  chooseCard(path){
   this.cardSource=path;this.$('#imports-source-name').textContent=path.split('/').filter(Boolean).pop()||path;
   this.$('#imports-source-path').textContent=path;this.$('#imports-source-path').title=path;this.changed();
  }
  async refresh(){
   clearTimeout(this.timer);this.timer=null;const epoch=++this.stateEpoch;
   try{const result=await this.api('/api/imports/state');if(epoch!==this.stateEpoch)return;this.renderState(result);}
   catch(error){if(epoch!==this.stateEpoch)return;this.feedback(this.safeError(error),true);}
   finally{if(epoch===this.stateEpoch)this.schedule();}
  }
  schedule(){
   clearTimeout(this.timer);this.timer=null;
   const scanning=this.scanId&&!this.scanResult;
   if(this.scanBlocked()||(this.visible&&(scanning||(this.state.tasks||[]).some(task=>ACTIVE.has(task.status)||task.worker_active===true))))this.timer=setTimeout(()=>this.refresh(),1500);
  }
  renderState(state){
   this.state=state||{};
   this.syncScanActivity();
   this.$('#imports-destination').textContent=state.destination||'请先选择原片位置';this.$('#imports-destination').title=state.destination||'';
   const sony=state.available?.sony,ready=available(sony);
   this.$('#imports-sony-status').textContent=ready?'SDK 可用 · 实机待验证':'SDK 尚不可用';
   this.$('#imports-sony-availability').textContent=typeof sony==='object'?(sony.reason||sony.message||''):(ready?'':'此电脑尚未准备好索尼 SDK，快速拷卡仍可使用。');
   const result=(state.scans||[]).find(scan=>scan.scan_id===this.scanId);
   if(result&&result.backend===this.backend&&!this.discardedScans.has(result.scan_id)){
    if(result.status==='ready'&&!this.liveScan(result))this.renderScan(result);
    else if(result.status==='failed'||result.status==='error'){
     this.scanResult=result;this.busy=false;this.$('#imports-scan-tag').textContent='扫描未完成';
     this.feedback(result.error||'扫描未完成，请检查连接后重新扫描。',true);
     if(result.details?.fingerprint)this.$('#imports-warnings').textContent='相机返回的证书指纹：'+String(result.details.fingerprint)+'。请与相机屏幕核对，一致后手动填写认证指纹，再重新扫描。';
    }else if(this.liveScan(result)){this.$('#imports-scan-tag').textContent=result.status==='ready'?'正在结束检查':'正在检查';this.feedback('正在读取来源目录和拍摄信息，尚未复制文件…');}
   }
   const focused=this.doc.activeElement?.closest?.('[data-import-action]');
   const focusedDetails=this.doc.activeElement?.closest?.('[data-import-details]');
   const focusTask=focused?.dataset.importTask,focusAction=focused?.dataset.importAction;
   this.$('#imports-tasks').innerHTML=(state.tasks||[]).slice(0,20).map(taskHTML).join('')||'<div class="card imports-tasks-empty">尚无导入任务。</div>';
   const controls=[...this.$('#imports-tasks').querySelectorAll('[data-import-action]')];
   for(const button of controls){button.disabled=button.dataset.importResumeBlocked==='true'||this.controlBusy.has(button.dataset.importTask);button.onclick=()=>{if(!button.disabled)return this.control(button.dataset.importTask,button.dataset.importAction,button);};}
   const detailButtons=[...this.$('#imports-tasks').querySelectorAll('[data-import-details]')];
   for(const button of detailButtons){button.disabled=!this.details;button.onclick=()=>{if(!button.disabled)return this.details.open(button.dataset.importDetails,button);};}
   const modalOpen=this.details?.dialog.open||this.history?.dialog.open;
   if(focusTask&&!modalOpen&&this.visible){const next=controls.find(button=>button.dataset.importTask===focusTask&&button.dataset.importAction===focusAction)||controls.find(button=>button.dataset.importTask===focusTask);if(next&&!next.disabled)next.focus();}
   if(focusedDetails&&!modalOpen){const next=detailButtons.find(button=>button.dataset.importDetails===focusedDetails.dataset.importDetails);if(next&&!next.disabled&&this.visible)next.focus();}
   this.updateControls();this.schedule();
  }
  renderScan(result){
   if(result.scan_id!==this.scanId||this.discardedScans.has(result.scan_id)||this.liveScan(result))return;
   this.scanResult=result;this.busy=this.starting;const summary=result.summary||{},entries=result.entries||[];
   this.$('#imports-scan-tag').textContent=(Number(summary.selected)||0)+' 个符合条件';
   const warnings=[...(result.warnings||[])];
   if(Number(summary.unknown)>0)warnings.unshift(summary.unknown+' 个文件无法读取拍摄日期；'+(this.scope()==='all'?'将按接收日期归档，这不是拍摄日期。':'本次日期筛选不会导入这些文件。'));
   this.$('#imports-warnings').innerHTML=warnings.map(warning=>'<p>'+escape(warning)+'</p>').join('');
   const total=Number(summary.selected)||0;
   if(this.selectionScanId!==result.scan_id){
    try{this.selection=new ImportSelection(total,summary);}
    catch(error){this.scanResult=null;this.feedback(error.message,true);this.updateControls();return;}
    this.selectionScanId=result.scan_id;this.pages.clear();this.page=0;this.pageLoading=false;++this.pageEpoch;
    const first=entries.slice(0,this.pageSize);
    if(first.length===Math.min(total,this.pageSize)&&first.every((entry,index)=>this.validPageEntry(entry)&&entry.selection_index===index)){this.pages.set(0,first);this.renderPage();}
    else this.loadPage(0);
    this.feedback(total>0?'检查完成。可取消不想导入的作品，开始后才会复制。':'检查完成，当前条件没有待导入作品。');
   }else if(this.selection.total!==total){
    this.invalidate();this.feedback('扫描清单已变化，请重新扫描后再选择作品。',true);this.updateControls();return;
   }
   this.renderSelectionStats();this.updateControls();
  }
  validPageEntry(entry){return this.selection?.valid(entry.selection_index)&&typeof entry.source_key==='string'&&entry.source_key.length>0;}
  cachePage(page,entries){
   this.pages.delete(page);this.pages.set(page,entries);
   // Selection lives in the compact bitset; browsing thousands of pages need
   // not retain the entire source manifest in the browser.
   while(this.pages.size>8)this.pages.delete(this.pages.keys().next().value);
  }
  renderSelectionStats(){
   if(!this.selection)return;
   const {stats,count,total}=this.selection;
   this.$('#imports-selection-count').textContent='符合条件 '+total+' 个 · 已选 '+count+' 个 · 排除 '+(total-count)+' 个';
   this.$('#imports-summary').innerHTML='<div><b>'+Math.max(0,stats.photos)+'</b><span>已选照片 · RAW</span></div><div><b>'+Math.max(0,stats.videos)+'</b><span>已选视频</span></div><div><b>'+bytes(stats.bytes)+'</b><span>已选文件大小'+this.spaceText(stats.bytes)+'</span></div>';
   this.renderSelectionNote();this.updateControls();
  }
  spaceText(selected){
   const free=Number(this.scanResult?.summary?.destination_free);
   if(!Number.isFinite(free)||free<0)return '';
   const short=free<selected+512*1024*1024;
   return '<small class="imports-space'+(short?' imports-space-short':'')+'">'+(short?'空间不足 · ':'')+'原片位置剩余 '+bytes(free)+'</small>';
  }
  renderSelectionNote(){
   this.$('#imports-watch-note').textContent=this.selection?.fixed?'已手选：断开重连后仅补齐选中的这批，不追加新拍文件。修改日期或类型需重新扫描；不能唤醒已关闭无线的相机。':'全选符合条件：断开重连后补齐本次日期与筛选范围内的新作品。本次拍摄日期保持不变；不能唤醒已关闭无线的相机。';
  }
  renderPage(){
   if(!this.selection)return;
   const entries=this.pages.get(this.page)||[];
   this.$('#imports-preview').innerHTML=previewHTML(entries,this.selection);
   for(const checkbox of this.$('#imports-preview').querySelectorAll('[data-import-index]')){
    checkbox.onchange=()=>{
     if(this.busy||this.starting||this.pageLoading)return;
     const index=Number(checkbox.dataset.importIndex),entry=entries.find(entry=>entry.selection_index===index);
     if(!entry||!this.validPageEntry(entry))return;
     this.selection.set(index,checkbox.checked,entry);checkbox.closest?.('tr')?.classList.toggle('imports-row-excluded',!checkbox.checked);this.renderSelectionStats();
    };
   }
   const total=this.selection.total;
   this.$('#imports-page-label').textContent=total?'第 '+(this.page*this.pageSize+1)+'–'+Math.min(total,(this.page+1)*this.pageSize)+' 个 / 共 '+total+' 个':'没有符合条件的作品';
   this.$('#imports-preview-caption').textContent=total?'每页最多 100 个。默认包含所有符合条件的文件；取消单项后，选择会跨页保留。':'';
   this.$('#imports-page-retry').hidden=true;this.renderSelectionStats();
  }
  selectAll(){if(this.busy||this.starting||this.pageLoading||!this.selection)return;this.selection.selectAll();this.renderPage();}
  selectNone(){if(this.busy||this.starting||this.pageLoading||!this.selection)return;this.selection.selectNone();this.renderPage();}
  selectPage(){
   if(this.busy||this.starting||this.pageLoading||!this.selection)return;
   this.selection.fixed=true;
   for(const entry of this.pages.get(this.page)||[])if(this.validPageEntry(entry))this.selection.set(entry.selection_index,true,entry);
   this.renderPage();
  }
  async loadPage(page,force=false){
   if(this.busy||this.starting||!this.selection||!this.scanId||!Number.isInteger(page)||page<0||page>=Math.max(1,Math.ceil(this.selection.total/this.pageSize)))return;
   if(this.pages.has(page)&&!force){++this.pageEpoch;this.pageLoading=false;this.cachePage(page,this.pages.get(page));this.page=page;this.renderPage();return;}
   const scanId=this.scanId,epoch=this.epoch,pageEpoch=++this.pageEpoch;
   this.requestedPage=page;this.pageLoading=true;this.$('#imports-page-label').textContent='正在读取第 '+(page+1)+' 页…';this.$('#imports-page-retry').hidden=true;this.updateControls();
   try{
    const result=await this.api('/api/imports/entries',{scan_id:scanId,page,page_size:this.pageSize});
    if(epoch!==this.epoch||pageEpoch!==this.pageEpoch||scanId!==this.scanId)return;
    if(result.scan_id!==scanId||result.page!==page||result.total!==this.selection.total||!Array.isArray(result.entries)||result.entries.length!==Math.min(this.pageSize,this.selection.total-page*this.pageSize)||!result.entries.every((entry,index)=>this.validPageEntry(entry)&&entry.selection_index===page*this.pageSize+index)){const error=Error('作品清单与扫描不一致，请重新扫描。');error.invalidList=true;throw error;}
    this.cachePage(page,result.entries);this.page=page;this.pageLoading=false;this.renderPage();
   }catch(error){
    if(epoch!==this.epoch||pageEpoch!==this.pageEpoch||scanId!==this.scanId)return;
    if(error.invalidList){this.invalidate();this.$('#imports-page-label').textContent='清单已失效，请重新扫描';}
    else{this.pageLoading=false;this.$('#imports-page-label').textContent='此页读取失败，已保留之前的选择';this.$('#imports-page-retry').hidden=false;}
    this.feedback(this.safeError(error),true);
   }finally{if(pageEpoch===this.pageEpoch)this.updateControls();}
  }
  async discover(backend){
   if(this.scanBlocked())return;
   const epoch=++this.discoveryEpoch,button=this.$('#imports-discover-'+backend);button.disabled=true;
   this.feedback(backend==='sony'?'正在查找索尼相机…':'正在检查已挂载的存储卡…');
   try{
    const result=await this.api('/api/imports/discover',{backend});if(epoch!==this.discoveryEpoch||backend!==this.backend)return;
    const sources=result.sources||[];
    if(backend==='card'){
     this.$('#imports-card-discovered').innerHTML=sources.map(source=>'<button type="button" class="imports-source-shortcut" data-import-source="'+escape(source.path||source.id)+'">▱ '+escape(source.name||source.path||source.id)+'</button>').join('');
     for(const b of this.$('#imports-card-discovered').querySelectorAll('[data-import-source]'))b.onclick=()=>this.chooseCard(b.dataset.importSource);
    }else{
     this.$('#imports-sony-device').innerHTML='<option value="">选择已发现的相机</option>'+sources.map(source=>'<option value="'+escape(source.id)+'">'+escape(source.name||source.id)+(source.transport?' · '+escape(source.transport):'')+'</option>').join('');
     this.$('#imports-sony-device').value='';this.invalidate();
    }
    this.feedback(sources.length?'找到 '+sources.length+' 个来源，请选择后扫描。':backend==='sony'?'尚未发现相机。请检查 USB 远程模式，或启用无线电脑连接后填写相机 IP。':'未发现可识别的存储卡，也可手动选择已挂载的来源文件夹。');
    this.$('#imports-warnings').innerHTML=(result.warnings||[]).map(warning=>'<p>'+escape(warning)+'</p>').join('');
   }catch(error){if(epoch===this.discoveryEpoch)this.feedback(this.safeError(error),true);}
   finally{if(epoch===this.discoveryEpoch)this.updateControls();}
  }
  async scan(){
   if(this.busy||this.starting||this.scanBlocked()||!this.source())return;
   const scope=this.scope(),day=scope==='today'?dayString():this.$('#imports-day').value;
   if(scope==='date'&&!/^\d{4}-\d{2}-\d{2}$/.test(day)){this.feedback('请选择有效的拍摄日期。',true);return;}
   this.visible=true;this.invalidate();const epoch=this.epoch;
   const secret=this.$('#imports-sony-password').value;
   const body={backend:this.backend,source:this.source(),scope,day,media:this.$('#imports-media').value||'all',protected_only:this.backend==='sony'&&this.$('#imports-protected').checked,min_rating:this.backend==='sony'?Number(this.$('#imports-rating').value)||0:0};
   if(this.backend==='sony')body.auth={username:this.$('#imports-sony-user').value,password:secret,fingerprint:this.$('#imports-sony-fingerprint').value.trim()};
   const request={backend:body.backend,source:body.source};this.scanRequest=request;this.unreviewedScanId=null;
   this.busy=true;this.updateControls();this.$('#imports-scan-tag').textContent='正在扫描';this.feedback('正在读取来源目录和拍摄信息，尚未复制文件…');
   try{
    const result=await this.api('/api/imports/scan',body);
    if(this.scanRequest===request)this.scanRequest=null;
    const known=(this.state.scans||[]).find(scan=>scan.scan_id===result.scan_id);
    if(!this.discardedScans.has(result.scan_id)&&this.liveScan(known||result))this.activeScan={...request,...result,...known};
    this.stopTargetId=result.scan_id;
    if(epoch===this.epoch&&!this.discardedScans.has(result.scan_id)){
     this.scanId=result.scan_id;
     if(result.status==='ready'&&!this.liveScan(result))this.renderScan(result);
     else await this.refresh();
    }else{this.unreviewedScanId=result.scan_id;await this.refresh();}
   }catch(error){
    if(this.scanRequest===request)this.scanRequest=null;
    if(epoch===this.epoch){this.busy=false;this.feedback(this.safeError(error,secret),true);this.$('#imports-scan-tag').textContent='扫描未完成';}
    // A lost reply does not prove that no read-only worker was created.
    await this.refresh();
   }finally{
    if(this.scanRequest===request)this.scanRequest=null;
    if(this.$('#imports-sony-password').value===secret)this.$('#imports-sony-password').value='';
    this.updateControls();this.schedule();
   }
  }
  async cancelScan(id=this.stopTargetId){
   if(this.starting||typeof id!=='string'||!id||this.scanCancel?.pending||(this.scanCancel?.scan_id===id&&!this.scanCancel.error))return;
   const record=this.activeScan?.scan_id===id?this.activeScan:(this.state.scans||[]).find(scan=>scan.scan_id===id)||this.scanCancel?.record||{scan_id:id};
   const cancellation={scan_id:id,record,pending:true,error:''};this.scanCancel=cancellation;
   this.discardedScans.add(id);this.unreviewedScanId=id;this.invalidate();this.feedback('正在停止检查；不会开始导入。');this.updateControls();this.schedule();
   try{
    const result=await this.api('/api/imports/scan/cancel',{scan_id:id});
    if(this.scanCancel!==cancellation)return;
    cancellation.pending=false;cancellation.record={...record,...result};
    if(this.activeScan?.scan_id===id)this.activeScan=cancellation.record;
    await this.refresh();
   }catch(error){
    if(this.scanCancel!==cancellation)return;
    cancellation.pending=false;cancellation.error=this.safeError(error);
    this.feedback('停止检查尚未确认，可重试。',true);
   }finally{this.updateControls();this.schedule();}
  }
  async start(){
   if(this.busy||this.starting||this.scanBlocked()||this.pageLoading||!this.scanId||this.discardedScans.has(this.scanId)||this.scanResult?.status!=='ready'||!(this.selection?.count>0))return;
   const epoch=this.epoch;this.starting=true;this.busy=true;this.updateControls();this.feedback('正在开始导入，原片会保留在来源中…');
   try{
    await this.api('/api/imports/start',{scan_id:this.scanId,watch:this.$('#imports-watch').checked,selection:this.selection.payload()});
    if(epoch!==this.epoch)return;
    // Consume the reviewed scan, preventing accidental double starts.
    this.scanId=null;this.scanResult=null;this.selection=null;this.selectionScanId=null;this.pages.clear();this.busy=false;++this.pageEpoch;this.$('#imports-start').disabled=true;
    this.feedback('导入已开始，可在下方查看进度。');await this.refresh();
   }catch(error){if(epoch!==this.epoch)return;this.busy=false;this.feedback(this.safeError(error),true);}
   finally{this.starting=false;if(epoch===this.epoch)this.busy=false;this.updateControls();}
  }
  async control(id,action,button){
   if(this.controlBusy.has(id))return;
   this.controlBusy.add(id);button.disabled=true;
   try{await this.api('/api/imports/control',{id,action});this.controlBusy.delete(id);await this.refresh();}
   catch(error){this.feedback(this.safeError(error),true);}
   finally{this.controlBusy.delete(id);button.disabled=false;}
  }
  async openSource(){
   if(global.PhotoDockChooseFolder){
    try{
     const result=await global.PhotoDockChooseFolder(this.api,'source',this.cardSource||'/Volumes',this.$('#imports-source-pick'));
     if(!result.unsupported){if(!result.cancelled){this.chooseCard(result.path);}return;}
    }catch(error){this.feedback(this.safeError(error),true);return;}
   }
   this.sourceCurrent=null;this.sourceParent=null;this.$('#imports-source-favorites').replaceChildren();this.dialog.showModal();
   await this.browse(this.cardSource||'/Volumes');
  }
  async browse(path){
   const epoch=++this.browseEpoch;this.sourceCurrent=null;this.sourceParent=null;
   this.$('#imports-source-use').disabled=true;this.$('#imports-source-up').disabled=true;
   this.$('#imports-source-status').textContent='正在读取来源文件夹…';this.$('#imports-source-status').classList.remove('imports-error');
   this.$('#imports-source-list').replaceChildren();this.$('#imports-source-current').textContent=path||'正在打开…';
   try{
    const result=await this.api('/api/imports/browse',{path});if(epoch!==this.browseEpoch||!this.dialog.open)return;
    this.sourceCurrent=result.selectable?result.path:null;this.sourceParent=result.parent;
    this.$('#imports-source-current').textContent=result.path;this.$('#imports-source-use').disabled=!result.selectable;this.$('#imports-source-up').disabled=!result.parent;
    this.$('#imports-source-status').textContent=!result.selectable?(result.reason||'此位置不能作为导入来源。'):result.truncated?'子文件夹较多，只显示前 300 项。':(result.folders||[]).length?'进入存储卡根目录，或使用当前位置。':'没有可见子文件夹，可以使用当前位置。';
    this.$('#imports-source-list').innerHTML=(result.folders||[]).map(folder=>'<button type="button" class="folder-entry" data-import-folder="'+escape(folder.path)+'"><span aria-hidden="true">▱</span><span>'+escape(folder.name)+'</span><span aria-hidden="true">›</span></button>').join('');
    this.$('#imports-source-favorites').innerHTML=(result.favorites||[]).map(folder=>'<button type="button" class="folder-favorite" data-import-folder="'+escape(folder.path)+'">'+escape(folder.name)+'</button>').join('');
    for(const button of this.dialog.querySelectorAll('[data-import-folder]'))button.onclick=()=>this.browse(button.dataset.importFolder);
   }catch(error){
    if(epoch!==this.browseEpoch||!this.dialog.open)return;
    this.$('#imports-source-status').textContent=this.safeError(error);this.$('#imports-source-status').classList.add('imports-error');
    if(!this.$('#imports-source-favorites').children.length){
     this.$('#imports-source-favorites').innerHTML='<button type="button" class="folder-favorite" data-import-folder="/Volumes">存储卡与磁盘</button><button type="button" class="folder-favorite" data-import-folder="/Users">用户文件夹</button>';
     for(const button of this.dialog.querySelectorAll('[data-import-folder]'))button.onclick=()=>this.browse(button.dataset.importFolder);
    }
   }
  }
 }
 const exports={PhotoDockImports,ImportSelection,previewHTML,taskHTML,dayString,bytes,available};
 if(typeof module!=='undefined'&&module.exports)module.exports=exports;else global.PhotoDockImports=PhotoDockImports;
})(globalThis);
