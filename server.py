"""Single-owner research backend. Run exactly one process/instance."""
import os, json, sqlite3, threading, time, uuid, secrets, re, unicodedata, hashlib, base64, logging
from urllib.parse import urlencode
import requests
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from research_engine import VERSION, utc, digest, search, prompt_stage, combined
from posting_reader import read_posting, PostingError

class PostingReadInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    url:str=Field(min_length=1,max_length=1600)
    title:str=Field(min_length=1,max_length=350)
    company:str=Field(min_length=1,max_length=160)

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
            CREATE TABLE IF NOT EXISTS personal_sync(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL);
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
            count=c.execute('SELECT COUNT(*) AS n FROM runs WHERE created>=?',(now[:10],)).fetchone()['n']
            if count>=int(os.getenv('RESEARCH_DAILY_LIMIT','5')):raise HTTPException(429,'일일 신규 조사 횟수 제한에 도달했습니다.')
            if c.execute("SELECT COUNT(*) AS n FROM runs WHERE state IN ('queued','running')").fetchone()['n']>=3:raise HTTPException(429,'대기 작업이 많습니다. 완료 후 요청하세요.')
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
        with self.db() as c:c.execute('INSERT INTO companies VALUES(?,?,?,?,?) ON CONFLICT(key,at) DO NOTHING',(key,report['at'],VERSION,os.getenv('OPENAI_MODEL',''),encode(report)))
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


    def import_completed(self,rid,p,report,created,updated):
        fp=digest([report['version'],report['model'],p])
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone()
            if row:
                if row['state']!='done':raise HTTPException(409,'같은 ID의 완료되지 않은 조사 기록이 있습니다.')
                return {'id':rid,'imported':False}
            c.execute('INSERT INTO runs(id,job_id,fingerprint,input,state,stage,created,updated,result,force) VALUES(?,?,?,?,?,?,?,?,?,?)',(rid,p['id'],fp,encode(p),'done','조사 완료 (브라우저 이전)',created,updated,encode(report),0))
            return {'id':rid,'imported':True}

    durable = False
    def personal(self):
        with self.db() as c:
            r=c.execute('SELECT revision,payload FROM personal_sync WHERE id=1').fetchone()
            return {'revision':r['revision'],'data':json.loads(r['payload'])} if r else {'revision':0,'data':{}}
    def personal_write(self,revision,data):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            r=c.execute('SELECT revision,payload FROM personal_sync WHERE id=1').fetchone()
            current=r['revision'] if r else 0
            if current!=revision:
                raise HTTPException(409,'다른 기기의 변경 사항이 있습니다. 다시 동기화하세요.')
            if r and json.loads(r['payload'])==data:return {'revision':current,'data':data}
            c.execute('INSERT INTO personal_sync(id,revision,payload) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,payload=excluded.payload',(current+1,encode(data)))
            return {'revision':current+1,'data':data}

def db_error_category(exc):
    # Classify only: never emit the driver message, URI, password, or exception chain.
    text=str(exc).casefold()
    state=getattr(exc,'sqlstate',None)
    if state=='28P01' or 'password authentication failed' in text:
        return 'AUTH_PASSWORD'
    if 'tenant or user not found' in text or 'tenant/user' in text or 'tenant not found' in text:
        return 'POOLER_PROJECT_OR_HOST'
    if 'circuit breaker' in text or 'too many authentication' in text:
        return 'POOLER_AUTH_LIMIT'
    if 'certificate' in text or 'sslrootcert' in text or 'ssl error' in text or 'tls' in text:
        return 'TLS_CERTIFICATE'
    if 'invalid connection' in text or 'invalid uri' in text or 'invalid percent' in text or 'missing "="' in text or 'invalid integer value' in text:
        return 'CONNECTION_URI'
    if 'could not translate host' in text or 'name or service not known' in text or 'getaddrinfo' in text or 'name resolution' in text:
        return 'DNS_HOST'
    if 'timeout' in text or 'timed out' in text:
        return 'NETWORK_TIMEOUT'
    if 'connection refused' in text or 'network is unreachable' in text or 'no route to host' in text:
        return 'NETWORK_CONNECTION'
    if state=='42501' or 'permission denied' in text:
        return 'DB_PERMISSION'
    if isinstance(exc,ImportError):return 'DRIVER_IMPORT'
    if isinstance(state,str) and re.fullmatch(r'[0-9A-Z]{5}',state):
        return 'POSTGRES_SQLSTATE_'+state
    return 'UNCLASSIFIED'

