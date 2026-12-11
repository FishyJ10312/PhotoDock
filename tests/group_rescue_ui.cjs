const assert=require('node:assert/strict');
const {GroupRescuePlan,faceRegion}=require('../web/group_rescue.js');
const ids=['m','a','b'];
const result={people:[
 {person:0,box:[.1,.2,.1,.1],main_eyes_closed:true,frames:[0,1,2],recommended_frame:2,status:'replace'},
 {person:1,box:[.5,.2,.1,.1],main_eyes_closed:false,frames:[0,1],recommended_frame:null,status:'ok'},
 {person:2,box:[.8,.2,.1,.1],main_eyes_closed:true,frames:[0],recommended_frame:null,status:'no_open_source'}]};
const name=process.argv[2];
if(name==='recommend'){
 const p=new GroupRescuePlan();p.setAnalysis(ids,result);
 const r=p.replacements(ids);assert.equal(r.length,1);assert.equal(r[0].source,2);assert.equal(r[0].person,0);
 assert.deepEqual(r[0].roi,faceRegion([.1,.2,.1,.1]));assert.equal(p.problem(ids),'');
 assert.match(p.summary(),/3 张人脸，2 人闭眼，其中 1 人/);
 p.setAnalysis(ids,{people:[...result.people,{person:3,box:[.3,.6,.1,.1],main_eyes_closed:false,eye_state:'uncertain',frames:[0,1],recommended_frame:null,suggested_frame:1,status:'uncertain'}]});
 assert.equal(p.replacements(ids).length,1,'squint is not replaced automatically');assert.match(p.summary(),/1 人可能眯眼/);
 // The server's region (kept off neighbouring faces) wins over the default head rectangle.
 p.setAnalysis(ids,{people:[{...result.people[0],region:[.09,.19,.21,.31]}]});
 assert.deepEqual(p.replacements(ids)[0].roi,[.09,.19,.21,.31]);
}else if(name==='choose'){
 const p=new GroupRescuePlan();p.setAnalysis(ids,result);
 assert.equal(p.choose(1,2),false,'frame without that person');assert.equal(p.choose(1,0),true);
 assert.equal(p.choose(0,1),true);assert.equal(p.replacements(ids)[0].source,1);
 p.choose(0,0);assert.equal(p.replacements(ids),null);assert.equal(p.problem(ids),null);
}else if(name==='selection_change'){
 const p=new GroupRescuePlan();p.setAnalysis(ids,result);
 assert.equal(p.replacements(['m','b','a']),null);assert.equal(p.sync(['m','b','a']),true);assert.equal(p.ids,null);
}else if(name==='manual'){
 const p=new GroupRescuePlan();
 assert.match(p.addManual(ids,null,1),/框选/);assert.match(p.addManual(ids,[.1,.1,.3,.3],0),/来源/);
 assert.equal(p.addManual(ids,[.1,.1,.3,.3],2),'');assert.deepEqual(p.replacements(ids),[{roi:[.1,.1,.3,.3],source:2}]);
 p.removeManual(0);assert.equal(p.replacements(ids),null);assert.equal(p.ids,null);
}else if(name==='manual_source_warning'){
 const p=new GroupRescuePlan();
 p.setAnalysis(ids,{people:[],images:[{faces:[]},{faces:[{box:[.1,.1,.1,.1],eye_state:'closed',usable_source:false}]},{faces:[{box:[.1,.1,.1,.1],eye_state:'open',usable_source:true},{box:[.6,.6,.1,.1],eye_state:'open',usable_source:false}]}]});
 assert.match(p.sourceWarning([.05,.05,.3,.3],1),/第 2 张.*闭眼/);
 assert.equal(p.sourceWarning([.05,.05,.3,.3],2),'');
 assert.match(p.sourceWarning([.5,.5,.8,.8],2),/侧脸、低头/);
 assert.equal(new GroupRescuePlan().sourceWarning([.1,.1,.3,.3],1),'','no analysis, no warning');
}else if(name==='too_many_frames'){
 const many=Array.from({length:11},(_,i)=>'f'+i),p=new GroupRescuePlan();p.addManual(many,[.1,.1,.3,.3],1);
 assert.match(p.problem(many),/2–10/);
}else if(name==='region'){
 const r=faceRegion([0,0,.2,.2]);assert.equal(r[0],0);assert.equal(r[1],0);assert.ok(Math.abs(r[2]-.29)<1e-9);
}else if(name==='draft_snapshot'){
 // Saved: the photographer moved person 0 to frame 1, kept person 1 on the main
 // photo although frame 1 was recommended, and added one manual rectangle.
 const two={people:[result.people[0],{...result.people[1],main_eyes_closed:true,recommended_frame:1,status:'replace'},result.people[2]]};
 const p=new GroupRescuePlan();assert.equal(p.snapshot(ids),null,'nothing to save before any rescue');
 p.setAnalysis(ids,two);p.choose(0,1);p.choose(1,0);p.addManual(ids,[.4,.6,.6,.9],2);
 const snap=JSON.parse(JSON.stringify(p.snapshot(ids)));
 assert.deepEqual(snap,{people:[{box:[.1,.2,.1,.1],frame:1},{box:[.5,.2,.1,.1],frame:null},{box:[.8,.2,.1,.1],frame:null}],manual:[{roi:[.4,.6,.6,.9],source:2}]});
 assert.equal(p.snapshot(['m','b','a']),null,'a plan for another order is not saved');
 // Reopened: the manual region is back at once; person choices wait for detection.
 const q=new GroupRescuePlan();assert.equal(q.restoreSnapshot(ids,snap),true);
 assert.deepEqual(q.replacements(ids),[{roi:[.4,.6,.6,.9],source:2}]);
 assert.deepEqual(JSON.parse(JSON.stringify(q.snapshot(ids))),snap,'saving again before detection returns keeps the choices');
 assert.match(q.problem(ids),/正在重新检测/,'no submit with half a plan');
 // Detection returns the same people (boxes jitter slightly, order differs).
 const again={people:[{...two.people[1],person:0,box:[.505,.2,.1,.1]},{...two.people[0],person:1,box:[.1,.205,.1,.1]},{...two.people[2]}]};
 const outcome=q.applyPending(ids,again);
 assert.deepEqual(outcome,{restored:3,converted:0,unmatched:0});assert.equal(q.problem(ids),'');
 assert.deepEqual(q.replacements(ids).map(r=>[r.person??null,r.source]),[[1,1],[null,2]],'person moved to frame 1 again; the kept person is not replaced by the recommendation');
 // A person no longer found, or a frame no longer usable, stays as a manual region.
 const r=new GroupRescuePlan();r.restoreSnapshot(ids,snap);
 assert.deepEqual(r.applyPending(ids,{people:[{...two.people[1],box:[.5,.2,.1,.1]}]}),{restored:1,converted:1,unmatched:0});
 assert.deepEqual(r.replacements(ids).map(x=>[x.person??null,x.source]),[[null,2],[null,1]]);
 assert.deepEqual(r.replacements(ids)[1].roi,faceRegion([.1,.2,.1,.1]));
 // A newly found closed-eye person is not replaced behind the photographer's back.
 const n=new GroupRescuePlan();n.restoreSnapshot(ids,snap);
 const extra={people:[...again.people,{person:3,box:[.3,.6,.1,.1],main_eyes_closed:true,frames:[0,2],recommended_frame:2,status:'replace'}]};
 assert.deepEqual(n.applyPending(ids,extra),{restored:3,converted:0,unmatched:1});assert.equal(n.replacements(ids).length,2);
 // Without the Vision helper every saved person choice becomes a manual region.
 const f=new GroupRescuePlan();f.restoreSnapshot(ids,snap);assert.equal(f.pendingToManual(),1);
 assert.deepEqual(f.replacements(ids),[{roi:[.4,.6,.6,.9],source:2},{roi:faceRegion([.1,.2,.1,.1]),source:1}]);
 assert.equal(new GroupRescuePlan().restoreSnapshot(ids,null),false);
}else throw Error('unknown case');
console.log('PASS '+name);
