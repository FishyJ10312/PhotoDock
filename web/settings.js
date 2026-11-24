/* Storage controls use draft paths until the user explicitly saves. */
(function(global){
 'use strict';
 const escape = s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 function changes(config,draft,revalidate=[]){
  const result={};
  for(const key of ['library','nas','archive_layout']){
   const old=key==='archive_layout'?(config[key]||'date'):config[key];
   if(draft[key]!==old || revalidate.includes(key))result[key]=draft[key];
  }
  return result;
 }
 let nativePending=false;
 async function chooseFolder(api,target,path,button){
  if(nativePending)throw Error('请先完成已打开的文件夹选择');
  nativePending=true;
  const id=global.crypto.randomUUID().replaceAll('-',''),doc=global.document,activity=doc.querySelector('#native-folder-activity'),cancel=doc.querySelector('#native-folder-cancel');
  const before=button?.disabled;let started=false,cancelled=false;
  if(button)button.disabled=true;
  const stop=()=>{cancelled=true;if(started)api('/api/folders/pick/cancel',{id}).catch(()=>{});};
  cancel.onclick=stop;doc.addEventListener('photodock:viewchange',stop);activity.hidden=false;
  try{
   let result=await api('/api/folders/pick',{id,target,path:path||''});started=true;
   if(result.unsupported)return result;
   if(cancelled)await api('/api/folders/pick/cancel',{id});
   while(result.status==='running'){
    await new Promise(resolve=>setTimeout(resolve,250));
    result=await api('/api/folders/pick/status',{id});
   }
   if(cancelled||result.status==='cancelled')return {cancelled:true};
   if(result.status!=='done'||!result.result?.path)throw Error(result.error||'未能选择文件夹，现有位置未改变');
   return result.result;
  }finally{
   activity.hidden=true;cancel.onclick=null;doc.removeEventListener('photodock:viewchange',stop);nativePending=false;
   if(button)button.disabled=before;
   if(button?.isConnected&&!button.closest('.hidden,dialog:not([open])'))button.focus({preventScroll:true});
  }
 }
 class StorageSettings{
  constructor(doc,api,onSaved,onError){
   this.doc=doc;this.api=api;this.onSaved=onSaved;this.onError=onError;this.epoch=0;this.revalidate=new Set();
   this.$=s=>doc.querySelector(s);this.dialog=this.$('#folder-dialog');this.form=this.$('#settings-form');
   for(const b of doc.querySelectorAll('[data-pick-folder]'))b.onclick=()=>this.open(b.dataset.pickFolder,b);
   for(const i of doc.querySelectorAll('input[name="archive-choice"]'))i.onchange=()=>{if(i.checked){this.$('#archive-layout').value=i.value;this.render();}};
   this.$('#nas-remove').onclick=()=>{this.$('#nas-path').value='';this.revalidate.delete('nas');this.render();};
   this.$('#folder-cancel').onclick=()=>this.dialog.close();
   this.dialog.addEventListener('cancel',e=>{if(this.creating)e.preventDefault();});
   this.dialog.addEventListener('close',()=>{++this.epoch;this.current=null;this.returnFocus?.focus();});
   this.$('#folder-new').onclick=()=>{this.$('#folder-create-form').hidden=false;this.$('#folder-use').disabled=true;this.$('#folder-name').focus();};
   this.$('#folder-create-cancel').onclick=()=>{this.$('#folder-create-form').hidden=true;this.$('#folder-use').disabled=!this.current;this.$('#folder-new').focus();};
   this.$('#folder-create-form').onsubmit=e=>{e.preventDefault();this.create();};
   this.$('#folder-up').onclick=()=>{if(this.parent)this.browse(this.parent);};
   this.$('#folder-use').onclick=()=>{
    if(!this.current)return;
    if(this.target==='relink'){const path=this.current;this.dialog.close();this.onChoose?.(path);return;}
    this.$(this.target==='library'?'#library-path':'#nas-path').value=this.current;
    this.revalidate.add(this.target);this.render();this.dialog.close();
    this.$('#settings-feedback').textContent='位置已选好，保存后用于新收到的文件。';
   };
   this.form.onsubmit=e=>{e.preventDefault();this.save();};
  }
  load(config){
   this.config={...config};this.revalidate.clear();
   this.$('#library-path').value=config.library;this.$('#nas-path').value=config.nas;
   this.$('#archive-layout').value=config.archive_layout||'date';
   this.render();
  }
  render(){
   for(const target of ['library','nas']){
    const value=this.$('#'+target+'-path').value.trim();
    this.$('#'+target+'-folder-name').textContent=value?(value.split('/').filter(Boolean).pop()||'/'):'尚未设置';
    this.$('#'+target+'-folder-path').textContent=value||'外置硬盘或已挂载的 NAS 文件夹';
    this.$('#'+target+'-folder-path').title=value;
   }
   this.$('#nas-remove').hidden=!this.$('#nas-path').value;
   const backupStatus=this.$('#storage-backup-status');if(backupStatus)backupStatus.textContent=this.$('#nas-path').value?'已设置 · '+this.$('#nas-folder-name').textContent:'未设置';
   const grouped=this.$('#archive-layout').value==='date_media';
   for(const input of this.doc.querySelectorAll('input[name="archive-choice"]'))input.checked=input.value===(grouped?'date_media':'date');
   const now=new Date(),year=now.getFullYear(),day=year+'-'+String(now.getMonth()+1).padStart(2,'0')+'-'+String(now.getDate()).padStart(2,'0');
   this.$('#layout-preview').textContent=year+' / '+day+(grouped?' / Photos · Videos':' / 照片、RAW、视频');
   const save=this.$('#storage-save');if(save)save.disabled=!Object.keys(changes(this.config||{}, {library:this.$('#library-path').value.trim(),nas:this.$('#nas-path').value.trim(),archive_layout:this.$('#archive-layout').value},[...this.revalidate])).length;
  }
  async open(target,button,options={}){
   try{
    const picked=await chooseFolder(this.api,target,target==='relink'?options.path||'/Volumes':this.$('#'+target+'-path').value,button);
    if(!picked.unsupported){
     if(picked.cancelled)return;
     if(target==='relink'){options.onChoose?.(picked.path);return;}
     this.$('#'+target+'-path').value=picked.path;this.revalidate.add(target);this.render();
     this.$('#settings-feedback').textContent='位置已选好，点击「保存更改」后生效。';return;
    }
   }catch(error){this.onError(error);return;}
   // Portable fallback only for platforms without AppKit. On macOS a failed
   // native panel is reported, never silently replaced by another workflow.
   this.onChoose=options.onChoose;
   this.$('.folder-dialog-foot small').textContent=target==='relink'?'所选位置只用于查找原片，确认关联后才更新资料库记录。':'选择后，保存设置才会更改存储位置。';
   this.$('#folder-new').hidden=target==='relink';
   this.target=target;this.returnFocus=button;this.current=null;this.parent=null;this.creating=false;
   this.$('#folder-title').textContent=target==='relink'?'寻找移动后的原片':target==='library'?'选择原片文件夹':'选择 NAS 副本文件夹';
   this.$('#folder-favorites').replaceChildren();this.dialog.showModal();
   await this.browse(target==='relink'?options.path||'/Volumes':this.$('#'+target+'-path').value||undefined);
  }
  async browse(path){
   if(this.creating)return;
   const epoch=++this.epoch;this.current=null;this.parent=null;this.location=null;
   this.$('#folder-new').disabled=true;this.$('#folder-create-form').hidden=true;this.$('#folder-name').value='';
   this.$('#folder-use').disabled=true;this.$('#folder-up').disabled=true;
   this.$('#folder-status').textContent='正在读取文件夹…';this.$('#folder-status').classList.remove('error');
   this.$('#folder-list').innerHTML='';this.$('#folder-current').textContent=path||'正在打开…';
   try{
    const result=await this.api('/api/folders',{target:this.target,path});
    if(epoch!==this.epoch||!this.dialog.open)return;
    this.current=result.selectable?result.path:null;this.parent=result.parent;this.location=result;
    this.$('#folder-new').disabled=!result.can_create;
    this.$('#folder-current').textContent=result.path;this.$('#folder-up').disabled=!result.parent;
    this.$('#folder-use').disabled=!result.selectable;
    this.$('#folder-status').textContent=!result.selectable?result.reason:result.truncated?'文件夹较多，只显示前 300 项。':result.folders.length?'点选子文件夹进入，或使用当前位置。':'没有可见的子文件夹，可以使用当前位置。';
    this.$('#folder-list').innerHTML=result.folders.map(f=>'<button type="button" class="folder-entry" data-folder="'+escape(f.path)+'"><span aria-hidden="true">▱</span><span>'+escape(f.name)+'</span><span aria-hidden="true">›</span></button>').join('');
    this.$('#folder-favorites').innerHTML=result.favorites.map(f=>'<button type="button" class="folder-favorite" data-folder="'+escape(f.path)+'">'+escape(f.name)+'</button>').join('');
    for(const b of this.dialog.querySelectorAll('[data-folder]'))b.onclick=()=>this.browse(b.dataset.folder);
   }catch(error){
    if(epoch!==this.epoch||!this.dialog.open)return;
    this.$('#folder-status').textContent=error.message;this.$('#folder-status').classList.add('error');
    // Keep navigation available even when the starting mount is offline.
    if(!this.$('#folder-favorites').children.length){
     this.$('#folder-favorites').innerHTML='<button type="button" class="folder-favorite" data-folder="/Volumes">磁盘与 NAS</button><button type="button" class="folder-favorite" data-folder="/Users">用户文件夹</button>';
     for(const b of this.dialog.querySelectorAll('[data-folder]'))b.onclick=()=>this.browse(b.dataset.folder);
    }
   }
  }
  async create(){
   if(this.creating||!this.location?.can_create)return;
   const parent=this.location,epoch=this.epoch;
   this.creating=true;
   const controls=[...this.dialog.querySelectorAll('button,input')],previous=controls.map(e=>e.disabled);
   controls.forEach(e=>e.disabled=true);this.$('#folder-status').classList.remove('error');
   this.$('#folder-status').textContent='正在新建文件夹…';
   let created;
   try{
    created=await this.api('/api/folders/create',{target:this.target,path:parent.path,identity:parent.identity,name:this.$('#folder-name').value});
   }catch(error){
    if(epoch===this.epoch&&this.dialog.open){this.$('#folder-status').textContent=error.message;this.$('#folder-status').classList.add('error');}
   }finally{
    this.creating=false;controls.forEach((e,i)=>e.disabled=previous[i]);
   }
   if(epoch!==this.epoch||!this.dialog.open)return;
   if(created){
    await this.browse(created.path);
    if(this.current===created.path){this.$('#folder-status').textContent='文件夹已新建。点击「使用此文件夹」，再保存存储设置。';this.$('#folder-use').focus();}
   }else this.$('#folder-name').focus();
  }
  async save(){
   const draft={library:this.$('#library-path').value.trim(),nas:this.$('#nas-path').value.trim(),archive_layout:this.$('#archive-layout').value};
   const payload=changes(this.config,draft,[...this.revalidate]);
   const controls=[...this.form.elements].filter(e=>'disabled' in e),previous=controls.map(e=>e.disabled);
   controls.forEach(e=>e.disabled=true);this.$('#settings-feedback').textContent='正在保存…';
   try{
    if(Object.keys(payload).length)await this.api('/api/settings',payload);
    await this.onSaved();this.$('#settings-feedback').textContent='已保存。新收到的文件将使用此设置，已有文件保留原位置。';
   }catch(error){this.$('#settings-feedback').textContent=error.message;this.onError(error);}
   finally{controls.forEach((e,i)=>e.disabled=previous[i]);this.render();}
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={changes,StorageSettings};
 else{global.PhotoDockStorage=StorageSettings;global.PhotoDockChooseFolder=chooseFolder;}
})(globalThis);
