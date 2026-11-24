const assert=require('node:assert/strict');
const {taskHTML}=require('../web/imports.js');
const totalBytes=1073741824*4;
const base={id:'large-video',backend:'card',status:'running',phase:'copying',total:2,done:0,duplicates:0,failed:0,bytes_done:0,current_file:{name:'C0001.MP4',kind:'video',slot:1,bytes_total:totalBytes,bytes_done:totalBytes/2,progress:.5,speed_bps:1048576*18,measurement:'local_staged_bytes'}};
const current=(overrides={},file={})=>taskHTML({...base,...overrides,current_file:{...base.current_file,...file}});
const phaseArea=html=>html.match(/<div class="imports-current-phase"[\s\S]*?<\/div>/)?.[0]||'';
const fileBar=html=>html.match(/<progress class="imports-file-progress"[^>]*>/)?.[0]||'';
const overallBar=html=>html.match(/<progress class="imports-overall-progress"[^>]*>/)?.[0]||'';

const halfway=current();assert.match(phaseArea(halfway),/正在复制 C0001\.MP4/);assert.match(phaseArea(halfway),/视频 · 卡槽 1 · 2\.0 GB \/ 4\.0 GB · 50% · 18\.0 MB\/s/);assert.match(fileBar(halfway),/value="50"/);assert.match(overallBar(halfway),/value="0"/);assert.match(halfway,/0 已归档 · 0 已存在 \/ 2 个文件/);
const written=current({}, {bytes_done:totalBytes,progress:1});assert.match(fileBar(written),/value="100"/);assert.match(overallBar(written),/value="0"/);assert.match(written,/复制到 100% 后仍需核对和归档/);assert.match(written,/0 已归档/,'A fully written staged file must not increment archived totals');
const existing=current({phase:'checking_existing'},{bytes_done:null,progress:null,speed_bps:null,measurement:'none'});assert.match(phaseArea(existing),/正在核对已导入文件 C0001\.MP4/);assert.match(phaseArea(existing),/视频 · 卡槽 1 · 4\.0 GB/);assert.match(phaseArea(existing),/核对来源与已归档原片，确认内容一致后才计入已存在/);assert.equal(fileBar(existing),'');assert.match(overallBar(existing),/value="0"/);assert.match(existing,/0 已归档 · 0 已存在 \/ 2 个文件/);
const existingEOF=current({phase:'checking_existing'},{bytes_done:totalBytes,progress:1});assert.equal(fileBar(existingEOF),'','Reading a candidate to EOF is not a verified archived match');assert.doesNotMatch(phaseArea(existingEOF),/100%|50%|MB\/s/);assert.match(overallBar(existingEOF),/value="0"/);assert.match(existingEOF,/0 已归档 · 0 已存在/,'Checking a potential match cannot invent completion');
const existingEscaped=current({phase:'checking_existing'},{name:'<script>candidate</script>.ARW',kind:'raw',bytes_total:NaN,bytes_done:null,progress:null,speed_bps:null,measurement:'none'});assert.match(phaseArea(existingEscaped),/正在核对已导入文件 &lt;script&gt;candidate&lt;\/script&gt;\.ARW/);assert.doesNotMatch(existingEscaped,/<script>|NaN|Infinity/);assert.equal(fileBar(existingEscaped),'');
const mismatchFallback=current({phase:'copying'},{bytes_done:0,progress:0,speed_bps:null});assert.match(phaseArea(mismatchFallback),/正在复制 C0001\.MP4/);assert.doesNotMatch(phaseArea(mismatchFallback),/核对已导入文件/);assert.match(fileBar(mismatchFallback),/value="0"/);assert.match(mismatchFallback,/0 已归档 · 0 已存在/);
const existingVerified=current({status:'done',phase:'checking_existing',done:0,duplicates:2,bytes_done:totalBytes*2});assert.equal(phaseArea(existingVerified),'');assert.match(existingVerified,/0 已归档 · 2 已存在/);assert.match(overallBar(existingVerified),/value="100"/,'Only backend-confirmed duplicates advance the overall progress');
for(const phase of ['verifying','archiving']){const html=current({phase});assert.match(phaseArea(html),phase==='verifying'?/正在核对完整性 C0001\.MP4/:/正在归档 C0001\.MP4/);assert.equal(fileBar(html),'');assert.doesNotMatch(phaseArea(html),/MB\/s|50%/);assert.match(overallBar(html),/value="0"/);}
const receive=current({backend:'sony',phase:'receiving'},{bytes_done:null,progress:null,speed_bps:null,measurement:'none'});assert.match(phaseArea(receive),/正在接收 C0001\.MP4/);assert.equal(fileBar(receive),'');assert.doesNotMatch(phaseArea(receive),/MB\/s|50%/);assert.match(phaseArea(receive),/随后更新已归档数量/);
assert.equal(fileBar(current({backend:'sony'})),'','Even malformed Sony copying data must not imply measured network progress');
const noProof=current({}, {measurement:'none'});assert.equal(fileBar(noProof),'');assert.doesNotMatch(phaseArea(noProof),/18\.0 MB\/s|50%/);
const unknownSize=current({}, {bytes_total:null,bytes_done:1024,progress:null,speed_bps:null});assert.match(fileBar(unknownSize),/当前文件复制进度/);assert.doesNotMatch(fileBar(unknownSize),/value=/);assert.match(phaseArea(unknownSize),/1 KB 已复制/);assert.doesNotMatch(phaseArea(unknownSize),/null|NaN|Infinity|· 0%/);
const zero=current({}, {bytes_done:0,progress:0,speed_bps:null});assert.match(fileBar(zero),/value="0"/);assert.match(phaseArea(zero),/0 B \/ 4\.0 GB · 0%/);
for(const bad of [NaN,Infinity,-1,'50',null]){
 const html=current({}, {bytes_done:bad,progress:bad,speed_bps:bad});assert.doesNotMatch(fileBar(html),/value=/);assert.doesNotMatch(phaseArea(html),/NaN|Infinity|MB\/s|-1 B|50%/);
}
for(const bad of [NaN,Infinity,-1,2,'0.5',null])assert.doesNotMatch(fileBar(current({}, {progress:bad})),/value=/,'Invalid fraction must stay indeterminate');
for(const speed of [0,-1,NaN,Infinity,'12',null])assert.doesNotMatch(phaseArea(current({}, {speed_bps:speed})),/MB\/s| B\/s/,'Unavailable or invalid speed must not be shown');
assert.doesNotMatch(fileBar(current({}, {progress:.9})),/value=/,'Inconsistent fraction and observed byte count must not display misleading progress');
assert.doesNotMatch(fileBar(current({}, {bytes_done:totalBytes+1,progress:1})),/value=/,'More observed bytes than the source size cannot count as valid complete transfer');
const precise=current({}, {bytes_done:totalBytes-1,progress:(totalBytes-1)/totalBytes});assert.match(fileBar(precise),/value="99"/,'Rounding must not display 100 percent before the last byte');
const escaped=current({}, {name:'<img src=x onerror=alert(1)>".MP4'});assert.doesNotMatch(escaped,/<img/);assert.match(phaseArea(escaped),/&lt;img src=x onerror=alert\(1\)&gt;&quot;\.MP4/);
const nextFile=current({done:1,bytes_done:totalBytes},{name:'C0002.MP4',bytes_done:0,progress:0,speed_bps:null});assert.match(phaseArea(nextFile),/正在复制 C0002\.MP4/);assert.doesNotMatch(phaseArea(nextFile),/C0001|50%|18\.0 MB\/s/);assert.match(fileBar(nextFile),/value="0"/);assert.match(overallBar(nextFile),/value="50"/);
const rescan=current({phase:'rescanning'});assert.match(phaseArea(rescan),/正在重新检查卡内作品/);assert.doesNotMatch(phaseArea(rescan),/C0001|50%|MB\/s/);assert.equal(fileBar(rescan),'');
const waitingNew=current({phase:'waiting_new',status:'waiting',done:2});assert.match(waitingNew,/<span>等待新作品<\/span>/);assert.match(phaseArea(waitingNew),/本次作品已归档，等待符合条件的新作品/);assert.equal(fileBar(waitingNew),'');
const incompleteWait=current({phase:'waiting_new',status:'waiting',done:1});assert.doesNotMatch(phaseArea(incompleteWait),/本次作品已归档/);
const waitingSource=current({phase:'waiting_source',status:'waiting',backend:'sony'});assert.match(waitingSource,/<span>等待相机重连<\/span>/);assert.match(phaseArea(waitingSource),/等待相机重新连接/);assert.doesNotMatch(phaseArea(waitingSource),/等待符合条件的新作品|C0001|50%|MB\/s/);
for(const status of ['paused','pausing','done','completed','cancelled','canceled','failed']){const html=current({status});assert.equal(phaseArea(html),'');assert.equal(fileBar(html),'','Stopped tasks must not retain old progress');}
const stopping=current({status:'paused',worker_active:true,can_resume:false});assert.match(stopping,/<span>正在暂停<\/span>/);assert.equal(fileBar(stopping),'');assert.match(stopping,/data-import-resume-blocked="true" disabled/);
const legacy=taskHTML({id:'legacy',backend:'sony',status:'waiting',total:1,done:0});assert.match(legacy,/<span>等待相机重连<\/span>/);assert.equal(phaseArea(legacy),'');assert.match(overallBar(legacy),/value="0"/);
assert.equal(phaseArea(current({phase:'<script>bad</script>'})),'' );assert.doesNotMatch(current({phase:'<script>bad</script>'}),/<script>/);
assert.doesNotMatch(current({total:Infinity,done:NaN,duplicates:-1,bytes_done:Infinity}),/NaN|Infinity/);
console.log('Import progress UI passed: measured local bytes, honest Sony receiving, no premature archive completion, phase transitions, paused/stopped cleanup, invalid data and speed guards, new-file reset, escaping, legacy compatibility');
