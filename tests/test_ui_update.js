// Run with NODE_PATH pointing to an installation of jsdom.
const fs=require('fs');const path=require('path');const {JSDOM,VirtualConsole}=require('jsdom');
const html=fs.readFileSync('output/index.html','utf8');const data=fs.readFileSync('output/dashboard-data.js','utf8');
const dom=new JSDOM('<!doctype html><html><head></head><body></body></html>',{url:'http://localhost:8000/',runScripts:'dangerously',pretendToBeVisual:true,virtualConsole:new VirtualConsole()});
const w=dom.window;let state={state:'idle',buildId:'old',watching:true,elapsed:0};let offline=false;
w.fetch=async (url)=>{if(offline) throw Error('offline');return {ok:true,json:async()=>String(url).includes('api/fix')?{entries:{}}:String(url).includes('api/8d')?{entries:{},stats:{}}:state}};
w.eval(data);
w.document.head.innerHTML=html.match(/<head>([\s\S]*)<\/head>/)[1].replace(/<script[\s\S]*?<\/script>/g,'');
w.document.body.innerHTML=html.match(/<body>([\s\S]*)<\/body>/)[1].replace(/<script[\s\S]*?<\/script>/g,'');
w.eval(html.match(/<script>\s*(const FIX_ROOTS[\s\S]*?)<\/script>/)[1]);
const $=s=>w.document.querySelector(s);const check=(x,msg)=>{if(!x)throw Error(msg);console.log('PASS',msg)};
(async()=>{
 await new Promise(r=>setTimeout(r,100));
 check(!!$('#open-upload') && !!$('#fix-open'),'application loaded and controls visible');
 state={state:'running',buildId:'new',watching:true,elapsed:21};await w.pollStatus();
 check($('#auto-refresh-text').textContent.includes('در حال ساخت'),'running status shown');
 state={state:'error',buildId:'old',watching:true,error:'خطای آزمایشی'};await w.pollStatus();
 check($('#update-banner').classList.contains('show') && $('#update-banner-text').textContent.includes('خطای آزمایشی'),'build error visible');
 offline=true;await w.pollStatus();await w.pollStatus();await w.pollStatus();
 check($('#auto-refresh-text').textContent.includes('قطع') && $('#update-banner-text').textContent.includes('قطع'),'disconnected server is not shown as endlessly building');
 dom.window.close();
})().catch(e=>{console.error(e);process.exitCode=1;dom.window.close()});
