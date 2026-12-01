'use strict';

const specialPackages = [
  ['special_intelligence', 'SPECIAL Advanced Intelligence', '고급 검색과 고객 상담 맥락'],
  ['special_learning', 'SPECIAL Advanced Learning', '모의 상담과 교육 성과 측정'],
  ['special_automation', 'SPECIAL Advanced Automation', '업무 승인과 실행 결과 검증'],
  ['special_all', 'SPECIAL ALL-IN-ONE', '지능·교육·자동화 패키지 포함']
];

function specialUseCases(){
  return stack(
    helperText('출시 후 활용 예시입니다. FAQ 진단과 검색 검수는 로컬 개발 검수 모드에서 체험할 수 있습니다.') +
    section('special-use-intelligence', 'Intelligence · 상담 중', stack(
      helperText('복잡한 질문에 답할 때 승인된 자료 여러 곳에서 관련 정책과 예외 조건을 찾아 상담 AI에 전달합니다.') +
      helperText('예를 들어 고객이 할인 상품을 교환할 수 있는지 물으면 일반 교환 정책과 할인 상품의 예외 조건을 함께 찾아 같은 채팅창에서 답변합니다.'))) +
    section('special-use-learning', 'Learning · 상담 후 교육·분석', stack(
      helperText('반복해서 빠뜨리는 답변 조건을 찾아 교육을 보완하고, 같은 모의 상담으로 교육 전후 답변을 비교합니다.') +
      helperText('예를 들어 교환 문의에서 할인 상품의 예외 조건을 자주 빠뜨렸다면, 해당 규칙을 보완한 뒤 모의 상담을 다시 실행해 조건을 제대로 안내하는지 확인합니다.'))) +
    section('special-use-automation', 'Automation · 상담 후 업무 처리', stack(
      helperText('상담에서 접수된 요청을 업무로 연결하고, 담당자 전달과 처리 결과를 기록합니다.') +
      helperText('예를 들어 교환에 필요한 정보를 정리해 담당자에게 전달하고 처리 결과를 남깁니다. 실제 환불처럼 중요한 업무는 관리자 승인 후 진행합니다.'))) +
    section('special-use-all', 'ALL-IN-ONE · 세 기능 함께 사용',
      helperText('복잡한 문의에 답하고, 답변 품질을 점검하고, 후속 업무까지 처리하는 데 세 패키지를 함께 활용합니다.'))
  );
}

async function specialPreviewPage(){
  const catalog = cfg?.special_catalog;
  if(!catalog) return pageTop('SPECIAL 패키지', '로컬 검수에서 볼 수 있습니다.');
  let learning = null;
  let tools = '';
  if(me.sample_tools && me.demo_view === 'developer'){
    const preview = await api('/api/special/preview');
    learning = preview.learning_sandbox_available ? await api('/api/special/learning/sandbox') : null;
    tools = (learning ? card('Learning 테스트 구독', specialLearningSandbox(learning)) : '') +
      card('검색 검수 결과 및 이력', specialFixtureReport(preview.report)) +
      card('승인된 교육자료 진단', specialApprovedDiagnostics(preview.diagnostics)) +
      card('승인 FAQ 검색 비교', specialLookupPanel());
  }else if(me.sample_tools){
    tools = card('검색 검수 체험', stack(
      helperText('개발 검수 모드에서 FAQ 진단, 검색 비교와 검수 실행을 체험할 수 있습니다. 전환 시 실제 결제는 발생하지 않습니다.') +
      actionFooter([btn('개발 검수 모드로 열기',
        "this.disabled=true;switchDemoView('developer').finally(()=>this.disabled=false)", 'primary')])
    ));
  }
  const packages = specialPackages.map(([key, title, scope]) =>
    [title, scope, money(catalog[key]), key === 'special_learning' && learning ?
      ({unsubscribed:'테스트 구독 가능',active:'테스트 구독 중',refunded:'테스트 환불 완료'}[learning.status] ||
       '테스트 구독 가능') : '출시 준비 중']);
  const overview = card('월 구독 구성', stack(
    helperText('현재 로컬 검수 단계이며, 실제 결제 가능한 상품은 출시 후 안내합니다.') +
    table(['패키지', '개발 범위', '월 요금', '상태'], packages, {numeric:[2]}))) +
    card('패키지별 활용 예시', specialUseCases()) +
    card('SPECIAL 크레딧 안내', stack(helperText(specialCreditNotice) +
      actionFooter([btn('사용량·크레딧 내역', "go('credits')", 'tertiary')], {divided:false})));
  return pageTop('SPECIAL 패키지', '출시 전 패키지 구성과 활용 예시를 확인합니다.') +
    stack(overview + tools, {gap:'sections'});
}

