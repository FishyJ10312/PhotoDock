/* Library database backups: status and a manual backup in Settings. */
(function(){
 'use strict';
 const $=s=>document.querySelector(s),root=$('#database-backup');if(!root)return;
 const when=iso=>{const d=new Date(iso);return Number.isNaN(d.getTime())?'':d.toLocaleString('zh-CN',{hour12:false});};
 const reasons={daily:'每日自动',upgrade:'升级前',manual:'手动'};
 function render(status){
  const latest=status?.latest;
  $('#database-backup-summary').textContent=latest?'最近 '+when(latest.at):'尚未备份';
  const parts=[];
  if(latest)parts.push('最近一次：'+when(latest.at)+'（'+(reasons[latest.reason]||latest.reason)+'）');
  parts.push('共保留 '+(status?.count||0)+' 份，位置：'+(status?.folder||''));
  if(status?.error)parts.push(status.error);
  $('#database-backup-detail').textContent=parts.join('；');
 }
 async function load(){
  try{const r=await fetch('/api/state');if(!r.ok)throw Error('本地服务不可用');render((await r.json()).database_backup);}
  catch(error){$('#database-backup-summary').textContent='暂时无法读取';}
 }
 root.addEventListener('toggle',()=>{if(root.open)load();});
 $('#database-backup-now').onclick=async event=>{
  const button=event.currentTarget;button.disabled=true;
  try{const result=await api('/api/library/db-backup',{});toast('已备份资料库：'+result.name);await load();}
  catch(error){toast(error.message,true);}
  finally{button.disabled=false;}
 };
 load();
})();
