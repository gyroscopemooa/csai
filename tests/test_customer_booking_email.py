"""No real mail: address opt-in, owner scope, quota, stale jobs and cancellation."""
from test_app import owner,post,patch,public,future,draft,confirm,setup_booking
from store import db,one
import booking_notifications as bn
import notifications

def test_customer_optin_and_state_messages():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    path='/api/customer/bookings/'+b['id']+'/email'
    body={'token':t,'confirmation':b['token'],'email':'reservation-test@example.com','consent':True}
    assert u.post(path,json=body|{'consent':False}).status_code==422
    assert u.post(path,json=body|{'confirmation':'bad'}).status_code==403
    assert post(u,path,body)['verification_required']
    assert post(u,path,body)['verification_required']
    ws=None
    with db() as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        m=bn.contact(conn,ws,'',b['id'])
    assert not m['verified']
    assert bn.tick(ws)==1
    assert bn.tick(ws)==0
    verify='/booking-email/verify/'+m['verify_token']
    assert u.get(verify).status_code==200
    assert not c.get('/api/booking-notifications/'+b['id']).json()['verified']
    assert u.post(verify).status_code==200
    assert c.get('/api/booking-notifications/'+b['id']).json()['verified']
    assert bn.tick(ws)==1
    post(c,'/api/bookings/'+b['id'],{'action':'approve'})
    assert bn.tick(ws)==1
    post(c,'/api/bookings/'+b['id'],{'action':'cancel'})
    assert bn.tick(ws)==1
    info=c.get('/api/booking-notifications/'+b['id']).json()
    assert {x['kind'] for x in info['deliveries']}=={'verify','received','confirmed','cancelled'}
    assert all(x['state']=='simulated' for x in info['deliveries'])
    assert c.get('/api/notifications').json()['quota']['used']==4
    assert u.post('/booking-email/unsubscribe/'+m['unsubscribe_token']).status_code==200
    assert not c.get('/api/booking-notifications/'+b['id']).json()['active']

def test_customer_mail_requires_paid_right_and_isolated_owner():
    c=setup_booking()
    b=post(c,'/api/bookings',{'start':future(),'payload':{'name':'테스트'}})
    path='/api/booking-notifications/'+b['id']
    body={'email':'another@example.com','consent':True}
    assert c.post(path,json=body).status_code==403
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.post(path,json=body).status_code==404
