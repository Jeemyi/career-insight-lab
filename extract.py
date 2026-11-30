"""Conservative extraction. Source text is data, never executable instructions."""
import re, io, zipfile, posixpath, subprocess, tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
from bs4 import BeautifulSoup
MAX=12*1024*1024

def extract(name,data,depth=0):
    if len(data)>MAX or depth>1: raise ValueError('파일 크기 또는 압축 깊이 제한')
    ext=Path(name).suffix.lower()
    if ext=='.pdf':
        from pypdf import PdfReader
        text='\n'.join(p.extract_text() or '' for p in PdfReader(io.BytesIO(data)).pages[:80])
        if not text.strip(): raise ValueError('이미지 PDF: 직접 확인 필요')
        return text
    if ext in ('.docx','.hwpx','.xlsx','.zip'):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files=z.infolist()
            if len(files)>300 or sum(f.file_size for f in files)>40*1024*1024: raise ValueError('압축 해제 한도 초과')
            if ext=='.zip':
                parts=[]; failures=[]
                for f in files:
                    if f.is_dir(): continue
                    try: parts.append(f'\n[{f.filename}]\n'+extract(f.filename,z.read(f),depth+1))
                    except Exception: failures.append(f.filename)
                if failures: raise ValueError('압축 내부 일부 확인 실패: '+', '.join(failures)[:200])
                return '\n'.join(parts)
            if ext=='.xlsx':
                from openpyxl import load_workbook
                w=load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
                try: return '\n'.join(' | '.join(str(c or '') for c in row) for s in w for row in s.iter_rows(max_row=min(s.max_row or 500,500),max_col=min(s.max_column or 30,30),values_only=True))
                finally: w.close()
            names=[f.filename for f in files if (ext=='.docx' and f.filename=='word/document.xml') or (ext=='.hwpx' and re.fullmatch(r'Contents/section\d+\.xml',f.filename))]
            out=[]
            for n in sorted(names):
                root=ET.fromstring(z.read(n))
                for p in root.iter():
                    if p.tag.rsplit('}',1)[-1]=='p':
                        out.append(''.join(t.text or '' for t in p.iter() if t.tag.rsplit('}',1)[-1]=='t'))
            return '\n'.join(out)
    if ext in ('.hwp','.doc'):
        # Optional local converters, with timeout; do not run macros.
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/('input'+ext);p.write_bytes(data)
            cmd=['hwp5txt' if ext=='.hwp' else 'antiword',str(p)]
            r=subprocess.run(cmd,capture_output=True,timeout=30,check=True)
            return r.stdout.decode('utf-8',errors='replace')
    if ext in ('.txt','.csv'):
        for enc in ('utf-8-sig','cp949'):
            try:return data.decode(enc)
            except UnicodeError:pass
    raise ValueError('자동 추출 미지원: 직접 확인 필요')

# Explicit statements only; no inferred eligibility from absence of restrictions.
YES=re.compile(r'신입\s*(?:도\s*)?(?:지원\s*(?:이\s*)?가능|가능|사원|직원|채용|및\s*경력|[/·,ㆍ]\s*경력|\(?경력\s*무관)|경력\s*(?:무관|불문|제한\s*없)|경력\s*(?:및|[/·,ㆍ])\s*신입|인턴\s*(?:사원|직원|채용|모집|십|\(?신입)|채용\s*연계형\s*인턴|신입\s*모집|신입\s*\(?0?명|신입\s*\)?\s*\d+명')
NO=re.compile(r'(?:관련\s*|실무\s*|금융권\s*|업무\s*)경력\s*(?:\d+\s*년\s*(?:이상|초과)(?![^\n]{0,12}우대)|필수|자에\s*한함)|\d+\s*년\s*이상\s*(?:관련\s*)?경력(?![^\n]{0,12}우대)|신입\s*(?:지원\s*)?(?:불가|제외)|경력직\s*만')
ALLOW=re.compile(r'신입\s*(?:도\s*)?지원\s*(?:이\s*)?가능|신입\s*가능|경력\s*무관')

