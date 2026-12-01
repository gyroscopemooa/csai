from fastapi.testclient import TestClient
from app import app
from test_app import owner,post,patch,public

def test_manual_sales_scoped_dashboard_and_customer_request():
    c=owner();post(c,'/api/demo/billing',{'plan':'lite','addons':['extra_agent','calendar','crm','tasks']});patch(c,{'enabled':True})
    a=post(c,'/api/agents',{'create':True,'brand':'별도 브랜드','enabled':True})
    pa='?agent='+a['id']
    post(c,'/api/commerce/settings',{'enabled':True});post(c,'/api/commerce/settings'+pa,{'enabled':True})
    p=post(c,'/api/commerce/products',{'sku':'A1','name':'상품','price':1000,'stock':3,'published':True,'description':'공개 설명'})
    assert c.get('/api/commerce'+pa).json()['products']==[]
    assert c.post('/api/commerce/products'+pa,json={'id':p['id'],'sku':'A1','name':'상품','price':1,'stock':1}).status_code==404
    post(c,'/api/commerce/orders',{'channel':'smartstore','reference':'order-1','product':'상품','quantity':2,'amount':2000})
    u,t=public(c)
    assert u.get('/api/customer/commerce/'+t).json()['products']==[{'name':'상품','variant':'','price':1000,'url':'','description':'공개 설명'}]
    body={'token':t,'client':'req1','kind':'return','channel':'smartstore','reference':'order-1','details':'반품 문의','confirmed':True}
    req=post(u,'/api/customer/commerce',body);assert post(u,'/api/customer/commerce',body)['duplicate']
    assert c.get('/api/commerce'+pa).json()['requests']==[]
    assert c.patch('/api/commerce/requests/'+req['id']+pa,json={'state':'resolved'}).status_code==404
    assert c.get('/api/business-dashboard').json()['sales']['recorded_amount']==2000
    assert c.get('/api/business-dashboard'+pa).json()['sales']['orders_today']==0
    assert owner().get('/api/commerce').status_code==403
    assert c.patch('/api/commerce/requests/'+req['id'],json={'state':'resolved'}).status_code==200
    assert c.get('/api/business-dashboard').json()['sales']['pending_requests']==0


def test_cross_channel_refund_collects_order_and_creates_review_without_disclosure():
    from store import db, now, one, uid

    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':[]})
    patch(c,{'enabled':True})
    post(c,'/api/commerce/settings',{'enabled':True})
    u,token=public(c)
    with db(True) as conn:
        visitor=one(conn,'SELECT ws FROM visitor WHERE token=?',(token,))
        ws=visitor['ws']
        conn.execute("UPDATE thread SET kind='kakao' WHERE ws=? AND visitor=?",(ws,token))
        previous_token,previous_thread=uid(),uid()
        conn.execute('INSERT INTO visitor(token,ws,expires,kind) VALUES(?,?,?,?)',(previous_token,ws,now()+86400,'public'))
        conn.execute('INSERT INTO thread(id,ws,visitor,kind,created,manual) VALUES(?,?,?,?,?,?)',(previous_thread,ws,previous_token,'naver',now(),0))
        conn.execute('INSERT INTO message VALUES(?,?,?,?,?,?)',(uid(),ws,previous_thread,'user','주문번호 AB-1234 비공개 상담 내용',now()))

    def chat(message, client):
        return post(u,'/api/chat',{'token':token,'message':message,'clientMessageId':client})

    first=chat('아까 네이버에서 상담했는데 결제한 거 취소돼요?','cross-first')
    assert first['reply']=='구매하신 판매처와 주문번호를 알려주시겠어요?'
    second=chat('스마트스토어요','cross-shop')
    assert second['reply']=='주문번호를 알려주시겠어요?'
    answer=chat('AB-1234','cross-order')
    assert answer['ownerHandoff'] and '취소·환불 문의를 접수했어요' in answer['reply']
    assert 'AB-1234' not in answer['reply'] and '비공개 상담 내용' not in answer['reply']
    assert chat('AB-1234','cross-order')==answer
    requests=c.get('/api/commerce').json()['requests']
    assert len(requests)==1 and requests[0]['reference']=='AB-1234'
    assert requests[0]['state']=='pending' and '후보 1건' in requests[0]['details']
    assert '비공개 상담 내용' not in requests[0]['details']


def test_resumed_consultation_uses_pending_topic_and_asks_only_for_missing_details():
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':[]})
    patch(c,{'enabled':True})
    post(c,'/api/commerce/settings',{'enabled':True})
    u,token=public(c)

    def chat(message, client):
        return post(u,'/api/chat',{'token':token,'message':message,'clientMessageId':client})

    assert '어떤 내용' in chat('아까 네이버 문의 이어서요','resume')['reply']
    assert '주문번호' in chat('쿠팡 택배 언제 와요?','delivery')['reply']
    result=chat('AB-9090','number')
    assert result['ownerHandoff'] and '배송 문의를 접수' in result['reply']
    assert c.get('/api/commerce').json()['requests'][0]['kind']=='delivery'


def test_resumed_booking_requests_date_and_sends_context_to_staff():
    from store import db, one

    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':['calendar']})
    patch(c,{'enabled':True})
    u,token=public(c)

    def chat(message, client):
        return post(u,'/api/chat',{'token':token,'message':message,'clientMessageId':client})

    assert '날짜와 시간' in chat('아까 상담했던 예약 확인 가능한가요?','booking')['reply']
    result=chat('12월 23일 오후 3시','date')
    assert result['ownerHandoff']
    with db() as conn:
        thread=one(conn,'SELECT id FROM thread WHERE visitor=?',(token,))['id']
    briefing=c.get('/api/inbox/'+thread+'/brief').json()
    assert '예약 날짜 접수' in briefing['consultation']['summary']
