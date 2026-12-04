"""Private, user-initiated public job-page reader; never publishes page content."""
import ipaddress, json, re, socket, threading, time
from urllib.parse import urlsplit, urljoin, parse_qs
from urllib.robotparser import RobotFileParser
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

AGENT='CareerInsightLab-PrivateReader/1.0'
MAX_BYTES=1_500_000
LOCK=threading.Lock()
ROBOTS={}
LAST={}
# Explicit first-party employers and recruitment boards, no arbitrary destinations.
HOSTS={
    'www.kofia.or.kr':'kofia','m.kofia.or.kr':'kofia','kofia.or.kr':'kofia',
    'www.kvca.or.kr':'kvca','kvca.or.kr':'kvca',
    'www.trustonasset.com':'truston','trustonasset.com':'truston',
    'robust.co.kr':'robust','www.robust.co.kr':'robust',
    'jobs.standardchartered.com':'career','careers.societegenerale.com':'career',
    'career.daolfn.com':'career','recruit.kakaobank.com':'career',
    'bankcampuscareers.tal.net':'career','mba.yonsei.ac.kr':'university',
    'job.hufs.ac.kr':'university','inno.hongik.ac.kr':'university',
    'hygood.career.greetinghr.com':'career','eugene.recruiter.co.kr':'career',
}
class PostingError(ValueError): pass

def validate_page(value):
    if not isinstance(value,str) or len(value)>1600: raise PostingError('개별 공고 주소가 필요합니다.')
    try:
        u=urlsplit(value)
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443) or u.hostname not in HOSTS or u.fragment:
            raise PostingError('자동 열람을 지원하지 않는 주소입니다. 원문 링크에서 직접 확인하세요.')
    except ValueError as exc:
        if isinstance(exc,PostingError): raise
        raise PostingError('공고 주소 형식 오류') from None
    host=u.hostname; kind=HOSTS[host]; p=u.path; q={k.lower():v[0] for k,v in parse_qs(u.query).items()}
    if any(re.search(r'token|password|secret|signature|session|auth|credential|api.?key',k,re.I) for k in q):
        raise PostingError('인증 정보가 포함된 주소는 사용하지 않습니다.')
    ok=(kind=='kofia' and re.fullmatch(r'/brd/m_\d+/view\.do',p) and q.get('seq','').isdigit()
        or kind=='kvca' and p.lower()=='/program/user_board/listbody.html' and q.get('po_no','').isdigit()
        or kind=='truston' and p in ('','/') and q.get('p','').isdigit()
        or kind=='robust' and p.startswith('/news-notice/') and q.get('board_pid','').isdigit() and q.get('mode')=='view'
        or kind=='university' and (p.endswith('/recruitment.do') and q.get('articleno','').isdigit() and q.get('mode')=='view'
            or p.endswith('/rcrt/view.do') and q.get('dataseq','').isdigit() or re.fullmatch(r'/career/boardview/\d+/\d+',p))
        or kind=='career' and (re.search(r'/(?:job|jobs|job-offers|job_posting|opp|o)/[^/]+',p) or p.endswith('/career/jobs') and q.get('jobid','').isdigit()))
    if not ok: raise PostingError('목록 또는 지원서가 아닌 개별 채용공고 주소가 필요합니다.')
    return u,kind

def public_dns(host):
    try:
        answers=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        if not answers or any(not ipaddress.ip_address(a[4][0]).is_global for a in answers):
            raise PostingError('공개 인터넷 주소가 아닙니다.')
    except OSError:
        raise PostingError('원문 사이트 DNS 연결 실패') from None

def get_page(session,address,limit=MAX_BYTES):
    host=urlsplit(address).hostname
    public_dns(host)
    try:
        with session.get(address,stream=True,timeout=(5,8),allow_redirects=False) as response:
            if response.status_code!=200:
                return response.status_code,''
            ctype=response.headers.get('Content-Type','').lower()
            if not any(t in ctype for t in ('text/html','text/plain','application/xhtml+xml')):
                raise PostingError('텍스트 페이지가 아닙니다.')
            body=bytearray()
            for chunk in response.iter_content(32768):
                body.extend(chunk)
                if len(body)>limit: raise PostingError('페이지 용량 제한')
            enc=response.encoding
            if not enc or enc.lower() in ('iso-8859-1','ascii'):
                # HTML parser detects declared charset; Korean board fallbacks.
                if 'html' in ctype:
                    return 200,BeautifulSoup(bytes(body),'html.parser').decode()
                enc='utf-8'
            return 200,bytes(body).decode(enc,errors='replace')
    except requests.RequestException:
        raise PostingError('원문 사이트 접속 실패 또는 시간 초과') from None

