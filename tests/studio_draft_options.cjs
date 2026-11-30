/* Runs the real studio draft capture/restore code; prints the captured drafts for server-side validation. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const start=source.indexOf('const draftCheckboxes='),end=source.indexOf("if(typeof PhotoDockDrafts!=='undefined')");
assert.ok(start>0&&end>start,'draft capture/restore code not found');
const ids=['a'.repeat(32),'b'.repeat(32),'c'.repeat(32)];
const checkboxIds=[...source.slice(start,end).matchAll(/'([a-z-]+-check)'/g)].map(m=>m[1]);

function harness(){
 const nodes={},radios=['long','portrait'].map(value=>({value,checked:value==='long'}));
 const node=selector=>nodes[selector]??={checked:false,value:'',textContent:'',classList:{toggle(){}},onchange(){}};
 for(const id of checkboxIds)node('#'+id);
 node('#align-check').checked=true;node('#match-exposure-check').checked=true;
 node('#fusion-mode').value='smooth';node('#export-format').value='jpg';node('#feather-input').value='8';
 const context={document:{querySelectorAll:s=>s==='input[name="mode"]'?radios:[]},
  $:s=>s==='input[name="mode"]:checked'?radios.find(r=>r.checked):node(s),
  refresh:async()=>{},changeSelection:value=>{context.fixture.select(value);},showView(){},renderAssets(){},drawCanvas(){}};
 vm.createContext(context);
 vm.runInContext(`let state={assets:[]},selected=[],roi=null,brushEditor=null,libraryBrowser=null,brushWasEnabled=false,lastPreviewRequest=null;\n`+
  source.slice(start,end)+`\nglobalThis.fixture={capture:captureStudioDraft,restore:restoreStudioDraft,select(value){selected=[...value];}};`,context);
 context.fixture.select(ids);
 return {api:context.fixture,node};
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
 process.stdout.write(JSON.stringify(drafts)+'\n');
})().catch(error=>{console.error(error);process.exit(1);});
