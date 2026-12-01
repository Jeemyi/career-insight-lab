"""Single-owner research backend. Run exactly one process/instance."""
import os, json, sqlite3, threading, time, uuid, secrets, re, unicodedata, hashlib, base64, logging
from urllib.parse import urlencode
import requests
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from research_engine import VERSION, utc, digest, search, prompt_stage, combined

class JobInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(min_length=1,max_length=80,pattern=r'^[A-Za-z0-9_-]+$')
    company:str=Field(min_length=1,max_length=160)
    title:str=Field(min_length=1,max_length=350)
    url:str=Field(default='',max_length=1600)
    apply_url:str=Field(default='',max_length=1600)
    posted:str=Field(default='',max_length=30)
    signature:str=Field(default='',max_length=128)
    evidence:list[str]=Field(default_factory=list,max_length=30)
    attachments:list[str]=Field(default_factory=list,max_length=30)
    questions:list[str]=Field(default_factory=list,max_length=30)
    force:bool=False

    def public(self):
        d=self.model_dump(exclude={'force','questions'}); d['company']=d['company'].strip(); d['title']=d['title'].strip()
        if not d['company'] or not d['title']: raise HTTPException(422,'회사명/공고 제목이 필요합니다.')
        for k in ('evidence','attachments'): d[k]=[x[:1200] for x in d[k]]
        return d

def company_key(name):
    # Keep legal suffixes: two distinct entities must not be merged by loose matching.
    return digest(unicodedata.normalize('NFKC',name).strip().casefold())

def fresh(at,days):
    return datetime.fromisoformat(at)>=datetime.now(timezone.utc)-timedelta(days=days)

def encode(x):return json.dumps(x,ensure_ascii=False)

