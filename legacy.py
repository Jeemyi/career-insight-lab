"""Collect public job metadata only; keep old data if a run fails."""
import argparse, json, re, time, os
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

BASE = 'https://www.kofia.or.kr'
BOARD = BASE + '/brd/m_96/'
AGENT = 'PersonalFinanceJobTracker/1.0'
KST = ZoneInfo('Asia/Seoul')
DEST = Path(__file__).parent / 'docs/jobs.json'

def clean(s): return ' '.join(s.split())

def sequence(a):
    for raw in (a.get('href',''), a.get('onclick','')):
        m = re.search(r'[?&]seq=(\d+)',raw)
        if m: return m.group(1)
        m = re.search(r'(?:fn\w*(?:view|detail)|(?:go|do|link|move)\w*(?:view|detail)|view)\s*\(\s*[\'\"]?(\d+)',raw,re.I)
        if m: return m.group(1)
    return None

def parse_list(html):
    soup = BeautifulSoup(html,'html.parser')
    out = []
    for tr in soup.select('tr'):
        cells = tr.find_all('td',recursive=False)
        if len(cells)<5: continue
        posted = re.search(r'\b\d{4}-\d{2}-\d{2}\b',cells[-1].get_text(' ',strip=True))
        if not posted: continue
        links = [(sequence(a),a) for a in cells[2].find_all('a')]
        links = [(s,a) for s,a in links if s]
        if not links: continue
        seq,a = links[0]
        title = clean(a.get_text(' ',strip=True)) or clean(cells[2].get_text(' ',strip=True))
        company = clean(cells[1].get_text(' ',strip=True))
        if title and company: out.append(dict(id='kofia-'+seq, company=company,title=title,posted=posted.group(),url=BOARD+'view.do?seq='+seq,source='금융투자협회'))
    if not out: raise ValueError('채용 목록을 읽지 못했습니다. 페이지 구조나 접근 제한을 확인하세요.')
    return out

def parse_deadline(text, posted):
    # Only explicit date after a range marker, no inference from arbitrary dates.
    m = re.search(r'(?:~|∼|～|까지\s*[:：])\s*(?:(20\d{2})\s*[.\-/년]\s*)?(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?:\s*일)?(?!\d)',text)
    if not m: return None
    y,mo,d=m.groups(); p=date.fromisoformat(posted)
    try:
        deadline=date(int(y) if y else p.year,int(mo),int(d))
        if not y and p.month==12 and deadline.month==1: deadline=deadline.replace(year=p.year+1)
        if not y and deadline<p-timedelta(days=7): return None
        return deadline.isoformat()
    except ValueError: return None

def tags(text):
    role_map={'운용지원':['운용지원','투자지원','오퍼레이션','운용 지원'], '트레이딩':['트레이더','트레이딩','주문집행'], '펀드회계':['펀드회계','기준가','사무관리'], '자산평가':['자산평가','가치평가','수익증권 평가'], '리스크관리':['리스크','위험관리'], '준법감시':['준법','컴플라이언스','내부통제'], '경영기획':['경영기획','전략기획','사업기획'], '운용':['운용역','투자운용','운용본부','펀드운용'], '리서치':['리서치','기업분석','애널리스트'], '영업·마케팅':['영업','마케팅','홀세일'], '경영지원':['경영지원','경영관리','재무회계','인사']}
    return [k for k,v in role_map.items() if any(w in text for w in v)]

def enrich(job):
    title=job['title']; out=dict(job)
    out['roles']=tags(title)
    out['career']=[k for k,v in {'신입':['신입'],'경력':['경력'],'인턴':['인턴'],'경력무관':['경력무관','경력 무관']}.items() if any(w in title for w in v)]
    if '경력무관' in out['career'] and not re.search(r'경력직|신입\s*[/·및과]\s*경력',title): out['career'].remove('경력')
    out['deadline']=parse_deadline(title,job['posted'])
    out['deadline_basis']='제목에서 추출 · 원문 확인' if out['deadline'] else '확인 필요'
    return out

def parse_detail(html, job):
    soup=BeautifulSoup(html,'html.parser')
    table=next((t for t in soup.find_all('table') if '접수기간' in t.get_text() and '회원사명' in t.get_text()),None)
    if table is None: raise ValueError('공고 상세 구조 확인 필요')
    values={}
    for row in table.find_all('tr'):
        cells=row.find_all(['th','td'],recursive=False)
        for i,c in enumerate(cells[:-1]):
            label=clean(c.get_text(' ',strip=True))
            if label in ('접수기간','사이트바로가기','사이트 바로가기') or re.fullmatch(r'첨부\s*\d*',label): values[label]=cells[i+1]
    period=clean(values['접수기간'].get_text(' ',strip=True)) if '접수기간' in values else ''
    end=parse_deadline(period,job['posted'])
    basis='상세 접수기간에서 추출 · 원문 확인'
    if not end:
        # Prefer a clearly labelled application-period line, not a random date in the body.
        for line in soup.get_text('\n',strip=True).splitlines():
            if not re.search(r'접수\s*(?:기간|마감)|지원\s*(?:기간|마감)|제출\s*기한',line): continue
            end=parse_deadline(line,job['posted'])
            if not end:
                m=re.search(r'(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?:\s*일)?(?:\s*\([^)]{1,8}\))?(?:\s*\d{1,2}\s*(?:시|:\d{2})(?:\s*\d{1,2}\s*분)?)?\s*까지',line)
                if m:
                    try: end=date(*map(int,m.groups())).isoformat()
                    except ValueError: pass
            if end: break
        basis='상세 본문의 접수일에서 추출 · 원문 확인'
    apply=None; attachments=[]
    for label,cell in values.items():
        for a in cell.find_all('a',href=True):
            url=urljoin(job['url'],a['href'])
            if urlparse(url).scheme not in ('http','https') or a['href'].startswith('#'): continue
            if label.startswith('첨부'): attachments.append({'name':clean(a.get_text(' ',strip=True)) or '첨부파일','url':url})
            elif not apply: apply=url
    return {'detail_deadline':end,'detail_deadline_basis':basis if end else None,'apply_url':apply,'attachments':attachments}