const specialCreditNotice = '고급 분석은 작업 범위에 따라 한 번에 SPECIAL 크레딧 여러 개를 사용할 수 있습니다. 완료 후 사용 내역에서 차감량을 확인할 수 있습니다. 기본 상담 횟수와 교육 크레딧은 별도로 관리합니다.';

function specialCreditUsage(learning){
  const history = learning?.history || [];
  const creditName = learning?.sandbox ? '테스트 크레딧' : '크레딧';
  const details = learning?.status === 'active' ?
    '월 ' + learning.monthly_credits + '개 · 남은 ' + creditName + ' ' + learning.remaining + '개' :
    learning?.status === 'refunded' ? '구독 환불 완료 · 남은 ' + creditName + ' 0개' :
    '사용 가능한 SPECIAL 크레딧이 없습니다.';
  return stack(
    helperText(specialCreditNotice) +
    helperText(details) +
    (history.length ? table(['일시', '작업', '사용 크레딧'],
      history.map(item => [new Date(item.created*1000).toLocaleString('ko-KR'), learning.sandbox ? '테스트 모의평가' : '고급 모의평가', item.charged]),
      {numeric:[2]}) : emptyState('아직 SPECIAL 크레딧 사용 내역이 없습니다.'))
  );
}

function specialLearningSandbox(learning){
  const active = learning.status === 'active';
  const action = {'unsubscribed': '테스트 구독 시작', 'active': '테스트 모의평가 실행'}[learning.status];
  const actions = action ? [btn(action,
    active ? "runSpecialLearning(this,'evaluate')" : "act(()=>openCheckout({kind:'special_learning'}))", 'primary')] : [];
  if(active && !learning.remaining) actions[0] = '';
  if(active) actions.push(btn('테스트 환불', "runSpecialLearning(this,'refund')"));
  return stack(
    helperText('로컬 검수에서는 가상 FAQ를 검사합니다. 테스트 크레딧만 사용하며 실제 결제와 외부 AI 호출은 없습니다.') +
    helperText(learning.status === 'refunded' ? '이번 달 테스트 구독을 환불했습니다.' :
      '월 ' + learning.monthly_credits + ' 테스트 크레딧 · 남은 크레딧 ' + learning.remaining +
      (active && !learning.remaining ? ' · 이번 달 사용 한도에 도달했습니다.' : '')) +
    (learning.history.length ? table(['사용 내역', '크레딧 사용', '검사 통과'],
      learning.history.map(item => ['테스트 모의평가', item.charged, item.passed + '/' + item.total]),
      {numeric:[1]}) : emptyState('아직 크레딧 사용 내역이 없습니다.')) +
    '<div id="special-learning-status" role="status"></div>' +
    actionFooter(actions, {note: active ? '완료된 테스트 모의평가 1회에 테스트 크레딧 1개를 사용합니다.' : ''})
  );
}

