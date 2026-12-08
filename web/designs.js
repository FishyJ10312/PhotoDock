/* B (graphite darkroom) is the only workspace design. */
(function(){
 'use strict';
 const root=document.documentElement;
 root.dataset.design='b';root.dataset.designPreview='false';
 root.classList.add('design-preview','workspace-live');
 root.dataset.skin='quiet';
 const $=s=>document.querySelector(s);
 document.title='PhotoDock · 石墨暗房';
 const icons={inbox:'inbox',imports:'download',library:'images',studio:'sliders-horizontal',settings:'settings'};
 const svg=name=>'<svg class="pd-icon" aria-hidden="true"><use href="/ui-icons.svg#'+name+'"></use></svg>';
 for(const button of document.querySelectorAll('[data-view]')){const old=button.querySelector('svg');if(old)old.outerHTML=svg(icons[button.dataset.view]);if(button.classList.contains('nav')&&!button.title)button.title=button.textContent.replace(/\d+$/,'').trim();}
 $('.sidebar-label').textContent='你的工作空间';$('.brand small').textContent='摄影工作台';
 $('.sidebar-bottom b').textContent='v'+(document.querySelector('meta[name="photodock-version"]')?.content||'');
 const queue=document.createElement('button');queue.type='button';queue.id='design-queue-open';queue.className='text-btn';queue.innerHTML=svg('inbox')+'<span>收件队列</span>';$('.topbar>div').append(queue);
 $('#help-btn').textContent='相机连接';
 const library=$('#library-view');
 const contact=document.createElement('div');contact.className='design-contact-sheet';const content=document.createElement('div');content.className='design-library-content';
 const grid=$('#library-grid');let node=$('.library-list-head');
 while(node){const next=node.nextElementSibling;contact.append(node);node=next;}
 content.append(contact);library.append(content);
 const inspector=document.createElement('aside');inspector.className='design-inspector';inspector.setAttribute('aria-label','照片详情');
 inspector.innerHTML='<div class="design-inspector-heading"><b>照片详情</b><button type="button" id="design-inspector-close" class="text-btn" aria-label="收起照片详情">'+svg('panel-right-close')+'</button></div><button class="design-preview-image" type="button" aria-label="放大查看当前照片" disabled><img alt="" hidden><span class="design-preview-placeholder">选择一张照片</span></button><div class="design-inspector-record"><span class="design-file-type">照片 / RAW / 视频</span><h3 id="design-file-name">选择一张照片</h3><div class="design-stars" role="group" aria-label="为当前照片标记星级"></div><p id="design-auto-xmp" class="asset-xmp-state" data-xmp-asset="">评级后自动保存 XMP</p><button type="button" id="design-auto-retry" class="text-btn" data-xmp-auto-retry="" hidden>重试 XMP 保存</button><dl><div><dt>拍摄日期</dt><dd id="design-file-date">—</dd></div><div><dt>文件大小</dt><dd id="design-file-size">—</dd></div><div><dt>原片位置</dt><dd id="design-file-location">—</dd></div><div><dt>NAS 原片</dt><dd id="design-file-backup">—</dd></div></dl><button type="button" id="design-file-xmp" hidden class="button secondary" disabled>同步星级到 XMP</button><button type="button" id="design-file-info" class="button secondary" disabled>'+svg('folder-open')+'文件详情</button><button type="button" id="design-file-relink" class="text-btn" disabled>'+svg('link')+'重新定位原片</button><p class="design-hint">缩略图可选入暗房，放大后检查细节。RAW 星级自动保存到 XMP；写入失败可重试，不改原片。</p></div>';
 content.append(inspector);let current=null,ratingBusy=false,previewKey='',detailEpoch=0;
 const detailCache=new Map();
 const toggle=document.createElement('button');toggle.type='button';toggle.className='text-btn';toggle.id='design-inspector-toggle';toggle.innerHTML=svg('panel-right-open')+'详情';toggle.setAttribute('aria-expanded','true');$('.library-list-head>div:last-child').append(toggle);
 // One XMP entry: the status strip's button refreshes auto-save state and opens the sync record dialog.
 {const xmpEntry=$('#xmp-auto-refresh');if(xmpEntry){xmpEntry.textContent='XMP 状态';xmpEntry.setAttribute('aria-haspopup','dialog');xmpEntry.addEventListener('click',()=>{if(typeof xmpSync!=='undefined')xmpSync?.history();});}}
 // Grid / filmstrip layout with an adjustable thumbnail size; a per-viewer convenience only.
 const libraryView=$('#library-view'),layout=document.createElement('div');layout.className='library-layout-controls';
 layout.innerHTML='<div role="group" aria-label="照片库排列"><button type="button" class="text-btn" data-library-layout="strip" aria-pressed="true">胶片条</button><button type="button" class="text-btn" data-library-layout="grid" aria-pressed="false">网格</button></div><label class="library-thumb-size" hidden>缩略图<input id="library-thumb-size" type="range" min="120" max="320" step="20" value="180"></label>';
 const remember=(k,v)=>{try{localStorage.setItem('photodock:'+k,v);}catch(e){}},recall=k=>{try{return localStorage.getItem('photodock:'+k);}catch(e){return null;}};
 function applyLayout(mode,size){
  libraryView.classList.toggle('library-grid-mode',mode==='grid');
  for(const b of layout.querySelectorAll('[data-library-layout]'))b.setAttribute('aria-pressed',String(b.dataset.libraryLayout===mode));
  layout.querySelector('.library-thumb-size').hidden=mode!=='grid';
  const value=Math.max(120,Math.min(320,Number(size)||180));layout.querySelector('input').value=String(value);libraryView.style.setProperty('--library-thumb',value+'px');
 }
 for(const b of layout.querySelectorAll('[data-library-layout]'))b.onclick=()=>{remember('library-layout',b.dataset.libraryLayout);applyLayout(b.dataset.libraryLayout,layout.querySelector('input').value);};
 layout.querySelector('input').oninput=e=>{remember('library-thumb',e.target.value);applyLayout('grid',e.target.value);};
 applyLayout(recall('library-layout')==='grid'?'grid':'strip',recall('library-thumb'));
 // Quiet skin: compact filter labels; full wording stays as the accessible name.
 for(const b of document.querySelectorAll('[data-library-rating]')){const v=b.dataset.libraryRating;if(/^\d$/.test(v)){b.setAttribute('aria-label',b.textContent.trim());b.textContent=v+'★+';}}
 {const s=$('.library-date-options>summary');if(s){s.setAttribute('aria-label',s.textContent.trim());s.textContent='日期';}}
 // Maintenance actions sit behind one "更多" menu instead of the main toolbar.
 const more=document.createElement('details');more.className='library-more';more.innerHTML='<summary class="text-btn">更多</summary><div class="library-more-menu" role="group" aria-label="更多照片库操作"></div>';
 const relinkButton=$('#library-relink');if(relinkButton){relinkButton.classList.remove('button','secondary');relinkButton.classList.add('text-btn');more.querySelector('.library-more-menu').append(relinkButton);}
 more.addEventListener('click',e=>{if(e.target.closest('.library-more-menu button'))more.open=false;});
 $('.library-list-head>div:last-child').append(layout,more);
 const collapse=()=>{const closed=content.classList.toggle('inspector-collapsed');toggle.setAttribute('aria-expanded',String(!closed));};toggle.onclick=collapse;$('#design-inspector-close').onclick=collapse;
 const stars=$('.design-stars');
 for(let rating=1;rating<=5;rating++){
  const button=document.createElement('button');button.type='button';button.dataset.designRating=rating;
  button.setAttribute('aria-label','标记 '+rating+' 星');button.innerHTML=svg('star');
  button.onclick=async()=>{
   if(!current||ratingBusy)return;const id=current.id;ratingBusy=true;inspect(current);
   try{
    const record=await api('/api/review/info',{id});
    const saved=await api('/api/review/rating',{id,rating,revision:record.rating_revision});
    // Use the same acknowledged-write path as the large viewer: update batch
    // revisions and reload an active rating filter without widening selection.
    batchRatings?.acceptSaved([saved]);applyBatchRatings([saved]);
    toast('已标记 '+rating+' 星');
   }catch(error){toast(error.message,true);}
   finally{ratingBusy=false;syncInspector();}
  };stars.append(button);
 }
 function inspect(asset){
  if(asset){
   // A paginated library row deliberately omits paths. Use a full recent
   // record, or request metadata only; never treat that omission as a lost file.
   const detail=detailCache.get(asset.id),recent=recentAssets.find(a=>a.id===asset.id);
   asset={...detail?.asset,...recent,...asset};
   if(!asset.path&&!detail){
    const id=asset.id,epoch=detailEpoch;detailCache.set(id,{loading:true});
    api('/api/assets/details',{id}).then(result=>{
     if(epoch!==detailEpoch)return;
     if(result?.asset?.id!==id||result.metadata_basis!=='archive_record')throw Error('文件记录不完整');
     detailCache.set(id,{asset:result.asset});if(current?.id===id)inspect(current);
    }).catch(()=>{if(epoch===detailEpoch){detailCache.set(id,{failed:true});if(current?.id===id)inspect(current);}});
   }
  }
  current=asset||null;
  for(const card of grid.querySelectorAll('.asset-card.quiet-current'))card.classList.remove('quiet-current');
  if(asset)grid.querySelector('.photo[data-id="'+CSS.escape(asset.id)+'"]')?.closest('.asset-card')?.classList.add('quiet-current');
  const stage=$('.design-preview-image'),image=stage.querySelector('img'),placeholder=stage.querySelector('.design-preview-placeholder');
  {const x=$('#design-auto-xmp');if(asset&&asset.kind!=='raw'){delete x.dataset.xmpAsset;x.textContent='星级保存在 PhotoDock';x.dataset.xmpState='local';}else{x.dataset.xmpAsset=asset?.id||'';x.dataset.xmpRating=String(asset?.rating||0);}}$('#design-auto-retry').dataset.xmpAutoRetry=asset?.id||'';autoXmp?.paint();
  stage.disabled=!asset;$('#design-file-xmp').disabled=!asset||ratingBusy;$('#design-file-info').disabled=!asset;$('#design-file-relink').disabled=!asset;
  for(const b of stars.children){b.disabled=!asset||ratingBusy;b.setAttribute('aria-pressed',String(!!asset&&Number(b.dataset.designRating)<=(asset.rating||0)));}
  if(!asset){
   previewKey='';image.onload=image.onerror=null;image.hidden=true;image.removeAttribute('src');placeholder.hidden=false;placeholder.textContent='没有符合条件的照片';
   $('#design-file-name').textContent='选择一张照片';$('.design-file-type').textContent='照片 / RAW / 视频';
   for(const id of ['date','size','location','backup'])$('#design-file-'+id).textContent='—';return;
  }
  $('#design-file-name').textContent=asset.name;
  const ext=asset.name.includes('.')?asset.name.split('.').pop().toUpperCase():'';
  $('.design-file-type').textContent=[ext,({image:'照片',raw:'RAW · 预览',video:'视频'})[asset.kind]||'文件'].filter(Boolean).join(' / ');
  $('#design-file-date').textContent=String(asset.captured||'').replace('T',' ').slice(0,16)||'日期未知';
  $('#design-file-size').textContent=bytes(asset.bytes);
  const folder=String(asset.path||'').split('/').slice(0,-1).join('/');
  $('#design-file-location').textContent=folder.split('/').slice(-2).join(' / ')||(detailCache.get(asset.id)?.failed?'未能读取 · 文件详情可重试':'正在读取记录…');$('#design-file-location').title=folder;
  $('#design-file-backup').textContent=({done:'已完成（归档记录）',pending:'待复制',error:'需重试',disabled:'未启用副本'})[asset.backup]||'未记录';
  $('#design-file-backup').title='归档记录不代表副本磁盘当前在线';
  stage.setAttribute('aria-label',(asset.kind==='video'?'查看视频文件详情：':'放大查看：')+asset.name);
  const nextKey=asset.id+':'+!!asset.preview;if(nextKey===previewKey)return;previewKey=nextKey;
  image.onload=image.onerror=null;image.hidden=true;image.removeAttribute('src');placeholder.hidden=false;
  placeholder.textContent=asset.kind==='video'?'视频 · 查看文件详情':asset.preview?'正在载入预览…':'暂无预览 · 可放大尝试读取或查看文件详情';
  if(asset.preview){
   image.alt=asset.name;
   image.onload=()=>{if(previewKey===nextKey){image.hidden=false;placeholder.hidden=true;}};
   image.onerror=()=>{if(previewKey===nextKey){image.hidden=true;placeholder.hidden=false;placeholder.textContent='预览未能读取 · 可重新定位原片';}};
   image.src='/preview/'+encodeURIComponent(asset.id);
  }
 }
 function syncInspector(){
  ++detailEpoch;detailCache.clear();const rows=libraryBrowser?.rows||[];inspect(rows.find(a=>a.id===current?.id)||rows[0]);
 }
 new MutationObserver(syncInspector).observe(grid,{childList:true});
 $('#relink-dialog')?.addEventListener('close',()=>{previewKey='';syncInspector();});
 grid.addEventListener('click',e=>{const id=e.target.closest('.asset-card')?.querySelector('.photo[data-id]')?.dataset.id;if(id)inspect(libraryBrowser.rows.find(a=>a.id===id));});
 $('.design-preview-image').onclick=e=>{if(!current)return;if(current.kind==='video'){assetDetails.open(current.id,e.currentTarget);return;}reviewFromLibrary=true;reviewViewer.open(current.id,libraryBrowser.rows,e.currentTarget);};
 $('#design-file-xmp').onclick=()=>{if(current&&!ratingBusy)xmpSync?.open([current]);};
 $('#design-file-info').onclick=e=>{if(current)assetDetails.open(current.id,e.currentTarget);};$('#design-file-relink').onclick=e=>{if(current)relinkControls.open([current.id],e.currentTarget);};
 function syncStorage(){} // Storage is edited by the shared draft controller.
 for(const id of ['help-btn','connection-btn'])$('#'+id).onclick=()=>{showView('settings');const connection=$('#storage-connection');connection.open=true;connection.scrollIntoView({block:'start',behavior:'auto'});};
 const tools=$('.studio-tools'),canvas=$('.studio-canvas');tools.classList.add('design-studio-tools');canvas.classList.add('design-studio-canvas');
 {tools.before(canvas);const help=document.createElement('details');help.className='design-canvas-notes';const summary=document.createElement('summary');summary.textContent='矩形选区与选片说明';help.append(summary);$('#roi-caption').before(help);for(const id of ['roi-caption','center-roi','studio-selection-note'])help.append($('#'+id));}
 const strip=$('#selected-strip'),film=document.createElement('div');film.className='design-filmstrip';film.innerHTML='<div class="design-filmstrip-caption"><b>本次选片</b><span>第一张为主图 · 可调整顺序</span></div>';strip.before(film);film.append(strip);
 const queueDialog=document.createElement('dialog');queueDialog.id='design-queue';queueDialog.setAttribute('aria-labelledby','design-queue-title');queueDialog.innerHTML='<div class="relink-heading"><div><span class="relink-kicker">'+'本机接收记录'+'</span><h2 id="design-queue-title">收件队列</h2><p>按接收日期汇总最近 7 个有记录的日期，展开查看文件。归档总数不代表整张卡已备份。</p></div><button type="button" id="design-queue-close" class="button secondary">关闭</button></div><div class="design-queue-summary"><span>'+svg('hard-drive')+'已归档 <b id="workspace-queue-total">—</b></span><span>'+svg('cloud')+'NAS 原片副本 <b id="workspace-queue-backup">—</b></span><span>待处理 / 重试 <b id="workspace-queue-pending">—</b></span></div><div class="design-queue-toolbar"><p id="workspace-queue-status" role="status">正在读取…</p><button type="button" id="workspace-queue-refresh" class="text-btn">刷新队列</button></div><div id="design-queue-rows"></div><button type="button" id="design-queue-relink" class="button secondary">'+svg('link')+'重新关联丢失原片</button>';
 document.body.append(queueDialog);$('#design-queue-close').onclick=()=>queueDialog.close();$('#design-queue-relink').onclick=e=>relinkControls.open(null,e.currentTarget);
 let queueEpoch=0,queueTimer=null;
 function paintQueue(s){
  $('#workspace-queue-total').textContent=String(s.counts.total);
  $('#workspace-queue-backup').textContent=s.config.nas?String(s.counts.backed_up||0)+' 已完成':'未设置';
  $('#workspace-queue-pending').textContent=String(s.pending_count);
  $('#workspace-queue-status').textContent=(s.running?'无线接收已开启':'无线接收未开启')+' · 最近 '+s.receipts.length+' 条记录';
  const groups=s.receipt_days||[],host=$('#design-queue-rows'),existing=new Map([...host.querySelectorAll('.receipt-day')].map(el=>[el.dataset.day,el]));
  $('#workspace-queue-status').textContent=(s.running?'无线接收已开启':'无线接收未开启')+' · 按接收日期分组 · '+groups.length+' 个日期';
  let groupIndex=0;
  for(const group of groups){
   let details=existing.get(group.day);existing.delete(group.day);
   if(!details){
    details=document.createElement('details');details.className='receipt-day';details.dataset.day=group.day;
    const summary=document.createElement('summary');summary.innerHTML='<span class="receipt-day-title"><time></time><small></small></span><span class="receipt-day-count"></span>';
    const body=document.createElement('div');body.className='receipt-day-body';details.append(summary,body);host.append(details);
    details.addEventListener('toggle',()=>{if(details.open&&!dayCache.has(group.day))loadDay(group.day);});
   }
   details.querySelector('time').textContent=group.day;details.querySelector('time').dateTime=group.day;
   details.querySelector('small').textContent=group.done+' 已归档'+(group.duplicates?' · '+group.duplicates+' 重复跳过':'')+(group.pending?' · '+group.pending+' 处理中':'')+(group.errors?' · '+group.errors+' 需重试':'');
   details.querySelector('.receipt-day-count').textContent=group.total+' 条记录';
   const signature=JSON.stringify(group),previous=details.dataset.signature;details.dataset.signature=signature;
   if(previous&&previous!==signature){dayCache.delete(group.day);if(details.open)loadDay(group.day);}
   if(host.children[groupIndex]!==details)host.insertBefore(details,host.children[groupIndex]||null);++groupIndex;
  }
  for(const element of existing.values())element.remove();
  host.querySelector('.design-queue-empty')?.remove();
  if(!groups.length){const empty=document.createElement('p');empty.className='design-queue-empty';empty.textContent='尚无接收记录。相机发送或导入文件后，会按接收日期显示在这里。';host.append(empty);}
 }
 const dayCache=new Map(),dayRequests=new Map();let dayEpoch=0;
 async function loadDay(day,append=false){
  const details=[...$('#design-queue-rows').querySelectorAll('.receipt-day')].find(el=>el.dataset.day===day);if(!details)return;
  const body=details.querySelector('.receipt-day-body'),previous=append?dayCache.get(day):null,epoch=dayEpoch,ticket=(dayRequests.get(day)||0)+1;dayRequests.set(day,ticket);
  if(previous?.loading)return;if(previous)previous.loading=true;
  if(!append)body.textContent='正在读取这一天的接收记录…';else body.querySelector('button').disabled=true;
  const query=new URLSearchParams({day,...(previous?.next?{before:previous.next,upper:previous.upper}:{})});
  try{
   const response=await fetch('/api/receipts?'+query);const result=await response.json();
   if(!response.ok)throw Error(result.error||'未能读取接收记录');
   if(epoch!==dayEpoch||dayRequests.get(day)!==ticket||!queueDialog.open||!details.isConnected)return;
   if(result.day!==day||!Array.isArray(result.rows)||result.rows.length>60)throw Error('接收记录不完整，请刷新');
   const items=[...(previous?.items||[]),...result.rows];dayCache.set(day,{items,next:result.next,upper:result.upper,loading:false});body.replaceChildren();
   for(const receipt of items){
    const row=document.createElement('div');row.className='design-queue-row';const title=document.createElement('b');title.textContent=receipt.name;
    const status=document.createElement('span');status.textContent=({done:'已归档',duplicate:'重复内容已跳过',queued:'等待归档',processing:'正在归档',error:'需重试'})[receipt.status]||'状态待检查';
    if(receipt.error){status.className='needs-relink';const note=document.createElement('small');note.textContent=receipt.error;status.append(note);}row.append(title,status);body.append(row);
   }
   const foot=document.createElement('div');foot.className='receipt-day-foot';const count=document.createElement('span');count.textContent='已显示 '+items.length+' / '+result.total+' 条 · 接收日期与拍摄日期可能不同';foot.append(count);
   const report=document.createElement('button');report.type='button';report.className='text-btn';report.textContent='核对报告';report.onclick=()=>{queueDialog.close();document.dispatchEvent(new CustomEvent('photodock:report',{detail:{scope:{scope:'receipt_day',day},opener:queue}}));};foot.append(report);
   if(result.next){const more=document.createElement('button');more.type='button';more.className='text-btn';more.textContent='加载更多';more.onclick=()=>loadDay(day,true);foot.append(more);}body.append(foot);
  }catch(error){
   if(epoch!==dayEpoch||dayRequests.get(day)!==ticket||!queueDialog.open)return;
   if(previous)previous.loading=false;else dayCache.delete(day);
   const note=document.createElement('p');note.textContent=error.message;const retry=document.createElement('button');retry.type='button';retry.className='text-btn';retry.textContent='重试这一天';retry.onclick=()=>loadDay(day,append);body.replaceChildren(note,retry);
  }
 }
 async function loadQueue(){
  const epoch=++queueEpoch;$('#workspace-queue-refresh').disabled=true;
  try{const response=await fetch('/api/state');if(!response.ok)throw Error('本地服务不可用');const s=await response.json();if(epoch===queueEpoch&&queueDialog.open)paintQueue(s);}
  catch(error){if(epoch===queueEpoch&&queueDialog.open)$('#workspace-queue-status').textContent='未能更新队列，请重试。'+error.message;}
  finally{if(epoch===queueEpoch)$('#workspace-queue-refresh').disabled=false;}
 }
 async function openQueue(day){
  if(!queueDialog.open){queueDialog.showModal();await loadQueue();queueTimer=setInterval(()=>{if(queueDialog.open&&serviceOnline&&state&&!$('#workspace-queue-refresh').disabled)paintQueue(state);},2000);}
  if(day){const target=[...$('#design-queue-rows').querySelectorAll('.receipt-day')].find(el=>el.dataset.day===day);if(target){target.open=true;target.querySelector('summary').focus();target.scrollIntoView({block:'nearest'});}}
 }
 queue.onclick=()=>openQueue();document.addEventListener('photodock:receiptday',event=>openQueue(event.detail.day));
 $('#workspace-queue-refresh').onclick=async()=>{++dayEpoch;dayCache.clear();await loadQueue();for(const el of $('#design-queue-rows').querySelectorAll('.receipt-day[open]'))loadDay(el.dataset.day);};
 queueDialog.addEventListener('close',()=>{++queueEpoch;++dayEpoch;dayCache.clear();clearInterval(queueTimer);for(const el of $('#design-queue-rows').querySelectorAll('.receipt-day'))el.open=false;$('#workspace-queue-refresh').disabled=false;queue.focus({preventScroll:true});});
 async function ready(){
  if(!state||!draftManager?.ready){setTimeout(ready,100);return;}
  syncInspector();syncStorage();
 }
 ready();
})();
