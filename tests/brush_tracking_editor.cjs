/* Execute the real editor state/events with generated observations and API records. */
'use strict';
const assert=require('node:assert/strict');
const {BrushDraft}=require('../web/brush.js');
const {fixture,ids,stroke,clone}=require('./brush_editor.cjs');
const tid='f'.repeat(32),seedSHA='7'.repeat(64),tick=()=>new Promise(resolve=>setImmediate(resolve));
const record=(extra={})=>({id:tid,status:'done',progress:1,reference_id:ids[0],selection_ids:ids,seed_sha256:seedSHA,frames:ids.map((id,index)=>({id,mask_url:'/brush-track-mask/'+tid+'/'+id+'/mask',uncertain_url:'/brush-track-mask/'+tid+'/'+id+'/uncertain',selected_pixels:130,index,uncertain_pixels:index?15:0,review_required:index>0})),...extra});
function setup(handler){
 const calls=[];const h=fixture({request:async(path,body)=>{calls.push({path,body:body===undefined?undefined:clone(body)});return handler?handler(path,body):body?{id:tid,status:'queued'}:record();}});
 h.editor.schedulePoll=function(epoch){this.scheduledEpoch=epoch;};h.loaded();h.paint(.25,.4,[.3,.7]);return {...h,calls};
}
async function run(name){
 if(name==='draft_identity'){
  const d=new BrushDraft();d.setSelection(ids);d.setEnabled(true);d.add(ids[0],stroke(.2));const seed=d.seedPayload();d.add(ids[1],stroke(.7));
  assert.equal(d.acceptTracking(record({selection_ids:[ids[1],ids[0],...ids.slice(2)]}),seed),false);
  assert.equal(d.acceptTracking(record(),seed),true);assert.equal(d.payload().confirmed,false);assert.equal(d.payload().frames.length,0);assert.deepEqual(d.payload().tracking,{id:tid,seed_sha256:seedSHA});
  const source=record();d.tracking=clone(source);source.frames[0].mask_url='/evil';assert.notEqual(d.tracking.frames[0].mask_url,'/evil');d.confirm();const accepted=d.payload();
  d.add(ids[1],stroke(.4,.5,{mode:'erase'}));assert.equal(d.payload().confirmed,false);assert.equal(d.payload().frames[0].strokes[0].mode,'erase');assert.equal(accepted.frames.length,0,'An accepted recipe owns an immutable token/correction snapshot');
  assert.equal(d.resetTracking(),true);assert.deepEqual(d.seedPayload(),seed);assert.equal(d.tracking,null);assert.equal(d.strokes(ids[1]).length,0);assert.equal(d.confirmed,false);
  assert.equal(d.acceptTracking(record(),seed),true);d.setSelection([ids[0],ids[2],ids[1],ids[3],ids[4]]);assert.equal(d.tracking,null);assert.deepEqual(d.strokes(ids[0]),seed.frames[0].strokes);assert.equal(d.strokes(ids[1]).length,0);
  d.setSelection([ids[2],ids[0],ids[1],ids[3],ids[4]]);assert.equal(d.payload(),null,'Changing main never applies the old seed to a new image');
 }else if(name==='track_correct_confirm'){
  const h=setup(),e=h.editor;const seed=clone(e.draft.seedPayload());assert.equal(await e.track(),true);assert.equal(e.trackingBusy,true);assert.equal(h.calls[0].path,'/api/brush-tracks');assert.deepEqual(h.calls[0].body,{ids,remove_brush:seed});assert.equal(h.nodes['#brush-confirm'].disabled,true);
  h.paint(.8,.8);assert.deepEqual(e.draft.seedPayload(),seed,'Painting is frozen while the seed is being tracked');assert.equal(e.confirm(),false);assert.match(e.problem(),/追踪/);
  assert.equal(await e.pollTracking(),true);assert.equal(e.trackingBusy,false);assert.equal(e.payload().frames.length,0);
  const beforeSource=h.images.length;h.images.at(-1).load();assert.equal(h.images.length,beforeSource+1,'Only red mask loads after source, never both masks concurrently');assert.match(h.images.at(-1).src,/\/mask$/);h.images.at(-1).load();assert.equal(h.images.length,beforeSource+2);assert.match(h.images.at(-1).src,/\/uncertain$/);assert.equal(e.loading,true);h.images.at(-1).load();assert.equal(e.loading,false);assert.ok(h.paints.some(p=>p.kind==='base'));assert.equal(h.nodes['#brush-uncertainty'].children.length,1,'Reuse loaded uncertainty image, do not trigger a duplicate image request');
  e.chooseFrame(ids[1]);h.loadAll();e.setZoom('400');e.tool='erase';h.paint(.65,.7);assert.equal(e.payload().frames.length,1);assert.equal(e.payload().frames[0].id,ids[1]);assert.equal(e.payload().frames[0].strokes[0].mode,'erase');assert.ok(h.paints.some(p=>p.kind==='arc'&&p.mode==='destination-out'));
  assert.equal(e.frameState(ids[1]),'已修正');assert.equal(h.nodes['#brush-clear'].textContent,'重置本张修正');assert.match(h.nodes['#brush-clear'].title,/保留自动追踪选区/);assert.equal(h.nodes['#brush-reset-track'].hidden,false);assert.equal(h.nodes['#brush-track'].hidden,true);
  e.nodes.review.onclick();assert.equal(e.draft.reviewed.has(ids[1]),true);assert.equal(e.confirm(),true);assert.equal(h.confirmed.length,1);assert.deepEqual(h.confirmed[0].tracking,{id:tid,seed_sha256:seedSHA});assert.equal(h.confirmed[0].frames.length,1);assert.equal(h.confirmed[0].frames[0].id,ids[1]);assert.equal(h.confirmed[0].confirmed,true);
  e.open();h.loadAll();const before=clone(e.payload());e.requestReset('tracking');assert.deepEqual(e.payload(),before,'The reset prompt alone must not discard corrections');e.dismissReset();assert.deepEqual(e.payload(),before);e.requestReset('tracking');e.commitReset();h.loadAll();assert.equal(e.draft.tracking,null);assert.deepEqual(e.draft.seedPayload(),seed);assert.equal(e.draft.strokes(ids[1]).length,0);assert.equal(h.confirmed[0].frames.length,1,'Resetting a draft must not mutate a submitted task');
 }else if(name==='late_and_closed'){
  let resolvePost;const h=setup((path,body)=>path==='/api/brush-tracks'?new Promise(resolve=>resolvePost=resolve):{id:tid,status:'cancelled'}),e=h.editor;
  const pending=e.track();e.setSelection([ids[0],ids[2],ids[1],ids[3],ids[4]]);resolvePost({id:tid,status:'queued'});assert.equal(await pending,false);await tick();assert.equal(e.draft.tracking,null);assert.ok(h.calls.some(c=>c.path==='/api/brush-tracks/'+tid+'/cancel'));assert.equal(e.trackingBusy,false);assert.deepEqual(e.payload().selection_ids,[ids[0],ids[2],ids[1],ids[3],ids[4]]);
  const other=setup(),o=other.editor;await o.track();o.close();assert.equal(o.image,null);assert.equal(o.trackingBusy,true);await o.pollTracking();assert.equal(o.trackingBusy,false);assert.ok(o.payload().tracking);assert.equal(o.image,null,'Closed editor may retain vectors and token but must not decode images');o.open();other.loadAll();assert.ok(o.baseImage);assert.equal(o.payload().frames.length,0);
  let resolveGet;const third=setup((path,body)=>body?{id:tid,status:'queued'}:new Promise(resolve=>resolveGet=resolve)),t=third.editor;await t.track();const poll=t.pollTracking();t.setSelection([ids[1],ids[0],...ids.slice(2)]);resolveGet(record());await poll;assert.equal(t.draft.tracking,null);assert.equal(t.payload(),null,'Late GET completion cannot restore old main intent');
 }else if(name==='existing_corrections_need_confirmation'){
  const h=setup(),e=h.editor;e.chooseFrame(ids[1]);h.loadAll();h.paint(.8,.6);const original=clone(e.payload());assert.equal(await e.track(),false);assert.equal(e.resetAction,'track');assert.equal(h.calls.length,0);e.dismissReset();assert.deepEqual(e.payload(),original);
  await e.track();e.commitReset();await tick();assert.equal(h.calls.length,1);assert.equal(e.trackingBusy,true);assert.deepEqual(e.payload().frames,original.frames,'Manual marks are retained until tracking succeeds');await e.pollTracking();h.loadAll();assert.ok(e.payload().tracking);assert.equal(e.payload().frames.length,0);
  e.tool='erase';h.paint(.4,.4);const corrected=clone(e.payload());e.requestReset('tracking');e.dismissReset();assert.deepEqual(e.payload(),corrected);assert.equal(e.payload().tracking.id,tid);
 }else if(name==='errors_and_mask_failure'){
  const h=setup(()=>{throw Error('generated unavailable');}),e=h.editor;const seed=clone(e.draft.seedPayload());assert.equal(await e.track(),false);assert.equal(e.trackingBusy,false);assert.deepEqual(e.draft.seedPayload(),seed);assert.match(e.error,/unavailable/);
  let failing=true;const retry=setup((path,body)=>body?{id:tid,status:'queued'}:failing?Promise.reject(Error('generated lost status')):record()),r=retry.editor;await r.track();for(let i=0;i<3;i++)await r.pollTracking();assert.equal(r.trackingBusy,false);assert.match(r.error,/lost status/);assert.equal(r.payload().frames.length,1);
  const mask=setup(),m=mask.editor;await m.track();await m.pollTracking();mask.images.at(-1).load();const count=mask.images.length;mask.images.at(-1).fail();assert.equal(mask.images.length,count,'Failed red mask must not start uncertainty decode');assert.equal(m.image,null);assert.equal(m.confirm(),false);assert.match(m.error,/追踪选区未能加载/);m.chooseFrame(ids[1]);mask.loadAll();assert.equal(m.loading,false);assert.ok(m.baseImage);assert.equal(m.error,'');
  const malformed=setup((path,body)=>body?{id:tid,status:'queued'}:record({frames:record().frames.map(f=>({...f,mask_url:'https://invalid.example/mask.png'}))}));await malformed.editor.track();await malformed.editor.pollTracking();malformed.images.at(-1).load();assert.match(malformed.editor.error,/地址无效/);assert.equal(malformed.editor.confirm(),false);
 }else if(name==='overlay_layering_and_corrections'){
  const fs=require('node:fs'),path=require('node:path'),css=fs.readFileSync(path.join(__dirname,'../web/brush.css'),'utf8'),html=fs.readFileSync(path.join(__dirname,'../web/index.html'),'utf8');
  const rules=selector=>css.split(selector+'{')[1].split('}')[0],z=selector=>Number(rules(selector).match(/z-index:(\d+)/)[1]);
  assert.ok(z('.brush-image-slot')<z('.brush-uncertainty'));assert.ok(z('.brush-uncertainty')<z('.brush-canvas'),'Amber hints must be below the actual selected red mask');assert.ok(z('.brush-canvas')<z('.brush-cursor'));
  assert.match(html,/红色将移除/);assert.match(html,/琥珀未选中，补涂才会移除/);
  const h=setup(),e=h.editor;await e.track();await e.pollTracking();h.loadAll();e.chooseFrame(ids[1]);h.loadAll();
  const hint=h.nodes['#brush-uncertainty'].children[0],images=h.images.length,base=e.baseImage;
  e.tool='add';h.paint(.45,.55);assert.equal(e.payload().frames[0].strokes[0].mode,'add');assert.equal(e.canvas.style.opacity,'.56');
  const redOpacity=Number(e.canvas.style.opacity),amberOpacity=Number(rules('.brush-uncertainty').match(/opacity:([.\d]+)/)[1]);
  const red=[240,78,83],amber=[242,182,65];for(const background of [[0,0,0],[255,255,255],[30,80,35]]){const color=red.map((v,i)=>v*redOpacity+(1-redOpacity)*(amber[i]*amberOpacity+background[i]*(1-amberOpacity)));assert.ok(color[0]-color[1]>60,'Selected overlap remains red-dominant on light, dark and green backgrounds');}
  h.nodes['#brush-undo'].onclick();assert.equal(e.payload().frames.length,0);assert.equal(e.baseImage,base);assert.equal(h.nodes['#brush-uncertainty'].hidden,false);h.nodes['#brush-redo'].onclick();assert.equal(e.payload().frames[0].strokes.length,1);
  e.tool='erase';h.paint(.45,.55);assert.equal(e.payload().frames[0].strokes.at(-1).mode,'erase');assert.equal(h.paints.filter(p=>p.kind==='arc').at(-1).mode,'destination-out');h.nodes['#brush-undo'].onclick();assert.equal(e.payload().frames[0].strokes.length,1);h.nodes['#brush-redo'].onclick();assert.equal(e.payload().frames[0].strokes.length,2);
  h.nodes['#brush-overlay'].checked=false;h.nodes['#brush-overlay'].onchange();assert.equal(e.canvas.style.opacity,'0');assert.equal(h.nodes['#brush-uncertainty'].hidden,true);h.nodes['#brush-overlay'].checked=true;h.nodes['#brush-overlay'].onchange();assert.equal(e.canvas.style.opacity,'.56');assert.equal(h.nodes['#brush-uncertainty'].hidden,false);
  assert.equal(h.nodes['#brush-uncertainty'].children[0],hint);assert.equal(h.images.length,images,'Painting/undo/redo/erasing/toggling hints add no image decodes or mask bitmaps');assert.equal(e.baseImage,base);
 }else if(name==='filmstrip_and_zoom'){
  const h=setup(),e=h.editor,n=h.nodes;assert.match(n['#brush-frames'].innerHTML,/data-brush-frame/);assert.match(n['#brush-frames'].innerHTML,/&lt;img onerror=1&gt;/);assert.ok(!n['#brush-frames'].innerHTML.includes('<img onerror=1>'));
  let writes=0,markup=n['#brush-frames'].innerHTML;Object.defineProperty(n['#brush-frames'],'innerHTML',{get:()=>markup,set:value=>{writes++;markup=value;}});e.setSelection(ids,e.assets);e.setSelection(ids,e.assets);assert.equal(writes,0,'Unchanged polling refresh must not rebuild filmstrip, refetch thumbnails, or discard its focus');
  n['#brush-zoom-400'].onclick();assert.equal(e.zoom,'400');assert.equal(n['#brush-zoom-400'].attrs['aria-pressed'],'true');n['#brush-next'].onclick();h.loadAll();assert.equal(e.frameId,ids[1]);assert.equal(e.zoom,'fit');assert.equal(n['#brush-frame-position'].textContent,'2 / 5');
  e.frameKey({key:'End',preventDefault(){}});h.loadAll();assert.equal(e.frameId,ids[4]);assert.equal(n['#brush-next'].disabled,true);e.frameKey({key:'Home',preventDefault(){}});h.loadAll();assert.equal(e.frameId,ids[0]);assert.equal(n['#brush-previous'].disabled,true);
 }else throw Error('Unknown tracking editor case: '+name);
 console.log('Brush tracking editor contracts passed: '+name);
}
run(process.argv[2]).catch(error=>{console.error(error);process.exitCode=1;});
