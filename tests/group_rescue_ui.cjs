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
}else throw Error('unknown case');
console.log('PASS '+name);
