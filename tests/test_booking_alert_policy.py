"""Booking alert policy: existing defaults, scoped writes, and queue suppression."""
from test_app import owner,post,public,draft,confirm,setup_booking
from store import db,one
import booking_notifications as bn

def test_booking_alert_policy_scope_and_disabled_queue():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    path='/api/booking-alert-policy/'+b['id']
    assert c.get(path).json()=={'events':list(bn.ALERT_EVENTS),'hours':24}
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.get(path).status_code==404
    assert c.post(path,json={'events':['invalid'],'hours':24}).status_code==422
    assert c.post(path,json={'events':[],'hours':1}).status_code==422
    assert post(c,path,{'events':['confirmed'],'hours':6})=={'events':['confirmed'],'hours':6}
    post(u,'/api/customer/bookings/'+b['id']+'/email',{'token':t,'confirmation':b['token'],'email':'policy-test@example.com','consent':True})
    with db() as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        m=bn.contact(conn,ws,'',b['id'])
    assert bn.tick(ws)==1
    assert u.post('/booking-email/verify/'+m['verify_token']).status_code==200
    assert bn.tick(ws)==0
    post(c,'/api/bookings/'+b['id'],{'action':'approve'})
    assert bn.tick(ws)==1
    assert post(c,path,{'events':[],'hours':12})=={'events':[],'hours':12}
    post(c,'/api/bookings/'+b['id'],{'action':'cancel'})
    assert bn.tick(ws)==0
    assert {x['kind'] for x in c.get('/api/booking-notifications/'+b['id']).json()['deliveries']}=={'verify','confirmed'}