class Client:
    def __init__(self):
        self.s=requests.Session(); self.s.headers['User-Agent']=AGENT
        r=self.s.get(BASE+'/robots.txt',timeout=20)
        if r.status_code==404:
            self.rules=None
        elif r.ok and 'text/html' not in r.headers.get('Content-Type','').lower() and '<html' not in r.text.lower():
            self.rules=RobotFileParser(); self.rules.parse(r.text.splitlines())
        else: raise RuntimeError('robots.txt 확인 실패: 수집 중단')
        self.delay=max(2, self.rules.crawl_delay(AGENT) or 0) if self.rules else 2
    def get(self,url,params=None):
        prepared=requests.Request('GET',url,params=params).prepare().url
        if self.rules and not self.rules.can_fetch(AGENT,prepared): raise RuntimeError('robots.txt에서 수집을 허용하지 않습니다.')
        time.sleep(self.delay)
        r=self.s.get(url,params=params,timeout=30); r.raise_for_status()
        if urlparse(r.url).hostname != urlparse(BASE).hostname: raise RuntimeError('예상하지 못한 리디렉션')
        if not r.encoding or r.encoding.lower()=='iso-8859-1': r.encoding=r.apparent_encoding
        return r.text

def main():
    p=argparse.ArgumentParser(); p.add_argument('--pages',type=int,default=15); args=p.parse_args()
    if not 1<=args.pages<=30: p.error('pages: 1~30')
    old=json.loads(DEST.read_text(encoding='utf-8')) if DEST.exists() else {'jobs':[]}
    jobs={j['id']:j for j in old['jobs']}; client=Client(); now=datetime.now(KST).isoformat(timespec='seconds')
    seen=set(); added=0
    for page in range(1,args.pages+1):
        batch=parse_list(client.get(BOARD+'list.do',{'page':page,'itm_seq_1':0,'itm_seq_2':0,'multi_itm_seq':0}))
        ids={j['id'] for j in batch}
        if not ids-seen: raise RuntimeError('페이지가 반복됩니다. 페이지 이동 방식 확인 필요')
        seen |= ids
        for item in batch:
            job=enrich(item); prev=jobs.get(job['id']); job['first_seen']=prev.get('first_seen',now) if prev else now
            job['last_seen']=now
            for key in ('detail_checked_at','detail_deadline','detail_deadline_basis','apply_url','attachments'):
                if prev and key in prev: job[key]=prev[key]
            if job.get('detail_deadline') and prev and prev.get('title')==job['title']:
                job['deadline']=job['detail_deadline']; job['deadline_basis']=job['detail_deadline_basis']
            job['changed_at']=now if prev and any(prev.get(k)!=job.get(k) for k in ('title','company','posted','deadline')) else (prev or {}).get('changed_at')
            if not prev: added+=1
            jobs[job['id']]=job
    candidates=[jobs[i] for i in seen]
    candidates.sort(key=lambda j:(j['posted'],int(j['id'].split('-')[-1])),reverse=True)
    candidates.sort(key=lambda j:bool(j.get('detail_checked_at')))
    checked=0
    for job in candidates:
        if checked>=20: break
        last=job.get('detail_checked_at')
        if last and now[:10]==last[:10] and not (job.get('changed_at')==now): continue
        if last and now[:10]>last[:10] and (date.fromisoformat(now[:10])-date.fromisoformat(last[:10])).days<3 and job.get('changed_at')!=now: continue
        checked+=1
        try:
            detail=parse_detail(client.get(job['url']),job)
        except requests.HTTPError as exc:
            print('상세 접근 실패:',job['id'],exc.response.status_code if exc.response is not None else '')
            break
        except (ValueError,requests.RequestException,RuntimeError) as exc:
            print('상세 확인 실패:',job['id'],str(exc)); break
        before=(job.get('deadline'),job.get('apply_url'),job.get('attachments'))
        job.update(detail); job['detail_checked_at']=now
        title_deadline=parse_deadline(job['title'],job['posted'])
        job['deadline']=detail['detail_deadline'] or title_deadline
        job['deadline_basis']=detail['detail_deadline_basis'] or ('제목에서 추출 · 원문 확인' if title_deadline else '확인 필요')
        if last and before!=(job.get('deadline'),job.get('apply_url'),job.get('attachments')): job['changed_at']=now
    result={'updated_at':now,'source':BOARD+'list.do','pages_checked':args.pages,'jobs':sorted(jobs.values(),key=lambda j:(j['posted'],int(j['id'].split('-')[-1])),reverse=True)}
    tmp=DEST.with_suffix('.tmp'); tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); os.replace(tmp,DEST)
    print(f'신규 {added}건 / 이번 확인 {len(seen)}건 / 누적 {len(jobs)}건')

if __name__=='__main__': main()
