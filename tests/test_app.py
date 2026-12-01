import os,tempfile,sys,base64,concurrent.futures
from pathlib import Path
from datetime import datetime,timedelta
os.environ['DATA_DIR']=tempfile.mkdtemp(prefix='csai-tests-');os.environ['DEMO_MODE']='1';os.environ['OPENAI_API_KEY']=''
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from app import app
import ai

def owner():
    c=TestClient(app); assert c.get('/auth/demo').status_code==200;return c

def test_health_endpoint():
    r=TestClient(app).get('/health');assert r.status_code==200 and r.json()['ok'] is True

def post(c,path,body):
    r=c.post(path,json=body);assert r.status_code==200,(path,r.status_code,r.text);return r.json()
def teach(c,q,a,unknown=None):
    job=post(c,'/api/faq',{'q':q,'a':a,**({'unknown':unknown} if unknown else {})})
    post(c,'/api/training/'+job['id']+'/run',{})
    return post(c,'/api/training/'+job['id']+'/publish',{})
def patch(c,body):
    r=c.patch('/api/settings',json=body);assert r.status_code==200,r.text

def setup_booking(auto=True,payment=False):
    c=owner();post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','change_booking']});policy=c.get('/api/policies/status').json();post(c,'/api/policies/automation-ack',{'version':policy['version'],'errors':True,'accuracy':True,'approval':True});patch(c,{'enabled':True,'fields':[{'key':'name','label':'고객명','type':'text','required':True}], 'modes':{'booking':'auto' if auto else 'manual'},'payment_required':payment});return c

def public(c):
    slug=c.get('/api/me').json()['slug'];u=TestClient(app);t=post(u,'/api/session',{'slug':slug})['token'];return u,t

def future():return (datetime.now()+timedelta(days=3)).strftime('%Y-%m-%d')+'T14:00'
def draft(u,t,start=None):
    v=u.get('/api/booking/form/'+t).json()['template_version'];return post(u,'/api/booking/draft',{'token':t,'version':v,'start':start or future(),'payload':{'name':'테스트'}})
def confirm(u,t,b):return u.post('/api/booking/'+b['id']+'/confirm',json={'token':t,'confirmation':b['token']})

def test_free_gate_idempotency():
    c=owner();patch(c,{'price':'150,000원'});t=post(c,'/api/session',{'test':True})['token'];p={'token':t,'message':'가격은?','clientMessageId':'one'}
    r=post(c,'/api/chat',p);assert r['remaining']==0 and r['reply']=='안녕하세요! 가격 안내드릴게요.\n150,000원';assert post(c,'/api/chat',p)==r
    assert c.post('/api/chat',json=p|{'clientMessageId':'two'}).status_code==402
    assert c.patch('/api/settings',json={'enabled':True}).status_code==403
    assert c.get('/api/public/'+c.get('/api/me').json()['slug']).status_code==404

def test_business_answers_use_requested_facts_and_greet_once(monkeypatch):
    def unexpected_model_call(*args, **kwargs):
        raise AssertionError('Registered business facts should not call the model')

    monkeypatch.setattr(ai, 'KEY', 'isolated-test')
    monkeypatch.setattr(ai, 'call', unexpected_model_call)
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':[]})
    patch(c,{'location':'테스트 주소','hours':'평일 07시부터 24시까지'})
    token=post(c,'/api/session',{'test':True})['token']
    first=post(c,'/api/chat',{'token':token,'message':'평일 몇 시까지 영업해요?','clientMessageId':'hours'})
    assert first['reply']=='안녕하세요! 영업시간 안내드릴게요.\n평일 07시부터 24시까지'
    second=post(c,'/api/chat',{'token':token,'message':'주소는 어디예요?','clientMessageId':'location'})
    assert second['reply']=='위치 안내드릴게요.\n테스트 주소'
    both=post(c,'/api/chat',{'token':token,'message':'주소랑 영업시간 알려주세요','clientMessageId':'both'})
    assert '테스트 주소' in both['reply'] and '평일 07시부터 24시까지' in both['reply']
    assert (first['remaining'],second['remaining'],both['remaining'])==(299,298,297)

