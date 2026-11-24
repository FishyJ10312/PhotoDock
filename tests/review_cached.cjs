const assert=require('node:assert/strict');
const {loadReviewImage}=require('../web/review.js');
(async()=>{
 const calls=[],blob=new Blob(['cached jpeg']);
 const response=(ok,extra={})=>({ok,headers:{get:()=>JSON.stringify({kind:'embedded',width:7008,height:4672})},json:async()=>({error:'原片位置已失联'}),blob:async()=>blob,...extra});
 let fetcher=async(url,options)=>{calls.push({url,options});return response(url.startsWith('/preview/'));};
 const cached=await loadReviewImage(fetcher,'a'.repeat(32),'secret',{preview:1});
 assert.equal(cached.info.kind,'cached');assert.equal(cached.blob,blob);
 assert.equal(calls.length,2);assert.equal(calls[0].options.headers['X-PhotoDock-Token'],'secret');assert.equal(calls[1].url,'/preview/'+'a'.repeat(32));
 calls.length=0;await assert.rejects(()=>loadReviewImage(fetcher,'a'.repeat(32),'secret',{preview:0}),/失联/);assert.equal(calls.length,1);
 await assert.rejects(()=>loadReviewImage(async()=>response(false),'a'.repeat(32),'secret',{preview:1}),/失联/);
 await assert.rejects(()=>loadReviewImage(async()=>response(false,{status:403}),'a'.repeat(32),'secret',{preview:1}),/失联/);
 const original=await loadReviewImage(async()=>response(true),'a'.repeat(32),'secret',{preview:1});assert.equal(original.info.kind,'embedded');
 console.log('Cached review fallback passed: missing original, absent cache, failed cache and full-size original');
})().catch(e=>{console.error(e);process.exitCode=1;});