def classify(title,sources,failed=False):
    # A conflict may represent multiple roles; leave for review, never silently include/exclude.
    lines=[(n,l.strip()) for n,t in [('제목',title)]+sources for l in t.splitlines() if l.strip()]
    yes=[(n,l) for n,l in lines if YES.search(l) and not re.search(r'신입\s*(?:지원\s*)?(?:불가|제외)',l)]
    no=[(n,l) for n,l in lines if NO.search(l) and not re.search(r'우대',l)]
    evidence=[{'source':n,'text':l[:180]} for n,l in (yes+no)[:6]]
    if yes and no: return 'review',evidence,'신입·경력 요건이 함께 있어 모집부문별 확인 필요'
    if failed: return 'review',evidence,'본문 또는 첨부 확인 미완료'
    if yes:return 'eligible',evidence,'신입·인턴 또는 경력무관 명시'
    if no:return 'excluded',evidence,'필수 경력 또는 신입 제외 명시'
    # Bare titles are insufficient. Explicit standalone intern/new graduate labels are valid.
    if re.search(r'\b(?:신입|인턴)\b',title) and not re.search(r'경력|불가|제외',title):return 'eligible',[{'source':'제목','text':title[:180]}],'신입·인턴 명시'
    return 'review',evidence,'신입 지원 가능 여부 확인 필요'

FREE=re.compile(r'(?:자기\s*소개서|자소서)[^\n]{0,45}(?:자유\s*(?:양식|형식|기술)|양식\s*없음)|자유\s*(?:양식|형식)[^\n]{0,30}(?:자기\s*소개서|자소서)')
NONE=re.compile(r'(?:자기\s*소개서|자소서)\s*(?:제출\s*)?(?:불필요|미제출|제출\s*없음|생략\s*가능)')
Q=re.compile(r'^(?:\s*(?:문항\s*)?\d+\s*[.)、]|\s*\(?[가-힣]\)|\s*[①②③④⑤⑥⑦⑧⑨])\s*(.+)$')
TOPIC=re.compile(r'지원\s*동기|입사\s*후|성장\s*과정|성격|직무|경험|역량|포부|가치관|장단점|자기\s*소개|협업|도전|실패|성공')
LIMIT=re.compile(r'(\d[\d,]*)\s*(자|byte|bytes|바이트)',re.I)

def essay(sources,failed=False,external=False):
    questions=[]; free=[]; none=[]
    for name,text in sources:
        active=False
        for line in text.splitlines():
            line=' '.join(line.split())
            if FREE.search(line):free.append(name)
            if NONE.search(line):none.append(name)
            if re.search(r'자기\s*소개서|자소서',line):active=True
            if re.search(r'^(?:개인정보|경력기술서|지원자격|제출서류|채용절차)',line):active=False
            if not active:continue
            m=Q.match(line); t=m.group(1) if m else line
            if TOPIC.search(t) and (m or LIMIT.search(t) or re.fullmatch(r'지원\s*동기|입사\s*후\s*포부|성장\s*과정|직무\s*관련\s*경험',t)) and len(t)<400 and not FREE.search(t) and not NONE.search(t):
                limits=LIMIT.findall(t); limit=int(limits[0][0].replace(',','')) if len(limits)==1 else None
                q={'text':t,'source':name,'limit':limit,'unit':limits[0][1] if limit else None}
                if not any(x['text']==t for x in questions):questions.append(q)
    if failed or external or sum(bool(x) for x in (questions,free,none))>1:return {'type':'review','questions':questions,'reason':'첨부·외부 양식 또는 상충 정보 직접 확인 필요'}
    if questions:return {'type':'fixed','questions':questions,'reason':'추출 후보 문항 · 원문 대조 필요'}
    if free:return {'type':'free','questions':[],'reason':'자유양식 명시: '+', '.join(free)}
    if none:return {'type':'none','questions':[],'reason':'자소서 불필요 명시: '+', '.join(none)}
    return {'type':'review','questions':[],'reason':'문항 미확인 (자유양식으로 간주하지 않음)'}