def test_training_file_review_publish_and_duplicate():
    c=owner();f={'name':'faq.txt','data':base64.b64encode('주말 예약? => 주말 예약은 가능합니다.'.encode()).decode()};a=post(c,'/api/files',f);assert post(c,'/api/files',f)['duplicate'];j=post(c,'/api/training/estimate',{'files':[a['id']]});assert j['enough'];r=post(c,'/api/training/'+j['id']+'/run',{});assert c.get('/api/me').json()['credits']==20-r['cost'];assert c.get('/api/me').json()['published']=={};post(c,'/api/training/'+j['id']+'/publish',{});assert c.get('/api/me').json()['published']['faq'];assert c.post('/api/training/'+j['id']+'/run',json={}).status_code==409

def test_web_booking_guide_paraphrase_uses_only_matching_approved_faq(monkeypatch):
    from knowledge_retrieval import approved_booking_guide
    from unittest.mock import Mock

    question='촬영 예약하려면 뭘 알려드리면 되나요?'
    row={'q':'촬영 예약은 어떻게 하나요?','a':'희망 날짜와 촬영 인원을 알려주세요.'}
    assert approved_booking_guide('촬영 예약 취소하려면 뭘 알려드리면 되나요?', [row]) is None
    assert approved_booking_guide('상담 예약하려면 뭘 알려드리면 되나요?', [row]) is None
    assert approved_booking_guide(question, [row,row|{'a':'다른 안내'}]) is None

    c=owner()
    teach(c,row['q'],row['a'])
    model=Mock(side_effect=AssertionError('Approved answer should not call the model'))
    monkeypatch.setattr(ai,'call',model)
    token=post(c,'/api/session',{'test':True})['token']
    result=post(c,'/api/chat',{'token':token,'message':question,'clientMessageId':'booking-paraphrase'})
    assert result['reply']==row['a'] and result['unknown'] is False
    model.assert_not_called()

def test_pet_visit_paraphrases_use_approved_answer_without_model(monkeypatch):
    from knowledge_retrieval import approved_pet_visit
    from unittest.mock import Mock

    row={'q':'반려동물 데리고 가도 되나요?','a':'반려동물과 함께 오셔도 됩니다.'}
    dog={'q':'반려견 동반 가능한가요?','a':'반려견은 입장할 수 없습니다.'}
    for question in ('반려동물 같이가도 ㄱㅊ나요?', '강아지랑 같이 방문해도 될까요?'):
        assert approved_pet_visit(question,[row])==row
    for question in ('반려동물 추가 요금이 있나요?', '반려동물 없이 가도 되나요?', '고양이와 방문해도 되나요?'):
        assert approved_pet_visit(question,[dog]) is None
    assert approved_pet_visit('강아지랑 같이 방문해도 될까요?',[row,dog]) is None

    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite'})
    teach(c,row['q'],row['a'])
    model=Mock(side_effect=AssertionError('Approved answer should not call the model'))
    monkeypatch.setattr(ai,'call',model)
    token=post(c,'/api/session',{'test':True})['token']
    for i,question in enumerate((row['q'],'반려동물 같이가도 ㄱㅊ나요?','강아지랑 같이 방문해도 될까요?')):
        result=post(c,'/api/chat',{'token':token,'message':question,'clientMessageId':f'pet-{i}'})
        assert result['reply']==row['a'] and not result['unknown']
    model.assert_not_called()


def test_training_removal_keeps_other_knowledge_and_spent_credits():
    c=owner()
    def run(q,a):
        job=post(c,'/api/faq',{'q':q,'a':a})
        post(c,'/api/training/'+job['id']+'/run',{})
        return job['id']
    keep=run('고정 질문?','남길 답변')
    post(c,'/api/training/'+keep+'/publish',{})
    remove=run('다른 질문?','지울 답변')
    post(c,'/api/training/'+remove+'/publish',{})
    draft=run('검토만 하는 질문?','미반영 답변')
    balance=c.get('/api/me').json()['credits']
    path='/api/training/'
    assert c.delete(path+remove+'?expected=review').status_code==409
    assert owner().delete(path+remove+'?expected=published').status_code==404
    assert c.delete(path+draft+'?expected=review').json()['state']=='cancelled'
    assert c.delete(path+remove+'?expected=published').json()['state']=='removed'
    assert c.delete(path+remove+'?expected=published').json()['state']=='removed'
    me=c.get('/api/me').json()
    assert me['credits']==balance
    assert me['published']['faq']==[{'q':'고정 질문?','a':'남길 답변'}]


