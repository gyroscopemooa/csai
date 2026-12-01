from test_app import owner,post,patch,setup_booking,future,public,draft,confirm
from urllib.parse import urlsplit
from store import db
from cryptography.fernet import Fernet
import google_calendar as gc,channel_live as cl
import httpx,pytest


@pytest.mark.parametrize('first_message,first_link,expected_notice',[
    ('','https://example.com/guide','https://example.com/guide'),
    ('방문은 예약제로 운영합니다.','','방문은 예약제로 운영합니다.'),
    ('방문은 예약제로 운영합니다.','https://example.com/guide','방문은 예약제로 운영합니다.\nhttps://example.com/guide'),
    ('','',''),
])
def test_kakao_booking_confirmation_requires_sent_offer_and_preserves_payment_gate(monkeypatch,first_message,first_link,expected_notice):
    monkeypatch.setenv('INTEGRATION_ENCRYPTION_KEY',Fernet.generate_key().decode())
    monkeypatch.setenv('KAKAO_CALLBACK_HOSTS','callback.example.com')
    monkeypatch.setattr(cl,'enabled',lambda:True)
    c=setup_booking(payment=True)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','kakao']})
    patch(c,{'external_booking_confirmation':True,'external_first_message':first_message,'external_first_link':first_link})
    path=urlsplit(post(c,'/api/integrations/channels/kakao',{'partner':'book-bot','active':True})['webhook']).path
    replies=[]

    def send(url, **kwargs):
        replies.append(kwargs['json']['template']['outputs'][0]['simpleText']['text'])
        return httpx.Response(200,json={'status':'SUCCESS'})

    monkeypatch.setattr(cl.httpx,'post',send)

    def chat_event(number,text):
        payload={'bot':{'id':'book-bot'},'userRequest':{'user':{'id':'booking-customer'},'utterance':text,'callbackUrl':f'https://callback.example.com/{number}'}}
        assert post(c,path,payload)['useCallback']
        assert process_owner_job(c)

    chat_event(1,'영업시간')
    if expected_notice:
        assert replies[-1].endswith('업체 안내: '+expected_notice)
    else:
        assert '업체 안내:' not in replies[-1]
    chat_event(6,'업체 위치')
    assert '업체 안내:' not in replies[-1]
    chat_event(2,'확정완료')
    assert '확인할 예약 제안이 없어요' in replies[-1]
    when=future()[:10]
    chat_event(3,f'{when} 14:00 예약하고 싶어요.\n고객명: 테스트')
    assert f'{when} 14:00' in replies[-1] and '확정완료' in replies[-1]
    assert c.get('/api/bookings').json()==[]
    chat_event(4,'확정완료')
    chat_event(5,'확정완료')
    bookings=c.get('/api/bookings').json()
    assert len(bookings)==1 and bookings[0]['status']=='pending_payment'
    assert '결제를 확인한 뒤' in replies[-1]

def test_calendar_oauth_mock_and_owned_sync(monkeypatch):
    monkeypatch.setenv('GOOGLE_CLIENT_ID','test');monkeypatch.setenv('GOOGLE_CLIENT_SECRET','test');monkeypatch.setenv('INTEGRATION_ENCRYPTION_KEY',Fernet.generate_key().decode());c=setup_booking();post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','google_calendar']});patch(c,{'enabled':True});u,t=public(c);b=draft(u,t);confirm(u,t,b)
    r=c.get('/auth/calendar/connect',follow_redirects=False);assert r.status_code==307
    from urllib.parse import urlsplit,parse_qs
    state=parse_qs(urlsplit(r.headers['location']).query)['state'][0]
    monkeypatch.setattr(gc,'token_exchange',lambda data:{'refresh_token':'refresh','access_token':'token'})
    assert c.get('/auth/calendar/callback',params={'state':state,'code':'test'},follow_redirects=False).status_code==303
    calls=[]
    def remote(method,path,token,**kw):
        calls.append((method,path,kw));return httpx.Response(404 if method=='GET' else 200,json={})
    monkeypatch.setattr(gc,'api',remote);assert post(c,'/api/integrations/calendar/sync/'+b['id'],{})['status']=='synced';assert calls[-1][0]=='POST';assert calls[-1][2]['json']['summary']=='CS AI 예약';assert '테스트' not in str(calls)
    monkeypatch.setattr(gc,'api',lambda *a,**k:httpx.Response(200,json={'extendedProperties':{'private':{}}}));assert c.post('/api/integrations/calendar/sync/'+b['id'],json={}).status_code==409
    post(c,'/api/integrations/calendar/disconnect',{});assert not c.get('/api/integrations/calendar').json()['connected']