async function runSpecialLearning(button, action){
  const status = document.getElementById('special-learning-status');
  const controls = [...button.closest('.ui-actions').querySelectorAll('button')];
  controls.forEach(control => control.disabled = true);
  status.textContent = '처리 중';
  try{
    const request_id = action === 'evaluate' ? (button.dataset.requestId ||= crypto.randomUUID()) : undefined;
    await api('/api/special/learning/sandbox', {action, request_id});
    await render();
  }catch(error){
    status.textContent = error.message;
  }finally{
    controls.forEach(control => control.disabled = false);
  }
}

function specialFixtureReport(report){
  const latest = report?.latest;
  const trend = report?.trend || [];
  return stack(
    helperText('고정된 가상 FAQ 검색 검사입니다. 고객 상담 품질과 LLM 응답은 별도 평가가 필요합니다.') +
    (latest ? table(['평가 사례', '검색 검사 통과율'],
      [[latest.evaluated_cases, (latest.check_pass_rate * 100).toFixed(1) + '%']], {numeric:[0,1]}) :
      emptyState('아직 실행한 검색 검수가 없습니다.')) +
    (trend.length ? table(['검수 날짜', '통과', '전체'],
      trend.map(run => [new Date(run.finished_at * 1000).toISOString().slice(0, 10), run.passed, run.total]),
      {numeric:[1,2]}) : '') +
    '<div id="special-fixture-status" role="status"></div>' +
    actionFooter([btn('무료 검색 검수 실행', 'runSpecialFixture(this)', 'primary')],
      {note:'평가 버전별 하루 1회 기록 · 로컬 검수'})
  );
}

async function runSpecialFixture(button){
  const status = document.getElementById('special-fixture-status');
  button.disabled = true;
  status.textContent = '검색 검수 중';
  try{
    await api('/api/special/preview/evaluate', {});
    await render();
    document.querySelector('[onclick="runSpecialFixture(this)"]')?.focus();
  }catch(error){
    status.textContent = error.message;
  }finally{
    button.disabled = false;
  }
}

function specialApprovedDiagnostics(diagnostics){
  const items = [
    ['승인된 FAQ 항목', 'total'], ['서로 다른 질문', 'distinct_questions'],
    ['중복 항목', 'duplicate_count'], ['확인 필요 답변 그룹', 'review_group_count'],
    ['잘못된 형식', 'invalid_count']
  ];
  if(diagnostics?.status !== 'measured') return emptyState('진단할 승인 FAQ가 없습니다.');
  return stack(helperText('같은 질문에 서로 다른 답변이 있으면 검토 대상으로 집계합니다.') +
    table(['진단 항목', '결과'], items.map(([name,key]) => [name, diagnostics[key]]), {numeric:[1]}));
}

function specialLookupPanel(){
  return '<form onsubmit="runSpecialLookup(this);return false">' + stack(
    label('검수 질문', '<input id="special-lookup-query" name="query" maxlength="200" required>',
      {hint:'현재 업체의 승인 FAQ에서 기존 검색과 확장 검색의 질문 후보를 비교합니다.'}) +
    '<div id="special-lookup-result" aria-live="polite"></div>' +
    actionFooter(['<button class="ui-button primary" type="submit">검색 비교</button>'])
  ) + '</form>';
}

async function runSpecialLookup(form){
  const button = form.querySelector('button');
  const result = form.querySelector('#special-lookup-result');
  button.disabled = true;
  result.textContent = '검색 중';
  try{
    const response = await api('/api/special/preview/lookup', {query:form.elements.query.value});
    if(response.status !== 'compared'){
      result.textContent = '현재 비교할 수 없습니다.';
      return;
    }
    result.innerHTML = stack(helperText('검수 대상 ' + response.approved_count + '개') +
      table(['검색 방식', '후보 질문'], [['기존 문자 검색', response.legacy], ['확장 검색', response.pilot]]
        .map(([name, rows]) => [name, rows?.length ? rows.join(' · ') : '후보 없음'])));
  }catch(error){
    result.textContent = error.message;
  }finally{
    button.disabled = false;
  }
}