def test_training_failure_refund(monkeypatch):
    c=owner();j=post(c,'/api/training/estimate',{'text':'교육자료'});monkeypatch.setattr(ai,'train',lambda *a:(_ for _ in ()).throw(RuntimeError('test')));assert c.post('/api/training/'+j['id']+'/run',json={}).status_code==502;assert c.get('/api/me').json()['credits']==20

def test_chat_failure_refund(monkeypatch):
    c=owner();t=post(c,'/api/session',{'test':True})['token'];monkeypatch.setattr(ai,'answer',lambda *a:(_ for _ in ()).throw(RuntimeError('test')));assert c.post('/api/chat',json={'token':t,'message':'hello','clientMessageId':'x'}).status_code==502;assert c.get('/api/me').json()['remaining']==1

def test_workspace_isolation():
    a,b=owner(),owner();f=post(a,'/api/files',{'name':'a.txt','data':'YWJj'});assert b.get('/api/files').json()==[];assert b.post('/api/training/estimate',json={'files':[f['id']]}).status_code==404;assert TestClient(app).get('/api/me').status_code==401

def test_unknown_and_manual():
    c=owner();post(c,'/api/demo/billing',{'plan':'lite'});patch(c,{'enabled':True});u,t=public(c);p={'token':t,'message':'새로운 질문','clientMessageId':'a'};r=post(u,'/api/chat',p);assert r['unknown'];q=c.get('/api/unknown').json()[0];teach(c,q['q'],'직접 교육 답변',q['id']);r=post(u,'/api/chat',p|{'clientMessageId':'b'});assert r['reply']=='직접 교육 답변';post(c,'/api/inbox/'+q['thread'],{'manual':True,'reply':'담당자가 답변합니다.'});assert any(x['role']=='staff' for x in u.get('/api/session/'+t+'/messages').json())


def test_unknown_improvement_links_and_manual_verification():
    from push_notifications import payload
    from store import db, one

    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite'})
    patch(c,{'enabled':True})
    u,token=public(c)
    post(u,'/api/chat',{'token':token,'message':'반려동물 입장 조건이 있나요?','clientMessageId':'unknown-verification'})
    q=c.get('/api/unknown').json()[0]
    path='/api/unknown/'+q['id']+'/verification'
    assert c.get('/api/inbox/'+q['thread']).json()['improvement_questions']==[{'id':q['id']}]
    with db() as conn:
        event=one(conn,"SELECT id,kind,ref FROM event_log WHERE kind='unknown' AND ref=?",(q['id'],))
    notification=payload(event)
    assert (notification['route'],notification['question'])==('education',q['id'])
    assert q['q'] not in str(notification)
    assert c.post(path,json={}).status_code==409
    assert owner().post(path,json={}).status_code==404
    teach(c,q['q'],'반려동물 동반 입장이 가능합니다.',q['id'])
    assert c.get('/api/unknown').json()[0]['can_verify']
    assert not c.get('/api/unknown').json()[0]['verified_at']
    assert c.get('/api/inbox/'+q['thread']).json()['improvement_questions']==[]
    post(c,path,{})
    assert c.get('/api/unknown').json()[0]['verified_at']


def test_staff_typing_is_opt_in_and_scoped_to_customer_session(monkeypatch):
    import app as app_module

    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite'})
    patch(c,{'enabled':True})
    customer,token=public(c)
    other,other_token=public(c)
    post(customer,'/api/chat',{'token':token,'message':'작성 표시 테스트','clientMessageId':'typing'})
    tid=c.get('/api/inbox',params={'q':'작성 표시 테스트'}).json()[0]['id']
    path='/api/inbox/'+tid
    presence='/api/session/'+token+'/messages?presence=true'
    assert owner().post(path+'/typing',json={}).status_code==404
    post(c,path,{'manual':True})
    post(c,path+'/typing',{})
    assert not customer.get(presence).json()['staff_typing']
    patch(c,{'show_staff_typing':True})
    post(c,path+'/typing',{})
    assert customer.get(presence).json()['staff_typing']
    assert not other.get('/api/session/'+other_token+'/messages?presence=true').json()['staff_typing']
    clock=app_module.now()
    with monkeypatch.context() as context:
        context.setattr(app_module,'now',lambda:clock+7)
        assert not customer.get(presence).json()['staff_typing']
    post(c,path+'/typing',{})
    post(c,path,{'reply':'직접 답장'})
    assert not customer.get(presence).json()['staff_typing']


