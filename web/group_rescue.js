// Group-photo rescue planning: closed-eye recommendations and per-region sources.
// Pure logic, no DOM. The server re-validates every replacement.
(function(global){
 'use strict';
 const MAX_FRAMES=10, MAX_REPLACEMENTS=20;
 // Head-and-hair rectangle around a Vision face box [x,y,w,h]; mirrors vision_faces.face_region.
 function faceRegion(box,margin=.45){
  const [x,y,w,h]=box;
  return [Math.max(0,x-w*margin),Math.max(0,y-h*(margin+.25)),Math.min(1,x+w*(1+margin)),Math.min(1,y+h*(1+margin*.6))];
 }
 class GroupRescuePlan{
  constructor(){this.clear();}
  clear(){this.ids=null;this.people=[];this.images=[];this.choices=new Map();this.manual=[];}
  // Analysis and source indices are tied to this exact ordered selection.
  matches(ids){return Array.isArray(this.ids)&&this.ids.length===ids.length&&this.ids.every((id,i)=>id===ids[i]);}
  sync(ids){if(this.ids&&!this.matches(ids)){this.clear();return true;}return false;}
  setAnalysis(ids,result){
   this.ids=[...ids];this.people=Array.isArray(result?.people)?result.people:[];this.images=Array.isArray(result?.images)?result.images:[];this.choices=new Map();
   for(const p of this.people)if(p.status==='replace'&&Number.isInteger(p.recommended_frame))this.choices.set(p.person,p.recommended_frame);
  }
  choose(person,frame){
   const p=this.people.find(x=>x.person===person);if(!p)return false;
   if(!frame){this.choices.delete(person);return true;}
   if(!p.frames.includes(frame)||frame<1)return false;
   this.choices.set(person,frame);return true;
  }
  addManual(ids,roi,source){
   if(!Array.isArray(roi)||roi.length!==4)return '请先在主图上框选区域。';
   if(!Number.isInteger(source)||source<1||source>=ids.length)return '请选择来源照片（不能是主图）。';
   if(this.ids&&!this.matches(ids))this.clear();
   if(!this.ids)this.ids=[...ids];
   if(this.count()>=MAX_REPLACEMENTS)return '一次最多替换 '+MAX_REPLACEMENTS+' 处。';
   this.manual.push({roi:roi.slice(),source});return '';
  }
  // A hand-drawn rectangle has no person attached; if the analysed source frame
  // shows a face there that is not clearly open and facing the camera, say so.
  sourceWarning(roi,source){
   const faces=this.images[source]?.faces;if(!Array.isArray(faces)||!Array.isArray(roi))return '';
   const words={closed:'闭眼',uncertain:'可能眯眼或半闭'};
   for(const f of faces){
    if(!Array.isArray(f.box)||f.usable_source!==false)continue;
    const cx=f.box[0]+f.box[2]/2,cy=f.box[1]+f.box[3]/2;
    if(cx<roi[0]||cx>roi[2]||cy<roi[1]||cy>roi[3])continue;
    return '第 '+(source+1)+' 张里这个区域的人脸'+(words[f.eye_state]||'侧脸、低头或眼睛不清楚')+'，换过来可能仍不理想，请放大确认或换一张来源。';
   }
   return '';
  }
  removeManual(index){this.manual.splice(index,1);if(!this.manual.length&&!this.people.length)this.ids=null;}
  count(){return this.choices.size+this.manual.length;}
  // Payload for /api/compose, or null for the legacy single-rectangle workflow.
  replacements(ids){
   if(!this.ids||!this.matches(ids)||!this.count())return null;
   const out=[];
   for(const p of this.people)if(this.choices.has(p.person))out.push({roi:faceRegion(p.box),source:this.choices.get(p.person),person:p.person});
   for(const m of this.manual)out.push({roi:m.roi.slice(),source:m.source});
   return out;
  }
  problem(ids){
   if(!this.replacements(ids))return null;
   if(ids.length<2||ids.length>MAX_FRAMES)return '合照救片一次使用 2–'+MAX_FRAMES+' 张同一组连拍，第一张为主图。';
   return '';
  }
  summary(){
   const n=this.people.length;if(!this.ids)return '';
   if(!n)return this.manual.length?'':'没有在主图中找到人脸，可继续手动框选。';
   const closed=this.people.filter(p=>p.main_eyes_closed).length,none=this.people.filter(p=>p.status==='no_open_source').length,unsure=this.people.filter(p=>p.status==='uncertain').length;
   return '主图 '+n+' 张人脸，'+closed+' 人闭眼'+(none?'，其中 '+none+' 人在其他照片中没有清楚睁眼的':'')+(unsure?'；另有 '+unsure+' 人可能眯眼，未自动替换，请放大确认':'')+'。';
  }
 }
 const api={GroupRescuePlan,faceRegion,MAX_FRAMES};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 // One plan per page, shared by the studio controls, canvas and submission.
 else{api.plan=new GroupRescuePlan();global.PhotoDockGroupRescue=api;}
})(typeof window!=='undefined'?window:globalThis);