class Repository:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, job_id TEXT NOT NULL, fingerprint TEXT NOT NULL, input TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, result TEXT, error TEXT, force INTEGER NOT NULL, partial TEXT NOT NULL DEFAULT '{}');
            CREATE INDEX IF NOT EXISTS runs_job ON runs(job_id,created);
            CREATE TABLE IF NOT EXISTS companies(key TEXT NOT NULL, at TEXT NOT NULL, version TEXT NOT NULL, model TEXT NOT NULL, report TEXT NOT NULL, PRIMARY KEY(key,at));''')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=20);c.row_factory=sqlite3.Row
        try:
            yield c;c.commit()
        except Exception:c.rollback();raise
        finally:c.close()
    def recover(self):
        with self.db() as c:c.execute("UPDATE runs SET state='failed',stage='중단',error='서버 재시작으로 중단됨. 이전 결과는 보존됨.',updated=? WHERE state='running'",(utc(),))
    def submit(self,p,force=False):
        fp=digest([VERSION,os.getenv('OPENAI_MODEL',''),p]); now=utc()
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute("SELECT * FROM runs WHERE job_id=? AND state IN ('queued','running') ORDER BY created DESC LIMIT 1",(p['id'],)).fetchone()
            if row:return self.view(row)
            row=c.execute("SELECT * FROM runs WHERE fingerprint=? AND state='done' ORDER BY created DESC LIMIT 1",(fp,)).fetchone()
            if not force and row and fresh(row['updated'],7):return self.view(row,reused=True)
            # Limit new paid jobs, including failed attempts; reset daily in UTC.
            count=c.execute('SELECT COUNT(*) FROM runs WHERE created>=?',(now[:10],)).fetchone()[0]
            if count>=int(os.getenv('RESEARCH_DAILY_LIMIT','5')):raise HTTPException(429,'일일 신규 조사 횟수 제한에 도달했습니다.')
            if c.execute("SELECT COUNT(*) FROM runs WHERE state IN ('queued','running')").fetchone()[0]>=3:raise HTTPException(429,'대기 작업이 많습니다. 완료 후 요청하세요.')
            rid=uuid.uuid4().hex
            c.execute('INSERT INTO runs(id,job_id,fingerprint,input,state,stage,created,updated,force) VALUES(?,?,?,?,?,?,?,?,?)',(rid,p['id'],fp,encode(p),'queued','대기 중',now,now,int(force)))
            return self.view(c.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone())
    def view(self,row,reused=False):
        d={k:row[k] for k in ('id','job_id','state','stage','created','updated','error')};d['reused']=reused;d['result']=json.loads(row['result']) if row['result'] else None
        return d
    def get(self,rid):
        with self.db() as c:
            row=c.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone()
            if not row:raise HTTPException(404,'조사 기록 없음')
            return self.view(row)
    def history(self,jid):
        with self.db() as c:
            rows=c.execute('SELECT id,job_id,state,stage,created,updated,error FROM runs WHERE job_id=? ORDER BY created DESC LIMIT 30',(jid,)).fetchall()
            return [dict(r) for r in rows]
    def company(self,key):
        with self.db() as c:
            r=c.execute('SELECT * FROM companies WHERE key=? AND version=? AND model=? ORDER BY at DESC LIMIT 1',(key,VERSION,os.getenv('OPENAI_MODEL',''))).fetchone()
            return json.loads(r['report']) if r and fresh(r['at'],30) else None
    def company_save(self,key,report):
        with self.db() as c:c.execute('INSERT INTO companies VALUES(?,?,?,?,?)',(key,report['at'],VERSION,os.getenv('OPENAI_MODEL',''),encode(report)))
    def claim(self):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');r=c.execute("SELECT * FROM runs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
            if r:c.execute("UPDATE runs SET state='running',stage='조사 시작',updated=? WHERE id=?",(utc(),r['id']))
            return dict(r) if r else None
    def progress(self,rid,stage,partial):
        with self.db() as c:c.execute('UPDATE runs SET stage=?,partial=?,updated=? WHERE id=?',(stage,encode(partial),utc(),rid))
    def finish(self,rid,result):
        with self.db() as c:c.execute("UPDATE runs SET state='done',stage='조사 완료',result=?,updated=? WHERE id=?",(encode(result),utc(),rid))
    def fail(self,rid,msg):
        with self.db() as c:c.execute("UPDATE runs SET state='failed',stage='조사 실패',error=?,updated=? WHERE id=?",(msg[:300],utc(),rid))
    def backup(self):
        with self.db() as c:return {'version':VERSION,'runs':[dict(r) for r in c.execute('SELECT * FROM runs')],'companies':[dict(r) for r in c.execute('SELECT * FROM companies')]}

def perform(repo,row,request=None):
    rid=row['id']; p=json.loads(row['input']); partial={}; ck=company_key(p['company'])
    def stage(label,scope,phase,info,earlier=None,company=None):
        repo.progress(rid,label,partial)
        prompt=prompt_stage(scope,phase,info,earlier,company)
        effort='medium' if phase==1 else 'high'
        res=search(prompt,effort=effort) if request is None else request(prompt)
        partial[label]=res;repo.progress(rid,label+' 완료',partial);return res
    company=repo.company(ck) if not row['force'] else None; reused=company is not None
    if company is None:
        info={'company':p['company'],'reference_job_url':p['url']}
        c1=stage('기업·산업 1차 조사','company',1,info)
        company=stage('기업·산업 2차 조사','company',2,info,c1);repo.company_save(ck,company)
    r1=stage('직무 1차 조사','role',1,p,company=company)
    role=stage('직무 2차 조사 및 검수','role',2,p,r1,company)
    report={'company':p['company'],'title':p['title'],'at':utc(),'company_report':company,'company_reused':reused,'role_report':role,'input':p,'model':os.getenv('OPENAI_MODEL',''),'version':VERSION}
    report['markdown']=combined(report);repo.finish(rid,report)

def worker(repo,stop):
    while not stop.is_set():
        row=repo.claim()
        if not row:stop.wait(1);continue
        try:perform(repo,row)
        except Exception as e:repo.fail(row['id'],str(e) if isinstance(e,RuntimeError) else '연결 또는 서버 오류. API 설정과 서버 로그를 확인하세요.')

# Single-owner Gmail OAuth, online access only. Tokens are handed to the same browser once.
GMAIL_SCOPE = 'https://www.googleapis.com/auth/gmail.readonly'
GMAIL_REDIRECT = 'https://career-insight-lab.onrender.com/api/gmail/callback'
GMAIL_RETURN = 'https://jeemyi.github.io/career-insight-lab/?gmail_return=1#settings'

class GmailCallbackLogFilter(logging.Filter):
    def filter(self, record):
        return '/api/gmail/callback' not in record.getMessage()

logging.getLogger('uvicorn.access').addFilter(GmailCallbackLogFilter())

def install_gmail(app, auth):
    pending = {}
    lock = threading.Lock()
    def clean():
        now=time.monotonic()
        for key in list(pending):
            if pending[key]['until'] <= now: pending.pop(key,None)
    def result(payload, status=200):
        return JSONResponse(payload,status_code=status,headers={'Cache-Control':'no-store','Pragma':'no-cache','Referrer-Policy':'no-referrer'})
    def back():
        return RedirectResponse(GMAIL_RETURN,status_code=303,headers={'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})
    class Ticket(BaseModel):
        state: str=Field(min_length=32,max_length=128)
        proof: str=Field(min_length=32,max_length=128)
    class Revoke(BaseModel):
        token: str=Field(min_length=10,max_length=4096)
    @app.post('/api/gmail/start',dependencies=[Depends(auth)])
    def gmail_start():
        cid=os.getenv('GMAIL_CLIENT_ID','').strip(); secret=os.getenv('GMAIL_CLIENT_SECRET','').strip()
        if not cid.endswith('.apps.googleusercontent.com') or not secret:
            raise HTTPException(503,'Render에 GMAIL_CLIENT_ID 및 GMAIL_CLIENT_SECRET 설정 필요')
        state=secrets.token_urlsafe(32); proof=secrets.token_urlsafe(32); verifier=secrets.token_urlsafe(64)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        with lock:
            clean()
            if len(pending)>=10: raise HTTPException(429,'인증 시도가 너무 많습니다. 잠시 후 다시 연결하세요.')
            pending[state]={'proof':proof,'verifier':verifier,'until':time.monotonic()+900,'status':'waiting','cid':cid}
        params={'client_id':cid,'redirect_uri':GMAIL_REDIRECT,'response_type':'code','scope':GMAIL_SCOPE,'state':state,'access_type':'online','prompt':'consent select_account','include_granted_scopes':'false','code_challenge':challenge,'code_challenge_method':'S256'}
        return result({'url':'https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(params),'state':state,'proof':proof})
    @app.get('/api/gmail/callback')
    def gmail_callback(state:str='',code:str='',error:str=''):
        with lock:
            clean(); item=pending.get(state)
            if not item or item['status']!='waiting':return back()
            item['status']='exchanging'
        out={'error':'Google 인증 실패'}
        if error:
            out={'error':'Google 인증이 취소되었거나 권한이 거부되었습니다.'}
        elif code and len(code)<=8192:
            try:
                r=requests.post('https://oauth2.googleapis.com/token',data={'client_id':item['cid'],'client_secret':os.getenv('GMAIL_CLIENT_SECRET','').strip(),'code':code,'grant_type':'authorization_code','redirect_uri':GMAIL_REDIRECT,'code_verifier':item['verifier']},timeout=25,allow_redirects=False)
                d=r.json()
                if r.ok and d.get('access_token') and GMAIL_SCOPE in d.get('scope','').split():
                    out={'access_token':d['access_token'],'expires_in':min(3600,int(d.get('expires_in',3600)))}
                elif r.ok:out={'error':'Gmail 읽기 전용 권한이 승인되지 않았습니다.'}
                else:out={'error':'Google 토큰 교환 실패 (HTTP '+str(r.status_code)+'). 클라이언트 보안 비밀번호와 리디렉션 URI를 확인하세요.'}
            except Exception:out={'error':'Google 토큰 교환 연결 실패. 다시 연결하세요.'}
        with lock:
            if pending.get(state) is item:
                item.update(status='done',out=out,until=time.monotonic()+180)
                item.pop('verifier',None)
        return back()
    @app.post('/api/gmail/finish',dependencies=[Depends(auth)])
    def gmail_finish(t:Ticket):
        with lock:
            clean(); item=pending.get(t.state)
            if not item or not secrets.compare_digest(item['proof'],t.proof):raise HTTPException(400,'인증 세션이 만료되었거나 일치하지 않습니다. 다시 연결하세요.')
            if item['status']!='done':raise HTTPException(409,'Google 인증이 완료되지 않았습니다.')
            pending.pop(t.state,None); out=item['out']
        if 'error' in out:return result({'detail':out['error']},400)
        return result(out)
    @app.post('/api/gmail/revoke',dependencies=[Depends(auth)])
    def gmail_revoke(t:Revoke):
        try:
            r=requests.post('https://oauth2.googleapis.com/revoke',data={'token':t.token},timeout=15,allow_redirects=False)
            return result({'revoked':r.ok})
        except requests.RequestException:return result({'revoked':False})

def create_app(repo=None,run_worker=True):
    @asynccontextmanager
    async def lifespan(app):
        app.state.repo=repo or Repository(os.getenv('CAREER_DB','private/research.sqlite3'))
        stop=threading.Event();thread=None
        if run_worker:
            app.state.repo.recover();thread=threading.Thread(target=worker,args=(app.state.repo,stop),daemon=True);thread.start()
        yield
        stop.set()
        if thread:thread.join(2)
    app=FastAPI(title='Career Lab Research',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    origins=[s.strip().rstrip('/') for s in os.getenv('CAREER_ALLOWED_ORIGINS','http://localhost:8000,http://127.0.0.1:8000').split(',') if s.strip() and s.strip()!='*']
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type'],allow_credentials=False)
    def auth(authorization:str=Header(default='')):
        token=os.getenv('CAREER_ACCESS_TOKEN','')
        if len(token)<32:raise HTTPException(503,'서버 접근 코드 설정 필요')
        if not secrets.compare_digest(authorization.encode(),('Bearer '+token).encode()):raise HTTPException(401,'접근 코드가 올바르지 않습니다.')
    install_gmail(app, auth)
    @app.get('/health')
    def health():return {'ok':True,'version':VERSION}
    @app.get('/api/config',dependencies=[Depends(auth)])
    def config():return {'ready':bool(os.getenv('OPENAI_API_KEY') and os.getenv('OPENAI_MODEL')),'model':os.getenv('OPENAI_MODEL',''),'daily_limit':int(os.getenv('RESEARCH_DAILY_LIMIT','5'))}
    @app.post('/api/research',dependencies=[Depends(auth)])
    def start(p:JobInput):
        if not os.getenv('OPENAI_API_KEY') or not os.getenv('OPENAI_MODEL'):raise HTTPException(503,'서버 API 키 및 모델 설정 필요')
        return app.state.repo.submit(p.public(),p.force)
    @app.get('/api/research/{rid}',dependencies=[Depends(auth)])
    def get(rid:str):return app.state.repo.get(rid)
    @app.get('/api/jobs/{jid}/research',dependencies=[Depends(auth)])
    def history(jid:str):return app.state.repo.history(jid)
    @app.get('/api/backup',dependencies=[Depends(auth)])
    def backup():return app.state.repo.backup()
    return app
app=create_app()
