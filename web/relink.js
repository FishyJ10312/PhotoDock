(function(global){
 'use strict';
 const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 class Relink{
  constructor(doc,api,options={}){
   this.doc=doc;this.api=api;this.options=options;this.task=null;this.path='';this.ids=[];this.polling=false;this.epoch=0;
   const dialog=doc.createElement('dialog');dialog.id='relink-dialog';dialog.setAttribute('aria-labelledby','relink-title');dialog.innerHTML=`<div class="relink-heading"><div><span class="relink-kicker">文件管理</span><h2 id="relink-title">重新关联原片</h2><p>找到移动后的文件，让照片、星级和暗房草稿重新连起来。</p></div><button type="button" id="relink-close" class="button secondary" aria-label="关闭关联窗口">关闭</button></div>
    <div class="relink-setup"><fieldset id="relink-scope"><legend>检查哪些记录</legend><label><input type="radio" name="relink-scope" value="missing" checked>全库丢失记录</label><label><input type="radio" name="relink-scope" value="selected">当前选中记录 <span id="relink-selection-count"></span></label></fieldset><div class="relink-location"><div><b>移动后的文件夹</b><span id="relink-path">尚未选择位置</span></div><button type="button" id="relink-pick" class="button secondary">选择文件夹</button></div><p class="field-note">只读检查文件大小与完整 SHA-256。改名也能识别；多个相同副本由你选择。启动检查后，本次范围固定。</p><button type="button" id="relink-scan" class="button primary" disabled>检查原片位置</button></div>
    <div class="relink-progress" aria-live="polite"><b id="relink-state">先选择原片的新位置</b><span id="relink-progress-note"></span><progress id="relink-progress" hidden aria-label="原片关联检查"></progress><button type="button" id="relink-cancel" class="text-btn" hidden>取消检查</button></div>
    <div id="relink-results" class="relink-results" hidden><div id="relink-totals" class="relink-totals"></div><div class="relink-table-scroll"><table><thead><tr><th>原片记录</th><th>检查结果</th><th>关联到</th></tr></thead><tbody id="relink-rows"></tbody></table></div></div>
    <div class="relink-foot"><p id="relink-feedback" role="status">确认后仅更新资料库的位置记录，资产编号、星级、草稿及副本记录保留。</p><button type="button" id="relink-apply" class="button primary" disabled>确认关联所选文件</button></div>`;
   doc.body.append(dialog);this.dialog=dialog;this.$=s=>dialog.querySelector(s);
   this.$('#relink-close').onclick=()=>dialog.close();dialog.addEventListener('close',()=>this.opener?.focus?.());
   this.$('#relink-pick').onclick=e=>options.pick(e.currentTarget,path=>{this.path=path;this.$('#relink-path').textContent=path;this.$('#relink-scan').disabled=false;});
   this.$('#relink-scan').onclick=()=>this.scan();this.$('#relink-cancel').onclick=()=>this.cancel();this.$('#relink-apply').onclick=()=>this.apply();
   this.$('#relink-rows').addEventListener('change',()=>this.canApply());
  }
  open(ids,opener){
   this.opener=opener;
   if(!this.task||['done','error','cancelled'].includes(this.task.status)){this.ids=[...(ids||this.options.selectedIds?.()||[])];this.$('[value="selected"]').disabled=!this.ids.length;this.$('[value="selected"]').checked=!!ids?.length;this.$('[value="missing"]').checked=!ids?.length;this.$('#relink-selection-count').textContent=this.ids.length?'('+this.ids.length+' 个)':'';}
   if(!this.dialog.open)this.dialog.showModal();if(this.task)this.render(this.task);
  }
  failure(error){if(this.task&&/过期|已重启/.test(error.message)){this.task={...this.task,status:'expired',error:error.message};this.render(this.task);}this.$('#relink-feedback').textContent=error.message;}
  async scan(){
   this.$('#relink-scan').disabled=true;this.$('#relink-apply').disabled=true;this.$('#relink-state').textContent='正在建立新的检查任务…';
   try{
    if(this.task?.status==='ready'){try{await this.api('/api/assets/relink/cancel',{id:this.task.id});}catch(error){if(!/过期|已重启/.test(error.message))throw error;}}
    this.$('#relink-scan').disabled=true;this.$('#relink-feedback').textContent='正在建立固定范围的检查任务…';
    const scope=this.$('[name="relink-scope"]:checked').value;
    this.task=await this.api('/api/assets/relink/scan',{path:this.path,scope,ids:[...this.ids]});this.render(this.task);this.poll();
   }catch(e){this.failure(e);this.$('#relink-scan').disabled=!this.path;}
  }
  async poll(){
   if(this.polling)return;this.polling=true;
   try{
    while(this.task&&['scanning','applying','cancelling','finishing'].includes(this.task.status)){
     await new Promise(resolve=>setTimeout(resolve,400));
     this.task=await this.api('/api/assets/relink/status',{id:this.task.id});this.render(this.task);
    }
   }catch(e){this.failure(e);this.$('#relink-cancel').hidden=true;}
   finally{this.polling=false;}
  }
  async cancel(){try{this.task=await this.api('/api/assets/relink/cancel',{id:this.task.id});this.render(this.task);this.poll();}catch(e){this.failure(e);}}
  choices(){const result={};for(const row of this.$('#relink-rows').querySelectorAll('[data-relink-asset]')){const control=row.querySelector('select,input[type="checkbox"]');if(control?.tagName==='SELECT'&&control.value)result[row.dataset.relinkAsset]=control.value;else if(control?.checked)result[row.dataset.relinkAsset]=control.value;}return result;}
  canApply(){const n=Object.keys(this.choices()).length;this.$('#relink-apply').disabled=this.task?.status!=='ready'||!n;this.$('#relink-apply').textContent=n?'确认关联 '+n+' 个文件':'确认关联所选文件';}
  async apply(){
   try{this.task=await this.api('/api/assets/relink/apply',{id:this.task.id,choices:this.choices()});this.render(this.task);await this.poll();if(this.task.status==='done')await this.options.onApplied?.();}
   catch(e){this.failure(e);}
  }
  render(t){
   const busy=['scanning','applying','cancelling','finishing'].includes(t.status),labels={scanning:'正在只读扫描',ready:'检查完成，请确认匹配',applying:'正在重新核验并关联',finishing:'位置已更新，正在生成缩略图',done:'原片已重新关联',cancelled:'已取消，位置记录保留',cancelling:'正在取消检查',error:'检查未完成',expired:'检查已过期，请重新扫描'};
   this.$('#relink-state').textContent=labels[t.status]||t.status;this.$('#relink-progress-note').textContent='已检查 '+t.files+' 个文件 · 完整读取 '+(t.hashed_bytes/1048576).toFixed(1)+' MB';this.$('#relink-progress').hidden=!busy;
   this.$('#relink-cancel').hidden=!['scanning','applying'].includes(t.status);this.$('#relink-cancel').textContent=t.status==='applying'?'取消本次关联':'取消检查';
   this.$('#relink-scope').disabled=busy||t.status==='ready';this.$('#relink-pick').disabled=busy;this.$('#relink-scan').disabled=busy||!this.path;
   const signature=JSON.stringify([t.present_count,t.results]);
   if(signature!==this.signature){
    this.signature=signature;this.$('#relink-results').hidden=!t.results.length&&!t.present_count;
    const n=s=>t.results.filter(r=>r.status===s).length;this.$('#relink-totals').textContent=n('unique')+' 唯一匹配 · '+n('multiple')+' 多个匹配 · '+n('missing')+' 未找到 · '+(t.present_count??n('present'))+' 原位置可用';
    this.$('#relink-rows').innerHTML=t.results.filter(r=>r.status!=='present').map(r=>'<tr data-relink-asset="'+esc(r.id)+'"><td><b>'+esc(r.name)+'</b><small>'+esc(r.old_path)+'</small></td><td>'+esc({unique:'唯一匹配',multiple:'请选择副本',missing:'未找到',present:'原位置可用'}[r.status])+'</td><td>'+(r.status==='unique'?'<label class="relink-match"><input type="checkbox" value="'+esc(r.candidates[0].id)+'" checked><span>'+esc(r.candidates[0].path)+'</span></label>':r.status==='multiple'?'<select aria-label="为 '+esc(r.name)+' 选择关联文件"><option value="">暂不关联</option>'+r.candidates.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.path.split('/').at(-1)+' · '+c.path.split('/').slice(-3,-1).join('/'))+'</option>').join('')+'</select>':r.status==='missing'?'请选择其他文件夹重新检查':'保持现有位置')+'</td></tr>').join('');
   }
   for(const control of this.$('#relink-rows').querySelectorAll('input,select'))control.disabled=t.status!=='ready';
   this.$('#relink-feedback').textContent=t.error|| (t.status==='done'?'已更新 '+t.updated+' 个位置记录。原片、星级和草稿保留。'+(t.warnings.join('；')):'确认后重新核验全部所选文件；任一文件或原记录发生变化时，整批停止。');this.canApply();
  }
 }
 global.PhotoDockRelink=Relink;
})(globalThis);
