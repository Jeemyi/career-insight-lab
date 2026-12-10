'use strict';
// The only personal information sent to the authenticated server is this allowlist.
const CLOUD_FIELDS=['snapshot','status','appliedAt','appliedVia','read','star','listHidden','decision','deadline','memo','migratedAliases','researchRun','researchSavedAt','researchReportAt'];
const CLOUD_JOB_FIELDS=['id','company','title','roles','url','apply_url','source','source_url','official_url','verification','posted','deadline','deadline_type','status','reason','evidence','attachments','first_seen','alias_ids','signature','archived','identity','role','role_group','posting_id','group_id'];
const CLOUD_ID=/^[A-Za-z0-9_-]{1,160}$/;
const cloudKey=()=>`career-cloud-base-v1:${researchURL}`;
const cloudEnabled=()=>!!researchURL&&localStorage.getItem('career-cloud-enabled:'+researchURL)==='1';
const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
const canonical=v=>v===undefined?'undefined':v===null?'null':Array.isArray(v)?'['+v.map(canonical).join(',')+']':typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
const sameCloud=(a,b)=>canonical(a)===canonical(b);
function cloudJob(j){return Object.fromEntries(CLOUD_JOB_FIELDS.filter(k=>own(j,k)).map(k=>[k,j[k]]))}
function cloudSnapshot(){let out={};for(const [id,r] of Object.entries(store.records)){if(!CLOUD_ID.test(id)||['__proto__','constructor','prototype'].includes(id)||!r||typeof r!=='object')continue;for(const k of CLOUD_FIELDS)if(own(r,k)&&r[k]!==undefined&&(k!=='snapshot'||r[k]&&typeof r[k]==='object'))out['r/'+id+'/'+k]=k==='snapshot'?cloudJob(r[k]):r[k]};for(const j of store.manual)if(j&&CLOUD_ID.test(j.id))out['m/'+j.id]=cloudJob(j);return JSON.parse(JSON.stringify(out))}
// Missing is a deletion only after a common baseline exists. Independent field edits merge.
function cloudMerge(base,local,server,prefer=''){const data={},conflicts=[];for(const k of new Set([...Object.keys(base),...Object.keys(local),...Object.keys(server)])){const b=base[k],l=local[k],s=server[k];let v;if(sameCloud(l,s))v=l;else if(sameCloud(l,b))v=s;else if(sameCloud(s,b))v=l;else if(k.endsWith('/snapshot')&&l&&s){v={...s,...l}}else{conflicts.push(k);v=prefer==='server'?s:l}if(v!==undefined)data[k]=v}return {data,conflicts}}
function cloudApply(next){const old=cloudSnapshot();for(const k of Object.keys(old)){if(own(next,k))continue;const [kind,id,field]=k.split('/');if(kind==='r'&&store.records[id]){if(field==='snapshot'&&Object.keys(store.records[id]).some(f=>!CLOUD_FIELDS.includes(f)))continue;delete store.records[id][field];if(!Object.keys(store.records[id]).length)delete store.records[id]}else if(kind==='m')store.manual=store.manual.filter(j=>j.id!==id)}
  for(const [k,v] of Object.entries(next)){const [kind,id,field]=k.split('/');if(!CLOUD_ID.test(id)||['__proto__','constructor','prototype'].includes(id))continue;if(kind==='r'&&CLOUD_FIELDS.includes(field)){if(!own(store.records,id))store.records[id]={};if(field==='snapshot')store.records[id][field]={...(store.records[id][field]||{}),...v};else store.records[id][field]=v}else if(kind==='m'){const i=store.manual.findIndex(j=>j.id===id);if(i<0)store.manual.push(v);else store.manual[i]={...store.manual[i],...v}}}
  // Keep local-only material, filters, credentials, Gmail identifiers, and draft text.
  try{localStorage.setItem(KEY,JSON.stringify(store));return true}catch{toast('동기화 결과를 브라우저에 저장하지 못했습니다. 개인 백업을 내려받으세요.');return false}}
