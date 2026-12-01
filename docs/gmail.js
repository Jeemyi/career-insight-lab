'use strict';
// Browser-only Gmail metadata access. No client secret, refresh token or server transfer.
const GMAIL_SCOPE='https://www.googleapis.com/auth/gmail.metadata';
let gm={token:'',expiry:0,busy:false,ready:false,message:'연결 전',pending:[],cache:new Map(),timer:null};
const gmNorm=s=>String(s||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
const gmCompany=s=>gmNorm(String(s||'').replace(/주식회사|㈜|\(주\)|유한회사/g,''));
const gmEmails=s=>[...new Set((String(s||'').match(/[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi)||[]).map(x=>x.toLowerCase()))];
function gmDay(t){return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date(t))}
// Public recruitment notices only. Date-bound hints are not private application records.
const GM_NOTICES=[
  {id:'gmail-notice-ky-20261125',company:'케이와이프라이빗에쿼티',title:'운용팀 체험형 인턴 채용',roles:['운용팀'],posted:'2026-11-25',deadline:'2026-12-04',recruit_email:'kype_op@kyprivateequity.com',url:'https://www1.epasskorea.com/Customer/employment_news.asp?Cate_IDX=&LEC_IDX=&TEA_IDX=&bcs_idx=&bg_idx=9&bmode=detail&intB_idx=19468&intBc_idx=122&link_idx=1574&page=1&pageb=&searchoption=&searchstring=',aliases:['케이와이프라이빗에퀴티','KY Private Equity','KYPE']},
  {id:'gmail-notice-blackboard-20261124',company:'블랙보드자산운용',title:'운용지원본부 체험형 인턴 채용',roles:['운용지원본부'],posted:'2026-11-24',deadline:'2026-12-04',recruit_email:'hr@blackboardasset.com',url:'https://epasskorea.com/Customer/employment_news.asp?Cate_IDX=&LEC_IDX=&TEA_IDX=&bcs_idx=&bg_idx=9&bmode=detail&intB_idx=19462&intBc_idx=122&link_idx=1573&page=1&pageb=&searchoption=&searchstring=',aliases:['Blackboard Asset Management']}
];
function gmBlocked(s){return /^(re|fw|fwd)\s*[:：]|문의|질문|검토\s*요청|첨삭|취소|철회|추천|전달|테스트|양식\s*요청|면접\s*(일정|안내|확인|감사)|합격\s*(안내|통보)|불합격/i.test(s)}
function gmIntent(s){return !gmBlocked(s)&&/입사\s*지원|채용\s*지원|지원\s*서|지원\s*합니다|지원\s*메일|지원\s*제출|인턴\s*지원|신입\s*지원|서류\s*제출|이력서\s*제출|job application|apply for/i.test(s)}
function gmFormat(s){return !gmBlocked(s)&&/(인턴|신입|경력|intern|resume|이력서|입사지원)/i.test(s)&&/[_＿]|[\[\]【】]|\bapplication\b/i.test(s)}
function gmSameCompany(a,b){return gmCompany(a).replace(/에퀴티/g,'에쿼티')===gmCompany(b).replace(/에퀴티/g,'에쿼티')}
function gmJobTitle(s){return gmNorm(s).replace(/체험형|채용연계형|채용공고|채용|모집|공고/g,'')}
function gmNoticeSame(j,h){return gmSameCompany(j.company,h.company)&&gmJobTitle(j.title)===gmJobTitle(h.title)&&(j.posted?Math.abs(Date.parse(j.posted)-Date.parse(h.posted))<=2*86400000:j.deadline===h.deadline)&&(!j.deadline||j.deadline===h.deadline)}
function gmEntries(jobs){
  const entries=jobs.map(j=>({j,h:null}));
  for(const h of GM_NOTICES){const hits=entries.filter(e=>gmNoticeSame(e.j,h));if(hits.length){for(const e of hits)e.h=h;continue}
    entries.push({j:{id:h.id,company:h.company,title:h.title,roles:h.roles,posted:h.posted,deadline:h.deadline,deadline_type:'date',recruit_email:h.recruit_email,url:h.url,source:'공개 채용공고 보완',status:'eligible',archived:true,reason:'공개 채용공고의 접수처 및 모집기간 확인',evidence:[{source:h.url,text:'공개 모집공고의 지원 이메일 및 접수기간 확인'}]},h});
  }return entries;
}
function gmMatch(m,jobs,record){
  if(gmBlocked(m.subject))return null;
  const explicit=gmIntent(m.subject), formatted=gmFormat(m.subject), subject=gmNorm(m.subject),day=gmDay(m.time), candidates=[];
  const entries=gmEntries(jobs);
  for(const {j,h} of entries){
    const r=record(j)||{}, names=[j.company,...(h?.aliases||[])].map(gmCompany), companyHit=names.some(n=>n.length>=3&&subject.includes(n));
    const addresses=gmEmails(r.gmailRecruiter||j.recruit_email||h?.recruit_email||''), addressHit=addresses.some(x=>m.to.includes(x));
    if(!(companyHit||addressHit))continue;
    if(addresses.length&&!addressHit)continue;
    const posted=j.posted||h?.posted||'',end=r.deadline||j.deadline||h?.deadline||'';
    if((posted&&day<posted)||(end&&day>end))continue;
    const roles=[...(j.roles||[]),...(h?.roles||[])].map(gmNorm).filter(x=>x.length>=3);
    const roleHit=roles.some(x=>subject.includes(x))||gmJobTitle(j.title).length>=4&&subject.includes(gmJobTitle(j.title));
    const internship=/인턴|intern/i.test(m.subject)&&/인턴|intern/i.test(j.title);
    const knownFormat=companyHit&&internship&&formatted;
    if(!(explicit||knownFormat||formatted&&addressHit&&roleHit))continue;
    // A generic internship title can auto-match only with a known exact recruitment address.
    candidates.push({j,companyHit,addressHit,roleHit,internship,dated:!!posted&&!!end});
  }
  const specific=candidates.filter(c=>c.roleHit),pool=specific.length?specific:candidates;
  if(pool.length>1)return {ambiguous:true,jobs:pool.map(c=>c.j)};
  if(pool.length===1){const c=pool[0];return {job:c.j,auto:c.dated&&c.addressHit&&(c.roleHit||c.companyHit&&c.internship)||c.dated&&explicit&&c.companyHit&&c.roleHit};}
  // Unknown employer/role: keep a review candidate, never guess the employer from an email alias.
  return explicit||formatted?{unmatched:true}:null;
}
function gmPendingMarkup(p,i){
  return `<div class="listitem"><strong>${esc(p.company||'공고 미매칭')} · ${esc(p.role||'회사·직무 확인 필요')}</strong><br><small>${esc(p.subject)} · ${esc(gmDay(p.time))} · ${esc((p.to||[]).join(', '))}</small><div class="line">${p.jobId?btn('지원완료','gmail-accept',`data-value="${i}"`):btn('기존 공고 연결 / 직접 등록','gmail-register',`data-value="${i}"`)} ${btn('무시','gmail-ignore',`data-value="${i}"`)}</div></div>`;
}
function gmailPanel(){
  return `<div class="section"><h2>Gmail 발신함 연동</h2><p class="muted">최근 발신 메일 최대 100건(90일 이내)의 제목·수신자·발송일만 이 브라우저에서 대조합니다. 본문·첨부파일은 읽지 않고 OpenAI, Render, GitHub에 메일 정보를 보내지 않습니다. Render는 Google 인증 코드와 일회용 토큰 교환에만 사용합니다. 수집 전 발송한 지원 메일도 대조하고, 미매칭 메일은 직접 확인 목록에 남깁니다.</p><p class="muted">팝업 없이 Google 인증 페이지로 이동합니다. 조사 서버 연결이 필요합니다.</p><div class="line"><button type="button" class="primary" onclick="gmConnect(event)">Google 계정 연결</button> ${btn('발신함 확인','gmail-scan',gm.busy?'disabled':'')} ${btn('연결 해제','gmail-disconnect')}</div><p class="muted" role="status">${esc(gm.message)}</p>${gm.pending.length?`<details open><summary>직접 확인할 지원 후보 (${gm.pending.length})</summary>${gm.pending.map(gmPendingMarkup).join('')}</details>`:''}<p class="muted">탭이 열려 있고 인증이 유효할 때 10분마다 확인합니다. 새로고침 또는 인증 만료 후에는 다시 연결해야 합니다. 채용 담당자 이메일은 공고 상세에서 직접 등록할 수 있습니다.</p></div>`;
}
function gmUpdate(message){gm.message=message;if(page==='applications'||page==='settings')render()}
function gmailDataReady(){
  // A later collected version of a public notice inherits the locally imported record only if unique.
  for(const h of GM_NOTICES){const old=store.records[h.id];if(!old||!applied(old.status))continue;const hits=data.jobs.filter(j=>gmNoticeSame(j,h));if(hits.length!==1)continue;const j=hits[0],r=store.records[j.id];if(r&&applied(r.status))continue;if(r&&(r.status==='검토 제외'||r.decision==='excluded'))continue;store.records[j.id]={...old,...r,status:old.status,appliedAt:old.appliedAt,snapshot:j};delete store.records[h.id];save()}
  gm.ready=true;render();gmFinishRedirect()
}
const GM_PENDING='career-gmail-oauth-pending';
async function gmConnect(event){
  event?.preventDefault();if(gm.busy)return;
  if(!researchURL||!accessToken){gmUpdate('설정에서 조사 서버를 먼저 연결하세요.');return}
  gm.busy=true;gmUpdate('Google 인증 페이지 준비 중…');
  try{
    const x=await api('/api/gmail/start',{method:'POST'});
    const u=new URL(x.url);if(u.origin!=='https://accounts.google.com'||u.pathname!=='/o/oauth2/v2/auth'||!x.state||!x.proof)throw Error('잘못된 인증 응답');
    sessionStorage.setItem(GM_PENDING,JSON.stringify({state:x.state,proof:x.proof,server:researchURL}));
    location.assign(u.href);
  }catch(e){gm.busy=false;gmUpdate('Google 인증 시작 실패: '+e.message)}
}
async function gmFinishRedirect(){
  const u=new URL(location.href);if(u.searchParams.get('gmail_return')!=='1')return;
  u.searchParams.delete('gmail_return');history.replaceState(null,'',u.pathname+u.search+u.hash);
  let p;try{p=JSON.parse(sessionStorage.getItem(GM_PENDING)||'null')}catch{}
  sessionStorage.removeItem(GM_PENDING);
  if(!p||p.server!==researchURL||!accessToken){gmUpdate('인증 세션이 없습니다. 같은 탭에서 조사 서버 연결 후 다시 시도하세요.');return}
  gmUpdate('Google 인증 완료 확인 중…');
  try{
    const x=await api('/api/gmail/finish',{method:'POST',body:JSON.stringify({state:p.state,proof:p.proof})});
    if(!x.access_token)throw Error('접근 토큰이 없습니다.');
    gm.token=x.access_token;gm.expiry=Date.now()+Number(x.expires_in||3600)*1000;gm.cache.clear();gm.pending=[];
    clearInterval(gm.timer);gm.timer=setInterval(()=>{if(!document.hidden&&gm.token)gmScan()},600000);gmScan();
  }catch(e){gmUpdate('Google 인증 완료 실패: '+e.message)}
}
async function gmGet(path,token){const res=await fetch('https://gmail.googleapis.com/gmail/v1/users/me/'+path,{headers:{Authorization:'Bearer '+token},cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer'});if(!res.ok)throw new Error('Gmail HTTP '+res.status);return res.json()}
function gmSeen(){if(!store.gmailSeen||typeof store.gmailSeen!=='object'||Array.isArray(store.gmailSeen))store.gmailSeen={};return store.gmailSeen}
function gmApply(j,p){if(!j||applied(state(j))||state(j)==='검토 제외'||effective(j)==='excluded')return false;const r=edit(j);r.snapshot=j;r.status='지원완료';r.appliedAt=new Date(p.time).toISOString();r.appliedVia='gmail';gmSeen()[p.id]=true;return true}
async function gmScan(){
  if(gm.busy)return;if(!gm.ready){gmUpdate('공고 데이터가 준비되지 않았습니다. 다시 확인해 주세요.');return}
  if(!gm.token||Date.now()>gm.expiry-30000){gm.token='';clearInterval(gm.timer);gmUpdate('Google 계정 연결이 필요합니다.');return}
  const token=gm.token;gm.busy=true;gmUpdate('발신함 대조 중…');
  try{
    const list=await gmGet('messages?labelIds=SENT&maxResults=100&fields=messages(id),nextPageToken',token);
    const ids=(list.messages||[]).map(m=>m.id), cutoff=Date.now()-90*86400000;let scanned=0,marked=0,pending=[];
    const query=new URLSearchParams({format:'metadata',fields:'id,internalDate,labelIds,payload(headers)'});for(const h of ['Subject','To'])query.append('metadataHeaders',h);
    for(let i=0;i<ids.length;i+=5){
      if(token!==gm.token)return;
      const batch=await Promise.all(ids.slice(i,i+5).map(async id=>{if(gm.cache.has(id))return gm.cache.get(id);const m=await gmGet('messages/'+encodeURIComponent(id)+'?'+query,token);const h=n=>m.payload?.headers?.find(x=>x.name.toLowerCase()===n)?.value||'';let x={id:m.id,time:Number(m.internalDate),subject:h('subject'),to:gmEmails(h('to')),sent:(m.labelIds||[]).includes('SENT')};gm.cache.set(id,x);return x}));
      if(token!==gm.token)return;
      for(const m of batch){if(!m.sent||!Number.isFinite(m.time)||m.time<cutoff||m.time>Date.now()+60000)continue;scanned++;if(gmSeen()[m.id])continue;
        const match=gmMatch(m,all(),rec);if(!match)continue;
        const base={id:m.id,subject:m.subject,time:m.time,to:m.to};
        if(match.unmatched){pending.push(base);continue}
        const targets=match.ambiguous?match.jobs:[match.job];
        for(const j of targets){if(applied(state(j))||state(j)==='검토 제외'||effective(j)==='excluded')continue;
          const p={...base,jobId:j.id,job:j,company:j.company,role:roleLabel(j)};
          if(!match.ambiguous&&match.auto){if(gmApply(j,p))marked++}else pending.push(p);
        }
      }
    }
    gm.pending=pending;save();gmUpdate(`최근 발신 ${scanned}건 확인 · 자동 지원완료 ${marked}건 · 직접 확인 ${pending.length}건${list.nextPageToken?' · 최대 100건 범위':''}`);
  }catch(e){save();if(token!==gm.token)return;if(e.message.includes('401')){gm.token='';clearInterval(gm.timer)}gmUpdate('Gmail 확인 실패: '+e.message+' · 연결 및 Gmail API 사용 설정 확인');}
  finally{gm.busy=false;if(page==='applications'||page==='settings')render()}
}
async function gmDisconnect(){const t=gm.token;gm.token='';gm.expiry=0;clearInterval(gm.timer);gm.cache.clear();gm.pending=[];sessionStorage.removeItem(GM_PENDING);if(t){try{const x=await api('/api/gmail/revoke',{method:'POST',body:JSON.stringify({token:t})});if(!x.revoked)throw Error()}catch{gmUpdate('브라우저 연결 해제됨 · Google 계정 설정에서 앱 접근을 취소할 수 있습니다.');return}}gmUpdate('연결 해제됨 · 기존 지원 기록 유지')}
function gmRegister(p){
  const company=prompt('지원한 회사명');if(!company?.trim())return false;
  const hits=all().filter(j=>gmSameCompany(j.company,company.trim()));
  if(hits.length){const answer=prompt('기존 공고를 연결하려면 번호를 입력하세요. 새 지원 기록은 0을 입력하세요.\n'+hits.map((j,i)=>`${i+1}. ${j.title} · ${roleLabel(j)} · ${j.posted||'등록일 미확인'}`).join('\n'),'1');if(answer===null)return false;const n=Number(answer);if(!Number.isInteger(n)||n<0||n>hits.length)return false;if(n){const j=hits[n-1];return gmApply(j,p)||applied(state(j))}}
  const role=prompt('지원 직무 또는 공고 제목');if(!role?.trim())return false;
  const j={id:'gmail-manual-'+(crypto.randomUUID?crypto.randomUUID():Date.now()+'-'+Math.random().toString(36).slice(2)),company:company.trim(),title:role.trim(),roles:[role.trim()],posted:'',deadline:null,status:'eligible',archived:true,source:'Gmail 지원 이력 직접 확인',reason:'발신 메일을 확인하여 직접 등록한 지원 이력',evidence:[]};
  return gmApply(j,p);
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(!b)return;switch(b.dataset.act){case 'gmail-scan':gmScan();break;case 'gmail-disconnect':gmDisconnect();break;case 'gmail-register':case 'gmail-accept':case 'gmail-ignore':{const i=Number(b.dataset.value),p=gm.pending[i];if(!p)break;
  if(b.dataset.act==='gmail-register'){if(!gmRegister(p))break;gmSeen()[p.id]=true}
  else if(b.dataset.act==='gmail-accept'){const j=all().find(j=>j.id===p.jobId)||p.job;if(!gmApply(j,p)&&!applied(state(j)))break;gmSeen()[p.id]=true}
  else gmSeen()[p.id]=true;
  gm.pending=gm.pending.filter(x=>x.id!==p.id);save();gmUpdate(`직접 확인 남은 ${gm.pending.length}건`);render();break}}});