def permitted(session,u,address):
    origin='https://'+u.hostname
    cached=ROBOTS.get(origin)
    if not cached or time.monotonic()-cached[0]>3600:
        code,body=get_page(session,origin+'/robots.txt',150_000)
        if code!=200 and code!=404:
            raise PostingError('robots.txt 확인 실패 또는 접근 제한')
        rules=RobotFileParser()
        rules.parse(body.splitlines() if code==200 else [])
        if code==404: rules.allow_all=True
        cached=(time.monotonic(),rules)
        ROBOTS[origin]=cached
    rules=cached[1]
    if not rules.can_fetch(AGENT,address):
        raise PostingError('원문 사이트 자동 열람 제한')
    delay=max(2,rules.crawl_delay(AGENT) or 0)
    if delay>10: raise PostingError('사이트 요청 간격 제한으로 직접 열람 필요')
    wait=delay-(time.monotonic()-LAST.get(origin,0))
    if wait>0: time.sleep(wait)
    LAST[origin]=time.monotonic()

def norm(s):
    return re.sub(r'[\W_]+','',str(s or '').casefold())

def same_heading(title,company,heading):
    # Fail closed if the page title does not identify this vacancy.
    t=re.sub(r'\(?\s*~?\s*\d{1,2}/\d{1,2}\s*\)?','',title)
    t=re.sub(r'\[[^\]]*?\]',lambda m:m.group(0)[1:-1]+' ',t)
    t=t.replace(company,'')
    h=norm(heading); key=norm(t)
    generic=r'채용공고|채용|공고|직원|사원|모집|직원채용|신입|경력|체험형|동계|인턴|신입직원'
    core=norm(re.sub(generic,'',t,flags=re.I))
    return bool((len(key)>=7 and key in h) or (len(core)>=4 and core in h))

def clean_node(node):
    clone=BeautifulSoup(str(node),'html.parser')
    for tag in clone.select('script,style,noscript,iframe,form,input,button,nav,footer,header,[hidden],[aria-hidden=true]'):
        tag.decompose()
    for br in clone.find_all('br'): br.replace_with('\n')
    for tr in clone.find_all('tr'):
        cells=tr.find_all(['th','td'],recursive=False)
        if cells: tr.replace_with('\n'+' | '.join(c.get_text(' ',strip=True) for c in cells)+'\n')
    for tag in clone.find_all(['p','div','li','h1','h2','h3','h4','section']):
        tag.append('\n')
    lines=[re.sub(r'[ \t\u00a0]+',' ',x).strip() for x in clone.get_text().splitlines()]
    return '\n'.join(x for x in lines if x)

def json_postings(soup):
    def walk(x):
        if isinstance(x,list):
            for v in x: yield from walk(v)
        elif isinstance(x,dict):
            types=x.get('@type',[])
            if types=='JobPosting' or isinstance(types,list) and 'JobPosting' in types:
                yield x
            if '@graph' in x: yield from walk(x['@graph'])
    for s in soup.find_all('script',type='application/ld+json'):
        try: yield from walk(json.loads(s.string or s.get_text()))
        except (ValueError,TypeError): continue

