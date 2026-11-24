/* Basecoat select bridge. Native fields remain the authoritative form API. */
(function(global){
 'use strict';
 const bridges=new WeakMap(),all=new Set();let active=null,serial=0;
 const value=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value');
 const index=Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'selectedIndex');
 const hasPopover=typeof HTMLElement.prototype.showPopover==='function';
 function closeAll(focus=false){if(active)active.root.close(focus);}
 function enhance(native){
  if(bridges.has(native)||native.multiple||native.size>1)return;
  const originalLabels=[...(native.labels||[])],originalFor=originalLabels.map(l=>l.getAttribute('for')),originalTab=native.getAttribute('tabindex');
  const fieldName=native.getAttribute('aria-label')||originalLabels.map(el=>{const copy=el.cloneNode(true);copy.querySelectorAll('select,input,output,button,.pd-select').forEach(n=>n.remove());return copy.textContent.trim().replace(/\s+/g,' ');}).join(' ')||native.id||'选择';
  const root=document.createElement('div');root.className='select pd-select';root.dataset.nativeId=native.id;
  const trigger=document.createElement('button');trigger.type='button';trigger.id=(native.id||'pd-select-'+(++serial))+'-trigger';trigger.setAttribute('aria-haspopup','listbox');trigger.setAttribute('aria-expanded','false');
  const label=document.createElement('span'),icon=document.createElementNS('http://www.w3.org/2000/svg','svg');icon.setAttribute('aria-hidden','true');icon.setAttribute('viewBox','0 0 24 24');
  const use=document.createElementNS('http://www.w3.org/2000/svg','use');use.setAttribute('href','/ui-icons.svg#chevron-down');icon.append(use);trigger.append(label,icon);
  const menu=document.createElement('div');menu.className='pd-select-menu';menu.dataset.popover='';menu.setAttribute('aria-hidden','true');if(hasPopover)menu.setAttribute('popover','auto');
  const list=document.createElement('div');list.setAttribute('role','listbox');list.id=trigger.id+'-options';list.setAttribute('aria-labelledby',trigger.id);trigger.setAttribute('aria-controls',list.id);menu.append(list);
  const input=document.createElement('input');input.type='hidden';root.append(trigger,menu,input);native.before(root);native.classList.add('pd-native-select');native.tabIndex=-1;
  const labels=originalLabels;
  for(const el of labels){if(!el.id)el.id=trigger.id+'-label';el.htmlFor=trigger.id;}
  trigger.setAttribute('aria-label',fieldName);
  const b={native,root,trigger,menu,list,input,label,originalLabels,originalFor,originalTab,signature:''};bridges.set(native,b);all.add(b);
  function sync(){
   const signature=JSON.stringify([...native.options].map(o=>[o.value,o.text,o.disabled||o.parentElement?.disabled]));
   if(signature!==b.signature){
    b.signature=signature;const frag=document.createDocumentFragment();
    [...native.options].forEach((o,i)=>{const item=document.createElement('div');item.setAttribute('role','option');item.id=trigger.id+'-option-'+i;item.dataset.value=o.value;item.dataset.label=o.text;item.textContent=o.text;item.setAttribute('aria-disabled',String(!!(o.disabled||o.parentElement?.disabled)));frag.append(item);});list.replaceChildren(frag);
   }
   input.value=value.get.call(native);root.refresh?.();
   label.textContent=native.selectedOptions[0]?.text||'请选择';trigger.setAttribute('aria-label',fieldName+'：'+label.textContent);trigger.disabled=native.matches(':disabled');trigger.title=native.title||native.selectedOptions[0]?.title||label.textContent;root.classList.toggle('pd-disabled',trigger.disabled);
   if(trigger.disabled&&active===b)root.close(false);else if(active===b)position(b);
  }
  b.sync=sync;sync();global.basecoat.init('select');
  const open=root.open,close=root.close;
  root.open=()=>{sync();if(trigger.disabled||!root.isConnected)return;closeAll(false);active=b;trigger.focus({preventScroll:true});open();if(hasPopover&&!menu.matches(':popover-open'))menu.showPopover();else menu.classList.add('pd-fallback-open');position(b);};
  root.close=(focus=true)=>{close(focus);if(hasPopover&&menu.matches(':popover-open'))menu.hidePopover();menu.classList.remove('pd-fallback-open');if(active===b)active=null;};
  if(hasPopover)menu.addEventListener('toggle',()=>{if(!menu.matches(':popover-open')&&trigger.getAttribute('aria-expanded')==='true')root.close(false);});
  // Options use aria-activedescendant on the trigger. In a native modal a
  // non-focusable option otherwise focuses the dialog on mousedown, so the
  // focus-leave listener hides it before click can commit the native value.
  // Keep this on mousedown, not touch/pointerdown: touch scrolling must work.
  menu.addEventListener('mousedown',e=>{if(e.button===0&&e.target.closest('[role="option"]'))e.preventDefault();});
  menu.addEventListener('click',e=>e.preventDefault());
  root.addEventListener('change',e=>{e.stopPropagation();const before=value.get.call(native);value.set.call(native,input.value);sync();if(before!==value.get.call(native))native.dispatchEvent(new Event('change',{bubbles:true}));});
  native.addEventListener('change',sync);
  Object.defineProperty(native,'value',{configurable:true,get(){return value.get.call(this);},set(v){value.set.call(this,v);sync();}});
  Object.defineProperty(native,'selectedIndex',{configurable:true,get(){return index.get.call(this);},set(v){index.set.call(this,v);sync();}});
  b.observer=new MutationObserver(sync);b.observer.observe(native,{attributes:true,subtree:true,childList:true,characterData:true});
  // Space opens without scrolling. The vendor handles arrows, Home/End and Enter.
  trigger.addEventListener('keydown',e=>{if(e.key===' '){e.preventDefault();root.togglePopover();}});
  sync();
 }
 function position(b){
  const r=b.trigger.getBoundingClientRect(),v=global.visualViewport,w=v?.width||innerWidth,h=v?.height||innerHeight;
  const width=Math.min(Math.max(r.width,188),w-24),below=h-r.bottom-12,above=r.top-12;
  const height=Math.min(292,Math.max(below,above),b.list.scrollHeight+8);
  const y=below>=height||below>=above?r.bottom+4:r.top-height-4;
  Object.assign(b.menu.style,{position:'fixed',inset:'auto',left:Math.max(12,Math.min(r.left,w-width-12))+'px',top:Math.max(8,y)+'px',width:width+'px',maxHeight:Math.max(40,height)+'px',margin:'0'});
 }
 function init(){
  document.querySelectorAll('select').forEach(enhance);
  new MutationObserver(records=>{for(const r of records)for(const n of r.addedNodes)if(n.nodeType===1){if(n.matches('select'))enhance(n);n.querySelectorAll('select').forEach(enhance);}for(const r of records)for(const n of r.removedNodes)if(n.nodeType===1){const removed=[...(n.matches('select')?[n]:[]),...n.querySelectorAll('select')];for(const native of removed){const b=bridges.get(native);if(b&&!native.isConnected){if(active===b)closeAll(false);b.observer.disconnect();all.delete(b);bridges.delete(native);b.root._destroy?.();b.root.remove();delete native.value;delete native.selectedIndex;native.classList.remove('pd-native-select');if(b.originalTab===null)native.removeAttribute('tabindex');else native.setAttribute('tabindex',b.originalTab);b.originalLabels.forEach((l,i)=>{if(b.originalFor[i]===null)l.removeAttribute('for');else l.setAttribute('for',b.originalFor[i]);});}}}if(active&&(!active.root.isConnected||active.root.closest('.hidden,[hidden]')))closeAll(false);}).observe(document.body,{childList:true,subtree:true});
  document.addEventListener('keydown',e=>{if(!active)return;if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();closeAll(true);}else if(e.key==='Tab')closeAll(false);},true);
  document.addEventListener('click',e=>{if(e.target.closest('[data-view],[data-go]'))closeAll(false);},true);
  document.addEventListener('close',()=>closeAll(false),true);
  document.addEventListener('cancel',e=>{if(active){e.preventDefault();e.stopImmediatePropagation();closeAll(true);}},true);
  document.addEventListener('scroll',e=>{if(active&&!active.menu.contains(e.target))closeAll(false);},true);
  global.addEventListener('resize',()=>closeAll(false));
  document.addEventListener('focusin',e=>{if(active&&!active.root.contains(e.target))closeAll(false);});
  document.addEventListener('photodock:viewchange',()=>closeAll(false));
  document.addEventListener('reset',()=>queueMicrotask(()=>all.forEach(b=>b.sync())));
 }
 global.PhotoDockControls={enhance,closeAll,sync:()=>all.forEach(b=>b.sync())};
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})(globalThis);