class PGAdapter:
    def __init__(self,conn):self.conn=conn
    def execute(self,sql,args=()):
        if sql=='BEGIN IMMEDIATE':return self.conn.execute('SELECT pg_advisory_xact_lock(673882901)')
        return self.conn.execute(sql.replace('?', '%s'),args)

class PostgresRepository(Repository):
    """Same research operations, but all committed rows are on Supabase Postgres."""
    durable=True
    def __init__(self,dsn):
        self.dsn=dsn
        with self.db(init=True) as c:
            c.execute('CREATE SCHEMA IF NOT EXISTS career_private')
            c.execute('REVOKE ALL ON SCHEMA career_private FROM PUBLIC')
            c.execute('SET LOCAL search_path TO career_private, pg_catalog')
            c.execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, job_id TEXT NOT NULL, fingerprint TEXT NOT NULL, input TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, result TEXT, error TEXT, force INTEGER NOT NULL, partial TEXT NOT NULL DEFAULT '{}')")
            c.execute('CREATE INDEX IF NOT EXISTS runs_job ON runs(job_id,created)')
            c.execute('CREATE TABLE IF NOT EXISTS companies(key TEXT NOT NULL, at TEXT NOT NULL, version TEXT NOT NULL, model TEXT NOT NULL, report TEXT NOT NULL, PRIMARY KEY(key,at))')
            c.execute('CREATE TABLE IF NOT EXISTS personal_sync(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)')
            # These tables are not in the public Data API schema; no browser DB keys.
            for table in ('runs','companies','personal_sync'):
                c.execute('ALTER TABLE '+table+' ENABLE ROW LEVEL SECURITY')
    @contextmanager
    def db(self,init=False):
        import psycopg
        from psycopg.rows import dict_row
        # System CA verification, not merely an encrypted but unverified connection.
        import certifi
        ca=os.getenv('SUPABASE_DB_CA_PEM','').strip()
        cafile=certifi.where()
        if ca:
            import tempfile
            # Optional official Supabase CA when the system trust bundle does not suffice.
            cafile=str(Path(tempfile.gettempdir())/'career-supabase-ca.pem')
            Path(cafile).write_text(ca+'\n',encoding='utf-8')
        with psycopg.connect(self.dsn,sslmode='verify-full',sslrootcert=cafile,connect_timeout=10,row_factory=dict_row,prepare_threshold=None) as conn:
            if not init:conn.execute('SET LOCAL search_path TO career_private, pg_catalog')
            yield PGAdapter(conn)

# No private experience, raw Gmail data, credentials or submitted essays in sync.
SYNC_FIELDS={'snapshot','status','appliedAt','appliedVia','read','star','listHidden','decision','deadline','memo','migratedAliases','researchRun','researchSavedAt','researchReportAt'}
SYNC_JOB_FIELDS={'id','company','title','roles','url','apply_url','source','source_url','official_url','verification','posted','deadline','deadline_type','status','reason','evidence','attachments','first_seen','alias_ids','signature','archived','identity','role','role_group','posting_id','group_id'}

def validate_sync(data):
    if not isinstance(data,dict) or len(data)>30000:raise HTTPException(422,'동기화 기록 형식 오류')
    if len(encode(data).encode('utf-8'))>6_000_000:raise HTTPException(413,'동기화 자료가 6MB를 초과합니다. 개인 백업을 이용하세요.')
    for key,value in data.items():
        parts=key.split('/')
        if len(parts) not in (2,3) or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}',parts[1]) or parts[1] in ('__proto__','constructor','prototype'):raise HTTPException(422,'동기화 기록 ID 오류')
        if parts[0]=='r' and len(parts)==3 and parts[2] in SYNC_FIELDS:
            if parts[2]=='snapshot' and (not isinstance(value,dict) or set(value)-SYNC_JOB_FIELDS):raise HTTPException(422,'동기화 공고 형식 오류')
        elif parts[0]=='m' and len(parts)==2 and isinstance(value,dict) and not set(value)-SYNC_JOB_FIELDS:pass
        else:raise HTTPException(422,'지원하지 않는 동기화 항목')
    return data

class SyncInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:int=Field(ge=0)
    data:dict


def perform(repo,row,request=None):
    def persist(fn,*args):
        for attempt in range(5):
            try:return fn(*args)
            except Exception:
                if not repo.durable or attempt==4:raise
                time.sleep(min(2**attempt,8))
    rid=row['id']; p=json.loads(row['input']); partial={}; ck=company_key(p['company'])
    def stage(label,scope,phase,info,earlier=None,company=None):
        persist(repo.progress,rid,label,partial)
        prompt=prompt_stage(scope,phase,info,earlier,company)
        effort='medium' if phase==1 else 'high'
        res=search(prompt,effort=effort) if request is None else request(prompt)
        partial[label]=res;persist(repo.progress,rid,label+' 완료',partial);return res
    company=repo.company(ck) if not row['force'] else None; reused=company is not None
    if company is None:
        info={'company':p['company'],'reference_job_url':p['url']}
        c1=stage('기업·산업 1차 조사','company',1,info)
        company=stage('기업·산업 2차 조사','company',2,info,c1);persist(repo.company_save,ck,company)
    r1=stage('직무 1차 조사','role',1,p,company=company)
    role=stage('직무 2차 조사 및 검수','role',2,p,r1,company)
    report={'company':p['company'],'title':p['title'],'at':utc(),'company_report':company,'company_reused':reused,'role_report':role,'input':p,'model':os.getenv('OPENAI_MODEL',''),'version':VERSION}
    report['markdown']=combined(report);persist(repo.finish,rid,report)

