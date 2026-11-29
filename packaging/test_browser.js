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
  const server=spawn(python,['serve.py','--host','127.0.0.1','--port',String(port),'--no-browser','--no-watch'],{cwd:app,env:{...process.env,PYTHONIOENCODING:'utf-8'},stdio:'ignore'});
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
    await page.locator('#up-file-warnings').waitFor();
    const response=page.waitForResponse(r=>r.url().endsWith('/api/inputs/upload') && r.request().method()==='POST');
    await page.locator('#up-file-warnings').setInputFiles(newfile);
    const uploaded=await response;
    if(!uploaded.ok()) throw Error('Upload failed: '+await uploaded.text());
    await page.waitForFunction(n=>window.DASHBOARD_DATA && window.DASHBOARD_DATA.warnings.length===n+1,initial,{timeout:180000});
    if(!await page.evaluate(()=>window.DASHBOARD_DATA.warnings.some(r=>r.id===900000123))) throw Error('New warning missing');
    if(errors.length) throw Error('Browser errors: '+errors.join('; '));
    console.log('PASS: real Chromium upload, rebuild and automatic reload with new warning');
  } finally {
    if(browser) await browser.close();
    server.kill();
    await new Promise(resolve=>{if(server.exitCode!==null) resolve();else server.once('exit',resolve)});
    fs.rmSync(temporary,{recursive:true,force:true});
  }
}
main().catch(e=>{console.error(e);process.exitCode=1});
