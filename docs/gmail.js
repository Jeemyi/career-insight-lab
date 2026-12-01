'use strict';
// Browser-only Gmail candidate body analysis; no body or attachments sent to server.
const GM_BUILD='2026-12-01-r4-flex';
const GMAIL_SCOPE='https://www.googleapis.com/auth/gmail.readonly';
let gm={token:'',expiry:0,busy:false,ready:false,message:'연결 전',pending:[],cache:new Map(),timer:null};
const gmNorm=s=>String(s||'').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');
const gmCompany=s=>gmNorm(String(s||'').replace(/주식회사|㈜|\(주\)|유한회사/g,''));
const gmEmails=s=>[...new Set((String(s||'').match(/[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi)||[]).map(x=>x.toLowerCase()))];
function gmDay(t){return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(new Date(t))}
// Public recruitment notices only. Date-bound hints are not private application records.
const GM_NOTICES=[
  {id:'gmail-notice-ky-20261125',company:'케이와이프라이빗에쿼티',title:'운용팀 체험형 인턴 채용',roles:['운용팀'],posted:'2026-11-25',deadline:'2026-12-04',recruit_email:'kype_op@kyprivateequity.com',url:'https://www1.epasskorea.com/Customer/employment_news.asp?Cate_IDX=&LEC_IDX=&TEA_IDX=&bcs_idx=&bg_idx=9&bmode=detail&intB_idx=19468&intBc_idx=122&link_idx=1574&page=1&pageb=&searchoption=&searchstring=',aliases:['케이와이프라이빗에퀴티','KY Private Equity','KYPE']},
  {id:'gmail-notice-blackboard-20261124',company:'블랙보드자산운용',title:'운용지원본부 체험형 인턴 채용',roles:['운용지원본부'],posted:'2026-11-24',deadline:'2026-12-04',recruit_email:'hr@blackboardasset.com',url:'https://epasskorea.com/Customer/employment_news.asp?Cate_IDX=&LEC_IDX=&TEA_IDX=&bcs_idx=&bg_idx=9&bmode=detail&intB_idx=19462&intBc_idx=122&link_idx=1573&page=1&pageb=&searchoption=&searchstring=',aliases:['Blackboard Asset Management']},
  {"id":"gmail-notice-kofia-42435","company":"가디언자산운용","title":"운용지원 부문 신입 또는 경력 채용","roles":["운용지원"],"posted":"2026-09-28","deadline":"2026-10-02","recruit_email":"hanjaechan@guardian-invest.co.kr","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42435","aliases":[],"subjectRule":"^입사지원서"},
  {"id":"gmail-notice-kofia-42250","company":"아이파트너스자산운용","title":"경영관리팀 신입/경력직 채용","roles":["경영관리팀","경영지원"],"posted":"2026-09-15","deadline":"2026-09-30","recruit_email":"skkim@ipam.co.kr","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42250","aliases":[],"subjectRule":"^입사지원경영관리팀"},
  {"id":"gmail-notice-kofia-42263","company":"포트코리아자산운용","title":"인턴(채용 전환형) 채용","roles":["인턴","운용지원"],"posted":"2026-09-16","deadline":"2026-09-21","recruit_email":"fort_hr@fortkorea.com","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42263","aliases":[],"subjectRule":"^입사지원인턴"},
  {"id":"gmail-notice-kofia-42221","company":"월넛자산운용","title":"인턴(체험형) 모집","roles":["경영지원팀 운용지원파트","운용지원본부"],"posted":"2026-09-14","deadline":"2026-09-18","recruit_email":"walnut@wimco.kr, dck@wimco.kr","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42221","aliases":[],"subjectRule":"^입사지원(?:서류재송부운용지원본부|경영지원팀운용지원본부인턴)"},
  {"id":"gmail-notice-kofia-42188","company":"흥국자산운용","title":"운용지원실 펀드회계팀 인턴(신입) 채용공고","roles":["운용지원실 펀드회계팀"],"posted":"2026-09-10","deadline":"2026-09-17","recruit_email":"recruit@hkfund.co.kr","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42188","aliases":[],"subjectRule":"^입사지원운용지원실펀드회계팀인턴"},
  {"id":"gmail-notice-kofia-42099","company":"씨앗자산운용","title":"자산운용본부 채용연계형 인턴 모집","roles":["자산운용본부"],"posted":"2026-09-07","deadline":"2026-09-13","recruit_email":"recruit@ssiaat.com","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42099","aliases":[],"subjectRule":"^입사지원자산운용본부채용연계형인턴"},
  {"id":"gmail-notice-kofia-42123","company":"더제이자산운용","title":"자산운용팀 인턴 채용","roles":["자산운용팀"],"posted":"2026-09-08","deadline":"2026-09-18","recruit_email":"recruit@thejasset.com","url":"https://www.kofia.or.kr/brd/m_96/view.do?seq=42123","aliases":[],"subjectRule":"^입사지원자산운용팀인턴"}
];
function gmBlocked(s){return /^(re|fw|fwd)\s*[:：]|문의|질문|검토\s*요청|첨삭|취소|철회|추천|전달|테스트|양식\s*요청|면접\s*(일정|안내|확인|감사)|합격\s*(안내|통보)|불합격/i.test(s)}
function gmIntent(s){return !gmBlocked(s)&&/입사\s*지원|채용\s*지원|지원\s*서|지원\s*합니다|지원\s*메일|지원\s*제출|인턴\s*지원|신입\s*지원|서류\s*제출|이력서\s*제출|job application|apply for/i.test(s)}
function gmFormat(s){return !gmBlocked(s)&&/(인턴|신입|경력|intern|resume|이력서|입사지원)/i.test(s)&&/[_＿]|[\[\]【】]|\bapplication\b/i.test(s)}
function gmSameCompany(a,b){return gmCompany(a).replace(/에퀴티/g,'에쿼티')===gmCompany(b).replace(/에퀴티/g,'에쿼티')}
function gmJobTitle(s){return gmNorm(s).replace(/체험형|채용연계형|채용공고|채용|모집|공고/g,'')}
function gmNoticeSame(j,h){
  if(!gmSameCompany(j.company,h.company))return false;
  if(j.id===h.id)return true;
  const seq=u=>{try{const x=new URL(u);return /(^|\.)kofia\.or\.kr$/.test(x.hostname)?x.searchParams.get('seq'):null}catch{return null}};
  const a=seq(j.url),b=seq(h.url);if(a&&b&&a===b)return true;
  const title=x=>gmJobTitle(String(x||'').replace(/\[마감\]|\(~[^)]*\)/g,''));
  return title(j.title)===title(h.title)&&(j.posted?Math.abs(Date.parse(j.posted)-Date.parse(h.posted))<=7*86400000:j.deadline===h.deadline)&&(!j.deadline||j.deadline===h.deadline);
}
function gmEntries(jobs){
  const entries=jobs.map(j=>({j,h:null}));
  for(const h of GM_NOTICES){const hits=entries.filter(e=>gmNoticeSame(e.j,h));if(hits.length){for(const e of hits)e.h=h;continue}
    entries.push({j:{id:h.id,company:h.company,title:h.title,roles:h.roles,posted:h.posted,deadline:h.deadline,deadline_type:'date',recruit_email:h.recruit_email,url:h.url,source:'공개 채용공고 보완',status:'eligible',archived:true,reason:'공개 채용공고의 접수처 및 모집기간 확인',evidence:[{source:h.url,text:'공개 모집공고의 지원 이메일 및 접수기간 확인'}]},h});
  }return entries;
}
function gmPublicMatch(m,jobs,record,extracted=null){
  if(gmBlocked(m.subject)||!gmIntent(m.subject))return null;
  const day=gmDay(m.time),subject=gmNorm(m.subject);
  const hits=gmEntries(jobs).filter(({j,h})=>{
    if(!h?.subjectRule||day<h.posted||day>h.deadline||!new RegExp(h.subjectRule).test(subject))return false;
    const addresses=gmEmails(h.recruit_email);
    if(!addresses.length||!addresses.every(x=>m.to.includes(x)))return false;
    return !extracted?.company||gmSameCompany(extracted.company,h.company);
  });
  if(hits.length){
    const groups=new Map();for(const e of hits){if(!groups.has(e.h.id))groups.set(e.h.id,[]);groups.get(e.h.id).push(e)}
    if(groups.size===1){const group=[...groups.values()][0];const done=group.filter(({j})=>applied((record(j)||{}).status));
      // Reuse an applied record, then a current collected posting, then the historical notice.
      const choice=done[0]||group.find(({j})=>!j.archived)||group.find(({j,h})=>j.id===h.id)||group[0];
      return {job:choice.j,auto:true,publicNotice:true};}
    return {ambiguous:true,jobs:hits.map(x=>x.j)};
  }
  return null;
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
// Read candidate message text locally. Never execute HTML or fetch attached parts.
function gmText(payload){
  const plain=[],html=[];
  function visit(p){if(!p||p.filename||p.body?.attachmentId||p.headers?.some(h=>h.name.toLowerCase()==='content-disposition'&&/^attachment/i.test(h.value)))return;
    if(p.mimeType==='message/rfc822')return;
    if(/^text\/(plain|html)$/i.test(p.mimeType||'')&&p.body?.data){try{const raw=p.body.data.replace(/-/g,'+').replace(/_/g,'/');const bytes=Uint8Array.from(atob(raw),c=>c.charCodeAt(0));const type=p.headers?.find(h=>h.name.toLowerCase()==='content-type')?.value||'';const charset=type.match(/charset\s*=\s*["']?([\w-]+)/i)?.[1]||'utf-8';let text;try{text=new TextDecoder(charset).decode(bytes)}catch{text=new TextDecoder().decode(bytes)};(p.mimeType.toLowerCase()==='text/plain'?plain:html).push(text)}catch{}}
    for(const x of p.parts||[])visit(x);
  }visit(payload);
  const clean=s=>s.replace(/<\s*(script|style|blockquote)\b[^>]*>[\s\S]*?<\s*\/\s*\1\s*>/gi,'').replace(/<(?:br\b[^>]*|\/(?:p|div|li|tr|h[1-6]))\s*>/gi,'\n').replace(/<[^>]*>/g,'').replace(/&(?:nbsp|#160|#xA0);/gi,' ').replace(/&amp;/gi,'&').replace(/&lt;/gi,'<').replace(/&gt;/gi,'>').replace(/&quot;/gi,'"');
  return (plain.length?plain.join('\n'):html.map(clean).join('\n')).split(/\n\s*(?:> |[- ]*Original Message|[- ]*Forwarded message|On .+wrote:)/i)[0].slice(0,12000);
}
function gmCleanCompany(s){return String(s||'').trim().replace(/^[\s,，:：.!！]+|[\s,，:：.!！]+$/g,'').replace(/^(?:안녕하십니까|안녕하세요|안녕하세요\s*[,，])\s*[,，.!！]?\s*/,'').replace(/(?:의|\s+귀중)$/,'').trim()}
function gmValidCompany(s){return s.length>=3&&s.length<=55&&/^[\p{L}\p{N}()㈜&.· -]+$/u.test(s)&&!/(?:지원하|지원자|입사지원|채용공고|첨부|안녕|귀하|귀사|귀\s*사|당사|담당자|인사팀|채용팀|인턴|신입|감사|입니다|드립니다|합니다)/.test(s)}
function gmCleanRole(s){return String(s||'').replace(/^\s*(?:\[?입사\s*지원\]?|\[?채용\s*지원\]?|지원\s*부문\s*[:：]|지원\s*직무\s*[:：])\s*[_\] :：-]*/,'').replace(/\s*채용\s*(?:공고)?\s*$/,'').replace(/\s*모집\s*$/,'').trim().replace(/^[\s\[【]+|[\s\]】]+$/g,'').trim()}
function gmValidRole(s){return s.length>=2&&s.length<=65&&!/지원하|지원자|제출|첨부|안녕|감사|검토|이력서|자기소개서|입니다|드립니다|합니다|^채용$|^입사지원$/.test(s)&&/[\p{L}]/u.test(s)&&/(운용|리서치|투자|관리|마케팅|영업|지원|본부|팀|부문|인턴|신입|경력|회계|재무|사무|직원|업무|전략|분석|개발|intern|analyst|research)/i.test(s)}
function gmRoleCore(s){return gmNorm(s).replace(/체험형|채용연계형|정규직|계약직|채용공고|채용|모집|공고|신입직원|신입|인턴사원|인턴|경력직|경력|지원자|부문|본부|직원|팀|internship|intern/g,'').replace(/위험관리/g,'리스크관리')}
function gmRoleCompatible(a,b){const x=gmRoleCore(a),y=gmRoleCore(b);if(!x||!y)return false;return x===y||(x.endsWith('운용역')&&y.endsWith('운용역'))||(Math.min(x.length,y.length)>=3&&(x.includes(y)||y.includes(x)))}
function gmExtract(m,jobs){
  const body=String(m.body||'').normalize('NFKC').replace(/\u200b|\u200c|\u200d|\ufeff/g,'').replace(/\r\n?/g,'\n');if(gmBlocked(m.subject)||!body)return null;
  // Only explicit submission language; inquiries and forwarded material are excluded.
  const submission=/(?:입사\s*지원서|지원\s*서류|지원서|이력서|자기소개서|입사지원\s*서류|서류).{0,35}(?:첨부|제출|송부|보내)|(?:첨부|제출|송부).{0,25}(?:지원서|이력서|서류)|(?:채용|인턴|신입|직무|부문|팀|본부).{0,25}(?:지원합니다|지원드립니다|지원하는|지원하고자)/i.test(body);
  if(!submission&&!(gmIntent(m.subject)&&/(?:첨부|제출|송부|보내드립니다|지원합니다|지원드립니다)/.test(body)))return null;
  const names=[];const add=s=>{s=gmCleanCompany(s);if(gmValidCompany(s)&&!names.some(x=>gmSameCompany(x,s)))names.push(s)};
  for(const line of body.split(/\r?\n/).slice(0,14)){
    const hit=line.match(/^\s*(?:안녕하십니까|안녕하세요)?\s*[,，.!！]?\s*([^,，:：.!！\n]{3,55}?)\s+(?:채용\s*담당자|인사\s*담당자|채용\s*팀|인사\s*팀)\s*(?:님|귀하|께|앞)?[,.!！\s]*$/);if(hit)add(hit[1]);
    const salutation=line.match(/(?:^|[,.!！]\s*)(?:안녕하십니까|안녕하세요)?\s*[,，.!！]?\s*([가-힣A-Za-z0-9㈜()&· .-]{2,45}?)\s*(?:채용|인사)\s*(?:담당자|팀)\s*(?:님|귀하|께|앞)/);if(salutation)add(salutation[1]);
    const explicit=line.match(/^\s*(?:지원\s*회사|회사명|지원\s*기업)\s*[:：]\s*(.+)$/);if(explicit)add(explicit[1]);
  }
  // A known company's exact name in the opening application sentences is a secondary source.
  const intro=body.split(/\r?\n/).slice(0,9).join(' ');
  if(!names.length){for(const j of jobs){const name=String(j.company||'').replace(/주식회사|㈜|\(주\)/g,'').trim();if(name.length>=3&&intro.includes(name)&&new RegExp('(?:채용|지원|담당자)').test(intro))add(name)}}
  if(!names.length){
    // Restrict extraction to company-form words in application sentences, not arbitrary body mentions.
    const matches=intro.matchAll(/([가-힣A-Za-z0-9&·-]{1,30}(?:자산운용|투자자문|투자일임|자산평가|투자증권|프라이빗에[쿼퀴]티|캐피탈|증권|선물|투자운용|자산관리))(?:의|에|에서|\s|[,.])/g);
    for(const x of matches)add(x[1]);
    if(!names.length){for(const j of jobs){const a=gmEmails(j.recruit_email||'');if(a.some(x=>m.to.includes(x)))add(j.company)}}
  }
  if(names.length!==1)return null;
  const company=names[0];let roles=[];
  for(const line of body.split(/\r?\n/).slice(0,18)){
    let s=line.trim().replace(/^(?:저는|이번|금번)\s+/,'').replace(/^(?:안녕하십니까|안녕하세요)\s*[,，.!！]?\s*/,'');if(s.startsWith(company))s=s.slice(company.length).replace(/^\s*(?:의\s*|에서\s*|에\s*)?/,'');s=s.replace(/^(?:에서\s*)?(?:모집(?:하는|중인)|채용\s*중인|채용\s*공고의)\s*/, '');
    const h=s.match(/^(.{2,75}?)\s*(?:채용\s*)?(?:에|으로)\s*지원(?:하는|합니다|드립니다|하고자|하였습니다|하여)/);const e=s.match(/^(?:지원\s*직무|지원\s*부문)\s*[:：]\s*(.+)$/);
    if(h||e){const r=gmCleanRole((h||e)[1]);if(gmValidRole(r)&&!roles.includes(r))roles.push(r)}
  }
  let subject=gmCleanRole(m.subject.replace(/^\s*\[?입사\s*지원(?:서|\s*서류\s*재송부)?\]?\s*[_ :：-]*/, '')).split(/[_＿]/)[0].trim();subject=subject.replace(/^\((.+)\)$/,'$1').replace(/^\[(.+)\]$/,'$1');if(subject.startsWith(company))subject=subject.slice(company.length).trim();subject=gmCleanRole(subject.replace(/\s*지원\s*$/,''));
  const specific=roles.filter(r=>gmRoleCore(r).length>=2);const role=specific[0]||((gmValidRole(subject)&&gmRoleCore(subject).length>=2)?subject:roles[0]);
  if(!role||!gmValidRole(role)||gmRoleCore(role).length<2||specific.some(r=>!gmRoleCompatible(r,role)))return {company,role:'',certain:false};
  return {company,role,certain:true};
}
function gmBodyMatch(m,jobs,record,extracted=gmExtract(m,jobs)){if(!extracted)return null;const {company,role,certain}=extracted;if(!certain)return {unmatched:true,company,role};
  const day=gmDay(m.time),entries=gmEntries(jobs),same=entries.filter(({j})=>gmSameCompany(j.company,company));
  const fits=same.filter(({j,h})=>{const r=record(j)||{},start=j.posted||h?.posted||'',end=r.deadline||j.deadline||h?.deadline||'';const roles=[j.title,...(j.roles||[])];if(!roles.some(x=>gmRoleCompatible(x,role)))return false;
    if(j.source==='Gmail 발신 지원 이력'){return r.appliedAt&&gmDay(Date.parse(r.appliedAt))===day}
    if((start&&day<start)||(end&&day>end))return false;
    const a=/인턴|intern/i.test(role+' '+m.subject),b=/인턴|intern/i.test(j.title),c=/신입|경력/.test(j.title);if(a&&!b&&c||!a&&/신입|경력/.test(role+' '+m.subject)&&b)return false;
    const addresses=gmEmails(r.gmailRecruiter||j.recruit_email||h?.recruit_email||'');return !addresses.length||addresses.some(x=>m.to.includes(x));
  });
  if(fits.length>1)return {ambiguous:true,jobs:fits.map(x=>x.j)};
  if(fits.length===1)return {job:fits[0].j,auto:true};
  // An overlapping but incompatible vacancy must be reviewed, not silently merged.
  const conflicts=same.filter(({j,h})=>{if(j.source==='Gmail 발신 지원 이력')return false;const r=record(j)||{},start=j.posted||h?.posted||'',end=r.deadline||j.deadline||h?.deadline||'';return !(start&&day<start||end&&day>end)&&[j.title,...(j.roles||[])].some(x=>gmRoleCompatible(x,role))});
  if(conflicts.length)return {unmatched:true,company,role};
  return {job:{id:'gmail-body-'+m.id,company,title:role,roles:[role],posted:'',deadline:null,status:'eligible',archived:true,source:'Gmail 발신 지원 이력',reason:'발신 지원 메일에서 회사와 직무 확인 (공개 공고 원문 미확인)',evidence:[]},auto:true};
}

// Separate proof of submission from identification of the exact vacancy.
function gmDomains(to){return [...new Set((to||[]).map(a=>String(a).toLowerCase().split('@')[1]).filter(Boolean))]}
function gmCorporate(to){return gmDomains(to).filter(d=>! /^(gmail\.com|naver\.com|daum\.net|hanmail\.net|outlook\.com|hotmail\.com|yahoo\.[\w.]+|icloud\.com|nate\.com|kakao\.com|proton\.me)$/.test(d))}
function gmSubjectRole(s,company=''){
  let r=String(s||'').normalize('NFKC').replace(/^\s*[\[【]?\s*(?:입사\s*지원(?:\s*서류\s*재송부|서)?|채용\s*지원|지원서\s*(?:제출|재송부)?)[\]】]?\s*[_ :：-]*/,'').split(/[_＿]/)[0].trim();
  r=r.replace(/^[\[(【]+|[\])】]+$/g,'').replace(/\s*(?:지원자|지원|채용|모집)\s*$/,'').trim();
  if(company&&r.startsWith(company))r=r.slice(company.length).trim();
  return gmValidRole(r)?r:'';
}
function gmGenericRole(r){return !r||!gmRoleCore(r)||/^(지원직무미확인|인턴|신입|경력|채용전환형인턴|채용연계형인턴|체험형인턴)$/.test(gmNorm(r))}
function gmFlexibleExtract(m,jobs){
  const body=String(m.body||'').normalize('NFKC').replace(/[\u200b\u200c\u200d\ufeff]/g,'').replace(/\r\n?/g,'\n');
  const intro=body.split('\n').slice(0,18).join('\n'), header=body.split('\n').slice(0,9).join(' '), sub=String(m.subject||'');
  if(gmBlocked(sub)||/^(?:입사\s*지원\s*(?:취소|철회)|지원\s*(?:취소|철회))/.test(sub))return null;
  const submit=/(?:입사\s*지원서|지원\s*서류|지원서|이력서|자기소개서|서류).{0,50}(?:첨부|제출|송부|보내)|(?:첨부|제출|송부).{0,30}(?:지원서|이력서|서류)|(?:채용|인턴|신입|직무|부문|팀|본부).{0,40}(?:지원합니다|지원드립니다|지원하는|지원하고자)|(?:지원합니다|지원드립니다|지원하고자|입사지원).{0,45}(?:첨부|제출|송부)/s.test(intro);
  const intent=gmIntent(sub)||/\b(?:job application|resume submission)\b/i.test(sub)||/지원자|채용\s*지원|신입\s*지원|인턴\s*지원|서류\s*재송부/.test(sub);
  const formatted=gmFormat(sub), domains=gmCorporate(m.to);
  if(!intent&&!submit&&!formatted)return null;
  if(!submit&&/(?:양식|공고|지원\s*자격|채용\s*여부).{0,20}(?:문의|질문|요청)|지원\s*(?:취소|철회)|지원서.{0,20}(?:첨삭|검토해\s*주)/s.test(intro))return null;
  const evidence=new Map();
  function add(name,score){name=gmCleanCompany(name);if(!gmValidCompany(name))return;const k=gmCompany(name);const old=evidence.get(k);if(!old||old.score<score)evidence.set(k,{name,score})}
  const entries=gmEntries(jobs);
  for(const {j,h} of entries){
    const name=j.company, addresses=gmEmails(j.recruit_email||h?.recruit_email||''), ns=[name,...(h?.aliases||[])].map(gmCompany).filter(n=>n.length>=3);
    if(addresses.some(a=>m.to.includes(a)))add(name,8);
    else if(gmCorporate(addresses).some(d=>domains.includes(d)))add(name,5);
    if(ns.some(n=>gmNorm(sub).includes(n)))add(name,9);
    if(ns.some(n=>gmNorm(header).includes(n)))add(name,9);
  }
  // Previously unseen employers: accept greeting, explicit company field, and company-form words.
  for(const line of intro.split('\n')){
    const explicit=line.match(/^\s*(?:지원\s*회사|회사명|지원\s*기업)\s*[:：]\s*(.+)$/);if(explicit)add(explicit[1],10);
    const greeting=line.match(/^(?:\s*(?:안녕하십니까|안녕하세요)[\s,.!，。]*)?\s*([^,，:：.!！\n]{3,55}?)\s*(?:채용|인사|HR)\s*(?:담당자|팀)(?:님|귀하|께|앞)?[\s,.!！]*$/i);if(greeting)add(greeting[1],10);
  }
  const companyWords=/(?:[가-힣A-Za-z0-9&·-]{1,30}(?:자산운용|투자자문|투자일임|자산평가|투자증권|프라이빗에[쿼퀴]티|캐피탈|증권|선물|투자운용|자산관리|인베스트먼트|파트너스|은행|보험|회계법인|Asset\s+Management|Capital|Securities))(?=의|에|에서|\s|[,.]|$)/gi;
  for(const match of (sub+' '+header).matchAll(companyWords))add(match[0],7);
  const strict=gmExtract(m,jobs);if(strict?.company)add(strict.company,10);
  const sorted=[...evidence.values()].sort((a,b)=>b.score-a.score);let company='';
  if(sorted.length&&(!sorted[1]||sorted[0].score>sorted[1].score))company=sorted[0].name;
  else if(sorted.length&&sorted.every(x=>gmSameCompany(x.name,sorted[0].name)))company=sorted[0].name;
  // No invented employer name: keep the actual recipient domain as a temporary label.
  const companyUnknown=!company; if(!company)company='회사명 미확인'+(domains.length===1?' ('+domains[0]+')':'');
  let role=gmSubjectRole(sub,companyUnknown?'':company);
  if(strict?.role&&(!role||gmGenericRole(role)))role=strict.role;
  if(!role){const x=intro.match(/(?:지원\s*직무|지원\s*부문)\s*[:：]\s*([^\n]+)/);if(x&&gmValidRole(gmCleanRole(x[1])))role=gmCleanRole(x[1]);}
  if(!role){for(const line of intro.split('\n')){let x=line.trim().replace(/^(?:안녕하십니까|안녕하세요)[\s,.!]*/,'');if(!companyUnknown&&x.startsWith(company))x=x.slice(company.length).replace(/^\s*(?:의|에서|에)?\s*(?:모집하는|모집중인)?\s*/,'');const r=x.match(/^(.{2,70}?)\s*(?:채용\s*)?(?:에|으로)\s*지원(?:하는|합니다|드립니다|하고자)/);if(r&&gmValidRole(gmCleanRole(r[1]))){role=gmCleanRole(r[1]);break}}}
  if(!role&&/인턴|intern/i.test(sub))role='인턴';if(!role&&/신입/.test(sub))role='신입';
  return {company,companyUnknown,role:role||'지원 직무 미확인',domains,confirmed:intent||submit||formatted&&!companyUnknown&&!!role&&!/업무보고|업무일지|회의|자료공유|정산|근무일지|일정|안내|합격|교육|급여/.test(sub),intent,submit};
}
function gmFlexibleMatch(m,jobs,record){
  const info=gmFlexibleExtract(m,jobs);if(!info)return null;
  const {company,companyUnknown,role,domains}=info, day=gmDay(m.time), generic=gmGenericRole(role), resent=/재송부|재제출|재발송|수정본|다시\s*(?:제출|송부)/.test(m.subject);
  if(!info.confirmed)return {unmatched:true,company:companyUnknown?'':company,role};
  const matches=[];
  for(const {j,h} of gmEntries(jobs)){
    const r=record(j)||{}, addresses=gmEmails(r.gmailRecruiter||j.recruit_email||h?.recruit_email||''), jd=[...gmCorporate(addresses),...(j.gmailDomains||[])];
    const addr=addresses.some(a=>m.to.includes(a)), domain=jd.some(d=>domains.includes(d)), same=!companyUnknown&&gmSameCompany(j.company,company), roleHit=!generic&&[j.title,...(j.roles||[])].some(x=>gmRoleCompatible(x,role));
    if(!same&&!addr&&!domain)continue;
    // A clear employer conflict or a different specific job cannot be linked just because the address matches.
    if(!companyUnknown&&!same&&!String(j.company).startsWith('회사명 미확인'))continue;
    const historical=j.source==='Gmail 발신 지원 이력';
    const start=j.posted||h?.posted||'',end=r.deadline||j.deadline||h?.deadline||'';
    const dateFit=(!start||day>=start)&&(!end||day<=end), dated=!!(start||end), prior=r.appliedAt?Date.parse(r.appliedAt):NaN, gap=Math.abs(m.time-prior)/86400000;
    if(historical){if(!(gap<=14&&(roleHit||resent&&(generic||gmGenericRole(j.title)))&&(same||addr||domain)))continue;matches.push({j,score:16+(roleHit?4:0)+(addr?2:0)});continue;}
    if(!roleHit&&!generic)continue;
    // Dates and recipient match are supporting evidence, not universal vetoes. Very distant postings are not auto-linked.
    const distance=day<start?(Date.parse(start)-Date.parse(day))/86400000:end&&day>end?(Date.parse(day)-Date.parse(end))/86400000:0;
    if(dated&&!dateFit&&distance>14)continue;
    if(!roleHit&&!(addr&&dateFit))continue;
    if(!same&&!addr)continue;
    const score=(same?5:0)+(addr?5:0)+(domain?2:0)+(roleHit?5:0)+(dated&&dateFit?3:0)+(dated&&!dateFit?-2:0);
    if(score>=10)matches.push({j,score});
  }
  matches.sort((a,b)=>b.score-a.score);
  if(matches.length&&(!matches[1]||matches[0].score>=matches[1].score+3))return {job:matches[0].j,auto:true,flexible:true};
  // An uncertain vacancy never blocks recording a clearly sent application.
  const j={id:'gmail-flex-'+m.id,company,title:role,roles:[role],posted:'',deadline:null,status:'eligible',archived:true,source:'Gmail 발신 지원 이력',gmailDomains:domains,gmailCompanyUnknown:companyUnknown,reason:'발신 지원 메일 확인 · '+(companyUnknown?'회사명 미확인 · ':'')+(matches.length?'기존 공고 연결 미확정':'공개 공고 원문 미확인'),evidence:[]};
  return {job:j,auto:true,flexible:true,provisional:companyUnknown||generic||matches.length>0};
}

function gmPendingMarkup(p,i){
  return `<div class="listitem"><strong>${esc(p.company||'공고 미매칭')} · ${esc(p.role||'회사·직무 확인 필요')}</strong><br><small>${esc(p.subject)} · ${esc(gmDay(p.time))} · ${esc((p.to||[]).join(', '))}</small><div class="line">${p.jobId?btn('지원완료','gmail-accept',`data-value="${i}"`):btn('기존 공고 연결 / 직접 등록','gmail-register',`data-value="${i}"`)} ${btn('무시','gmail-ignore',`data-value="${i}"`)}</div></div>`;
}
function gmailPanel(){
  return `<div class="section"><h2>Gmail 발신함 연동</h2><p class="muted">매칭 버전 ${GM_BUILD}</p><p class="muted">최근 발신 메일 최대 100건(90일 이내)의 제목·수신자·발송일을 확인하고 지원 후보의 본문에서 회사·직무를 추출합니다. 읽기 전용 권한이며 첨부파일을 별도로 조회하지 않습니다. 본문은 저장하거나 OpenAI, Render, GitHub에 전송하지 않습니다. 지원 메일로 판단되면 기존 공고 연결 또는 지원 이력 자동 등록합니다. 회사·직무·공고가 불확실해도 지원 이력을 등록하고 미확인으로 표시합니다. 지원 여부 자체가 애매한 경우만 직접 확인합니다. Render는 인증 코드와 일회용 토큰 교환에만 사용합니다.</p><p class="muted">팝업 없이 Google 인증 페이지로 이동합니다. 조사 서버 연결이 필요합니다.</p><div class="line"><button type="button" class="primary" onclick="gmConnect(event)">Google 계정 연결</button> ${btn('발신함 확인','gmail-scan',gm.busy?'disabled':'')} ${btn('연결 해제','gmail-disconnect')}</div><p class="muted" role="status">${esc(gm.message)}</p>${gm.pending.length?`<details open><summary>직접 확인할 지원 후보 (${gm.pending.length})</summary>${gm.pending.map(gmPendingMarkup).join('')}</details>`:''}<p class="muted">탭이 열려 있고 인증이 유효할 때 10분마다 확인합니다. 새로고침 또는 인증 만료 후에는 다시 연결해야 합니다. 채용 담당자 이메일은 공고 상세에서 직접 등록할 수 있습니다.</p></div>`;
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
    const ids=(list.messages||[]).map(m=>m.id), cutoff=Date.now()-90*86400000;let scanned=0,marked=0,publicMatched=0,provisional=0,pending=[];
    const query=new URLSearchParams({format:'metadata',fields:'id,internalDate,labelIds,payload(headers)'});for(const h of ['Subject','To'])query.append('metadataHeaders',h);
    const messages=[];
    for(let i=0;i<ids.length;i+=5){
      if(token!==gm.token)return;
      const batch=await Promise.all(ids.slice(i,i+5).map(async id=>{if(gm.cache.has(id))return gm.cache.get(id);const m=await gmGet('messages/'+encodeURIComponent(id)+'?'+query,token);const h=n=>m.payload?.headers?.find(x=>x.name.toLowerCase()===n)?.value||'';let x={id:m.id,time:Number(m.internalDate),subject:h('subject'),to:gmEmails(h('to')),sent:(m.labelIds||[]).includes('SENT')};gm.cache.set(id,x);return x}));
      if(token!==gm.token)return;
      messages.push(...batch);
    }
    // Oldest first so a later resend can reuse the original record.
    messages.sort((a,b)=>a.time-b.time);
    for(const m of messages){if(!m.sent||!Number.isFinite(m.time)||m.time<cutoff||m.time>Date.now()+60000)continue;scanned++;if(gmSeen()[m.id])continue;
        // Match an exact, date-bound public recruitment notice before using heuristic body extraction.
        let match=gmPublicMatch(m,all(),rec);
        if(!match&&!gmBlocked(m.subject)&&(gmIntent(m.subject)||gmFormat(m.subject)||/인턴|신입|채용|이력서|resume|application|지원자|재송부/i.test(m.subject))){
          // Read text for candidate messages only, discard raw body immediately after local matching.
          if(!m.bodyChecked){try{const full=await gmGet('messages/'+encodeURIComponent(m.id)+'?format=full&fields=payload',token);if(token!==gm.token)return; m.body=gmText(full.payload);m.bodyChecked=true;}catch(e){if(token!==gm.token)return;if(/HTTP (401|403)/.test(e.message))throw e;}}
          try{match=gmFlexibleMatch(m,all(),rec)}finally{delete m.body;m.bodyChecked=false;}
        }
        if(!match)continue;
        if(match.publicNotice)publicMatched++;
        const base={id:m.id,subject:m.subject,time:m.time,to:m.to};
        if(match.unmatched){pending.push({...base,company:match.company,role:match.role});continue}
        const targets=match.ambiguous?match.jobs:[match.job];
        for(const j of targets){if(applied(state(j))){if(!match.ambiguous){gmSeen()[m.id]=true;const r=rec(j);if((match.publicNotice||match.flexible)&&r.appliedVia==='gmail'&&r.appliedAt&&m.time<Date.parse(r.appliedAt))r.appliedAt=new Date(m.time).toISOString()}continue}if(state(j)==='검토 제외'||effective(j)==='excluded')continue;
          const p={...base,jobId:j.id,job:j,company:j.company,role:roleLabel(j)};
          if(!match.ambiguous&&match.auto){if(gmApply(j,p)){marked++;if(match.provisional)provisional++}}else pending.push(p);
        }
    }
    gm.pending=pending;save();gmUpdate(`최근 발신 ${scanned}건 확인 · 자동 지원완료 ${marked}건 · 공개 공고 대조 ${publicMatched}건 · 정보 미확정 자동 등록 ${provisional}건 · 직접 확인 ${pending.length}건${list.nextPageToken?' · 최대 100건 범위':''}`);
  }catch(e){save();if(token!==gm.token)return;if(e.message.includes('401')){gm.token='';clearInterval(gm.timer)}gmUpdate('Gmail 확인 실패: '+e.message+(e.message.includes('403')?' · Google 읽기 전용 권한 승인 및 서버 업데이트 확인':' · 연결 및 Gmail API 사용 설정 확인'));}
  finally{gm.busy=false;if(page==='applications'||page==='settings')render()}
}
async function gmDisconnect(){const t=gm.token;gm.token='';gm.expiry=0;clearInterval(gm.timer);gm.cache.clear();gm.pending=[];sessionStorage.removeItem(GM_PENDING);if(t){try{const x=await api('/api/gmail/revoke',{method:'POST',body:JSON.stringify({token:t})});if(!x.revoked)throw Error()}catch{gmUpdate('브라우저 연결 해제됨 · Google 계정 설정에서 앱 접근을 취소할 수 있습니다.');return}}gmUpdate('연결 해제됨 · 기존 지원 기록 유지')}
function gmRegister(p){
  const company=prompt('지원한 회사명',p.company||'');if(!company?.trim())return false;
  const hits=all().filter(j=>gmSameCompany(j.company,company.trim()));
  if(hits.length){const answer=prompt('기존 공고를 연결하려면 번호를 입력하세요. 새 지원 기록은 0을 입력하세요.\n'+hits.map((j,i)=>`${i+1}. ${j.title} · ${roleLabel(j)} · ${j.posted||'등록일 미확인'}`).join('\n'),'1');if(answer===null)return false;const n=Number(answer);if(!Number.isInteger(n)||n<0||n>hits.length)return false;if(n){const j=hits[n-1];return gmApply(j,p)||applied(state(j))}}
  const role=prompt('지원 직무 또는 공고 제목',p.role||'');if(!role?.trim())return false;
  const j={id:'gmail-manual-'+(crypto.randomUUID?crypto.randomUUID():Date.now()+'-'+Math.random().toString(36).slice(2)),company:company.trim(),title:role.trim(),roles:[role.trim()],posted:'',deadline:null,status:'eligible',archived:true,source:'Gmail 지원 이력 직접 확인',reason:'발신 메일을 확인하여 직접 등록한 지원 이력',evidence:[]};
  return gmApply(j,p);
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(!b)return;switch(b.dataset.act){case 'gmail-scan':gmScan();break;case 'gmail-disconnect':gmDisconnect();break;case 'gmail-register':case 'gmail-accept':case 'gmail-ignore':{const i=Number(b.dataset.value),p=gm.pending[i];if(!p)break;
  if(b.dataset.act==='gmail-register'){if(!gmRegister(p))break;gmSeen()[p.id]=true}
  else if(b.dataset.act==='gmail-accept'){const j=all().find(j=>j.id===p.jobId)||p.job;if(!gmApply(j,p)&&!applied(state(j)))break;gmSeen()[p.id]=true}
  else gmSeen()[p.id]=true;
  gm.pending=gm.pending.filter(x=>x.id!==p.id);save();gmUpdate(`직접 확인 남은 ${gm.pending.length}건`);render();break}}});
