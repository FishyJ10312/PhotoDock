/* Each open draft saves independently; transitions await a confirmed save. */
(function(global){
 'use strict';
 const draftFingerprint=value=>JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])):item);
 class DraftAutosave{
  constructor(doc,api,options){
   this.doc=doc;this.api=api;this.options=options;this.$=s=>doc.querySelector(s);this.revision=0;this.ready=false;this.saving=false;this.pending=null;this.error=false;this.applying=false;this.timer=null;this.lastSaved=JSON.stringify(options.capture());this.emptyDraft=JSON.parse(this.lastSaved);this.id=null;this.name='未命名草稿';this.inflight=null;this.managerBusy=false;this.renameTarget=null;this.showTrash=false;this.entries=[];
   if(options.named)this.setupNamed();
   this.$('#draft-restore').onclick=()=>this.restore();this.$('#draft-use-current').onclick=()=>this.useCurrent();this.$('#draft-retry').onclick=()=>{this.error=false;return this.ready?this.flush():this.start();};
   global.addEventListener?.('beforeunload',e=>{if(this.dirty()){e.preventDefault();e.returnValue='';}});
   doc.addEventListener?.('visibilitychange',()=>{if(doc.visibilityState==='hidden')this.flush();});
  }
  status(text,error=false){this.$('#draft-status').textContent=text;this.$('#draft-status').classList.toggle('imports-error',error);this.$('#draft-retry').hidden=!error;}
  dirty(){return JSON.stringify(this.options.capture())!==this.lastSaved;}
  showPending(result){this.pending=result;this.revision=result.revision;this.setName(result.name||this.name);this.$('#draft-recovery').hidden=false;
   this.$('#draft-recovery-note').textContent=result.issues?.length?result.issues.join('；'):'「'+this.name+'」包含 '+result.draft.ids.length+' 张照片 · '+String(result.updated||'').replace('T',' ').slice(0,19)+'。恢复后请检查选区，再确认处理。';
   this.$('#draft-restore').disabled=!!result.issues?.length;this.status('发现已保存草稿，等待选择恢复或保存本页编辑。');}
  async start(){
   try{let recoveredCreate=false;if(this.options.named){
     const list=await this.api('/api/drafts/list',{});this.storageKey='photodock-draft:'+list.library_key;this.entries=list.drafts;
     let wanted;try{wanted=global.localStorage?.getItem(this.storageKey)??null;}catch(e){}
     const intent=this.readCreateIntent();
     // Only select an existing committed draft. A later explicit selection in
     // another page wins, and opening this page never repeats the create/write.
     if(intent&&wanted===intent.previous&&this.entries.some(d=>d.id===intent.id&&!d.deleted)){wanted=intent.id;recoveredCreate=true;}
     this.id=this.entries.some(d=>d.id===wanted&&!d.deleted)?wanted:null;
    }
    const result=await this.getCurrent();this.setName(result.name||'未命名草稿');if(!Number.isSafeInteger(result.revision)||!Array.isArray(result.issues))throw Error('草稿响应无效');this.revision=result.revision;this.ready=true;this.error=false;
    if(result.draft){this.showPending(result);if(recoveredCreate)this.status('找到上次已保存但未收到确认的新草稿，请选择恢复继续。');}else{this.status('暗房编辑会自动保存到此资料库');this.observe();}
   }catch(e){this.error=true;this.status('草稿尚未读取；为避免覆盖，自动保存暂缓。'+e.message,true);}
  }
  observe(){if(!this.ready||this.applying||this.pending||this.error)return;if(!this.dirty())return;
   this.status(this.saving?'正在保存，后续修改将继续保存…':'有修改，准备保存…');clearTimeout(this.timer);this.timer=setTimeout(()=>this.flush(),650);
  }
  flush(){if(this.inflight)return this.inflight;this.inflight=this.flushNow().finally(()=>{this.inflight=null;});return this.inflight;}
  async flushNow(){
   clearTimeout(this.timer);if(!this.ready||this.saving||this.pending||this.applying||this.error||!this.dirty())return;
   if(!this.options.canSave()){this.timer=setTimeout(()=>this.flush(),650);return;}
   const draft=this.options.capture(),key=JSON.stringify(draft);this.saving=true;this.status('正在保存暗房草稿…');
   try{const result=await this.api(this.id?'/api/drafts/save':'/api/studio-draft/save',{...(this.id?{id:this.id}:{}),revision:this.revision,draft});
    if(result.conflict){const latest=await this.getCurrent();this.showPending(latest);this.status('其他窗口已更新草稿，本页尚未覆盖。请选择恢复最新草稿或保存本页编辑。',true);}
    else{if(result.saved!==true||!Number.isSafeInteger(result.revision))throw Error('保存结果未确认');this.revision=result.revision;if(result.name)this.setName(result.name);this.lastSaved=key;this.status('草稿已保存 · '+result.updated+' · 原片未改动');}
   }catch(e){this.error=true;this.status('草稿未能确认保存：'+e.message+'。请重试后再离开。',true);}
   finally{this.saving=false;if(!this.error&&!this.pending&&this.dirty())this.observe();}
  }
  async restore(){
   if(this.applying||this.saving)return;
   if(!this.options.canSave()){this.status('请先结束当前笔划或追踪，再恢复草稿。',true);return;}
   this.applying=true;this.$('#draft-restore').disabled=true;this.$('#draft-use-current').disabled=true;
   try{const result=await this.getCurrent();if(!result.draft)throw Error('没有可恢复的草稿');if(result.issues?.length){this.showPending(result);return;}
    this.applying=true;await this.options.restore(result);this.revision=result.revision;this.setName(result.name||this.name);this.remember(true);this.lastSaved=JSON.stringify(this.options.capture());this.pending=null;this.error=false;this.$('#draft-recovery').hidden=true;this.status('已恢复选片、参数和画笔；画笔移除需重新检查并确认。');
   }catch(e){this.error=true;this.status('草稿未恢复：'+e.message,true);}
   finally{this.applying=false;this.$('#draft-use-current').disabled=false;this.$('#draft-restore').disabled=!!this.pending?.issues?.length;}
  }
  async useCurrent(){
   if(this.saving||this.applying||!this.options.canSave())return;
   // The explicit button is the only action allowed to replace a pending saved draft.
   this.pending=null;this.error=false;this.$('#draft-recovery').hidden=true;this.lastSaved=null;await this.flush();
  }
  getCurrent(){return this.api(this.id?'/api/drafts/get':'/api/studio-draft/get',this.id?{id:this.id}:{});}
  setName(value){this.name=value;if(this.options.named)this.$('#draft-current-name').textContent=value;}
  readCreateIntent(){
   if(!this.storageKey)return null;
   try{const raw=global.localStorage?.getItem(this.storageKey+':creating');if(!raw||raw.length>256)return null;const value=JSON.parse(raw);
    return value?.version===1&&/^[a-f0-9]{32}$/.test(value.id)&&(value.previous===null||typeof value.previous==='string'&&value.previous.length<=80)?value:null;
   }catch(e){return null;}
  }
  recordCreateIntent(id){
   // Small identity journal only: image data and editing payload stay in the
   // library. Write before dispatch so a lost response cannot lose this link.
   if(this.storageKey)try{global.localStorage?.setItem(this.storageKey+':creating',JSON.stringify({version:1,id,previous:global.localStorage?.getItem(this.storageKey)??null}));}catch(e){}
  }
  remember(explicitSelection=false){if(this.storageKey)try{
   if(this.id)global.localStorage?.setItem(this.storageKey,this.id);else global.localStorage?.removeItem(this.storageKey);
   if(explicitSelection||this.readCreateIntent()?.id===this.id)global.localStorage?.removeItem(this.storageKey+':creating');
  }catch(e){}}
  async ensureSaved(){
   if(!this.ready||!this.options.canSave()||this.applying)throw Error('请先结束当前笔划、追踪或提交，再切换草稿');
   if(this.pending){if(this.dirty())throw Error('本页有未保存编辑：请先存为新草稿，或处理上方的恢复提示');return;}
   await this.flush();if(this.error||this.pending||this.dirty())throw Error('当前编辑尚未确认保存，暂不切换，请重试保存或另存新草稿');
  }
  setupNamed(){
   this.dialog=this.$('#draft-library-dialog');
   this.$('#draft-library-open').onclick=()=>this.openManager(false);
   this.$('#draft-save-as').onclick=()=>this.openManager(true);
   this.$('#draft-library-close').onclick=()=>{if(!this.managerBusy)this.dialog.close();};
   this.dialog.addEventListener('cancel',e=>{if(this.managerBusy)e.preventDefault();});
   this.$('#draft-library-refresh').onclick=()=>this.runManager(()=>this.listDrafts());
   this.$('#draft-tab-active').onclick=()=>{this.showTrash=false;this.renderList();};
   this.$('#draft-tab-trash').onclick=()=>{this.showTrash=true;this.renderList();};
   this.$('#draft-name-cancel').onclick=()=>this.resetName();
   this.$('#draft-name-form').onsubmit=e=>{e.preventDefault();return this.runManager(()=>this.submitName());};
  }
  managerStatus(text,error=false){this.$('#draft-library-status').textContent=text;this.$('#draft-library-status').classList.toggle('imports-error',error);}
  async runManager(action){if(this.managerBusy)return;this.managerBusy=true;this.managerControls();
   try{await action();}catch(e){this.managerStatus(e.message||'操作未完成，当前编辑保留',true);}finally{this.managerBusy=false;this.managerControls();}}
  managerControls(){for(const b of this.dialog.querySelectorAll('button,input'))b.disabled=this.managerBusy||b.dataset.blocked==='true';}
  resetName(){this.renameTarget=null;this.$('#draft-name-label').textContent='为当前编辑命名';this.$('#draft-name-submit').textContent='保存新草稿';this.$('#draft-name-input').value='';this.$('#draft-name-cancel').hidden=true;}
  async openManager(focusName){this.resetName();this.showTrash=false;if(!this.dialog.open)this.dialog.showModal();await this.runManager(()=>this.listDrafts());if(focusName)this.$('#draft-name-input').focus();}
  async listDrafts(){const result=await this.api('/api/drafts/list',{});this.entries=result.drafts;this.renderList();this.managerStatus('删除可在“已删除”中恢复。当前打开的草稿请先切换再删除。');}
  renderList(){
   const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
   this.$('#draft-tab-active').setAttribute('aria-pressed',String(!this.showTrash));this.$('#draft-tab-trash').setAttribute('aria-pressed',String(this.showTrash));
   const entries=this.showTrash?this.entries.filter(d=>d.deleted):[{id:'',name:'未命名草稿',updated:'原有自动保存工作区'},...this.entries.filter(d=>!d.deleted)];
   this.$('#draft-library-list').innerHTML=entries.map(d=>{const current=(d.id||null)===this.id;
    const button=(action,label,blocked=false)=>`<button type="button" class="text-btn" data-draft-action="${action}" data-draft-id="${esc(d.id)}" data-blocked="${blocked}" ${blocked?'disabled':''} aria-label="${esc(label+'：'+d.name)}">${label}</button>`;
    return `<article class="draft-list-item${current?' is-current':''}"><div><b>${esc(d.name)}${current?' · 当前':''}</b><small>${d.count===undefined?'':d.count+' 张 · '}${esc(d.updated?.replace('T',' ').slice(0,19))}</small></div><div class="draft-list-actions">${d.deleted?button('recover','恢复'):button('open','切换',current)+(d.id?button('rename','改名')+button('trash','删除',current):'')}</div></article>`;
   }).join('')||'<p class="field-note">这里还没有已删除的草稿。</p>';
   for(const b of this.$('#draft-library-list').querySelectorAll('[data-draft-action]'))b.onclick=()=>this.runManager(()=>this.rowAction(b.dataset.draftAction,b.dataset.draftId));this.managerControls();
  }
  async submitName(){
   const title=this.$('#draft-name-input').value.trim();if(!title||title.length>80)throw Error('请输入1至80个字符的名称');
   if(this.renameTarget){
    const target=this.entries.find(d=>d.id===this.renameTarget.id);
    if(!target||target.deleted)throw Error('草稿已不在当前列表，请取消改名，刷新并在“已删除”中核对');
    if(target.id===this.id){
     await this.ensureSaved();if(this.pending)throw Error('请先关闭管理窗口，恢复已保存草稿或将本页编辑存为新草稿');
     const latest=await this.getCurrent();
     // A title-only change may advance the revision; unseen edits must keep
     // their conflict barrier. Object key order differs between JS and storage.
     if(latest.issues?.length||latest.revision!==this.revision){
      if(latest.issues?.length||!this.lastSaved||draftFingerprint(latest.draft)!==draftFingerprint(JSON.parse(this.lastSaved))){
       this.showPending(latest);throw Error('其他窗口改变了草稿内容；本页编辑保留。请关闭管理窗口后恢复最新草稿，或存为新草稿');
      }
      this.revision=latest.revision;this.setName(latest.name);
     }
    }
    const saved=await this.api('/api/drafts/rename',{id:target.id,revision:target.id===this.id?this.revision:target.revision,name:title});
    if(saved.id===this.id){this.revision=saved.revision;this.setName(saved.name);}
    this.resetName();await this.listDrafts();this.managerStatus('草稿已改名');return;
   }
   if(!this.ready||!this.options.canSave()||this.applying)throw Error('请先结束当前操作再保存新草稿');
   // Hold the draft identity through creation. A timer/visibility flush must not
   // start an old-draft write whose late reply could replace the new revision.
   this.applying=true;clearTimeout(this.timer);let saved;
   try{
    if(this.inflight)await this.inflight;
    const draft=this.options.capture();if(!draft.ids.length)throw Error('请先在照片库选择照片，再保存为新草稿');
    const key=JSON.stringify({name:title,draft});
    if(this.createAttempt?.key!==key)this.createAttempt={key,id:global.crypto.randomUUID().replaceAll('-','')};
    this.recordCreateIntent(this.createAttempt.id);
    saved=await this.api('/api/drafts/create',{id:this.createAttempt.id,name:title,draft});
    this.id=saved.id;this.revision=saved.revision;this.setName(saved.name);this.remember();this.lastSaved=JSON.stringify(draft);this.pending=null;this.error=false;this.$('#draft-recovery').hidden=true;this.createAttempt=null;
    this.status('草稿已保存 · '+saved.updated+' · 原片未改动');this.resetName();
   }finally{this.applying=false;this.observe();}
   await this.listDrafts();this.managerStatus('已存为「'+saved.name+'」，后续编辑会自动保存到此草稿');
  }
  async switchTo(id){
   if((id||null)===this.id)return;await this.ensureSaved();
   const result=await this.api(id?'/api/drafts/get':'/api/studio-draft/get',id?{id}:{});
   if(result.issues?.length)throw Error(result.issues.join('；'));
   if(!result.draft)result.draft=JSON.parse(JSON.stringify(this.emptyDraft));
   this.applying=true;
   try{await this.options.restore(result);this.id=id||null;this.revision=result.revision;this.setName(result.name||'未命名草稿');this.remember(true);this.lastSaved=JSON.stringify(this.options.capture());this.pending=null;this.error=false;this.$('#draft-recovery').hidden=true;clearTimeout(this.timer);this.status('已切换到「'+this.name+'」· 画笔需重新检查并确认');}
   finally{this.applying=false;}
  }
  async rowAction(action,id){
   if(action==='open'){await this.switchTo(id);this.dialog.close();return;}
   const row=this.entries.find(d=>d.id===id);if(!row)throw Error('草稿不在列表中，请刷新');
   if(action==='rename'){this.renameTarget={...row};this.$('#draft-name-label').textContent='修改草稿名称';this.$('#draft-name-input').value=row.name;this.$('#draft-name-submit').textContent='保存名称';this.$('#draft-name-cancel').hidden=false;return;}
   if(action==='trash'&&id===this.id)throw Error('请先切换到其他草稿，再删除此草稿');
   await this.api(action==='recover'?'/api/drafts/restore':'/api/drafts/trash',{id,revision:row.revision});await this.listDrafts();this.managerStatus(action==='recover'?'草稿已恢复，可在全部草稿中打开':'已移入“已删除”，可随时恢复；原片和成片保持不变');
  }

 }
 if(typeof module!=='undefined'&&module.exports)module.exports={DraftAutosave};else global.PhotoDockDrafts={DraftAutosave};
})(globalThis);