let cloudBusy=false,cloudTimer=null,cloudMessage='동기화 사용 안 함',cloudConflicts=[],cloudAgain=false,cloudLast='';
function cloudBase(){try{return JSON.parse(localStorage.getItem(cloudKey())||'{}')}catch{return {}}}
function cloudSetBase(x){try{localStorage.setItem(cloudKey(),JSON.stringify(x));return true}catch{return false}}
function cloudLabel(s){cloudMessage=s;const el=$('cloud-status');if(el)el.textContent=s;const c=$('cloud-conflict');if(c)c.hidden=!cloudConflicts.length;const t=$('cloud-conflict-list');if(t)t.textContent=cloudConflicts.slice(0,8).map(k=>{const [,id,f]=k.split('/');return (store.records[id]?.snapshot?.company||id)+' '+(f||'직접 등록 공고')}).join(' · ')+(cloudConflicts.length>8?' …':'')}
function cloudPanel(){return `<div class="section"><h2>영구 저장 및 기기 동기화</h2><p class="note">심층조사 결과는 Supabase DB에 저장됩니다. 동기화를 켜면 지원 상태·지원일·관심·숨김·열람·메모와 공고 정보가 같은 서버를 쓰는 기기에서 공유됩니다. Gmail 원문·토큰·수신자 주소 목록, 내 자료, 제출본과 개인 작성용 자료는 전송하지 않습니다. Gmail에서 만든 지원 기록 ID에는 원본 메일 식별자가 포함될 수 있습니다. 메모에 개인정보를 쓰면 메모도 서버에 저장됩니다.</p><div class="line">${btn(cloudEnabled()?'지금 동기화':'동기화 시작','cloudsync','','primary')}${btn('기존 브라우저 보고서 이전','cloudreports')}${cloudEnabled()?btn('이 기기 동기화 끄기','cloudstop'):''}</div><p class="muted" id="cloud-status">${esc(cloudMessage)}</p><div id="cloud-conflict" ${cloudConflicts.length?'':'hidden'}><p class="note">같은 항목이 양쪽에서 변경되어 선택이 필요합니다. <span id="cloud-conflict-list">${esc(cloudConflicts.join(' · '))}</span></p><div class="line">${btn('충돌 항목: 이 기기 값 유지','cloudlocal')}${btn('충돌 항목: 서버 값 유지','cloudserver')}</div></div></div>`}
function cloudSchedule(){if(!cloudEnabled()||!accessToken)return;clearTimeout(cloudTimer);cloudTimer=setTimeout(()=>cloudSync(),1000)}
async function cloudSync(prefer=''){if(!cloudEnabled()||!researchURL||!accessToken||document.hidden)return;if(cloudBusy){cloudAgain=true;return}if(cloudConflicts.length&&!prefer)return;cloudBusy=true;const url=researchURL,token=accessToken;const active=()=>url===researchURL&&token===accessToken&&cloudEnabled();cloudLabel('동기화 중…');try{
  let base=cloudBase();if(!base||typeof base!=='object'||Array.isArray(base))base={};
  for(let attempt=0;attempt<3;attempt++){
    const remote=await api('/api/personal');if(!active())return;const before=cloudSnapshot();const merged=cloudMerge(base,before,remote.data||{},prefer);
    if(merged.conflicts.length&&!prefer){cloudConflicts=merged.conflicts;cloudLabel('충돌 '+cloudConflicts.length+'건 · 선택 필요 (양쪽 기록 유지)');return}
    let committed=remote;
    if(!sameCloud(merged.data,remote.data)){try{committed=await api('/api/personal',{method:'POST',body:JSON.stringify({revision:remote.revision,data:merged.data})})}catch(e){if(e.message.includes('다른 기기의 변경'))continue;throw e}}
    if(!active())return;const current=cloudSnapshot();const final=cloudMerge(before,current,committed.data,'local').data;const changed=!sameCloud(current,final);
    if(!cloudApply(final)||!cloudSetBase(committed.data))throw Error('브라우저 저장 공간 부족 · 개인 백업 필요');
    migrateAliasRecords();
    cloudConflicts=[];cloudLast=new Date().toLocaleTimeString('ko-KR');cloudLabel('동기화 완료 · '+cloudLast);if(!sameCloud(final,committed.data))cloudAgain=true;
    if(changed){const el=document.activeElement;if(el&&['INPUT','TEXTAREA','SELECT'].includes(el.tagName)){cloudDeferredRender=true}else render();if(page==='prepare'){restoredResearch.clear();if(job())restoreResearch(job())}}
    return;
  }throw Error('다른 기기 변경이 계속되어 다시 시도하세요.');
}catch(e){if(active())cloudLabel('동기화 실패 · 이 기기 기록 유지: '+e.message)}finally{cloudBusy=false;if(cloudAgain){cloudAgain=false;cloudSchedule()}}}
let cloudDeferredRender=false;
function cloudStart(){if(!researchURL||!accessToken){toast('조사 서버부터 연결하세요.');return}if(!cloudEnabled()){if(!confirm('지원 기록·공고·관심·숨김·메모를 Render를 통해 Supabase에 저장하고 다른 기기와 공유할까요? Gmail 원문과 개인 경험자료는 보내지 않습니다. Gmail에서 생성한 지원 기록 ID에는 메일 식별자가 포함될 수 있습니다.'))return;localStorage.setItem('career-cloud-enabled:'+researchURL,'1');render()}cloudSync()}
function cloudStop(){if(!confirm('이 기기의 자동 동기화를 끌까요? 서버와 브라우저의 기존 기록은 삭제하지 않습니다.'))return;localStorage.removeItem('career-cloud-enabled:'+researchURL);clearTimeout(cloudTimer);cloudConflicts=[];cloudLabel('동기화 사용 안 함');render()}
function cloudInit(){if(cloudEnabled()){cloudLabel(accessToken?'동기화 연결 확인 중':'동기화 켜짐 · 조사 서버 연결 필요');if(accessToken)cloudSchedule()}document.addEventListener('visibilitychange',()=>{if(!document.hidden)cloudSchedule()});window.addEventListener('focus',cloudSchedule);document.addEventListener('focusout',()=>{if(cloudDeferredRender){cloudDeferredRender=false;setTimeout(()=>{if(!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement?.tagName))render()},0)}});setInterval(()=>{if(!document.hidden&&cloudEnabled()&&accessToken)cloudSync()},120000)}

async function cloudReports(){if(!researchURL||!accessToken){toast('조사 서버부터 연결하세요.');return}if(!confirm('이 브라우저에 저장된 완료 조사 보고서만 영구 DB로 복사할까요? API 조사 비용은 발생하지 않습니다.'))return;try{const rows=(await reportTransaction('readonly',o=>o.getAll())).filter(validReport);let done=0,failed=0;for(const x of rows){try{await api('/api/research/import',{method:'POST',body:JSON.stringify(x)});done++}catch{failed++}}toast('보고서 이전 '+done+'건 · 실패 '+failed+'건 · 로컬 원본 유지')}catch(e){toast('보고서 이전 실패: '+e.message)}}