def worker(repo,stop):
    while not stop.is_set():
        try:row=repo.claim()
        except Exception:
            logging.getLogger(__name__).warning('Research DB unavailable; worker will retry.')
            stop.wait(15);continue
        if not row:stop.wait(5 if not repo.durable else 15);continue
        try:perform(repo,row)
        except Exception as e:
            # Never log connection strings or fall back to ephemeral storage.
            try:repo.fail(row['id'],str(e) if isinstance(e,RuntimeError) else '연결 또는 서버 오류. API 설정과 서버 로그를 확인하세요.')
            except Exception:logging.getLogger(__name__).warning('Could not persist failed research state.')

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
        dsn=os.getenv('SUPABASE_DB_URL','').strip()
        try:app.state.repo=repo or (PostgresRepository(dsn) if dsn else Repository(os.getenv('CAREER_DB','private/research.sqlite3')))
        except Exception as exc:
            if dsn:
                raise RuntimeError('Supabase DB initialization failed ['+db_error_category(exc)+']. Credentials and driver message omitted.') from None
            raise
        app.state.require_durable=bool(os.getenv('RENDER') or os.getenv('CAREER_REQUIRE_DURABLE')=='1') and repo is None
        stop=threading.Event();thread=None
        if run_worker and (app.state.repo.durable or not app.state.require_durable):
            app.state.repo.recover();thread=threading.Thread(target=worker,args=(app.state.repo,stop),daemon=True);thread.start()
        yield
        stop.set()
        if thread:thread.join(2)
    app=FastAPI(title='Career Lab Research',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    origins=[s.strip().rstrip('/') for s in os.getenv('CAREER_ALLOWED_ORIGINS','http://localhost:8000,http://127.0.0.1:8000').split(',') if s.strip() and s.strip()!='*']
    @app.middleware('http')
    async def private_no_cache(request:Request,call_next):
        response=await call_next(request)
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control']='no-store'
        return response
    app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST'],allow_headers=['Authorization','Content-Type'],allow_credentials=False)
    def auth(authorization:str=Header(default='')):
        token=os.getenv('CAREER_ACCESS_TOKEN','')
        if len(token)<32:raise HTTPException(503,'서버 접근 코드 설정 필요')
        if not secrets.compare_digest(authorization.encode(),('Bearer '+token).encode()):raise HTTPException(401,'접근 코드가 올바르지 않습니다.')
    install_gmail(app, auth)
    @app.get('/health')
    def health():return {'ok':True,'version':VERSION}
    @app.post('/api/posting/read',dependencies=[Depends(auth)])
    def posting_read(p:PostingReadInput):
        try:return read_posting(p.url,p.title,p.company)
        except PostingError as exc:raise HTTPException(422,str(exc)) from None
    @app.get('/api/config',dependencies=[Depends(auth)])
    def config():return {'ready':bool(os.getenv('OPENAI_API_KEY') and os.getenv('OPENAI_MODEL')) and (app.state.repo.durable or not app.state.require_durable),'durable':app.state.repo.durable,'storage':'supabase' if app.state.repo.durable else 'local','model':os.getenv('OPENAI_MODEL',''),'daily_limit':int(os.getenv('RESEARCH_DAILY_LIMIT','5'))}
    @app.get('/api/personal',dependencies=[Depends(auth)])
    def personal():
        if not app.state.repo.durable:raise HTTPException(503,'Supabase 영구 DB 연결 필요')
        return app.state.repo.personal()
    @app.post('/api/personal',dependencies=[Depends(auth)])
    def personal_write(p:SyncInput):
        if not app.state.repo.durable:raise HTTPException(503,'Supabase 영구 DB 연결 필요')
        return app.state.repo.personal_write(p.revision,validate_sync(p.data))
    @app.post('/api/research',dependencies=[Depends(auth)])
    def start(p:JobInput):
        if app.state.require_durable and not app.state.repo.durable:raise HTTPException(503,'유료 조사 실행 전에 Supabase 영구 DB를 연결하세요.')
        if not os.getenv('OPENAI_API_KEY') or not os.getenv('OPENAI_MODEL'):raise HTTPException(503,'서버 API 키 및 모델 설정 필요')
        return app.state.repo.submit(p.public(),p.force)
    @app.get('/api/research/{rid}',dependencies=[Depends(auth)])
    def get(rid:str):return app.state.repo.get(rid)
    @app.get('/api/jobs/{jid}/research',dependencies=[Depends(auth)])
    def history(jid:str):return app.state.repo.history(jid)
    @app.post('/api/research/import',dependencies=[Depends(auth)])
    def import_completed(x:dict):
        if not app.state.repo.durable:raise HTTPException(503,'Supabase 영구 DB 연결 필요')
        rid=x.get('id','');report=x.get('result')
        if not isinstance(rid,str) or not re.fullmatch(r'[a-f0-9]{32}',rid) or not isinstance(report,dict) or x.get('state')!='done':raise HTTPException(422,'완료 보고서 형식 오류')
        if len(encode(report).encode('utf-8'))>3_000_000:raise HTTPException(413,'보고서가 3MB를 초과합니다.')
        if not all(isinstance(report.get(k),str) for k in ('markdown','model','version','at','company','title')) or not all(isinstance(report.get(k),dict) for k in ('company_report','role_report','input')):raise HTTPException(422,'보고서 필수 항목 누락')
        try:
            p=JobInput(**report['input']).public()
            created=datetime.fromisoformat(x['created']);updated=datetime.fromisoformat(x['updated'])
            if created.tzinfo is None or updated.tzinfo is None:raise ValueError()
            created=created.astimezone(timezone.utc).isoformat();updated=updated.astimezone(timezone.utc).isoformat()
        except Exception:raise HTTPException(422,'보고서 공고 정보 또는 날짜 오류') from None
        if x.get('job_id')!=p['id'] or report['company']!=p['company'] or report['title']!=p['title']:raise HTTPException(422,'보고서와 공고 정보 불일치')
        return app.state.repo.import_completed(rid,p,report,created,updated)
    @app.get('/api/backup',dependencies=[Depends(auth)])
    def backup():return app.state.repo.backup()
    return app
app=create_app()
