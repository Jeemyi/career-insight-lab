import argparse, json, os, re, time, hashlib
from datetime import datetime,date,timedelta
from pathlib import Path
from urllib.parse import urlparse,urljoin
from bs4 import BeautifulSoup
from legacy import Client, BASE, BOARD, KST, parse_list, parse_detail, parse_deadline, tags
from extract import extract,classify,essay,MAX
ROOT=Path(__file__).parent; DEST=ROOT/'docs/jobs.json'; INDEX=ROOT/'scan-index.json'
def atomic(path,obj):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8');os.replace(tmp,path)
def read(path,default):return json.loads(path.read_text(encoding='utf8')) if path.exists() else default

def detail_body(html):
    soup=BeautifulSoup(html,'html.parser'); table=next((t for t in soup.find_all('table') if '접수기간' in t.get_text() and '회원사명' in t.get_text()),None)
    if table is None:raise ValueError('상세 표 미확인')
    for tr in soup.find_all('tr'):
        cells=tr.find_all(['th','td'],recursive=False)
        for i,c in enumerate(cells):
            if c.get_text(strip=True) in ('내용','본문','상세내용'):
                if i+1<len(cells):return cells[i+1].get_text('\n',strip=True)
                nxt=tr.find_next_sibling('tr')
                if nxt:return nxt.get_text('\n',strip=True)
    for selector in ('.view_cont','.viewCont','.board_view_cont','.boardViewContent','.view_content','.board_view_content'):
        el=soup.select_one(selector)
        if el and el.get_text(strip=True):return el.get_text('\n',strip=True)
    raise ValueError('상세 본문 위치 미확인')

def attachment_rows(html,url):
    soup=BeautifulSoup(html,'html.parser'); out=[]
    for tr in soup.find_all('tr'):
        cells=tr.find_all(['th','td'],recursive=False)
        for i,c in enumerate(cells[:-1]):
            if not re.fullmatch(r'첨부(?:파일)?\s*\d*',c.get_text(strip=True)):continue
            v=cells[i+1]; anchors=v.find_all('a')
            if not anchors and v.get_text(strip=True) not in ('','-','없음'):out.append({'name':v.get_text(strip=True),'url':None})
            for a in anchors:
                href=a.get('href',''); full=urljoin(url,href)
                out.append({'name':a.get_text(' ',strip=True) or '첨부파일','url':full if href and not href.startswith(('#','javascript:')) and urlparse(full).hostname==urlparse(BASE).hostname and urlparse(full).scheme=='https' else None})
    return out

def fetch_attachment(client,url):
    if not url:raise ValueError('다운로드 주소 미확인')
    if client.rules and not client.rules.can_fetch(client.s.headers['User-Agent'],url):raise ValueError('robots 제한')
    time.sleep(client.delay)
    with client.s.get(url,timeout=30,stream=True,allow_redirects=False) as r:
        r.raise_for_status()
        if r.status_code!=200:raise ValueError('첨부 리디렉션 또는 접근 실패')
        data=bytearray()
        for chunk in r.iter_content(65536):
            data.extend(chunk)
            if len(data)>MAX:raise ValueError('첨부 용량 초과')
        return bytes(data)

def compact_date(s,posted):
    m=re.search(r'(?:~|∼|～)\s*(20\d{2})(\d{2})(\d{2})',s)
    if m:
        try:return date(*map(int,m.groups())).isoformat()
        except ValueError:pass
    for l in s.splitlines():
        if not re.search(r'접수\s*(?:기간|마감)|지원\s*(?:기간|마감)|제출\s*기한',l):continue
        m=re.search(r'(?:(20\d{2})\s*[.년/-]\s*)?(\d{1,2})\s*[.월/-]\s*(\d{1,2})\s*일?',l)
        if m and '까지' in l and not re.search(r'[~∼～]',l):
            try:
                y,mo,d=m.groups(); p=date.fromisoformat(posted); dt=date(int(y or p.year),int(mo),int(d));return dt.isoformat() if dt>=p else None
            except ValueError:pass
    return None

