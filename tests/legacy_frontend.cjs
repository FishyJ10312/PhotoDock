const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../web/app.js'),'utf8'),nodes={};let constructed=0,loaded=0;
const document={activeElement:null,querySelector:s=>node(s),querySelectorAll:()=>[],dispatchEvent(){},body:{addEventListener(){}}};
function node(selector){
 return nodes[selector]??={content:'generated-local-token',textContent:'',innerHTML:'',value:selector==='input[name="mode"]:checked'?'long':'',checked:false,disabled:false,open:false,isConnected:true,
  style:{setProperty(){}},classList:{add(){},remove(){},toggle(){}},dataset:{},ownerDocument:document,
  querySelector:s=>node(s),querySelectorAll:()=>[],contains(){return false;},addEventListener(){},setAttribute(){},getAttribute(){return null;},removeAttribute(){},focus(){},showModal(){this.open=true;},close(){this.open=false;}};
}
const state={version:'0.4.12',imaging:true,running:false,clients:0,assets:[],jobs:[],events:[],addresses:[],pending_count:0,counts:{total:0,bytes:0},config:{library:'/temporary-generated',nas:'',username:'camera',ftp_port:2121,brand:'sony'}};
class CustomEvent {
 constructor(type,{detail}){this.type=type;this.detail=detail;}
}
const context={document,CustomEvent,window:{scrollTo(){}},navigator:{clipboard:{}},fetch:async()=>({ok:true,json:async()=>state}),setInterval(){},setTimeout(){},clearTimeout(){}};
if(process.argv[2]==='present'){
 context.PhotoDockStorage=class{constructor(){constructed++;}load(){loaded++;}};
 context.PhotoDockCameras=require('../web/cameras.js');
}
(async()=>{
 vm.createContext(context);vm.runInContext(source,context);await new Promise(setImmediate);
 vm.runInContext("showView('settings')",context);
 if(process.argv[2]==='missing'){
  assert.match(node('#settings-feedback').textContent,/重启/);
  assert.match(node('#brand-guide').textContent,/重启/);
  assert.match(node('#compose-feedback').textContent,/重启/);
  assert.equal(node('#receive-label').textContent,'接收服务未开启');
 }else {assert.equal(constructed,1);assert.equal(loaded,1);assert.match(node('#brand-guide').innerHTML,/A7M5/);}
 console.log('Legacy bootstrap contract passed: '+process.argv[2]);
})().catch(error=>{console.error(error);process.exitCode=1;});
