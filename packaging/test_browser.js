/* Real Chromium test of file selection, upload, automatic rebuild and reload.
   Run from the repo root on a Windows runner with playwright-core installed. */
const {chromium} = require('playwright-core');
const fs = require('fs');
const os = require('os');
const path = require('path');
const net = require('net');
const {spawn, execFileSync} = require('child_process');

async function main(){
  const temporary=fs.mkdtempSync(path.join(os.tmpdir(),'ekhtar-ui-'));
  const app=path.join(temporary,'app');
  const source=path.resolve('portable-windows');
  fs.cpSync(source,app,{recursive:true});
  const python=path.join(app,'runtime','python.exe');
  const newfile=path.join(app,'browser-test.xlsx');
  const code=`import openpyxl,sys\nw=openpyxl.load_workbook(sys.argv[1]);s=w['گزارش اخطار کيفي'];h=[c.value for c in s[1]];i=h.index('سريال اخطار');r=[c.value for c in s[2]];r[i]=900000123;s.append(r);w.save(sys.argv[2])`;
  execFileSync(python,['-c',code,path.join(app,'گزارش اخطار کيفي (3).xlsx'),newfile],{cwd:app,env:{...process.env,PYTHONIOENCODING:'utf-8'}});
  const listener=net.createServer();
  await new Promise((resolve,reject)=>listener.once('error',reject).listen(0,'127.0.0.1',resolve));
  const port=listener.address().port;
  await new Promise(resolve=>listener.close(resolve));
  const base=`http://127.0.0.1:${port}/`;
  const logPath=path.join(temporary,'server.log'), logFd=fs.openSync(logPath,'w');
  const server=spawn(python,['serve.py','--host','127.0.0.1','--port',String(port),'--no-browser','--no-watch'],{cwd:app,env:{...process.env,PYTHONIOENCODING:'utf-8'},stdio:['ignore',logFd,logFd]});
  let browser;
  try{
    for(let n=0;n<100;n++){
      if(server.exitCode!==null) throw Error('server exited');
      try {const r=await fetch(base+'api/status');if(r.ok)break;}catch(e){}
      await new Promise(r=>setTimeout(r,200));
    }
    const chrome=path.join(process.env.PROGRAMFILES,'Google','Chrome','Application','chrome.exe');
    browser=await chromium.launch({executablePath:chrome,headless:true});
    const page=await browser.newPage();
    const errors=[]; page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base,{waitUntil:'load'});
    const initial=await page.evaluate(()=>window.DASHBOARD_DATA.warnings.length);
    await page.locator('#open-upload').click();
    const pick=page.locator('[data-pick="warnings"]');
    await pick.waitFor({state:'visible'});
    const chooserPromise=page.waitForEvent('filechooser');
    await pick.click();
    const chooser=await chooserPromise;
    const response=page.waitForResponse(r=>r.url().endsWith('/api/inputs/upload') && r.request().method()==='POST');
    await chooser.setFiles(newfile);
    const uploaded=await response;
    if(!uploaded.ok()) throw Error('Upload failed: '+await uploaded.text());
    await page.waitForFunction(n=>window.DASHBOARD_DATA && window.DASHBOARD_DATA.warnings.length===n+1,initial,{timeout:180000});
    if(!await page.evaluate(()=>window.DASHBOARD_DATA.warnings.some(r=>r.id===900000123))) throw Error('New warning missing');
    if(errors.length) throw Error('Browser errors: '+errors.join('; '));
    console.log('PASS: real Chromium upload, rebuild and automatic reload with new warning');
  } catch (e) {
    try { e.message += '\nSERVER STATUS: '+await (await fetch(base+'api/status')).text(); } catch (_) {}
    try { e.message += '\nSERVER LOG: '+fs.readFileSync(logPath,'utf8').slice(-4000); } catch (_) {}
    throw e;
  } finally {
    if(browser) await browser.close();
    server.kill();
    await new Promise(resolve=>{if(server.exitCode!==null) resolve();else server.once('exit',resolve)});
    fs.closeSync(logFd);
    fs.rmSync(temporary,{recursive:true,force:true,maxRetries:5,retryDelay:500});
  }
}
main().catch(e=>{const details=String(e.stack||e);if(process.env.GITHUB_ACTIONS)console.log('::error::'+details.replace(/%/g,'%25').replace(/\r/g,'%0D').replace(/\n/g,'%0A'));console.error(details);process.exitCode=1});
