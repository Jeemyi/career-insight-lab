'use strict';
// Browser-only Gmail metadata access. No client secret, refresh token or server transfer.
const GMAIL_SCOPE='https://www.googleapis.com/auth/gmail.metadata';
let gm={token:'',expiry:0,busy:false,ready:false,message:'연결 전',pending:[],cache:new Map(),timer:null};
const gmNorm=s=>String(s||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
const gmCompany=s=>gmNorm(String(s||'').replace(/주식회사|㈜|\(주\)|유한회사/g,''));
const gmEmails=s=>[...new Set((String(s||'').match(/[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi)||[]).map(x=>x.toLowerCase()))];
function gmDay(t){return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date(t))}
function gmIntent(s){return !/^(re|fw|fwd)\s*[:：]|문의|질문|검토\s*요청|첨삭|취소|철회|추천|전달|테스트|양식\s*요청/i.test(s)&&/입사\s*지원|채용\s*지원|지원\s*서|지원\s*합니다|지원\s*메일|지원\s*제출|인턴\s*지원|신입\s*지원|서류\s*제출/i.test(s)}
function gmMatch(m,jobs,record){
  if(!gmIntent(m.subject))return null;
  const subject=gmNorm(m.subject), day=gmDay(m.time);
  let candidates=[];
  for(const j of jobs){
    const r=record(j)||{}, company=gmCompany(j.company), companyHit=company.length>=3&&subject.includes(company);
    const addresses=gmEmails(r.gmailRecruiter||j.recruit_email||''), addressHit=addresses.some(x=>m.to.includes(x));
    const roles=(j.roles||[]).map(gmNorm).filter(x=>x.length>=3), roleHit=roles.some(x=>subject.includes(x));
    if(!(companyHit||addressHit))continue;
    if(addresses.length&&!addressHit)continue;
    const posted=j.posted||'', end=r.deadline||j.deadline||'';
    if((posted&&day<posted)||(end&&day>end))continue;
    candidates.push({j,companyHit,addressHit,roleHit,dated:!!posted});
  }
  // A known exact recipient or explicit company name is needed; do not guess a role.
  const roleCandidates=candidates.filter(c=>c.roleHit);
  const pool=roleCandidates.length?roleCandidates:candidates;
  if(pool.length!==1)return pool.length?{ambiguous:true,jobs:pool.map(c=>c.j)}:null;
  const c=pool[0];
  return {job:c.j,auto:c.dated&&((c.roleHit&&(c.companyHit||c.addressHit))||(c.companyHit&&c.addressHit&&candidates.length===1))};
}
function gmailPanel(){
  return `<div class="section"><h2>Gmail 발신함 연동</h2><p class="muted">최근 발신 메일 최대 100건(90일 이내)의 제목·수신자·발송일만 이 브라우저에서 대조합니다. 본문·첨부파일은 읽지 않고 OpenAI, Render, GitHub에 메일 정보를 보내지 않습니다. Render는 Google 인증 코드와 일회용 토큰 교환에만 사용합니다. 명확히 일치하는 지원 메일만 자동 체크합니다.</p><p class="muted">팝업 없이 Google 인증 페이지로 이동합니다. 조사 서버 연결이 필요합니다.</p><div class="line"><button type="button" class="primary" onclick="gmConnect(event)">Google 계정 연결</button> ${btn('발신함 확인','gmail-scan',gm.busy?'disabled':'')} ${btn('연결 해제','gmail-disconnect')}</div><p class="muted" role="status">${esc(gm.message)}</p>${gm.pending.length?`<details open><summary>직접 확인할 지원 후보 (${gm.pending.length})</summary>${gm.pending.map((p,i)=>`<div class="listitem"><strong>${esc(p.company)} · ${esc(p.role)}</strong><br><small>${esc(p.subject)} · ${esc(gmDay(p.time))}</small><div class="line">${btn('지원완료','gmail-accept',`data-value="${i}"`)} ${btn('무시','gmail-ignore',`data-value="${i}"`)}</div></div>`).join('')}</details>`:''}<p class="muted">탭이 열려 있고 인증이 유효할 때 10분마다 확인합니다. 새로고침 또는 인증 만료 후에는 다시 연결해야 합니다. 채용 담당자 이메일은 공고 상세에서 직접 등록할 수 있습니다.</p></div>`;
}
function gmUpdate(message){gm.message=message;if(page==='applications'||page==='settings')render()}
function gmailDataReady(){gm.ready=true;gmFinishRedirect()}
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
        const match=gmMatch(m,all(),rec);if(!match)continue;if(match.ambiguous){for(const j of match.jobs){if(!applied(state(j))&&state(j)!=='검토 제외'&&effective(j)!=='excluded')pending.push({id:m.id,jobId:j.id,company:j.company,role:roleLabel(j),subject:m.subject,time:m.time})}continue}const j=match.job;if(applied(state(j))||state(j)==='검토 제외'||effective(j)==='excluded')continue;
        const p={id:m.id,jobId:j.id,company:j.company,role:roleLabel(j),subject:m.subject,time:m.time};
        if(match.auto){if(gmApply(j,p))marked++}else pending.push(p);
      }
    }
    gm.pending=pending;save();gmUpdate(`최근 발신 ${scanned}건 확인 · 자동 지원완료 ${marked}건 · 직접 확인 ${pending.length}건${list.nextPageToken?' · 최대 100건 범위':''}`);
  }catch(e){save();if(token!==gm.token)return;if(e.message.includes('401')){gm.token='';clearInterval(gm.timer)}gmUpdate('Gmail 확인 실패: '+e.message+' · 연결 및 Gmail API 사용 설정 확인');}
  finally{gm.busy=false;if(page==='applications'||page==='settings')render()}
}
async function gmDisconnect(){const t=gm.token;gm.token='';gm.expiry=0;clearInterval(gm.timer);gm.cache.clear();gm.pending=[];sessionStorage.removeItem(GM_PENDING);if(t){try{const x=await api('/api/gmail/revoke',{method:'POST',body:JSON.stringify({token:t})});if(!x.revoked)throw Error()}catch{gmUpdate('브라우저 연결 해제됨 · Google 계정 설정에서 앱 접근을 취소할 수 있습니다.');return}}gmUpdate('연결 해제됨 · 기존 지원 기록 유지')}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(!b)return;switch(b.dataset.act){case 'gmail-scan':gmScan();break;case 'gmail-disconnect':gmDisconnect();break;case 'gmail-accept':case 'gmail-ignore':{const i=Number(b.dataset.value),p=gm.pending[i];if(!p)break;if(b.dataset.act==='gmail-accept'){const j=all().find(j=>j.id===p.jobId);gmApply(j,p)}else gmSeen()[p.id]=true;gm.pending=gm.pending.filter(x=>x.id!==p.id);save();render();break}}});
