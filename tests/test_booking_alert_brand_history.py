"""Brand defaults and scoped notification history regression checks."""
from test_app import owner,post,setup_booking,public,draft,confirm
from store import db,one
import booking_notifications as bn
import json

def test_brand_defaults_do_not_override_other_brands_or_booking_policy():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        templates=json.dumps(bn.DEFAULT_TEMPLATES)
        conn.execute('INSERT INTO booking_alert_defaults VALUES(?,?,?,?)',(ws,json.dumps(['received']),24,templates))
        conn.execute('INSERT INTO booking_alert_brand_defaults VALUES(?,?,?,?,?)',(ws,'brand-a',json.dumps(['confirmed']),6,templates))
        assert bn.alert_policy(conn,ws,'brand-a','booking-a')=={'events':['confirmed'],'hours':6}
        assert bn.alert_policy(conn,ws,'brand-b','booking-b')=={'events':['received'],'hours':24}
        conn.execute('INSERT INTO booking_alert_policy VALUES(?,?,?,?,?)',(ws,'brand-a','booking-a',json.dumps(['cancelled']),12))
        assert bn.alert_policy(conn,ws,'brand-a','booking-a')=={'events':['cancelled'],'hours':12}
    assert c.get('/api/booking-alert-defaults?agent=brand-a').status_code==403

def test_history_filters_and_workspace_isolation():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    post(u,'/api/customer/bookings/'+b['id']+'/email',{'token':t,'confirmation':b['token'],'email':'history-test@example.com','consent':True})
    with db() as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
    assert bn.tick(ws)==1
    path='/api/booking-alert-history'
    r=c.get(path+'?days=7&state=simulated').json()
    assert len(r['records'])==1 and r['records'][0]['booking']==b['id']
    assert 'email' not in r['records'][0] and 'verify_token' not in r['records'][0]
    assert c.get(path+'?state=attention').json()['records']==[]
    assert c.get(path+'?days=1').status_code==422
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.get(path).json()['records']==[]