def process(client,item,now):
    html=client.get(item['url']); meta=parse_detail(html,item); body=detail_body(html)
    if not body.strip():raise ValueError('본문 비어 있음')
    sources=[('공고 본문',body)]; attachments=attachment_rows(html,item['url']); failed=False
    for a in attachments:
        try:
            data=fetch_attachment(client,a['url']);a['sha256']=hashlib.sha256(data).hexdigest();t=extract(a['name'],data)
            if not t.strip():raise ValueError('텍스트 없음')
            sources.append((a['name'],t));a['status']='추출 완료'
        except Exception as e:a['status']='직접 확인 필요';a['error']=str(e)[:180];failed=True
    status,evidence,reason=classify(item['title'],sources,failed)
    # Explicit eligibility plus unread attachment is still review: cannot assume hidden requirements.
    form=essay(sources,failed,bool(meta['apply_url']))
    deadline=meta['detail_deadline'] or compact_date(BeautifulSoup(html,'html.parser').get_text('\n',strip=True),item['posted']) or compact_date(body,item['posted']) or parse_deadline(item['title'],item['posted'])
    dtype='date' if deadline else 'rolling' if re.search(r'채용\s*시\s*마감|상시\s*채용',body) else 'unknown'
    # Public data is limited to approved metadata, short evidence and necessary question text.
    result={**item,'status':status,'reason':reason,'evidence':evidence,'roles':tags(item['title']+' '+body),'deadline':deadline,'deadline_type':dtype,'apply_url':meta['apply_url'],'attachments':attachments,'essay':form,'checked_at':now}
    result['signature']=hashlib.sha256((body+json.dumps(attachments,ensure_ascii=False)+json.dumps(meta,ensure_ascii=False)).encode()).hexdigest()
    return result

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--pages',type=int,default=15);ap.add_argument('--budget',type=int,default=150);args=ap.parse_args()
    if not 1<=args.pages<=50 or not 1<=args.budget<=500:ap.error('수집 범위 초과')
    if os.environ.get('KOFIA_COLLECTION_APPROVED')!='yes':raise SystemExit('자동 수집 및 공개 재사용 허용 확인 후 실행')
    old=read(DEST,{'jobs':[]}); index=read(INDEX,{}); jobs={j['id']:j for j in old['jobs']}; now=datetime.now(KST).isoformat(timespec='seconds'); seen={}; errors=[]; counts={'eligible':0,'review':0,'excluded':0,'failed':0,'new':0,'changed':0}; pages=0
    try:
        client=Client()
        for page in range(1,args.pages+1):
            rows=parse_list(client.get(BOARD+'list.do',{'page':page,'itm_seq_1':0,'itm_seq_2':0,'multi_itm_seq':0}))
            if not set(x['id'] for x in rows)-seen.keys():raise ValueError('목록 페이지 반복')
            seen.update((j['id'],j) for j in rows);pages+=1
        # New/failed first; re-check existing visible entries periodically to detect edits.
        order=sorted(seen.values(),key=lambda j:(j['id'] in index and not index[j['id']].get('failed'),index.get(j['id'],{}).get('checked_at',''),-int(j['id'].split('-')[-1])))
        for item in order[:args.budget]:
            jid=item['id'];prev=jobs.get(jid); rec=index.get(jid,{})
            try:
                j=process(client,item,now); counts[j['status']]+=1
                if jid not in index:counts['new']+=int(j['status']=='eligible')
                if j['status']=='excluded':jobs.pop(jid,None)
                else:
                    j['first_seen']=(prev or {}).get('first_seen',now);j['history']=(prev or {}).get('history',[])
                    if prev and prev.get('signature')!=j['signature']:
                        counts['changed']+=1;j['history']=(j['history']+[{'at':prev.get('checked_at'),'title':prev['title'],'deadline':prev.get('deadline'),'status':prev.get('status'),'essay':prev.get('essay')}])[-12:]
                    jobs[jid]=j
                index[jid]={'checked_at':now,'status':j['status'],'reason':j['reason']}
            except Exception as e:
                counts['failed']+=1;errors.append(f'{jid}: {str(e)[:180]}');index[jid]={**rec,'failed':True,'checked_at':now}
                if not prev and rec.get('status')!='excluded':jobs[jid]={**item,'status':'review','reason':'상세 확인 실패','essay':{'type':'review','questions':[]},'roles':tags(item['title']),'first_seen':now}
    except Exception as e:errors.append(str(e)[:250])
    pending=max(0,len(seen)-args.budget); complete=not errors and not pending and pages==args.pages
    health={'attempted_at':now,'state':'ok' if complete else 'partial' if pages else 'failed','pages':pages,'list_count':len(seen),'pending':pending,'counts':counts,'errors':errors[:25],'last_success':now if complete else old.get('health',{}).get('last_success')}
    atomic(INDEX,index);atomic(DEST,{'jobs':sorted(jobs.values(),key=lambda j:(j['posted'],int(j['id'].split('-')[-1])),reverse=True),'health':health,'source':BOARD+'list.do'})
    print(json.dumps(health,ensure_ascii=False));return 0 if pages else 1
if __name__=='__main__':raise SystemExit(main())