def test_unified_inbox_filters_search_and_external_reply_boundary():
    from store import db,one,uid,now
    c=owner();post(c,'/api/demo/billing',{'plan':'lite'});patch(c,{'enabled':True})
    u,token=public(c);post(u,'/api/chat',{'token':token,'message':'촬영 문의 특별단어','clientMessageId':'search-one'})
    slug=c.get('/api/me').json()['slug']
    with db(True) as conn:
        ws=one(conn,'SELECT id FROM workspace WHERE slug=?',(slug,))['id']
        visitor_id=uid();external_thread=uid()
        conn.execute('INSERT INTO visitor(token,ws,expires,kind) VALUES(?,?,?,?)',(visitor_id,ws,now()+86400,'public'))
        conn.execute('INSERT INTO thread(id,ws,visitor,kind,created) VALUES(?,?,?,?,?)',(external_thread,ws,visitor_id,'naver',now()))
        conn.execute('INSERT INTO message VALUES(?,?,?,?,?,?)',(uid(),ws,external_thread,'user','네이버 교환 요청',now()))
    assert len(c.get('/api/inbox?kind=public').json())==1
    assert [x['id'] for x in c.get('/api/inbox?kind=naver&q=교환').json()]==[external_thread]
    assert c.get('/api/inbox?kind=naver&q=특별단어').json()==[]
    assert c.get('/api/inbox?q=%25').json()==[]
    assert c.get('/api/inbox?kind=other').status_code==422
    assert c.post('/api/inbox/'+external_thread,json={'reply':'답변 전송'}).status_code==409
    assert c.get('/api/inbox/'+external_thread).json()['messages'][0]['body']=='네이버 교환 요청'

def test_booking_race_and_idempotent():
    c=setup_booking();a,t=public(c);b,u=public(c);x=draft(a,t);y=draft(b,u)
    with concurrent.futures.ThreadPoolExecutor(2) as ex:r=list(ex.map(lambda z:confirm(*z),[(a,t,x),(b,u,y)]))
    assert sorted(i.status_code for i in r)==[200,409];winner=(a,t,x) if r[0].status_code==200 else (b,u,y);assert confirm(*winner).json()['status']=='confirmed';assert len(c.get('/api/bookings').json())==1

def test_booking_change_availability_uses_owned_booking_and_its_resource():
    c=setup_booking();owner_client,token=public(c);other,other_token=public(c)
    day=future()[:10]
    booking=draft(owner_client,token,day+'T14:00')
    assert confirm(owner_client,token,booking).json()['status']=='confirmed'
    occupied=draft(other,other_token,day+'T16:00')
    assert confirm(other,other_token,occupied).json()['status']=='confirmed'
    path='/api/booking/availability'
    query={'token':token,'date':day}
    assert '14:30' not in post(owner_client,path,query)
    change_query=query|{'change_booking_id':booking['id']}
    slots=post(owner_client,path,change_query)
    assert '14:30' in slots and '14:00' not in slots
    assert '16:00' not in slots
    assert other.post(path,json=change_query|{'token':other_token}).status_code==404


def test_booking_payment_and_manual():
    c=setup_booking(payment=True);u,t=public(c);b=draft(u,t);r=confirm(u,t,b);assert r.json()['status']=='pending_payment';path='/api/bookings/'+b['id'];assert c.post(path,json={'action':'approve'}).status_code==409;assert post(c,path,{'action':'approve','paid':True})['status']=='confirmed';assert post(c,path,{'action':'cancel'})['status']=='cancelled'
    c=setup_booking(auto=False);u,t=public(c);b=draft(u,t);assert confirm(u,t,b).json()['status']=='pending';assert post(c,'/api/bookings/'+b['id'],{'action':'approve'})['status']=='confirmed'

