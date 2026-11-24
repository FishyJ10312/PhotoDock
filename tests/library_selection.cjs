const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8');
const doc={body:{id:'body'},activeElement:null,querySelectorAll:s=>s==='.photo'?[...nodes['#recent-grid'].photos,...nodes['#library-grid'].photos]:[]};
const nodes={},focusCalls=[];
function node(id){
 let html='';const n={id:id.slice(1),photos:[],textContent:'',value:'',checked:false,disabled:false,attrs:{},
  classList:{toggle(){},add(){},remove(){}},setAttribute(k,v){this.attrs[k]=v;},
  querySelectorAll:()=>n.photos,focus(options){doc.activeElement=n;focusCalls.push({id:n.id,options});},
  get innerHTML(){return html;},set innerHTML(value){
   html=value;for(const p of n.photos){p.isConnected=false;if(doc.activeElement===p)doc.activeElement=doc.body;}
   n.photos=Array.from(value.matchAll(/<button class="photo([^"]*)" data-id="([^"]*)"([^>]*)>/g),m=>{
    const p={dataset:{id:m[2],...(m[3].includes('data-select="true"')?{select:'true'}:{})},selected:m[1].includes('selected'),isConnected:true,
     closest:s=>s==='#library-grid .photo'&&n.id==='library-grid'?p:null,
     focus(options){doc.activeElement=p;focusCalls.push({id:p.dataset.id,options});},click(){p.focus();p.onclick();}};
    return p;
   });
  }};return nodes[id]=n;
}
for(const id of ['#recent-grid','#library-grid','#dropzone','#library-empty','#selection-label','#fusion-mode','#people-check','#small-people-check','#preserve-motion-check','#clean-region-check','#shadow-check','#detail-check','#protect-check','#align-check','#export-format','#feather-input'])node(id);
nodes['#detail-check'].checked=false;
nodes['#fusion-mode'].value='smooth';nodes['#export-format'].value='png';nodes['#feather-input'].value='8';
const globals=source.match(/^let state = .*$/m)[0];
const photoCode=source.slice(source.indexOf('function photo('),source.indexOf('function renderJobList('));
const detailCode=source.slice(source.indexOf('function detailRegionAvailable('),source.indexOf('function switchRegionPurpose('));
const payload=source.slice(source.indexOf('function composeParams('),source.indexOf('function composeDraftKey('));
const ctx={document:doc,$:s=>s==='input[name="mode"]:checked'?{value:'portrait'}:nodes[s],esc:String,bytes:String,updateComposeControls(){},showView(){}};
vm.createContext(ctx);vm.runInContext(globals+'\n'+photoCode+'\n'+detailCode+'\n'+payload+`\nglobalThis.fixture={
 init(assets){state={assets};view='library';selected=[];roi=null;renderAssets();},
 refresh(assets){state.assets=assets;renderAssets();},region(r){roi=r;},view(name){view=name;},
 current(){return {ids:[...selected],roi,params:composeParams(false)};}};`,ctx);
const api=ctx.fixture,A={id:'A',name:'same.JPG',bytes:10,kind:'image',preview:true},B={...A,id:'B'},C={...A,id:'C'};
const button=id=>nodes['#library-grid'].photos.find(p=>p.dataset.id===id);
api.init([A,B]);assert.equal(nodes['#detail-check'].checked,false);assert.equal(api.current().params.detail_roi,null);button('A').click();
assert.equal(doc.activeElement.dataset?.id,'A','Selection redraw must restore the same photo focus');
button('B').click();assert.equal(doc.activeElement.dataset.id,'B');assert.deepEqual(Array.from(api.current().ids),['A','B']);
api.region([.3,.2,.7,.8]);const oldB=button('B');oldB.focus();api.refresh([C,B,A]);
assert.equal(oldB.isConnected,false);assert.equal(doc.activeElement,button('B'),'Background reorder must resolve focus by identity, not position or duplicate name');
assert.deepEqual(Array.from(api.current().ids),['A','B']);assert.deepEqual(Array.from(api.current().roi),[.3,.2,.7,.8]);
assert.deepEqual(Array.from(api.current().params.ids),['A','B']);assert.deepEqual(Array.from(api.current().params.roi),[.3,.2,.7,.8]);
assert.ok(focusCalls.at(-1).options.preventScroll,'Background refresh must not scroll the library unexpectedly');
const canvas={id:'roi-canvas'};doc.activeElement=canvas;api.view('studio');api.refresh([A,C,B]);assert.equal(doc.activeElement,canvas,'A background library redraw must not steal focus from the studio');
api.view('library');button('B').focus();api.refresh([A,C]);assert.equal(doc.activeElement,nodes['#library-grid'],'An absent photo must fall back to the list, never select another photo');
assert.deepEqual(Array.from(api.current().ids),['A','B'],'Missing data must not silently replace the reference or alter selection');
api.refresh([C,B,A]);button('A').click();assert.deepEqual(Array.from(api.current().ids),['B']);assert.equal(api.current().roi,null,'Changing the main frame must clear the old region');
assert.equal(doc.activeElement.dataset.id,'A');button('C').click();assert.deepEqual(Array.from(api.current().params.ids),['B','C']);assert.equal(api.current().params.roi,null);
console.log('Library selection contracts passed: keyboard redraw focus, reorder and duplicate names, stable reference/region, no focus steal, missing photo fallback, new-main region reset');
