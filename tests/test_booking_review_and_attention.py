"""Local, no-provider coverage for owner review and inbox attention separation."""
import base64
import hashlib
import hmac
import json
from test_app import owner,post,patch,public,future
from store import db,one,uid,now

def test_inbox_ai_answer_keeps_unread_without_attention():
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite'})
    patch(c,{'enabled':True,'price':'100원'})
    u,t=public(c)
    post(u,'/api/chat',{'token':t,'message':'가격은?','clientMessageId':'price'})
    x=c.get('/api/inbox').json()[0]
    assert x['unread']==1 and not x['needs_attention'] and x['attention_count']==0
    post(u,'/api/chat',{'token':t,'message':'등록되지 않은 특수 문의','clientMessageId':'unknown'})
    x=c.get('/api/inbox').json()[0]
    assert x['needs_attention'] and x['attention_count']>=1
    messages=c.get('/api/inbox/'+x['id']).json()['messages']
    post(c,'/api/inbox/'+x['id']+'/read',{'message':next(m['id'] for m in reversed(messages) if m['role']=='user')})
    x=c.get('/api/inbox').json()[0]
    assert x['unread']==0 and x['needs_attention'] and x['attention_count']==0

def test_review_requires_owner_and_real_platform_confirmation(monkeypatch):
    secret='test-secret-'+'x'*32
    monkeypatch.setenv('BOOKING_INBOUND_ADDRESS','booking@example.com')
    monkeypatch.setenv('BOOKING_INBOUND_SECRET',secret)
    c=owner();other=owner()
    for client in (c,other):
        post(client,'/api/demo/billing',{'plan':'lite','addons':['external_booking']})
    patch(c,{'fields':[{'key':'name','label':'고객명','type':'text','required':True}],'payment_required':True})
    address=post(c,'/api/booking-email',{})['address']
    assert address and address!=post(other,'/api/booking-email',{})['address']

    def receive(label):
        raw=('From: service@example.com\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n'
             '예약번호: A123\r\n예약 상태: '+label+'\r\n결제 상태: 완료\r\n').encode()
        body=json.dumps({'recipient':address,'raw':base64.b64encode(raw).decode(),'dmarc':False}).encode()
        ts=str(now());sig=hmac.new(secret.encode(),ts.encode()+b'.'+body,hashlib.sha256).hexdigest()
        headers={'x-csai-timestamp':ts,'x-csai-signature':sig,'content-type':'application/json'}
        result=c.post('/api/webhooks/booking-email',content=body,headers=headers)
        assert result.status_code==200 and result.json()['accepted']
        return c.get('/api/booking-email').json()['candidates']

    x=receive('신규')[0];i=x['id']
    assert c.get('/api/bookings').json()==[]
    assert other.get('/api/booking-email').json()['candidates']==[]
    path='/api/booking-email/'+i+'/review'
    body={'action':'register','provider':'sample','reference':'A123','start':future(),'payload':{'name':'테스트'},'paid':False}
    assert c.post(path,json=body).status_code==422
    assert other.post(path,json=body|{'verified':True}).status_code==404
    b=post(c,path,body|{'verified':True})['record']
    assert b['status']=='pending_payment' and not b['paid']
    assert post(c,path,body|{'verified':True})['already_reviewed']
    assert len(c.get('/api/bookings').json())==1
    receive('중복 확인')
    x=next(v for v in c.get('/api/booking-email').json()['candidates'] if not v['review_action'])
    assert c.post('/api/booking-email/'+x['id']+'/review',json=body|{'verified':True}).status_code==409
    receive('취소')
    x=next(v for v in c.get('/api/booking-email').json()['candidates'] if v['data']['reported_status']=='취소')
    cancel=post(c,'/api/booking-email/'+x['id']+'/review',{'action':'cancel','provider':'sample','reference':'A123','verified':True})
    assert cancel['record']['status']=='cancelled'
    assert c.get('/api/bookings').json()[0]['status']=='cancelled'