def test_booking_validation_and_version():
    c=setup_booking();u,t=public(c);v=u.get('/api/booking/form/'+t).json()['template_version'];assert u.post('/api/booking/draft',json={'token':t,'version':v,'start':future(),'payload':{}}).status_code==422;b=draft(u,t);patch(c,{'duration':90});assert confirm(u,t,b).status_code==409

def test_paid_permissions_and_qr():
    c=owner();assert c.get('/api/bookings').status_code==403;post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','naver','kakao','channels']});m=c.get('/api/me').json();assert 'calendar' in m['entitlements'] and 'naver' in m['entitlements'] and 'naver' not in m['addons'];assert c.get('/api/qr').headers['content-type']=='image/png';assert c.get('/api/export').status_code==403

def test_external_refund_never_executes():
    c=owner();post(c,'/api/demo/billing',{'plan':'lite'});patch(c,{'links':[{'name':'마이리얼트립','url':'https://www.myrealtrip.com/'}]});t=post(c,'/api/session',{'test':True})['token'];r=post(c,'/api/chat',{'token':t,'message':'마이리얼트립 환불','clientMessageId':'x'});assert 'https://' in r['reply'] and '신청' in r['reply']

def test_refund_followup_and_unknown_off():
    c=owner();post(c,'/api/demo/billing',{'plan':'lite'});patch(c,{'links':[{'name':'마이리얼트립','url':'https://www.myrealtrip.com/'}],'modes':{'unknown':'off'}});t=post(c,'/api/session',{'test':True})['token'];r=post(c,'/api/chat',{'token':t,'message':'환불하려고요','clientMessageId':'x'});assert '판매처' in r['reply'];r=post(c,'/api/chat',{'token':t,'message':'마이리얼트립이요','clientMessageId':'y'});assert 'https://' in r['reply'];r=post(c,'/api/chat',{'token':t,'message':'전혀 새로운 질문','clientMessageId':'z'});assert not r['unknown'];assert c.get('/api/unknown').json()==[]

def test_old_booking_draft_invalidated():
    c=setup_booking();u,t=public(c);a=draft(u,t);b=draft(u,t);assert confirm(u,t,a).status_code==409;assert confirm(u,t,b).status_code==200


def test_published_training_manual_edit_replaces_only_edited_content(monkeypatch):
    c = owner()
    teach(c, '영업시간?', '오전 10시부터예요.')
    quote = post(c, '/api/faq', {'q': '교환 기한?', 'a': '7일이에요.'})
    path = '/api/training/' + quote['id']
    post(c, path + '/run', {})
    post(c, path + '/publish', {})
    job = next(j for j in c.get('/api/training').json() if j['id'] == quote['id'])
    credits = c.get('/api/me').json()['credits']
    previous = job['result']
    result = previous | {'style': '짧은 존댓말', 'rules': ['교환은 14일 이내 가능해요.'],
                         'faq': [{'q': '교환 기한?', 'a': '14일이에요.'}]}
    def unexpected_ai(*args, **kwargs):
        raise AssertionError('Direct edits must not call AI')
    monkeypatch.setattr(ai, 'call', unexpected_ai)
    payload = {'previous': previous, 'result': result}
    assert c.patch(path + '/published', json=payload).status_code == 200
    assert c.patch(path + '/published', json=payload).status_code == 200
    stale = payload | {'result': result | {'style': '오래된 편집 내용'}}
    assert c.patch(path + '/published', json=stale).status_code == 409
    me = c.get('/api/me').json()
    assert me['credits'] == credits
    assert me['published']['faq'] == [{'q': '영업시간?', 'a': '오전 10시부터예요.'},
                                     {'q': '교환 기한?', 'a': '14일이에요.'}]
    assert all(rule not in me['published']['rules'] for rule in previous['rules'])
    assert '교환은 14일 이내 가능해요.' in me['published']['rules']
    assert me['published']['style'] == '짧은 존댓말'
    after = next(j for j in c.get('/api/training').json() if j['id'] == job['id'])
    assert after['state'] == 'published' and after['cost'] == job['cost']
    assert c.get('/api/knowledge/versions').json()[0]['label'] == '반영 내용 수정 전'