def process_owner_job(client):
    from store import db, one
    slug = client.get('/api/me').json()['slug']
    with db() as connection:
        workspace = one(connection, 'SELECT id FROM workspace WHERE slug=?', (slug,))
    return cl.process_one(workspace['id'])


def test_live_naver_mock_ingress_worker(monkeypatch):
    monkeypatch.setenv('INTEGRATION_ENCRYPTION_KEY',Fernet.generate_key().decode());monkeypatch.setattr(cl,'enabled',lambda:True);c=owner();post(c,'/api/demo/billing',{'plan':'lite','addons':['naver']});patch(c,{'enabled':True,'price':'123원'});x=post(c,'/api/integrations/channels/naver',{'partner':'p1','credential':'mock-key','active':True});from urllib.parse import urlsplit
    path=urlsplit(x['webhook']).path;payload={'event':'send','user':'u1','partner':'p1','textContent':{'text':'가격은?'}};assert c.post(path+'/bad',json=payload).status_code==404;assert c.post(path,json=payload).status_code==200
    sent=[]
    def send(url,**kw):sent.append((url,kw));return httpx.Response(200,json={'success':True,'resultCode':'00'})
    monkeypatch.setattr(cl.httpx,'post',send);assert process_owner_job(c);assert sent[0][0]=='https://gw.talk.naver.com/chatbot/v1/event' and sent[0][1]['json']['textContent']['text']=='123원';assert c.get('/api/integrations/channels/naver').json()['jobs'][0]['status']=='sent';assert c.get('/api/me').json()['remaining']==299

def test_kakao_callback_allowlist_and_mock(monkeypatch):
    monkeypatch.setenv('INTEGRATION_ENCRYPTION_KEY',Fernet.generate_key().decode());monkeypatch.setenv('KAKAO_CALLBACK_HOSTS','callback.example.com');monkeypatch.setattr(cl,'enabled',lambda:False);monkeypatch.setenv('ENABLE_KAKAO_WEBHOOK','1');monkeypatch.setenv('KAKAO_WEBHOOK_ORIGIN','https://skill.example.com');c=owner();post(c,'/api/demo/billing',{'plan':'lite','addons':['kakao']});patch(c,{'enabled':True,'price':'500원'});x=post(c,'/api/integrations/channels/kakao',{'partner':'b1','active':True});from urllib.parse import urlsplit
    assert x['webhook'].startswith('https://skill.example.com/hooks/kakao/')
    assert cl.active_channel_job_scopes()==('kakao',)
    patch(c, {'enabled': False})
    status = c.get('/api/integrations/channels/kakao').json()
    assert status['requested_active'] is True
    assert status['active'] is False
    assert status['verified'] is False
    patch(c, {'enabled': True})
    path=urlsplit(x['webhook']).path;payload={'bot':{'id':'b1'},'userRequest':{'user':{'id':'u1'},'utterance':'가격','callbackUrl':'https://127.0.0.1/private'}};assert c.post(path,json=payload).status_code==422;payload['userRequest']['callbackUrl']='https://callback.example.com/token';assert post(c,path,payload)['useCallback'];assert post(c,path,payload)['useCallback'];sent=[]
    monkeypatch.setattr(cl.httpx,'post',lambda url,**kw:(sent.append((url,kw)) or httpx.Response(200,json={'status':'SUCCESS'})));assert process_owner_job(c);assert len(sent)==1;assert sent[0][1]['json']['template']['outputs'][0]['simpleText']['text']=='500원';assert c.get('/api/me').json()['remaining']==299
    assert c.get('/api/integrations/channels/kakao').json()['verified'] is True
    post(c, '/api/integrations/channels/kakao', {'partner': 'b2', 'active': True})
    assert c.get('/api/integrations/channels/kakao').json()['verified'] is False
