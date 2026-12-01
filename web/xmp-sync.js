/* Explicit exports own their snapshot; closing a window never starts another batch. */
(function(global){
 'use strict';
 const ACTIVE=['checking','syncing','cancelling'];
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 class XmpSync{
  constructor(doc,api){
   this.doc=doc;this.api=api;this.$=s=>doc.querySelector(s);this.root=this.$('#xmp-dialog');this.task=null;this.items=[];this.pending=false;this.timer=null;this.epoch=0;
   this.$('#xmp-close').onclick=()=>this.root.close();
   this.$('#xmp-apply').onclick=()=>this.act('apply');this.$('#xmp-cancel').onclick=()=>this.act('cancel');
   this.$('#xmp-refresh').onclick=()=>this.refresh();this.$('#xmp-recheck').onclick=()=>this.check();
   this.root.addEventListener('close',()=>{clearTimeout(this.timer);this.timer=null;});
  }
  message(text,error=false){this.$('#xmp-status').textContent=text;this.$('#xmp-status').classList.toggle('imports-error',error);}
  async open(assets){
   if(this.pending){if(!this.root.open)this.root.showModal();return;}
   if(this.task&&ACTIVE.includes(this.task.status)){if(!this.root.open)this.root.showModal();await this.refresh();this.message('已有批次正在处理，仍显示该批次；没有加入新选片。');return;}
   this.items=assets.map(a=>({id:a.id,revision:a.rating_revision||0}));
   if(!this.root.open)this.root.showModal();
   if(!this.items.length){this.message('请先批选 RAW，或打开一张照片后同步。',true);return;}
   return this.check();
  }
  async history(){
   if(!this.root.open)this.root.showModal();
   if(this.pending)return;
   if(this.task)return this.refresh();
   this.items=[];this.pending=true;this.paint();this.message('正在读取最近一次同步记录…');
   try{this.task=(await this.api('/api/xmp-sync/latest',{})).task;this.message(this.task?'已读取最近一次任务；不会自动重复写入。':'还没有同步记录。');}
   catch(e){this.message(e.message||'读取记录失败',true);}
   finally{this.pending=false;this.paint();this.poll();}
  }
  async check(){
   if(this.pending||!this.items.length||this.task&&ACTIVE.includes(this.task.status))return;
   const epoch=++this.epoch;this.pending=true;this.task=null;this.paint();this.message('正在检查 RAW 和已有 XMP，尚未写入旁车…');
   try{const task=await this.api('/api/xmp-sync/plan',{items:this.items.map(a=>({...a}))});if(epoch===this.epoch)this.task=task;}
   catch(e){this.message((e.message||'检查未完成')+'；如请求结果未确认，可从同步记录找回原任务。',true);}
   finally{if(epoch===this.epoch){this.pending=false;this.paint();this.poll();}}
  }
  async refresh(){
   if(this.pending)return;
   if(!this.task)return this.history();
   this.pending=true;
   try{this.task=await this.api('/api/xmp-sync/status',{id:this.task.id});this.paint();}
   catch(e){this.message((e.message||'状态读取失败')+'；可刷新查看原任务，不会重新提交。',true);}
   finally{this.pending=false;this.buttons();this.poll();}
  }
  async act(action){
   if(this.pending||!this.task)return;
   if(action==='apply'&&(this.task.status!=='ready'||!this.task.syncable))return;
   this.pending=true;this.buttons();
   try{this.task=await this.api('/api/xmp-sync/'+action,{id:this.task.id});this.paint();}
   catch(e){this.message((e.message||'请求结果未确认')+'；请刷新原任务状态后重试。',true);}
   finally{this.pending=false;this.buttons();this.poll();}
  }
  buttons(){
   const t=this.task,active=t&&ACTIVE.includes(t.status);
   this.$('#xmp-apply').disabled=this.pending||!t||t.status!=='ready'||!t.syncable;
   this.$('#xmp-cancel').hidden=!active&&t?.status!=='ready';this.$('#xmp-cancel').disabled=this.pending||t?.status==='cancelling';
   this.$('#xmp-refresh').disabled=this.pending;
   this.$('#xmp-recheck').hidden=!this.items.length;this.$('#xmp-recheck').disabled=this.pending||!!active;
  }
  paint(){
   this.buttons();const t=this.task,progress=this.$('#xmp-progress');
   progress.hidden=!t;this.$('#xmp-summary').textContent=t?`${t.total} 个已选文件 · 可同步 ${t.syncable} · 已完成 ${t.completed} · 跳过 ${t.skipped} · 失败 ${t.failed}`+(t.items.some(a=>a.rating===0&&['create','update','unchanged'].includes(a.action))?' · 未评级文件将写入 0，清除 XMP 已有星级':''):'仅写入你明确选择的 RAW 旁车，不改变暗房选片。';
   if(!t){this.$('#xmp-items').replaceChildren();return;}
   progress.max=Math.max(1,t.total);progress.value=t.status==='checking'?t.checked:t.status==='ready'?t.total:t.completed+t.failed+t.skipped;
   const actions={pending:'等待检查',create:'新建 XMP',update:'保留调色，更新星级',unchanged:'星级相同',skipped:'不支持',error:'检查失败'};
   const statuses={planned:'待确认',synced:'已写入',unchanged:'未重复写入',skipped:'已跳过',error:'未完成',pending:'等待'};
   this.$('#xmp-items').innerHTML=t.items.map(a=>`<li class="xmp-item"><div><b>${esc(a.name)}</b><span>${a.rating?esc(a.rating)+' ★':'未评级 → 写入 0'}</span></div><small>${esc(statuses[a.status]||a.status)} · ${esc(actions[a.action]||a.action)}</small>${a.target?'<code>'+esc(a.target)+'</code>':''}${a.message?'<p>'+esc(a.message)+'</p>':''}${a.backup?'<details><summary>原始 XMP 备份位置</summary><code>'+esc(a.backup)+'</code></details>':''}</li>`).join('');
   if(t.status==='ready')this.message(t.syncable?'检查完成。确认文件和星级后开始同步；已有 XMP 的其他字段保持不变。':'本批没有可同步的 RAW，请查看逐项原因或重新检查。',!t.syncable);
   else if(t.status==='checking')this.message(`正在只读检查 ${t.checked} / ${t.total}…`);
   else if(t.status==='syncing')this.message('正在写入 XMP。可关闭窗口，稍后从「XMP 同步记录」查看。');
   else this.message(t.message||'任务已结束。',t.failed>0||t.status==='error'||t.status==='interrupted');
  }
  poll(){clearTimeout(this.timer);this.timer=null;if(this.root.open&&this.task&&ACTIVE.includes(this.task.status))this.timer=setTimeout(()=>this.refresh(),700);}
 }
 const out={XmpSync};if(typeof module!=='undefined'&&module.exports)module.exports=out;else global.PhotoDockXmp=out;
})(globalThis);
