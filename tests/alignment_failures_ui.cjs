const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const code=source.slice(source.indexOf('function renderJobList('),source.indexOf('function renderJobs()'));
function container(){
 const doc={activeElement:null,body:{},querySelector:()=>null};let html='',buttons=[];
 return {ownerDocument:doc,contains:()=>false,get innerHTML(){return html},set innerHTML(v){html=v;buttons=[...v.matchAll(/<button([^>]*)>/g)].map(m=>{const dataset={};for(const a of m[1].matchAll(/data-([a-z-]+)="([^"]*)"/g))dataset[a[1].replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=a[2];return {dataset,attrs:m[1],onclick:null};});},
  querySelectorAll(sel){const keys=[...sel.matchAll(/data-([a-z-]+)/g)].map(m=>m[1].replace(/-([a-z])/g,(_,c)=>c.toUpperCase()));return buttons.filter(b=>keys.some(k=>k in b.dataset));}};
}
const ids=['m','a','bad','c','bad2'];
const job={id:'j1',mode:'long',status:'error',error:'第 3 张（bad.ARW）无法与主图对齐',preview:true,can_compare:true,alignment_failures:[{index:2,id:'bad',name:'bad.ARW',reason:'x'},{index:4,id:'bad2',name:'bad2.ARW',reason:'x'}],alignment_can_exclude:true,ids};
function setup(sel){
 const ctx={esc:s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])),selected:[...sel],toasts:[],opened:null,libraryBrowser:null,state:{assets:[{id:'bad',name:'bad.ARW',kind:'raw'}]},reviewFromLibrary:true,
  jobCancellation:{observe(){},view:j=>j,isPending:()=>false,message:()=>'',request(){}},comparison:{open(){}},previewDraftNotice:()=>''};
 ctx.toast=m=>ctx.toasts.push(m);ctx.changeSelection=next=>{if(next.length===ctx.selected.length)return false;ctx.selected=next;return true;};
 ctx.reviewViewer={open:(id,rows)=>{ctx.opened={id,rows};}};
 vm.createContext(ctx);vm.runInContext(code+';this.renderJobList=renderJobList;',ctx);return ctx;
}
const name=process.argv[2];
if(name==='exclude'){
 const ctx=setup(ids),c=container();ctx.renderJobList([job],c);
 assert.match(c.innerHTML,/第 3 张 · bad\.ARW/);assert.match(c.innerHTML,/第 5 张 · bad2\.ARW/);assert.match(c.innerHTML,/排除这 2 张/);
 c.querySelectorAll('[data-exclude-failed]')[0].onclick();
 assert.deepEqual([...ctx.selected],['m','a','c']);assert.match(ctx.toasts[0],/重新计算/);
}else if(name==='review'){
 const ctx=setup(ids),c=container();ctx.renderJobList([job],c);
 c.querySelectorAll('[data-review-failed]')[1].onclick();
 assert.equal(ctx.opened.id,'bad2');assert.deepEqual([...ctx.opened.rows.map(r=>r.id)],['m','bad','bad2']);assert.equal(ctx.opened.rows[1].kind,'raw');assert.equal(ctx.reviewFromLibrary,false);
}else if(name==='changed_selection'){
 const ctx=setup(['m','a']),c=container();ctx.renderJobList([job],c);
 assert.doesNotMatch(c.innerHTML,/data-exclude-failed/);assert.match(c.innerHTML,/当前选片已变化/);
}else if(name==='not_excludable'){
 const ctx=setup(ids),c=container();ctx.renderJobList([{...job,alignment_can_exclude:false}],c);
 assert.doesNotMatch(c.innerHTML,/data-exclude-failed/);assert.match(c.innerHTML,/100% 查看/);
}else if(name==='escaped'){
 const ctx=setup(ids),c=container();ctx.renderJobList([{...job,alignment_failures:[{index:2,id:'bad',name:'<img src=x>',reason:''}]}],c);
 assert.doesNotMatch(c.innerHTML,/<img src=x>/);
}else throw Error('unknown case');
console.log('PASS '+name);
