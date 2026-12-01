/* Explicit file inspection never changes studio selection or reads media bytes. */
(function(global){
 'use strict';
 class AssetDetails{
  constructor(doc,api){
   this.doc=doc;this.api=api;this.$=s=>doc.querySelector(s);this.dialog=this.$('#asset-detail-dialog');
   this.epoch=0;this.asset=null;this.opener=null;this.revealing=false;
   this.$('#asset-detail-close').onclick=()=>this.dialog.close();
   this.$('#asset-detail-retry').onclick=()=>this.open(this.id,this.opener);
   this.$('#asset-detail-reveal').onclick=()=>this.reveal();
   this.$('#asset-detail-copy').onclick=()=>this.copyPath();
   this.dialog.addEventListener('close',()=>{
    ++this.epoch;this.asset=null;
    const candidates=[...doc.querySelectorAll('[data-asset-info]')];
    const opener=this.opener?.isConnected?this.opener:candidates.find(b=>b.dataset.assetInfo===this.id&&b.getClientRects().length);
    if(opener&&!opener.disabled&&opener.getClientRects().length)opener.focus({preventScroll:true});
   });
  }
  status(message,error=false){this.$('#asset-detail-status').textContent=message;this.$('#asset-detail-status').classList.toggle('imports-error',error);}
  async open(id,opener){
   const epoch=++this.epoch;this.id=id;this.opener=opener;this.asset=null;this.revealing=false;
   this.$('#asset-detail-title').textContent='文件详情';this.$('#asset-detail-content').hidden=true;
   this.$('#asset-detail-retry').hidden=true;this.$('#asset-detail-reveal').disabled=true;this.$('#asset-detail-copy').disabled=true;
   const image=this.$('#asset-detail-image');image.onload=image.onerror=null;image.hidden=true;image.removeAttribute('src');
   this.$('#asset-detail-placeholder').hidden=false;this.$('#asset-detail-placeholder').textContent='文件';
   this.status('正在读取归档记录…');if(!this.dialog.open)this.dialog.showModal();
   try{
    const result=await this.api('/api/assets/details',{id});if(epoch!==this.epoch||!this.dialog.open)return;
    const a=result?.asset;
    if(!a||a.id!==id||result.metadata_basis!=='archive_record'||typeof result.can_reveal!=='boolean'||
       !['name','path','kind','sha','created'].every(k=>typeof a[k]==='string')||!['image','raw','video'].includes(a.kind)||!Number.isSafeInteger(a.bytes)||a.bytes<0)throw Error('文件记录不完整，请重试');
    this.asset=a;this.$('#asset-detail-title').textContent=a.name;
    const kind={image:'照片',raw:'RAW 原片',video:'视频'}[a.kind];
    this.$('#asset-detail-kind').textContent=kind;
    this.$('#asset-detail-size').textContent=(a.bytes>=1024**3?(a.bytes/1024**3).toFixed(2)+' GB':(a.bytes/1024**2).toFixed(2)+' MB')+' · '+a.bytes.toLocaleString()+' 字节';
    this.$('#asset-detail-captured').textContent=a.captured?String(a.captured).replace('T',' '):'未记录拍摄日期';
    const c=a.camera&&typeof a.camera==='object'?a.camera:{};
    const body=[c.make,c.model].filter(Boolean).join(' '),lens=c.lens||'';
    const exposure=[c.focal_length&&(c.focal_length+(c.focal_length_35mm&&c.focal_length_35mm!==c.focal_length?'（等效 '+c.focal_length_35mm+'）':'')),c.aperture,c.exposure,c.iso&&('ISO '+c.iso)].filter(Boolean).join(' · ');
    const cameraRow=this.$('#asset-detail-camera-row'),exposureRow=this.$('#asset-detail-exposure-row');
    if(cameraRow){cameraRow.hidden=!(body||lens);this.$('#asset-detail-camera').textContent=[body,lens].filter(Boolean).join(' · ');}
    if(exposureRow){exposureRow.hidden=!exposure;this.$('#asset-detail-exposure').textContent=exposure;}
    this.$('#asset-detail-created').textContent=a.created.replace('T',' ');
    this.$('#asset-detail-backup').textContent=({done:'原片副本已校验（归档记录）',pending:'原片待复制',error:'原片副本待重试',disabled:'未启用副本'})[a.backup]||'未记录原片副本状态';
    const xmp=result.xmp_backup||{},xs=xmp.status||'pending';
    this.$('#asset-detail-xmp-row').hidden=a.kind!=='raw'||xs==='unsupported';
    const xmpLabel=({done:'相邻 XMP 与历史版本已校验',versioned:'最新 XMP 已另存 · 相邻版本不同',absent:'上次核对未发现本机 XMP',error:'XMP 副本需重试',pending:'XMP 待核对',disabled:'未启用 NAS'})[xs]||'XMP 状态未记录';
    this.$('#asset-detail-xmp').textContent=xmpLabel+(xmp.checked_label?' · '+xmp.checked_label:'')+(xmp.message?' · '+xmp.message:'');
    this.$('#asset-detail-xmp-paths').hidden=!xmp.snapshot_path;
    this.$('#asset-detail-xmp-paths').open=false;
    this.$('#asset-detail-xmp-adjacent').textContent=xmp.adjacent_path||'';
    this.$('#asset-detail-xmp-history').textContent=xmp.snapshot_path||'';
    this.$('#asset-detail-path').value=a.path;this.$('#asset-detail-sha').textContent=a.sha;
    this.$('#asset-detail-placeholder').textContent=kind+' · 暂无缩略图';
    if(a.preview){
     image.onload=()=>{if(epoch===this.epoch&&this.dialog.open){image.hidden=false;this.$('#asset-detail-placeholder').hidden=true;}};
     image.onerror=()=>{if(epoch===this.epoch){image.hidden=true;this.$('#asset-detail-placeholder').hidden=false;}};
     image.src='/preview/'+encodeURIComponent(id);
    }
    this.$('#asset-detail-content').hidden=false;this.$('#asset-detail-copy').disabled=false;
    this.$('#asset-detail-reveal').disabled=!result.can_reveal;
    this.status(result.can_reveal?'这里显示上次归档与核对记录，不代表磁盘当前在线。':'这里显示归档记录。此系统可复制路径，Finder 定位仅支持 macOS。');
   }catch(error){if(epoch===this.epoch&&this.dialog.open){this.status(error?.message||'无法读取文件记录',true);this.$('#asset-detail-retry').hidden=false;}}
  }
  async reveal(){
   if(!this.asset||this.revealing||this.$('#asset-detail-reveal').disabled)return;
   const epoch=this.epoch,id=this.asset.id;this.revealing=true;this.$('#asset-detail-reveal').disabled=true;this.status('正在检查位置并请求 Finder 显示…');
   try{
    const result=await this.api('/api/assets/reveal',{id});
    if(epoch===this.epoch&&this.dialog.open){if(result?.requested!==true)throw Error('定位结果未确认，请重试');this.status('已请求 Finder 显示原片位置；未重新校验文件内容。');}
   }catch(error){if(epoch===this.epoch&&this.dialog.open)this.status(error?.message||'定位未完成，请重试',true);}
   finally{if(epoch===this.epoch){this.revealing=false;this.$('#asset-detail-reveal').disabled=false;}}
  }
  async copyPath(){
   if(!this.asset)return;const epoch=this.epoch,path=this.asset.path;
   try{await global.navigator.clipboard.writeText(path);if(epoch===this.epoch&&this.dialog.open)this.status('原片路径已复制');}
   catch(error){if(epoch===this.epoch&&this.dialog.open){this.$('#asset-detail-path').focus();this.$('#asset-detail-path').select();this.status('已选中路径，请按 ⌘C（或 Ctrl+C）复制。');}}
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={AssetDetails};else global.PhotoDockAssetDetails={AssetDetails};
})(globalThis);
