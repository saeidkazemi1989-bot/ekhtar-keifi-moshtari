"""End-to-end upload test against an isolated copy and a real local server.

Usage: python packaging/test_updates.py [app-folder]. On Windows the copy's
bundled runtime is used. No real user data is edited.
"""
from __future__ import annotations
import json
from contextlib import closing
import os
import re
import shutil
import sqlite3
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SOURCE = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]


def copy_app(dest):
    for d in ('src', 'output', 'data'):
        if (SOURCE / d).exists():
            shutil.copytree(SOURCE / d, dest / d, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.building-*', 'backups', 'inputs', 'اصلاح ریشه و قطعه.json', '8d-forms.json'))
    for p in SOURCE.iterdir():
        if p.is_file() and (p.name in ('build_report.py', 'serve.py') or p.suffix.lower() in ('.xlsx','.docx')):
            shutil.copy2(p, dest / p.name)
    if (SOURCE / 'runtime').exists():
        shutil.copytree(SOURCE / 'runtime', dest / 'runtime')


def main():
    import openpyxl
    with tempfile.TemporaryDirectory(prefix='ekhtar-test-') as tmp:
        app = Path(tmp) / 'app'; app.mkdir(); copy_app(app)
        python = app / 'runtime' / 'python.exe' if sys.platform == 'win32' and (app / 'runtime').exists() else Path(sys.executable)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0)); port=s.getsockname()[1]
        base=f'http://127.0.0.1:{port}/'
        env={**os.environ, 'PYTHONIOENCODING':'utf-8'}
        server_log = (app / 'server-test.log').open('w', encoding='utf-8')
        process=subprocess.Popen([str(python), 'serve.py', '--host','127.0.0.1','--port',str(port),'--no-browser'], cwd=app, env=env, stdout=server_log, stderr=subprocess.STDOUT)
        def get(path):
            with urllib.request.urlopen(base+path, timeout=15) as r: return json.load(r)
        def upload(key, path):
            req=urllib.request.Request(base+'api/inputs/upload', data=path.read_bytes(), method='POST', headers={'X-Input-Key':key,'X-File-Name':urllib.parse.quote(path.name),'Content-Type':'application/octet-stream'})
            with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)
        def wait_build():
            end=time.monotonic()+600; starts=set()
            while time.monotonic()<end:
                state=get('api/status')
                if state['state']=='running': starts.add(state['started'])
                elif state['state']=='done': return state, starts
                elif state['state']=='error': raise RuntimeError(state.get('error','build error')+'\n'+state.get('log',''))
                time.sleep(.4)
            raise TimeoutError('build did not finish')
        def data():
            with urllib.request.urlopen(base+'dashboard-data.js?test='+str(time.time()),timeout=30) as r: raw=r.read().decode('utf-8')
            return json.loads(raw.split('window.DASHBOARD_DATA = ',1)[1].strip().removesuffix(';'))
        try:
            for _ in range(100):
                if process.poll() is not None: raise RuntimeError('server exited')
                try: get('api/status'); break
                except OSError: time.sleep(.2)
            else: raise TimeoutError('server not available')
            before=data(); old_count=len(before['warnings'])
            cache_file=app/'data'/'cache'/'warning-mapping.sqlite3'
            with closing(sqlite3.connect(cache_file)) as db: cached_before=db.execute('SELECT COUNT(*) FROM mapped').fetchone()[0]
            wb=openpyxl.load_workbook(app/'گزارش اخطار کيفي (3).xlsx')
            ws=wb['گزارش اخطار کيفي']; header=[c.value for c in ws[1]]
            serial_col=header.index('سريال اخطار')+1; make_col=header.index('گروه ساخت')+1
            old_serial=int(ws.cell(2,serial_col).value)
            new_serial=max(int(r[serial_col-1]) for r in ws.iter_rows(min_row=2,values_only=True) if isinstance(r[serial_col-1],(int,float)))+1000
            copied=[c.value for c in ws[2]]; copied[serial_col-1]=new_serial
            ws.cell(2,make_col).value='تست تغییر قدیمی'
            ws.append(copied)
            warnings_file=app/'updated-warnings.xlsx'; wb.save(warnings_file); wb.close()
            wb=openpyxl.load_workbook(app/'C_Plus_405(20).xlsx'); ws=wb['اخطار']
            heads=[c.value for c in ws[1]]
            review_ids={r['id'] for r in before['warnings']}
            serial_index=heads.index('سريال')+1
            row_number=next(i for i in range(2,ws.max_row+1) if ws.cell(i,serial_index).value in review_ids)
            review_serial=int(ws.cell(row_number,serial_index).value)
            values=[c.value for c in ws[row_number]]
            values[heads.index('سريال')]=new_serial
            values[heads.index('آنالیز علت ایراد')]='اتصالی تست قطعه'
            values[heads.index('منشاء ایراد')]='تولید'
            ws.cell(row_number,heads.index('آنالیز علت ایراد')+1).value='ریشه به‌روزشدهٔ آزمون'
            ws.cell(row_number,heads.index('منشاء ایراد')+1).value='مواد اولیه'
            ws.append(values)
            review_file=app/'updated-review.xlsx'; wb.save(review_file); wb.close()
            # Several complete snapshots arrive while the first build is running.
            for key,path in [('warnings',warnings_file),('review',review_file),('listdata',app/'ListData - 2026-10-21T094225.228.xlsx'),('catalog',app/'گروه بندی محصولات.xlsx')]:
                assert upload(key,path)['ok'], key
            status,starts=wait_build()
            result=data(); rows={r['id']:r for r in result['warnings']}
            assert len(rows)==old_count+1, (old_count,len(rows))
            assert rows[old_serial]['make']=='تست تغییر قدیمی'
            assert new_serial in rows and rows[new_serial]['hasReview'] and rows[new_serial]['cause']=='اتصالی تست قطعه'
            assert rows[new_serial]['process']=='تولید'
            assert rows[review_serial]['cause']=='ریشه به‌روزشدهٔ آزمون' and rows[review_serial]['process']=='مواد اولیه'
            assert len(starts)<=2, f'unexpected duplicate builds: {len(starts)}'
            log=status.get('log','')
            with closing(sqlite3.connect(cache_file)) as db: cached_after=db.execute('SELECT COUNT(*) FROM mapped').fetchone()[0]
            assert cached_after==cached_before+2, (cached_before,cached_after,log[-4000:])
            print('PASS: 4 uploads, new row, changed row, review merge, reuse and bounded queue', 'builds=',len(starts), flush=True)
            # Recompute the updated snapshot without cache and compare each mapped field.
            compare_code = r"""import sys
sys.path.insert(0, '.')
import pandas as pd
from pathlib import Path
from src.catalog import load_catalog
from src.mapper import ProductMapper,enrich_warnings
from src.incremental import mapping_namespace,enrich_cached
w=pd.read_excel('updated-warnings.xlsx',sheet_name='گزارش اخطار کيفي')
l=Path('ListData - 2026-10-21T094225.228.xlsx'); c=Path('گروه بندی محصولات.xlsx')
m=ProductMapper(l,load_catalog(c))
d=[l,c]+[Path('src')/n for n in ('mapper.py','catalog.py','taxonomy.py','normalize.py')]
a=enrich_warnings(w,m)
b,reused,computed=enrich_cached(w,m,mapping_namespace(w,d),Path('data/cache/warning-mapping.sqlite3'))
pd.testing.assert_frame_equal(a,b,check_dtype=False)
assert reused==len(w) and computed==0,(reused,computed)
"""
            subprocess.run([str(python),'-c',compare_code],cwd=app,env=env,check=True,timeout=120)
            print('PASS: cached result equals full recomputation of changed snapshot',flush=True)
            # A corrupt file must not become the active input or damage the last report.
            active=get('api/inputs')['inputs']; old_id=status['buildId']
            bad=app/'bad.xlsx'; bad.write_bytes(b'PK\x03\x04broken')
            try: upload('warnings',bad); raise AssertionError('corrupt file accepted')
            except urllib.error.HTTPError as exc: assert exc.code==400
            assert get('api/inputs')['inputs']==active
            assert get('api/status')['buildId']==old_id
            # An XLSX without the required worksheet is rejected before replacing the active file.
            wb=openpyxl.Workbook();wb.active.title='incorrect';wrong=app/'wrong-sheet.xlsx';wb.save(wrong);wb.close()
            try: upload('warnings',wrong); raise AssertionError('wrong worksheet accepted')
            except urllib.error.HTTPError as exc: assert exc.code==400
            assert get('api/inputs')['inputs']==active
            # A syntactically valid file with duplicated serials fails during the build.
            # The previous published dashboard must remain intact.
            wb=openpyxl.load_workbook(warnings_file); ws=wb['گزارش اخطار کيفي']
            ws.append([c.value for c in ws[2]])
            invalid=app/'duplicate-serial.xlsx';wb.save(invalid);wb.close()
            assert upload('warnings',invalid)['ok']
            end=time.monotonic()+120
            while time.monotonic()<end:
                state=get('api/status')
                if state['state']=='error':break
                time.sleep(.4)
            else: raise AssertionError('invalid sheet did not report an error')
            assert state['buildId']==old_id and len(data()['warnings'])==old_count+1
            print('PASS: invalid uploads report error and keep previous published dashboard', flush=True)
            assert upload('warnings',warnings_file)['ok']
            state,_=wait_build()
            assert len(data()['warnings'])==old_count+1
            print('PASS: recovery after failed update',flush=True)
        finally:
            process.terminate()
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
            server_log.close()

if __name__=='__main__':
    try:
        main()
    except BaseException:
        import traceback
        details = traceback.format_exc().encode('ascii', 'backslashreplace').decode('ascii')
        # CI annotations remain accessible even where full build logs cannot be downloaded.
        if os.environ.get('GITHUB_ACTIONS'):
            print('::error::' + details.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A'), flush=True)
        print(details, file=sys.stderr)
        raise SystemExit(1)
