/* Runs the real studio draft capture/restore code; prints the captured drafts for server-side validation. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const start=source.indexOf('const draftCheckboxes='),end=source.indexOf("if(typeof PhotoDockDrafts!=='undefined')");
assert.ok(start>0&&end>start,'draft capture/restore code not found');
const ids=['a'.repeat(32),'b'.repeat(32),'c'.repeat(32)];
const checkboxIds=[...source.slice(start,end).matchAll(/'([a-z-]+-check)'/g)].map(m=>m[1]);

const rescueApi=require('../web/group_rescue.js');
const analysis={people:[{person:0,box:[.1,.2,.1,.1],main_eyes_closed:true,frames:[0,1,2],recommended_frame:1,status:'replace'},
 {person:1,box:[.5,.2,.1,.1],main_eyes_closed:false,frames:[0,1,2],recommended_frame:null,status:'ok'}],images:[]};
function harness(faceAnalysis=true){
 const nodes={},radios=['long','portrait'].map(value=>({value,checked:value==='long'}));
 const node=selector=>nodes[selector]??={checked:false,value:'',textContent:'',classList:{toggle(){}},onchange(){}};
 for(const id of checkboxIds)node('#'+id);
 node('#align-check').checked=true;node('#match-exposure-check').checked=true;
 node('#fusion-mode').value='smooth';node('#export-format').value='jpg';node('#feather-input').value='8';
 const context={document:{querySelectorAll:s=>s==='input[name="mode"]'?radios:[]},
  $:s=>s==='input[name="mode"]:checked'?radios.find(r=>r.checked):node(s),
  refresh:async()=>{},changeSelection:value=>{context.fixture.select(value);},showView(){},renderAssets(){},drawCanvas(){},
  renderFaceRescue(){},updateComposeControls(){},toasts:[],toast(message){context.toasts.push(message);},
  api:async(route,params)=>{assert.equal(route,'/api/faces');assert.deepEqual([...params.ids],ids);return JSON.parse(JSON.stringify(analysis));},
  PhotoDockGroupRescue:{...rescueApi,plan:new rescueApi.GroupRescuePlan()}};
 context.globalThis=context;
 vm.createContext(context);
 vm.runInContext(`let state={assets:[],face_analysis:${faceAnalysis}},selected=[],roi=null,brushEditor=null,libraryBrowser=null,brushWasEnabled=false,lastPreviewRequest=null;\n`+
  source.slice(start,end)+`\nglobalThis.fixture={capture:captureStudioDraft,restore:restoreStudioDraft,select(value){selected=[...value];}};`,context);
 context.fixture.select(ids);
 return {api:context.fixture,node,context,plan:context.PhotoDockGroupRescue.plan};
}

(async()=>{
 const drafts=[];
 {const {api,node}=harness();drafts.push(api.capture());
  node('#export-format').value='tiff16';node('#match-exposure-check').checked=false;const off=api.capture();drafts.push(off);
  assert.equal(off.options.format,'tiff16');
  assert.equal(off.options.match_exposure,false,'turning exposure matching off must be kept in the draft');
  const restored=harness();restored.node('#match-exposure-check').checked=true;
  await restored.api.restore({draft:JSON.parse(JSON.stringify(off)),assets:[]});
  assert.equal(restored.node('#match-exposure-check').checked,false,'restoring must turn exposure matching back off');
  assert.equal(restored.node('#export-format').value,'tiff16');
  assert.deepEqual(JSON.parse(JSON.stringify(restored.api.capture())),JSON.parse(JSON.stringify(off)));}
 {const {api,node}=harness();const legacy=JSON.parse(JSON.stringify(api.capture()));delete legacy.options.match_exposure;
  node('#match-exposure-check').checked=false;await api.restore({draft:legacy,assets:[]});
  assert.equal(node('#match-exposure-check').checked,true,'drafts saved before the option existed restore the default (on)');}
 {// Group rescue: person 0 moved to frame 3, person 1 kept, one manual rectangle from frame 2.
  const {api,plan}=harness();plan.setAnalysis(ids,analysis);plan.choose(0,2);plan.addManual(ids,[.4,.6,.6,.9],1);
  const saved=JSON.parse(JSON.stringify(api.capture()));drafts.push(saved);
  assert.deepEqual(saved.rescue,{people:[{box:[.1,.2,.1,.1],frame:2},{box:[.5,.2,.1,.1],frame:null}],manual:[{roi:[.4,.6,.6,.9],source:1}]},'group rescue choices must be kept in the draft');
  const back=harness();await back.api.restore({draft:saved,assets:[]});await new Promise(r=>setImmediate(r));
  assert.deepEqual(JSON.parse(JSON.stringify(back.plan.replacements(ids))).map(r=>[r.person??null,r.source]),[[0,2],[null,1]]);
  assert.match(back.context.toasts.join(),/已恢复草稿里的逐人替换/);
  assert.deepEqual(JSON.parse(JSON.stringify(back.api.capture())).rescue,saved.rescue);
  const none=harness(false);await none.api.restore({draft:saved,assets:[]});await new Promise(r=>setImmediate(r));
  assert.deepEqual(JSON.parse(JSON.stringify(none.plan.replacements(ids))),[{roi:[.4,.6,.6,.9],source:1},{roi:rescueApi.faceRegion([.1,.2,.1,.1]),source:2}]);
  assert.match(none.context.toasts.join(),/没有闭眼检测组件.*手动区域/);
  const plain=harness();plain.plan.setAnalysis(ids,analysis);await plain.api.restore({draft:drafts[0],assets:[]});
  assert.equal(plain.plan.ids,null,'restoring a draft without a plan clears the old one');}
 process.stdout.write(JSON.stringify(drafts)+'\n');
})().catch(error=>{console.error(error);process.exit(1);});
