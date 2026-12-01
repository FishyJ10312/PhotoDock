/* Whole-library browsing keeps one page and explicit selected records in memory. */
(function(global){
 'use strict';
 const emptyFilters=()=>({name:'',kind:'all',start:'',end:''});
 const decimal=value=>typeof value==='string'&&/^(0|[1-9][0-9]{0,18})$/.test(value);
 class LibraryBrowser{
  constructor(doc,api,render){
   this.doc=doc;this.api=api;this.render=render;this.$=s=>doc.querySelector(s);
   this.rows=[];this.selected=new Map();this.display=null;this.loading=false;this.visible=false;this.epoch=0;this.kind='all';this.ratingFilter='all';this.flagFilter='all';this.latestTotal=null;
   this.$('#library-filters').onsubmit=e=>{e.preventDefault();return this.load(this.draft());};
   this.$('#library-refresh').onclick=()=>this.load(this.display?.filters||this.draft());
   this.$('#library-reset').onclick=()=>{this.setDraft(emptyFilters());return this.load(emptyFilters());};
   this.$('#library-today').onclick=()=>{const d=new Date(),day=[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');this.$('#library-start').value=this.$('#library-end').value=day;return this.load(this.draft());};
   this.$('#library-prev').onclick=()=>this.navigate(-1);
   this.$('#library-next').onclick=()=>this.navigate(1);
   this.$('#library-retry').onclick=()=>{if(this.retry)return this.load(...this.retry);};
   for(const button of doc.querySelectorAll('[data-library-rating]'))if(button.dataset.libraryRating!==undefined)button.onclick=()=>{this.ratingFilter=button.dataset.libraryRating;this.kindControls();return this.load(this.draft());};
   for(const button of doc.querySelectorAll('[data-library-flag]'))button.onclick=()=>{this.flagFilter=button.dataset.libraryFlag;this.kindControls();return this.load(this.draft());};
   if(this.$('#library-label'))this.$('#library-label').onchange=()=>this.load(this.draft());
   for(const button of doc.querySelectorAll('[data-library-kind]'))button.onclick=()=>{this.kind=button.dataset.libraryKind;this.kindControls();return this.load(this.draft());};
  }
  draft(){return {name:this.$('#library-search').value.trim(),kind:this.kind,start:this.$('#library-start').value,end:this.$('#library-end').value,...(this.ratingFilter==='all'?{}:{rating_filter:this.ratingFilter}),...(this.flagFilter==='all'?{}:{flag_filter:this.flagFilter}),...(this.labelFilter()==='all'?{}:{label_filter:this.labelFilter()})};}
  labelFilter(){return this.$('#library-label')?.value||'all';}
  setDraft(f){this.$('#library-search').value=f.name;this.$('#library-start').value=f.start;this.$('#library-end').value=f.end;this.kind=f.kind;this.ratingFilter=f.rating_filter||'all';this.flagFilter=f.flag_filter||'all';if(this.$('#library-label'))this.$('#library-label').value=f.label_filter||'all';this.kindControls();}
  kindControls(){for(const b of this.doc.querySelectorAll('[data-library-flag]'))b.setAttribute('aria-pressed',String(b.dataset.libraryFlag===this.flagFilter));for(const b of this.doc.querySelectorAll('[data-library-kind]'))b.setAttribute('aria-pressed',String(b.dataset.libraryKind===this.kind));for(const b of this.doc.querySelectorAll('[data-library-rating]'))if(b.dataset.libraryRating!==undefined)b.setAttribute('aria-pressed',String(b.dataset.libraryRating===this.ratingFilter));}
  setVisible(visible){this.visible=visible;if(visible&&!this.display&&!this.loading)return this.load(this.draft());}
  capture(ids,assets){
   const records=new Map(assets.map(a=>[a.id,a]));
   this.selected=new Map(ids.filter(id=>records.has(id)||this.selected.has(id)).map(id=>[id,{...(records.get(id)||this.selected.get(id))}]));
  }
  merge(recent){return [...new Map([...this.selected.values(),...recent,...this.rows].map(a=>[a.id,a])).values()];}
  observeTotal(total){this.latestTotal=total;this.updateNotice();}
  updateNotice(){this.$('#library-updates').hidden=!this.display||this.latestTotal===null||this.latestTotal===this.display.library_total;}
  controls(){
   const d=this.display;
   this.$('#library-prev').disabled=this.loading||!d||d.index===0;
   this.$('#library-next').disabled=this.loading||!d||!d.next;
   this.$('#library-refresh').disabled=this.loading;
   this.$('#library-retry').disabled=this.loading;
   this.$('#library-grid').setAttribute('aria-busy',String(this.loading));
   this.$('#library-page').textContent=d?'第 '+(d.index+1)+' / '+Math.max(1,Math.ceil(d.total/60))+' 页 · '+d.total+' 个文件 · 每页 60 个':'尚未载入';
   if(d){const f=d.filters,k={all:'全部类型',image:'照片',raw:'RAW',video:'视频'}[f.kind];this.$('#library-applied').textContent=[k,f.name?'文件名含「'+f.name+'」':'全部文件名',f.start||f.end?(f.start||'最早')+' 至 '+(f.end||'最新'):'全部拍摄日期',f.rating_filter?(f.rating_filter==='unrated'?'未评级':f.rating_filter+'星及以上'):'全部星级',...(f.flag_filter?[{pick:'已选中',reject:'已拒绝',unflagged:'无旗标'}[f.flag_filter]]:[]),...(f.label_filter?[f.label_filter==='none'?'无色标':{red:'红',yellow:'黄',green:'绿',blue:'蓝',purple:'紫'}[f.label_filter]+'色标']:[])].join(' · ');}
   this.updateNotice();this.render();
  }
  navigate(delta){
   if(this.loading||!this.display)return;
   const d=this.display,index=d.index+delta;
   if(index<0||delta===1&&!d.next)return;
   const cursors=d.cursors.slice(0,index+1);if(delta===1)cursors[index]=d.next;
   return this.load(d.filters,index,cursors,d.upper);
  }
  async load(filters,index=0,cursors=[null],upper=null){
   const epoch=++this.epoch;filters={...filters};this.loading=true;this.retry=[filters,index,[...cursors],upper];
   this.$('#library-status').textContent='正在读取照片库…';this.$('#library-status').classList.remove('imports-error');this.$('#library-retry').hidden=true;this.controls();
   try{
    const result=await this.api('/api/library',{...filters,...(upper===null?{}:{upper}),...(cursors[index]?{before:cursors[index],...(this.display?.notesRevision?{notes_revision:this.display.notesRevision}:{})}:{})});
    if(epoch!==this.epoch)return;
    if(!result||!decimal(result.upper)||(upper!==null&&result.upper!==upper)||result.page_size!==60||!Number.isSafeInteger(result.total)||result.total<0||!Number.isSafeInteger(result.library_total)||result.library_total<result.total||!Array.isArray(result.assets)||result.assets.length>60||new Set(result.assets.map(a=>a?.id)).size!==result.assets.length||result.assets.some(a=>!a||typeof a.id!=='string'||typeof a.name!=='string'||!['image','raw','video'].includes(a.kind))||!Object.keys(filters).every(k=>result.filters?.[k]===filters[k])||result.next_cursor!==null&&(!decimal(result.next_cursor)||result.next_cursor==='0'||result.assets.length!==60))throw Error('列表响应不完整，请重试');
    if(result.reset){index=0;cursors=[null];}
    this.rows=result.assets;this.display={filters,index,cursors:[...cursors],upper:result.upper,next:result.next_cursor,total:result.total,library_total:result.library_total,notesRevision:result.notes_revision};
    this.latestTotal=result.library_total;
    this.$('#library-status').textContent=result.reset?'评级已改变，已回到筛选结果第一页，避免翻页遗漏。':result.total?('按入库先后倒序（最新入库在前），每页 60 个；不按拍摄日期或文件夹分页。'):'没有符合条件的文件，试试清除筛选。';
   }catch(error){
    if(epoch!==this.epoch)return;
    this.$('#library-status').textContent=(this.display?'未能更新，仍显示上次结果。':'未能读取照片库。')+' '+(error?.message||'请重试');
    this.$('#library-status').classList.add('imports-error');this.$('#library-retry').hidden=false;
   }finally{
    if(epoch===this.epoch){this.loading=false;this.controls();}
   }
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={LibraryBrowser};else global.PhotoDockLibrary={LibraryBrowser};
})(globalThis);
