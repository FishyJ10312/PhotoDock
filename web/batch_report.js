/* Shooting-batch reconciliation report: explicit user action, records first, optional read-only re-verification. */
(function(global){
 'use strict';
 const doc=global.document;
 const $=selector=>doc.querySelector(selector);
 const dialog=$('#batch-report-dialog');
 if(!dialog)return;
 const token=(doc.querySelector('meta[name="photodock-token"]')||{}).content||'';
 const count=value=>Number.isSafeInteger(value)?value.toLocaleString('zh-CN'):'—';
 const size=value=>!Number.isSafeInteger(value)?'—':value>=1073741824?(value/1073741824).toFixed(2)+' GB':value>=1048576?(value/1048576).toFixed(1)+' MB':value>=1024?Math.round(value/1024)+' KB':value+' B';
 const CHECK={running:'正在核验',cancelling:'正在停止',done:'核验完成',cancelled:'已停止',error:'核验出错',interrupted:'上次退出时中断'};
 let scope=null,manifest=null,manifestName='',verification=null,timer=null,epoch=0,opener=null,busy=false;

 async function post(path,body){
  const response=await global.fetch(path,{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-PhotoDock-Token':token},body:JSON.stringify(body)});
  if(!response.ok){let message='请求失败，请重试';try{message=(await response.json()).error||message;}catch(_){}throw Error(message);}
  return response;
 }
 function request(extra){return Object.assign({},scope,manifest?{manifest}:{},verification?{verification}:{},extra||{});}
 function status(text,error){const el=$('#batch-report-status');el.textContent=text||'';el.classList.toggle('imports-error',!!error);}
 function setBusy(value){busy=value;for(const id of ['#batch-report-csv','#batch-report-json','#batch-report-refresh','#batch-report-manifest'])$(id).disabled=value;const verify=$('#batch-report-verify');if(verify.dataset.action==='start')verify.disabled=value;}

 function tile(label,value,tone){const div=doc.createElement('div');const b=doc.createElement('b');b.textContent=value;const span=doc.createElement('span');span.textContent=label;div.append(b,span);if(tone)div.dataset.tone=tone;return div;}
 function list(title,items){
  const wrap=doc.createElement('div');wrap.className='batch-report-finding';
  const head=doc.createElement('b');head.textContent=title;wrap.append(head);
  const ul=doc.createElement('ul');
  for(const item of items.slice(0,20)){const li=doc.createElement('li');li.textContent=Array.isArray(item)?item.join(' ＝ '):String(item);ul.append(li);}
  if(items.length>20){const li=doc.createElement('li');li.textContent='… 另有 '+(items.length-20)+' 项，详见导出文件';ul.append(li);}
  wrap.append(ul);return wrap;
 }

 function paint(result){
  $('#batch-report-title').textContent=result.scope_label||'拍摄批次核对';
  $('#batch-report-generated').textContent='生成于 '+String(result.generated_at||'').replace('T',' ').slice(0,19)+' · 接收日期与拍摄日期分别列出';
  $('#batch-report-evidence').textContent=result.evidence||'';
  const s=result.summary||{};
  const nas=s.nas||{},xmp=s.xmp||{};
  $('#batch-report-summary').replaceChildren(
   tile('记录',count(s.rows)),tile('已归档',count(s.archived)),tile('内容已存在',count(s.duplicate)),
   tile('等待归档',count(s.pending),s.pending?'warn':''),tile('需重试',count(s.failed),s.failed?'bad':''),
   tile('原片总量',size(s.archived_bytes)),
   tile('NAS 已复制',count(nas.done)),tile('NAS 待复制/失败',count((nas.pending||0)+(nas.error||0)),nas.error?'bad':(nas.pending?'warn':'')),
   tile('XMP 已备份',count(xmp.done)),tile('需处理',count(s.needs_action),s.needs_action?'warn':''));
  const rec=result.reconciliation||{},host=$('#batch-report-reconcile');host.replaceChildren();
  const verdict=doc.createElement('p');verdict.className='batch-report-verdict';
  verdict.dataset.tone=rec.passed===true?'good':rec.passed===false?'bad':'unknown';
  verdict.textContent=rec.passed===true?'对账通过':rec.passed===false?'对账未通过':'未对账：没有源卡清单';
  const note=doc.createElement('p');note.className='field-note';note.textContent=rec.statement||'';host.append(verdict,note);
  if(rec.basis==='source_manifest'){
   const p=doc.createElement('p');p.className='field-note';p.textContent='源卡清单 '+count(rec.manifest_files)+' 个文件 · '+count(rec.unique_contents)+' 份不同内容 · 已归档匹配 '+count(rec.matched_contents)+' 份';host.append(p);
  }else if(rec.basis==='import_ledger'){
   const p=doc.createElement('p');p.className='field-note';p.textContent='本次选入 '+count(rec.selected_files)+' 个 · 已完成 '+count(rec.completed_files)+' 个 · 未选入 '+count(rec.excluded)+' 个';host.append(p);
  }
  if(Array.isArray(rec.missing_files)&&rec.missing_files.length)host.append(list(rec.basis==='import_ledger'?'未完成或失败（'+count(rec.missing)+'）':'源卡有但未归档（'+count(rec.missing)+'）',rec.missing_files));
  if(Array.isArray(rec.extra_files)&&rec.extra_files.length)host.append(list('清单外的已归档文件（'+count(rec.extra)+'）',rec.extra_files));
  if(Array.isArray(rec.duplicate_source_files)&&rec.duplicate_source_files.length)host.append(list('来源内容重复，只归档一份（'+count(rec.duplicate_sources)+'）',rec.duplicate_source_files));
  if(Array.isArray(rec.misplaced_files)&&rec.misplaced_files.length)host.append(list('归档日期或类型位置不符（'+count(rec.misplaced)+'）',rec.misplaced_files));
  if(Array.isArray(rec.misclassified_files)&&rec.misclassified_files.length)host.append(list('归档分类与拍摄日期/类型不同（'+count(rec.misclassified)+'）',rec.misclassified_files));
  const rows=$('#batch-report-rows');rows.replaceChildren();
  for(const row of result.attention||[]){
   const tr=doc.createElement('tr');
   const name=doc.createElement('td');const b=doc.createElement('b');b.textContent=row.original_name||row.archive_name||'文件名未记录';const small=doc.createElement('small');small.textContent=[row.source_method,row.received_date&&('接收 '+row.received_date),row.captured_date&&('拍摄 '+row.captured_date)].filter(Boolean).join(' · ');name.append(b,small);
   const state=doc.createElement('td');state.textContent=row.status_label||'';if(row.error){const e=doc.createElement('small');e.className='imports-error';e.textContent=row.error;state.append(e);}
   const next=doc.createElement('td');next.textContent=row.next_step||'';
   tr.append(name,state,next);rows.append(tr);
  }
  if(!rows.children.length){const tr=doc.createElement('tr');const td=doc.createElement('td');td.colSpan=3;td.className='import-details-empty';td.textContent='没有需要处理的文件。';tr.append(td);rows.append(tr);}
  paintVerification(result.verification);
 }

 function paintVerification(job){
  const button=$('#batch-report-verify'),note=$('#batch-report-verify-status');
  if(!job){button.textContent='重新核验原片';button.dataset.action='start';button.disabled=busy;note.textContent='按记录逐个读取归档原片并计算完整 SHA-256，只读不改动，收片优先。';return;}
  const counts=job.counts||{};
  const parts=[CHECK[job.status]||job.status,count(job.checked)+' / '+count(job.total)];
  if(counts.verified)parts.push(counts.verified+' 一致');
  const bad=(counts.size_mismatch||0)+(counts.content_mismatch||0);if(bad)parts.push(bad+' 不一致');
  if(counts.unreadable)parts.push(counts.unreadable+' 无法读取');
  if(counts.record_changed)parts.push(counts.record_changed+' 记录已变化');
  note.textContent=parts.join(' · ');
  const live=job.status==='running'||job.status==='cancelling';
  button.textContent=live?'停止核验':'再次核验';button.dataset.action=live?'cancel':'start';button.disabled=job.status==='cancelling';
 }

 async function load(){
  const ticket=++epoch;setBusy(true);status('正在读取记录…');
  try{
   const result=await (await post('/api/reports/summary',request())).json();
   if(ticket!==epoch||!dialog.open)return;
   // Freeze the scope: later downloads list exactly what this summary counted.
   scope=Object.assign({},result.scope);paint(result);status('');
  }catch(error){if(ticket===epoch)status(error.message,true);}
  finally{if(ticket===epoch)setBusy(false);}
 }

 async function download(format){
  if(busy)return;setBusy(true);status('正在生成 '+format.toUpperCase()+'…');
  try{
   const response=await post('/api/reports/export',request({format}));
   const blob=await response.blob();
   const match=/filename="([^"]+)"/.exec(response.headers.get('Content-Disposition')||'');
   const url=global.URL.createObjectURL(blob),a=doc.createElement('a');
   a.href=url;a.download=match?match[1]:'PhotoDock-batch-report.'+format;a.hidden=true;doc.body.append(a);a.click();a.remove();
   global.setTimeout(()=>global.URL.revokeObjectURL(url),30000);
   status('已下载 '+a.download+'。报告是记录与核验结果，不会改动任何文件。');
  }catch(error){status(error.message,true);}
  finally{setBusy(false);}
 }

 async function poll(){
  global.clearTimeout(timer);
  if(!verification||!dialog.open)return;
  try{
   const job=await (await post('/api/reports/verify/status',{id:verification})).json();
   paintVerification(job);
   if(job.status==='running'||job.status==='cancelling')timer=global.setTimeout(poll,1000);
   else await load();
  }catch(error){status(error.message,true);}
 }

 async function verify(){
  const button=$('#batch-report-verify');
  try{
   if(button.dataset.action==='cancel'){button.disabled=true;await post('/api/reports/verify/cancel',{id:verification});await poll();return;}
   const body=Object.assign({},scope);
   const job=await (await post('/api/reports/verify/start',body)).json();
   verification=job.id;paintVerification(job);poll();
  }catch(error){status(error.message,true);button.disabled=false;}
 }

 function readManifest(file){
  if(!file)return;
  if(file.size>8*1024*1024){status('源卡清单过大（上限 8MB）',true);return;}
  const reader=new global.FileReader();
  reader.onload=()=>{
   try{const data=JSON.parse(String(reader.result));if(!data||data.schema!==1||!Array.isArray(data.files))throw Error();manifest=data;manifestName=file.name;}
   catch(_){status('无法读取源卡清单：需要 verify_capture_batch.py 生成的 JSON',true);return;}
   $('#batch-report-manifest-name').textContent=manifestName+' · '+count(manifest.files.length)+' 个文件';$('#batch-report-manifest-clear').hidden=false;load();
  };
  reader.onerror=()=>status('无法读取源卡清单文件',true);
  reader.readAsText(file);
 }
 
 function open(detail,from){
  if(!detail||typeof detail!=='object')return;
  scope=Object.assign({},detail);manifest=null;manifestName='';verification=null;opener=from||doc.activeElement;global.clearTimeout(timer);
  $('#batch-report-manifest-name').textContent='未载入：只能说明已收到的范围';$('#batch-report-manifest-clear').hidden=true;$('#batch-report-manifest').value='';
  $('#batch-report-summary').replaceChildren();$('#batch-report-reconcile').replaceChildren();$('#batch-report-rows').replaceChildren();
  $('#batch-report-title').textContent='拍摄批次核对';$('#batch-report-generated').textContent='';paintVerification(null);
  if(!dialog.open)dialog.showModal();
  load();
 }

 $('#batch-report-close').onclick=()=>dialog.close();
 $('#batch-report-refresh').onclick=()=>{if(scope){delete scope.upper;load();}};
 $('#batch-report-csv').onclick=()=>download('csv');
 $('#batch-report-json').onclick=()=>download('json');
 $('#batch-report-verify').onclick=verify;
 $('#batch-report-manifest').onchange=event=>readManifest(event.target.files&&event.target.files[0]);
 $('#batch-report-manifest-clear').onclick=()=>{manifest=null;manifestName='';$('#batch-report-manifest').value='';$('#batch-report-manifest-name').textContent='未载入：只能说明已收到的范围';$('#batch-report-manifest-clear').hidden=true;load();};
 dialog.addEventListener('close',()=>{++epoch;global.clearTimeout(timer);if(opener&&opener.isConnected&&typeof opener.focus==='function')opener.focus();});
 doc.addEventListener('photodock:report',event=>open(event.detail&&event.detail.scope,event.detail&&event.detail.opener));
 global.PhotoDockBatchReport={open};
})(window);
