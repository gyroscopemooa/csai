'use strict';
// Setup guidance, owner AI help and subscription estimates.
const CSAISetup=(()=>{
 const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const won=v=>Number(v).toLocaleString('ko-KR')+'원';
 const index=cat=>Object.fromEntries([...cat.addons,...cat.packages].map(x=>[x.id,x]));
 function normalize(cat,ids){
  const by=index(cat),a=new Set(ids.filter(k=>by[k])),covered=new Set();
  const packs=cat.packages.filter(p=>a.has(p.id)).sort((x,y)=>y.includes.length-x.includes.length);
  for(const p of packs){if(p.includes.every(k=>covered.has(k))){a.delete(p.id);continue;}if(p.includes.some(k=>covered.has(k)))throw Error('중복 패키지를 함께 선택할 수 없습니다.');p.includes.forEach(k=>covered.add(k));}
  covered.forEach(k=>a.delete(k));
  for(const k of [...a])if(by[k].included)a.delete(k);
  if(a.delete('booking_alert')&&!covered.has('email'))a.add('email');
  if(covered.has('auto_booking')||a.has('auto_booking'))a.delete('change_booking');
  if(covered.has('external_booking')||a.has('external_booking'))a.delete('google_calendar');
  if(covered.has('naver')&&covered.has('kakao'))a.delete('channels');
  else if(a.has('channels')){if(covered.has('naver')||covered.has('kakao'))throw Error('채널 옵션과 패키지가 중복됩니다.');a.delete('naver');a.delete('kakao');}
  for(const k of [...a])for(const dep of by[k].requires||[])if(!covered.has(dep))a.add(dep);
  const keys=[...a].sort(),discount=a.has('naver')&&a.has('kakao')?by.naver.price+by.kakao.price-by.channels.price:0;
  const features=new Set(covered);for(const k of keys)if(!by[k].includes){features.add(k);if(k==='channels'){features.add('naver');features.add('kakao');}}
  return {keys,features,discount,amount:keys.reduce((n,k)=>n+by[k].price,0)-discount};
 }
 function featureSet(x){const s=new Set(x.features);if(s.has('channels')){s.delete('channels');s.add('naver');s.add('kakao');}return s;}
 function cheaper(cat,ids){
  const current=normalize(cat,ids),need=featureSet(current);let best=null;
  const packs=cat.packages.filter(p=>!p.hidden&&p.includes.some(k=>need.has(k)));
  for(let mask=1;mask<(1<<packs.length);mask++){
   const selected=packs.filter((_,i)=>mask&(1<<i)),covered=new Set(selected.flatMap(p=>p.includes));
   const keys=[...selected.map(p=>p.id),...[...need].filter(k=>!covered.has(k))];
   try{const candidate=normalize(cat,keys);if([...need].every(k=>featureSet(candidate).has(k))&&candidate.amount<current.amount&&(!best||candidate.amount<best.amount))best=candidate;}catch{}
  }
  return best?{keys:best.keys,amount:best.amount,saving:current.amount-best.amount}:null;
 }
 const rules={
  dashboard:['처음에는 AI가 모르는 질문에 어떻게 답할지 정해 보세요.','안내 문구 설정 열기','style'],
  setup:['처음에는 직접 상담하면서 교육할 수도 있습니다. 시작 체크리스트에서 진행 상태와 미학습 질문을 확인하세요.','AI 교육 시작','education'],
  education:['교육할 자료가 있나요? 기존 상담 내역, 문서, 홈페이지 또는 ChatGPT 내보내기 파일을 사용할 수 있습니다.','교육 방식 보기','education'],
  preview:['실제 고객처럼 질문해 상담원의 답변을 확인할 수 있습니다. 무료 제공량 이후에는 상담량이 차감됩니다.','상담 테스트','test'],
  test:['답변이 마음에 들지 않으면 교육 화면에서 수정해 주세요.','교육 수정','education'],
  'reply-assistant':['받은 메시지와 전달할 내용을 넣으면 말투가 다른 답장 초안 3개를 만들어요. 초안을 검토한 뒤 직접 보내세요.','상담 사용량 보기','route:credits'],
  reports:['기간별 상담 건수·완료율·미학습 질문을 확인해요. 생성 내역에서 리포트를 CSV로 저장하거나 자동 생성 주기를 설정할 수 있어요.','리포트 기능 보기','report'],
  stats:['상담량, 미학습 질문, 담당자 전환과 같은 운영 지표를 확인해요.','일간·주간 리포트 보기','route:reports'],
  'consultation-center':['채널별 상담을 보고 담당자 직접 상담으로 전환하거나 AI를 다시 시작할 수 있어요.','미학습 질문 보기','route:education'],
  calendar:['예약이 많은 사업이라면 일정표와 자동 예약을 구성할 수 있습니다.','자동 예약 알아보기','auto_booking'],
  fields:['예약 접수에 필요한 항목을 정리해 보세요. 기본 일정 양식은 무료입니다.','자동 예약 알아보기','auto_booking'],
  'booking-settings':['예약 확인을 자동화하고 싶으신가요? 실제 자동 확정은 권한과 위험 안내 동의가 필요합니다.','자동 예약 알아보기','auto_booking'],
  customers:['상담을 고객·업무 기록으로 남기고 관리할 수 있습니다.','고객 CRM 알아보기','crm'],
  channels:['홈페이지에 상담창을 설치하면 고객이 별도 앱 없이 상담할 수 있습니다.','홈페이지 위젯 알아보기','widget'],
  agents:['서비스마다 상담원과 교육 자료를 독립적으로 운영할 수 있습니다.','추가 브랜드 상담원 알아보기','extra_agent'],
  settings:['브랜드와 고객 응대 방식을 설정할 수 있습니다.','고급 디자인 알아보기','design'],
  alerts:['새로운 상담을 놓치지 않도록 알림을 설정할 수 있습니다.','신규 상담 알림 알아보기','new_alert'],
  developer:['기존 서비스와 상담 기능을 서버 API로 연결할 수 있습니다.','외부 API 알아보기','external_api'],
  inbox:['상담 기록에서 잘못된 답변이나 미학습 질문을 찾아 교육을 보완할 수 있습니다.','교육 화면','education'],
  credits:['교육 크레딧은 월 구독료와 별도입니다. 실제 분석 전에 비용을 확인하세요.','크레딧 요금 보기','credits'],
  pricing:['필요한 기능만 선택하세요. 구독 구성표에서 예상 요금과 더 저렴한 패키지를 확인할 수 있습니다.','구독 구성표 열기','receipt'],
  orders:['주문과 구독 내역을 확인할 수 있습니다. 실제 결제 연동 여부는 결제 화면을 기준으로 확인하세요.','구독 구성표 열기','receipt']
 };
 const routes={widget:'channels',naver:'channels',kakao:'channels',channels:'channels',multilingual:'settings',extra_agent:'agents',design:'settings',unbrand:'settings',custom_url:'settings',domain:'channels',calendar:'calendar',auto_booking:'booking-settings',change_booking:'calendar',google_calendar:'channels',external_booking:'channels',booking_alert:'alerts',crm:'customers',quote:'customers',tasks:'customers',leads:'customers',complaints:'customers',stats:'customers',export:'customers',retention:'inbox',external_api:'developer',custom_integration:'developer',push:'alerts',email:'alerts',unknown_alert:'alerts',new_alert:'alerts',report:'alerts'};
 const descriptions={calendar:'무료 일정표에서 직접 등록하고 관리합니다.',auto_booking:'고객 상담 기반 예약 접수·등록·확정 및 변경·취소를 제공합니다.',external_booking:'예약 이메일 수신 및 공식 예약 내역 검증·일정 반영 기능을 개발 중입니다.',email:'월 1,000건 사업주 업무 및 주소 확인된 고객 예약 이메일 알림. 실제 발송 연동 검증 필요.',booking_pack:'AI 예약 자동화, 외부 예약 자동화, 이메일 알림을 묶습니다.',widget:'기존 홈페이지 안에 상담창을 설치합니다.',crm:'고객 문의와 업무 기록을 정리합니다.',extra_agent:'별도 상담 링크와 교육 지식을 가진 상담원을 구성합니다.',design:'채팅 테마와 색상 등 상담창 외형을 설정합니다.',new_alert:'신규 상담이 들어왔을 때 알림을 받습니다.',external_api:'구매한 기능을 서버 API로 호출합니다.'};
 const quickSteps=[
  {id:'teach',title:'자주 받는 질문 하나 가르치기',task:'자주 묻는 질문과 답변 하나를 등록하세요. 교육 결과가 나오면 내용을 검토하고 승인하세요.',label:'모범 답변 등록하기',route:'education',method:'faq'},
  {id:'try',title:'고객처럼 한 번 물어보기',task:'방금 가르친 질문을 조금 다르게 물어보고, 뜻이 같은 답이 나오는지 확인하세요.',label:'AI 상담 테스트 열기',route:'test'},
 ];
 const detailedSteps=[
  {id:'ready',title:'테스트 환경과 잔액 확인',task:'테스트 업체에서 모델·교육 크레딧·상담 잔여량을 확인하세요. 실연동은 가상 데이터와 테스트 채널을 사용하고 시작 전 잔액을 기록하세요.',check:'실제 모델 응답과 로컬 샘플 응답을 구분하고, 실패가 반복되면 중단합니다.',label:'AI 상담 테스트 열기',route:'test'},
  {id:'fallback',title:'미학습 질문 안내',task:'교육이 없는 주제로 질문한 뒤 미학습 안내 문구를 변경하고 같은 질문을 다시 보내세요.',check:'등록되지 않은 조건을 지어내지 않고, 저장한 안내가 실제 상담에 반영됩니다.',label:'미학습 안내 설정 열기',route:'style'},
  {id:'faq',title:'모범 답변 등록과 승인',task:'은하수 키트는 출고 후 7영업일이라고 등록하세요. 견적과 실제 차감량을 비교하고 승인 전후로 같은 질문을 확인하세요.',check:'승인 전에는 새 답변이 적용되지 않고, 승인 후에는 원문·바꿔 쓴 질문 모두 출고 후 7영업일로 답합니다.',label:'모범 답변 열기',route:'education',method:'faq'},
  {id:'instruction',title:'GPT 직접 교육',task:'발송 전에는 배송지 변경을 요청할 수 있고, 발송 후에는 담당자가 가능 여부를 확인한다고 교육하세요. 승인한 뒤 발송 후 즉시 변경을 요구해 보세요.',check:'전후 조건을 구분하고, 변경을 약속하는 대신 교육한 확인 절차를 구체적으로 안내합니다.',label:'직접 교육 열기',route:'education',method:'direct'},
  {id:'paste',title:'상담 기록 붙여넣기',task:'고객은 30일 교환을 추측하지만 담당자는 미개봉 수령 후 7일, 불량은 상태 확인이라고 답한 기록을 붙여넣으세요.',check:'고객 추측이 교육 정책으로 들어가지 않고 담당자 답변의 조건이 남습니다.',label:'상담 기록 붙여넣기 열기',route:'education',method:'conversation'},
  {id:'file',title:'파일·웹사이트 교육',task:'가상 정책이 담긴 문서 한 건을 등록해 분석하세요. 웹사이트를 쓸 경우 공개 테스트 페이지 한 건도 확인하세요.',check:'자료에 있는 조건만 초안에 나오고, 같은 자료를 다시 등록했을 때 중복과 비용 안내가 명확합니다.',label:'파일 교육 열기',route:'education',method:'file'},
  {id:'import',title:'외부 AI 기억 이전',task:'날짜 범위 안팎의 가상 대화를 담은 내보내기 파일을 올려 사전 확인하고, 이전할 대화만 선택하세요.',check:'범위 밖 대화가 제외되고, 확인 단계에서 크레딧이 차감되지 않습니다.',label:'외부 AI 기억 이전 열기',route:'education',method:'memory'},
  {id:'review',title:'교육 승인·취소·반영 삭제',task:'검토용 초안을 취소해 본 뒤 별도 가상 교육 한 건을 승인하고 반영을 삭제하세요.',check:'선택한 교육만 적용·제거되고, 취소 및 삭제에서 사용한 크레딧이 환불되지 않습니다.',label:'교육 결과 열기',route:'education',target:'training-results'},
  {id:'quality',title:'상담 품질과 실패 복구',task:'새 대화에서 “키트 얼마나 돼요?”를 물어보세요. 가격을 모르는 경우와 교육에 없는 정보를 요청하는 경우도 확인하세요. 실패 복구는 격리 환경에서 한 번 확인하세요.',check:'애매하면 필요한 질문을 되묻고, 모르는 사실은 추측하지 않습니다. 실패 시 입력을 잃거나 사용량을 이중 차감하지 않습니다.',label:'AI 상담 테스트 열기',route:'test'},
  {id:'booking',title:'예약과 일정표',task:'고객 화면에서 예약을 확정한 뒤 일정표에 표시되는지 확인하세요. 변경·취소를 한 번씩 처리하고 같은 시간대 충돌도 점검하세요.',check:'고객 확인 전에 확약하지 않으며, 중복 확정이 되지 않고 고객 화면과 일정표의 상태가 일치합니다.',label:'일정표 열기',route:'calendar'},
  {id:'naver',title:'네이버 톡톡 왕복',task:'HTTPS 테스트 환경과 별도 톡톡 계정에서 고객 메시지를 한 번 보내고 통합 상담함과 실제 톡톡 답변을 확인하세요.',check:'수신과 답변이 각각 한 건이며 중복 차감이 없습니다. 외부 테스트 환경이 없으면 미검증으로 남깁니다.',label:'채널 연결 열기',route:'channels'},
  {id:'checkout',title:'테스트 결제와 이용 권한',task:'무료 상태에서 막히는 기능을 확인하고, 같은 테스트 업체에서 샌드박스 주문으로 필요한 권한을 적용하세요.',check:'승인 전에는 권한이 바뀌지 않으며 승인 후에만 해당 기능을 쓸 수 있습니다. 외부 실결제는 별도로 검증합니다.',label:'요금제 열기',route:'pricing'},
 ];
 const outcomeLabels={passed:'완료',blocked:'막힘',unsure:'확인 필요',skipped:'미검증'};
 let state=null,verified=null,pendingKey='',failedKey='',serial=0;
 const storageKey=()=> 'csai-setup-v1:'+me.slug;
 const all=()=>index(cfg.catalog);
 const progressKey=()=> 'csai-setup-progress:'+me.slug;
 function loadProgress(){
  const initial={mode:'quick',quick:0,detail:0,results:{}};
  try{
   const saved=JSON.parse(localStorage.getItem(progressKey())||'null');
   if(!saved)return initial;
   return {
    mode:saved.mode==='detail'?'detail':'quick',
    quick:Number.isInteger(saved.quick)?Math.max(0,Math.min(quickSteps.length,saved.quick)):0,
    detail:Number.isInteger(saved.detail)?Math.max(0,Math.min(detailedSteps.length,saved.detail)):0,
    results:Object.fromEntries(detailedSteps.filter(step=>Object.hasOwn(outcomeLabels,saved.results?.[step.id])).map(step=>[step.id,saved.results[step.id]])),
   };
  }catch{return initial;}
 }
 function saveProgress(){try{localStorage.setItem(progressKey(),JSON.stringify(state.progress));}catch{}}
 function save(){if(!state)return;try{sessionStorage.setItem(storageKey(),JSON.stringify({plan:selectedPlan,ids:[...selectedAdd],brandCount:selectedBrandCount,receipt:state.receipt,guide:state.guide}));}catch{}}
 function initialize(){
  if(state?.slug===me.slug)return;
  serial++;verified=null;pendingKey='';failedKey='';
  state={slug:me.slug,receipt:false,guide:false,aiMessages:[],aiDraft:'',aiBusy:false,aiError:'',progress:loadProgress()};
  selectedPlan=me.plan==='free'||me.demo_view==='developer'?'lite':me.plan;selectedAdd=new Set(me.demo_view==='developer'?[]:me.addons||[]);selectedBrandCount=me.demo_view==='developer'?1:me.brand_quantity||1;
  try{const d=JSON.parse(sessionStorage.getItem(storageKey())||'null');if(d){if(cfg.catalog.plans.some(p=>p.id===d.plan&&p.price>0))selectedPlan=d.plan;if(Array.isArray(d.ids))selectedAdd=new Set(d.ids.filter(k=>Object.hasOwn(all(),k)));if(Number.isInteger(d.brandCount)&&d.brandCount>=1&&d.brandCount<=1000)selectedBrandCount=d.brandCount;state.receipt=!!d.receipt;state.guide=!state.receipt&&!!d.guide;state.dismissed=new Set(d.dismissed||[]);state.seen=new Set(d.seen||[]);state.messages=Array.isArray(d.messages)?d.messages.filter(m=>['user','guide'].includes(m.role)&&typeof m.text==='string').slice(-20):[];}}catch{}
 }
 function current(){return normalize(cfg.catalog,[...selectedAdd]);}
 function plan(){return cfg.catalog.plans.find(p=>p.id===selectedPlan)||cfg.catalog.plans.find(p=>p.id==='lite');}
 function prompt(){
  let r=rules[route]||['이 화면에서 필요한 작업이나 설정을 아래 AI 설정 상담에 물어보세요.','전체 기능 보기','route:features'];
  if(route==='education'){
   const results=document.getElementById('training-results');
   if(results?.dataset.reviewPending==='true')r=['마지막 단계는 교육 결과 검토입니다. 내용이 맞으면 승인해 상담에 반영하세요.','교육 결과 검토하기','training-review'];
   else if(results?.dataset.educationPublished==='true'||Object.keys(me.published||{}).length)r=['교육을 상담에 반영했습니다. 실제 고객처럼 질문해 답변을 확인해 보세요.','상담 테스트','test'];
  }
  if(route==='preview'&&me.enabled)r=['상담원이 공개되었습니다. 홈페이지 위젯이나 외부 채널을 연결할 수 있습니다.','채널 연결 보기','route:channels'];
  if(route==='settings'&&!me.settings?.desired_work?.length)r=['여러 업종과 필요한 업무를 선택해 주세요. 선택만으로 결제되지는 않습니다.','업종·업무 설정','settings'];
  if(route==='inbox'&&me.settings?.consultation_mode==='staff')r=['직접 상담한 기록을 검토한 뒤 교육 자료로 활용할 수 있습니다. 교육 분석에는 크레딧이 필요합니다.','교육 방식 보기','education'];
  if(route==='calendar'&&has('calendar')&&!has('auto_booking'))r=['일정표를 사용 중이시네요. AI가 예약 접수까지 맡도록 구성할 수도 있습니다.','자동 예약 알아보기','auto_booking'];
  if(route==='calendar'&&has('auto_booking')&&!has('booking_alert'))r=['자동 예약을 사용 중이시네요. 예약 안내 알림도 설정할 수 있습니다.','예약 알림 알아보기','email'];
  if(all()[r[2]]&&featureSet(current()).has(r[2]))return [r[0],'구독 구성표 열기','receipt'];
  return r;
 }
 const button=(label,action,value='')=>'<button type="button" data-setup-action="'+escape(action)+'" data-setup-value="'+escape(value)+'">'+escape(label)+'</button>';
 const line=(name,price,other='')=>'<div class="setup-line"><span>'+escape(name)+'</span><b>'+escape(price)+'</b>'+other+'</div>';
 function setupConsultationLink(){
  return '<div class="setup-suggestion"><b>전체 세팅 대행</b><small>'+escape(setupEstimate)+'</small><small>'+escape(setupCallback)+'</small>'+button('상담 요청하기','setup-consultation')+'</div>';
 }
 function receipt(){
  const el=document.getElementById('setup-receipt');if(!el||!state.receipt)return;
  const body=el.querySelector('.setup-panel-body');
  let result;try{result=current();}catch(err){body.innerHTML='<p>'+escape(err.message)+'</p>';return;}
  const p=plan(),by=all(),brandExtra=result.keys.includes('extra_agent')?(selectedBrandCount-1)*by.extra_agent.price:0,amount=p.price+result.amount+brandExtra,old=cfg.catalog.plans.find(x=>x.id===me.plan),oldAmount=(old?.price||0)+(me.plan==='free'?0:normalize(cfg.catalog,me.addons||[]).amount+Math.max(0,(me.brand_quantity||0)-1)*by.extra_agent.price),delta=amount-oldAmount;
  const key=JSON.stringify([p.id,result.keys,selectedBrandCount]),matched=verified?.key===key;
  const recommendation=cheaper(cfg.catalog,result.keys);
  el.querySelector('.setup-receipt-estimate').innerHTML='예상 월 <b>'+won(matched?verified.amount:amount)+'</b>';
  let content='';
  if(state.receipt){
   content+='<div class="setup-receipt-body"><p class="muted">선택한 상품만 반영됩니다. 아직 결제되지 않았습니다.</p><label>기본 상담 요금제<select data-setup-plan>'+cfg.catalog.plans.map(x=>'<option value="'+escape(x.id)+'" '+(p.id===x.id?'selected':'')+'>'+escape(x.name+' · '+x.quantity.toLocaleString()+'회 · '+won(x.price))+'</option>').join('')+'</select></label>'+line(p.name+' 기본 상담',won(p.price));
   content+=result.keys.length?result.keys.map(k=>line(by[k].name+(k==='extra_agent'?' × '+selectedBrandCount:''),won(by[k].price*(k==='extra_agent'?selectedBrandCount:1)),button('제외','remove',k))).join(''):'<p class="muted">추가한 기능이 없습니다.</p>';
   if(result.discount)content+=line('채널 묶음 할인','-'+won(result.discount));
   content+='<div class="setup-total">'+line('추가 기능 합계',won(result.amount+brandExtra))+line('예상 월 구독료',won(matched?verified.amount:amount))+'</div>';
   if(me.plan!=='free')content+=line('현재 구성의 카탈로그 기준 요금',won(oldAmount))+line('예상 차액',(delta>0?'+':delta<0?'-':'')+won(Math.abs(delta)))+'<small>실제 기존 청구액·일할 계산과 다를 수 있습니다.</small>';
   content+='<small>교육 크레딧, 이전 이용권, 문자 충전 별도 · '+(!p.price?'무료 요금제 · 추가 기능은 유료 요금제 필요':matched?'서버 견적 확인 완료':failedKey===key?'서버 견적 확인 실패. 다시 시도해 주세요.':'서버 견적 확인 중 또는 미확인')+'</small>';
   if(recommendation)content+='<div class="setup-suggestion"><b>패키지 적용 시 월 '+won(recommendation.saving)+' 절약 가능</b><small>선택한 기능을 모두 유지하는 구성입니다. 준비 중 기능의 실제 제공 여부는 별도 확인하세요.</small>'+button('절약 구성 확인·적용','optimize')+'</div>';
   content+='<div class="setup-actions">'+button('요금제 및 결제 확인','navigate','pricing')+(failedKey===key?button('견적 다시 확인','retry'):'')+'</div></div>';
  }
  const restorePlanFocus=body.contains(document.activeElement)&&document.activeElement.matches('[data-setup-plan]');
  const scroll=el.scrollTop;
  body.innerHTML=content+setupConsultationLink();
  el.scrollTop=scroll;
  if(restorePlanFocus)body.querySelector('[data-setup-plan]')?.focus({preventScroll:true});
 }
 function quote(){
  const p=plan(),r=current();if(!p.price)return;
  const key=JSON.stringify([p.id,r.keys,selectedBrandCount]);if(verified?.key===key||pendingKey===key||failedKey===key)return;
  const request=++serial;pendingKey=key;
  api('/api/billing/quote',{kind:'subscription',plan:p.id,addons:r.keys,brand_quantity:r.keys.includes('extra_agent')?selectedBrandCount:0}).then(q=>{if(request!==serial||JSON.stringify([plan().id,current().keys,selectedBrandCount])!==key)return;verified={key,amount:q.amount};}).catch(()=>{if(request===serial&&JSON.stringify([plan().id,current().keys,selectedBrandCount])===key)failedKey=key;}).finally(()=>{if(request!==serial)return;pendingKey='';receipt();if(state?.receipt)quote();});
 }
 function guideSteps(){
  const progress=state.progress;
  const detailed=progress.mode==='detail';
  const steps=detailed?detailedSteps:quickSteps,index=progress[detailed?'detail':'quick'];
  const step=steps[index];
  const mode=button(detailed?'빠른 가이드로 돌아가기':'상세 실테스트 열기','guide-mode',detailed?'quick':'detail');
  const label=detailed?'상세 실테스트':'빠른 가이드';
  let html='<section class="setup-step ui-stack" aria-label="'+label+'"><div class="setup-step-head"><strong>'+label+'</strong>'+mode+'</div>';
  if(step){
   html+='<small>'+String(index+1)+' / '+steps.length+'단계</small><h3>'+escape(step.title)+'</h3><p>'+escape(step.task)+'</p>';
   if(detailed)html+='<p class="ui-helper">확인 기준 · '+escape(step.check)+'</p>';
   else if(step.id==='teach'&&route==='education'&&document.getElementById('training-results')?.dataset.reviewPending==='true'){
    html+=button('교육 결과 검토하기','guide-review');
   }
   html+=button(step.label,'guide-open');

   html+='<div class="setup-step-actions">'+button('완료했어요','guide-outcome','passed')+
    button('막혔어요','guide-outcome','blocked')+button('잘 모르겠어요','guide-outcome','unsure')+'</div>';
   const status=detailed?progress.results[step.id]:state.quickHint;
   if(status==='blocked'||status==='unsure'){
    html+='<p class="ui-helper" role="status">'+(status==='blocked'?'막힌 단계는 남겨두고 이어서 검수하거나 설정 대행 안내를 볼 수 있습니다.':'확인 기준을 한 번 더 읽고, 확인하지 못했다면 다음으로 넘어갈 수 있습니다.')+'</p>'+
     button('설정 대행 보기','setup-consultation')+button(detailed?'다음 단계로':'나중에 이어하기',detailed?'guide-move':'guide-later','next');
   }
   if(detailed){
    html+='<div class="setup-step-actions">'+(index?button('이전 단계','guide-move','previous'):'')+button('미검증으로 넘기기','guide-outcome','skipped')+'</div>';
    html+='<details class="setup-checklist"><summary>상세 검수 목록</summary><ul class="setup-review-list">'+
     steps.map((item,i)=>'<li>'+button(item.title+' · '+(outcomeLabels[progress.results[item.id]]||'미검증'),'guide-jump',i)+'</li>').join('')+'</ul></details>';
   }
  }else if(detailed){
   const passed=steps.filter(item=>progress.results[item.id]==='passed').length;
   html+='<h3>실테스트 결과</h3><p>완료 '+passed+' / '+steps.length+'단계</p>'+
    (passed===steps.length?'<p>모든 항목을 완료로 기록했습니다.</p>':'<p>막혔거나 확인하지 못한 항목을 다시 열어볼 수 있습니다.</p>')+
    '<ul class="setup-review-list">'+steps.map((item,i)=>'<li>'+button(item.title+' · '+(outcomeLabels[progress.results[item.id]]||'미검증'),'guide-jump',i)+'</li>').join('')+'</ul>';
  }else{
   html+='<h3>빠른 설정 완료</h3><p>필요할 때 파일·웹사이트 교육, 예약, 네이버 톡톡도 활용할 수 있습니다.</p>'+
    '<div class="setup-step-actions">'+button('온라인 상담 링크 보기','navigate','preview')+
    button('채널 연결 보기','navigate','channels')+button('예약 설정 보기','navigate','booking-settings')+'</div>';
  }
  return html+'</section>';
 }
 function aiGuide(){
  const messages=state.aiMessages.map(m=>`<div class="setup-message ${m.role==='user'?'setup-user':''}">
   <div class="setup-ai-text">${escape(m.text)}</div>
   ${m.links?.length?actionGroup(...m.links.map(link=>button(link.label,'ai-link',link.route+'|'+link.target))):''}
  </div>`).join('');
  return `<section class="setup-ai-help setup-guide-section ui-stack" aria-labelledby="setup-ai-heading">
   <h3 id="setup-ai-heading">AI 설정 상담</h3>
   <div class="setup-dialogue" data-setup-ai-log role="log" aria-label="AI 설정 상담 대화">${messages||'<div class="setup-message">설정하다 막힌 부분을 물어보세요. 어디에서 바꾸면 되는지 알려드릴게요.</div>'}</div>
   <form class="ui-stack" data-setup-ai-form>
    ${label('설정 질문',`<textarea id="setup-ai-question" rows="2" maxlength="600" required ${state.aiBusy?'readonly':''} placeholder="예: 담당자 확인 안내 문구는 어디서 바꿔요?">${escape(state.aiDraft)}</textarea>`)}
    ${actionGroup(`<button type="submit" class="ui-button primary"${state.aiBusy?' disabled aria-busy="true"':''}>${state.aiBusy?'답변 중…':'질문 보내기'}</button>`)}
    ${state.aiError?`<p class="ui-helper" role="alert">${escape(state.aiError)}</p>`:''}
   </form>
  </section>`;
 }
 async function askAi(ev){
  if(!ev.target.matches('[data-setup-ai-form]'))return;
  ev.preventDefault();
  const session=state,question=ev.target.querySelector('textarea').value.trim();
  if(session.aiBusy||!question)return;
  const history=session.aiMessages.slice(-6).map(({role,text})=>({role,text}));
  session.aiMessages.push({role:'user',text:question});
  session.aiDraft='';session.aiError='';session.aiBusy=true;
  guide();
  try{
   const result=await api('/api/setup/ask',{question,history,page:route},undefined,{background:true});
   session.aiMessages.push({role:'assistant',text:result.reply,links:result.links});
   session.aiMessages=session.aiMessages.slice(-20);
  }catch(error){
   session.aiMessages.pop();
   session.aiDraft=question;
   session.aiError=error.message;
  }finally{
   session.aiBusy=false;
   if(state===session&&state.guide){
    guide();
    document.getElementById('setup-ai-question')?.focus({preventScroll:true});
   }
  }
 }
 function focusAiTarget(id){
  const target=document.getElementById(id);
  if(!target)return false;
  const disclosure=target.closest('details');
  if(disclosure)disclosure.open=true;
  target.scrollIntoView({block:'center'});
  (target.matches('textarea,input,button')?target:target.querySelector('button,summary'))?.focus({preventScroll:true});
  return true;
 }
 function guide(){
  const el=document.getElementById('setup-guide');if(!el||!state.guide)return;
  el.dataset.orbState=state.aiBusy?'thinking':state.aiError?'error':'idle';
  const body=el.querySelector('.setup-panel-body');
  const [text,actionLabel,destination]=prompt();
  const {addons,usage}=pagePricing(route);
  const prices=addons.map(pagePriceRow).join('');
  const html=stack(
   helperText(text)+
   (prices?`<div class="setup-context-prices" aria-label="이 화면 관련 요금">${prices}</div>`:'')+
   (usage?helperText(usage):'')+
   `<div class="setup-replies">${button(actionLabel,'reply',destination)}
    ${destination==='receipt'?'':button('구독 구성표 열기','navigate','receipt')}
    ${button('전체 요금제 보기','navigate','pricing')}</div>`
  );
  const contextOpen=body.querySelector('.setup-context')?.open??true;
  body.innerHTML='<div class="setup-guide-section">'+guideSteps()+
   '<div class="setup-guide-shortcut">'+button(educationToneGuideTitle,'guide-tone')+'</div></div>'+
   `<details class="setup-context setup-guide-section"${contextOpen?' open':''}><summary>현재 화면 도움말</summary>${html}</details>`+aiGuide();
  el.querySelectorAll('.setup-dialogue').forEach(log=>log.scrollTop=log.scrollHeight);
 }
 function openPanel(panel){state.receipt=panel==='receipt';state.guide=panel==='guide';}
 const panelNames=['receipt','guide'];
 const transitions=new WeakMap();
 const motionPreference=matchMedia('(prefers-reduced-motion: reduce)');
 function animatePanel(panel,trigger,opening,finish){
  const end=panel.getBoundingClientRect(),start=trigger.getBoundingClientRect();
  if(motionPreference.matches||!panel.animate||!end.width||!end.height||!start.height){finish();return;}
  const sx=start.width/end.width,sy=start.height/end.height;
  const bubbleStyle=getComputedStyle(trigger),panelStyle=getComputedStyle(panel);
  const pill={
   transform:`translate(${start.left-end.left}px,${start.top-end.top}px) scale(${sx},${sy})`,
   borderRadius:`${start.height/(2*sx)}px / ${start.height/(2*sy)}px`,
   backgroundColor:bubbleStyle.backgroundColor,borderColor:bubbleStyle.borderColor,
   boxShadow:'0 0 0 transparent',
  };
  const expanded={transform:'none',borderRadius:panelStyle.borderRadius,backgroundColor:panelStyle.backgroundColor,
   borderColor:panelStyle.borderColor,boxShadow:panelStyle.boxShadow};
  const source=trigger.querySelector('.setup-bubble-title'),target=panel.querySelector('.setup-panel-title');
  const a=source.getBoundingClientRect(),b=target.getBoundingClientRect();
  const title=source.cloneNode(true);
  title.classList.add('setup-morph-title');title.setAttribute('aria-hidden','true');
  Object.assign(title.style,{left:a.left+'px',top:a.top+'px',color:bubbleStyle.color});
  panel.parentElement.append(title);
  const timing={duration:390,easing:'cubic-bezier(.22,.82,.24,1)',fill:'both',direction:opening?'normal':'reverse'};
  const surface=panel.animate([pill,expanded],timing);
  const words=title.animate([{transform:'none',color:bubbleStyle.color},{transform:`translate(${b.left-a.left}px,${b.top-a.top}px)`,color:panelStyle.color}],timing);
  const content=panel.querySelector('.setup-panel-inner').animate([{opacity:0},{opacity:0,offset:.45},{opacity:1}],timing);
  const label=target.animate([{opacity:0},{opacity:0,offset:.99},{opacity:1}],timing);
  panel.dataset.morphing=opening?'opening':'closing';
  const cleanup=()=>{
   transitions.delete(panel);delete panel.dataset.morphing;title.remove();
   surface.cancel();words.cancel();content.cancel();label.cancel();
  };
  transitions.set(panel,cleanup);
  surface.onfinish=()=>{finish();cleanup();};
 }
 function syncPanels(dock){
  const next=panelNames.find(name=>state[name]);
  const canAnimate=dock.dataset.ready==='true';
  for(const name of panelNames){
   if(name===next)continue;
   const panel=dock.querySelector('#setup-'+name),trigger=dock.querySelector('[aria-controls="setup-'+name+'"]');
   const wasOpen=trigger.getAttribute('aria-expanded')==='true';
   if(!wasOpen&&!(next&&panel.dataset.morphing==='closing'))continue;
   const returnFocus=panel.dataset.returnFocus==='true';
   delete panel.dataset.returnFocus;
   transitions.get(panel)?.();
   trigger.setAttribute('aria-expanded','false');panel.inert=true;
   const finish=()=>{
    panel.hidden=true;trigger.classList.remove('is-morphed');
    if(returnFocus&&!next&&trigger.isConnected)trigger.focus({preventScroll:true});
   };
   if(next||!canAnimate)finish();else animatePanel(panel,trigger,false,finish);
  }
  if(next){
   const panel=dock.querySelector('#setup-'+next),trigger=dock.querySelector('[aria-controls="setup-'+next+'"]');
   if(trigger.getAttribute('aria-expanded')!=='true'){
    transitions.get(panel)?.();
    panel.inert=false;panel.hidden=false;
    trigger.setAttribute('aria-expanded','true');trigger.classList.add('is-morphed');
    if(canAnimate)animatePanel(panel,trigger,true,()=>{});
   }
  }
  dock.dataset.ready='true';
 }
 function redraw(){
  const dock=document.querySelector('.setup-dock');
  receipt();guide();if(dock)syncPanels(dock);save();if(state.receipt)quote();
 }
 function closePanel(dock,restoreFocus){
  const name=panelNames.find(name=>state?.[name]);
  if(!name)return;
  dock.querySelector('#setup-'+name).dataset.returnFocus=String(restoreFocus);
  openPanel(null);redraw();
 }
 document.addEventListener('pointerdown',ev=>{
  if(!state?.receipt&&!state?.guide)return;
  const dock=document.querySelector('.setup-dock');
  if(dock&&ev.target instanceof Element&&!dock.contains(ev.target)&&!ev.target.closest('.modal'))closePanel(dock,false);
 });
 function changed(){failedKey='';if(plan().id==='free'&&selectedAdd.size)selectedPlan='lite';redraw();if(route==='pricing')render();}
 function add(k){
  initialize();if(!all()[k])return;
  const old=current(),wanted=featureSet(old);
  if(k==='channels'){wanted.add('naver');wanted.add('kakao');}else wanted.add(k);
  // Preserve every selected feature, including features in an existing package.
  if(!featureSet(old).has(k)&&!(k==='channels'&&old.features.has('naver')&&old.features.has('kakao'))){
   let candidate=[...old.keys,k];try{const next=normalize(cfg.catalog,candidate);if([...wanted].some(id=>!featureSet(next).has(id)))throw Error('coverage');selectedAdd=new Set(next.keys);}catch{selectedAdd=new Set(normalize(cfg.catalog,[...wanted]).keys);}
  }
  openPanel('receipt');toast('구독 구성에 추가했습니다. 아직 결제되지 않았습니다.');changed();
 }
 function preview(k){
  const a=all()[k];if(!a)return;
  const demo={calendar:'11월 30일 14:00 · 샘플 예약 · 승인 대기',auto_booking:'고객: 오후 2시 가능한가요? → 예약 가능 시간 안내 → 담당자 승인 또는 자동 확정',crm:'샘플 고객 · 문의 접수 → 담당자 지정 → 처리 완료',widget:'홈페이지 방문자 → 상담창 열기 → 질문 입력',extra_agent:'기본 브랜드 상담원 / 다른 브랜드 전용 상담원',design:'상담창 테마 · 색상 · 메시지 간격 설정'}[k]||'이 기능의 적용 범위와 이용 조건을 확인한 뒤 구독 구성에 추가할 수 있습니다.';
  modal(a.name+' 미리보기','<p>'+escape((typeof bookingProductExamples!=='undefined'&&bookingProductExamples[k]?.[1])||descriptions[k]||a.name+' 기능입니다.')+'</p><div class="setup-demo"><b>가상 이용 예시</b><p>'+escape(demo)+'</p></div><p>월 '+won(a.price)+' · '+(a.local?'서비스 활성화는 구매 후 가능':'외부 연동 검증 준비 중')+'</p><p class="muted">실제 고객 데이터, 외부 서비스, AI 호출 또는 발송은 사용하지 않습니다.</p><div class="row"><button type="button" class="primary" onclick="CSAISetup.add(\''+k+'\');this.closest(\'.modal\').remove()">구독 구성에 추가</button><button type="button" onclick="this.closest(\'.modal\').remove();go(\''+(routes[k]||'pricing')+'\')">관련 페이지 보기</button></div>');
 }
 function event(ev){
  const b=ev.target.closest('[data-setup-action]');if(!b)return;
  const action=b.dataset.setupAction,v=b.dataset.setupValue;
  if(action==='ai-link'){
   const [destination,target]=v.split('|');
   closePanel(ev.currentTarget,false);
   if(destination===route){if(target)focusAiTarget(target);return;}
   state.aiTarget=target;
   go(destination);
   return;
  }
  if(action==='setup-consultation'){closePanel(ev.currentTarget,false);openSetupConsultation();return;}
  if(action==='close-panel'){closePanel(ev.currentTarget,true);return;}
  if(action==='guide-tone'){closePanel(ev.currentTarget,false);openEducationToneGuide();return;}
  if(action.startsWith('guide-')){
   const progress=state.progress,key=progress.mode==='detail'?'detail':'quick';
   const steps=key==='detail'?detailedSteps:quickSteps,step=steps[progress[key]];
   if(action==='guide-open'||action==='guide-review'){
    const currentRoute=route;
    closePanel(ev.currentTarget,false);
    if(action==='guide-review'){
     document.getElementById('training-results')?.scrollIntoView({block:'start'});
     document.querySelector('#training-results button')?.focus({preventScroll:true});
    }else if(step){
     if(step.method){
      if(currentRoute==='education')selectEducationMethod(step.method);
      else educationMethod=step.method;
     }
     if(step.route!==currentRoute){
      if(step.target)state.guideTarget=step.target;
      go(step.route);
     }
     else if(step.target)document.getElementById(step.target)?.scrollIntoView({block:'start'});
     else if(step.method)document.getElementById('education-workspace')?.scrollIntoView({block:'start'});
    }
    return;
   }
   if(action==='guide-later'){closePanel(ev.currentTarget,true);return;}
   if(action==='guide-mode')progress.mode=v==='detail'?'detail':'quick';
   else if(action==='guide-move')progress[key]=Math.max(0,Math.min(steps.length,progress[key]+(v==='previous'?-1:1)));
   else if(action==='guide-jump'&&steps[Number(v)])progress[key]=Number(v);
   else if(action==='guide-outcome'&&step&&Object.hasOwn(outcomeLabels,v)){
    if(key==='detail')progress.results[step.id]=v;else state.quickHint=v;
    if(v==='passed'||v==='skipped')progress[key]++;
   }
   saveProgress();redraw();
   const heading=ev.currentTarget.querySelector('#setup-guide .setup-step h3');
   if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}
   return;
  }
  const direct=action==='receipt'||action==='guide';
  if(direct)openPanel(action);
  else if(action==='navigate'){if(v==='receipt')openPanel('receipt');else go(v);}
  else if(action==='reply'&&v==='training-review'){
   closePanel(ev.currentTarget,false);
   const results=document.getElementById('training-results');
   results?.scrollIntoView({block:'start'});
   results?.querySelector('button')?.focus({preventScroll:true});
   return;
  }
  else if(action==='reply'){
   if(all()[v])preview(v);
   else if(v==='receipt')openPanel('receipt');
   else go(v.startsWith('route:')?v.slice(6):v);
  }
  else if(action==='remove'){
   let old=current(),ids=old.keys.filter(k=>k!==v),next=normalize(cfg.catalog,ids);
   if(next.keys.includes(v)){toast('다른 선택 기능에 필요한 항목입니다. 관련 기능을 먼저 제외해 주세요.');return;}
   selectedAdd=new Set(next.keys);changed();return;
  }else if(action==='optimize'){const rec=cheaper(cfg.catalog,current().keys);if(rec&&confirm('선택한 기능을 유지하면서 월 '+won(rec.saving)+' 절약되는 패키지 구성으로 변경할까요?')){selectedAdd=new Set(rec.keys);changed();return;}}
  else if(action==='retry'){failedKey='';verified=null;}
  redraw();
  if(direct||((action==='navigate'||action==='reply')&&v==='receipt')){
   const name=panelNames.find(name=>state[name]);
   if(name)ev.currentTarget.querySelector('#setup-'+name).focus({preventScroll:true});
  }
 }
 function setupPanel(name,title,icon){
  return `<section id="setup-${name}" aria-labelledby="setup-${name}-title" tabindex="-1" hidden inert>
   <div class="setup-panel-inner"><header class="setup-panel-head setup-${name}-head">
    <span class="setup-panel-title" id="setup-${name}-title">${uiIcon(icon)}<strong>${title}</strong></span>
    ${name==='receipt'?'<span class="setup-receipt-estimate"></span>':''}
    <button type="button" data-setup-action="close-panel" class="setup-panel-close" aria-label="${title} 닫기">${uiIcon('chevron-down')}</button>
   </header><div class="setup-panel-body"></div></div>
  </section>`;
 }
 function mount(){
  if(publicMode||!me||!me.policy?.accepted)return;
  const main=document.querySelector('.layout main');if(!main)return;
  initialize();
  if(!main.querySelector('.setup-dock')){
   const dock=document.createElement('div');
   dock.className='setup-dock';
   dock.innerHTML=`<div class="setup-bubbles">
    <button type="button" data-setup-action="receipt" aria-controls="setup-receipt" aria-expanded="false"><span class="setup-bubble-title">${uiIcon('receipt')}구독 구성</span></button>
    <button type="button" data-setup-action="guide" aria-controls="setup-guide" aria-expanded="false"><span class="setup-bubble-title">${uiIcon('message-circle')}설정 도우미</span></button>
   </div>
   ${setupPanel('receipt','구독 구성','receipt')}
   <span class="setup-ai-orb" aria-hidden="true"><span class="setup-orb-disc"><span class="setup-orb-sheen"></span><span class="setup-orb-rim"></span></span></span>
   ${setupPanel('guide','설정 도우미','message-circle')}`;
   dock.addEventListener('click',event);
   dock.addEventListener('submit',askAi);
   dock.addEventListener('input',ev=>{if(ev.target.id==='setup-ai-question')state.aiDraft=ev.target.value;});
   dock.addEventListener('change',ev=>{if(ev.target.matches('[data-setup-plan]')){selectedPlan=ev.target.value;changed();}});
   dock.addEventListener('keydown',ev=>{
    if(ev.key!=='Escape'||(!state.receipt&&!state.guide))return;
    ev.preventDefault();ev.stopPropagation();
    closePanel(dock,true);
   });
   main.append(dock);
  }
  redraw();
  if(state.aiTarget&&focusAiTarget(state.aiTarget))delete state.aiTarget;
  if(state.guideTarget){
   const target=document.getElementById(state.guideTarget);
   if(target){delete state.guideTarget;requestAnimationFrame(()=>target.scrollIntoView({block:'start'}));}
  }
 }
 function afterPurchase(){if(!state||state.slug!==me.slug)return;selectedPlan=me.plan==='free'?'lite':me.plan;selectedAdd=new Set(me.addons||[]);selectedBrandCount=me.brand_quantity||1;verified=null;failedKey='';pendingKey='';serial++;save();}
 return {normalize,cheaper,mount,add,preview,afterPurchase,initialize,featureRoute:key=>routes[key]};
})();