def extract_page(html,address,title,company,kind):
    soup=BeautifulSoup(html,'html.parser')
    headings=' '.join(x.get_text(' ',strip=True) for x in soup.select('title,h1,h2,h3,h4,.view_title,.viewTitle,.board-title,.entry-title,th,td')[:160])
    full=soup.get_text(' ',strip=True)
    if re.search(r'자동\s*(?:수집|크롤링).{0,35}(?:금지|불허)',full):
        raise PostingError('페이지에 자동 수집 금지 안내가 있습니다.')
    node=None; body=''
    for obj in json_postings(soup):
        if same_heading(title,company,obj.get('title','')) and isinstance(obj.get('description'),str):
            node=BeautifulSoup(obj['description'],'html.parser');body=clean_node(node);break
    if not body:
        if not same_heading(title,company,headings):
            raise PostingError('공고 제목 대조 실패 · 다른 공고일 수 있습니다.')
        if kind=='kofia':
            for tr in soup.find_all('tr'):
                cells=tr.find_all(['th','td'],recursive=False)
                for i,c in enumerate(cells):
                    if c.get_text(strip=True) in ('내용','본문','상세내용'):
                        node=cells[i+1] if i+1<len(cells) else tr.find_next_sibling('tr')
                        if node: break
                if node: break
        selectors={
            'kofia':'.view_cont,.viewCont,.board_view_cont,.boardViewContent,.view_content,.board_view_content',
            'kvca':'.view_cont,.viewCont,.board_view_cont,.boardViewContent,.view_content,.board_view_content,.board_view .content,.view-content',
            'truston':'.entry-content,.board-view-content,.view_content,.board_view_content,.bbs_content,.view-cont',
            'robust':'.board_view_content,.board-view-content,.view_content,.view-content,.entry-content,.kboard-content',
            'university':'.b-content-box,.b-con-box,.board-view-content,.view_content,.viewCont,.board_view_cont,.board-view .content',
            'career':'[itemprop=description],.job-description,.jobDescription,.job_description,.jobdescription,.job-details,.job-description-content,.posting-content,.recruit-content,[data-testid=job-description]'
        }
        if node is None:
            node=next((n for n in soup.select(selectors[kind]) if len(n.get_text(' ',strip=True))>=90),None)
        if node is not None: body=clean_node(node)
    if len(body)<90: raise PostingError('본문이 이미지이거나 사이트 본문 구조를 확인하지 못했습니다.')
    # No broad page fallback and no applicant form text. Mark explicit size limit.
    body=re.split(r'\n(?:개인정보의 수집\s*[·ㆍ및]\s*이용\s*[·ㆍ및]\s*제공 동의서|개인정보 수집 및 이용 동의서)',body,maxsplit=1)[0]
    if len(body)<90: raise PostingError('채용 본문을 확인하지 못했습니다.')
    files=[]; seen=set()
    # Only real document links within the page's posting area or attachment rows.
    anchors=list(node.find_all('a',href=True)) if node else []
    for area in soup.select('tr,.attachment,.attachments,.attach-file,.file-list,.board_file'):
        if re.search(r'첨부\s*(?:파일)?|다운로드',area.get_text(' ',strip=True)):
            anchors.extend(area.find_all('a',href=True))
    for a in anchors:
        href=a.get('href',''); name=a.get_text(' ',strip=True)
        if not href or href.startswith(('#','javascript:','mailto:','tel:')):continue
        address2=urljoin(address,href); u=urlsplit(address2)
        if u.scheme!='https' or u.hostname!=urlsplit(address).hostname or u.username or u.password or u.port not in (None,443):continue
        if not re.search(r'\.(?:pdf|hwp|hwpx|docx?|xlsx?|zip)(?:$|[?#])',address2+' '+name,re.I) and not re.search(r'download|filedown|file_down|attachno',address2,re.I):continue
        if re.search(r'(?:token|password|secret|signature|session|auth|credential|api.?key)=',u.query,re.I):continue
        if address2 in seen:continue
        seen.add(address2);files.append({'name':(name or '첨부파일')[:160],'url':address2,'status':'원문 페이지 링크 · 파일 내용 미확인'})
        if len(files)>=15:break
    return {'text':body[:24000],'truncated':len(body)>24000,'source':address,'attachments':files,
            'checked_at':datetime.now(timezone.utc).isoformat()}

def read_posting(address,title,company):
    u,kind=validate_page(address)
    if not LOCK.acquire(blocking=False): raise PostingError('다른 원문을 읽는 중입니다. 잠시 후 다시 시도하세요.')
    try:
        with requests.Session() as session:
            session.trust_env=False
            session.headers.update({'User-Agent':AGENT,'Accept':'text/html,application/xhtml+xml,text/plain'})
            permitted(session,u,address)
            code,html=get_page(session,address)
            if code!=200: raise PostingError('원문 사이트 접근 실패 또는 리디렉션 제한 (HTTP '+str(code)+')')
            return extract_page(html,address,title,company,kind)
    finally: LOCK.release()
