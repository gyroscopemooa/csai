"""Business defaults, per-booking precedence and safe email template substitution."""
from test_app import owner,post,public,draft,confirm,setup_booking
from store import db,one
import booking_notifications as bn

def test_defaults_inheritance_and_override():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    path='/api/booking-alert-defaults'
    initial=c.get(path).json()
    assert initial['hours']==24
    assert set(initial['events'])==set(bn.ALERT_EVENTS)
    templates=dict(initial['templates'])
    templates['confirmed']='{{업체명}} 예약 {{예약번호}}'
    data={'events':['confirmed','reminder'],'hours':6,'templates':templates}
    assert post(c,path,data)==data
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    booking='/api/booking-alert-policy/'+b['id']
    assert c.get(booking).json()=={'events':['confirmed','reminder'],'hours':6}
    assert post(c,booking,{'events':['cancelled'],'hours':12})=={'events':['cancelled'],'hours':12}
    post(c,path,data|{'hours':48})
    assert c.get(booking).json()=={'events':['cancelled'],'hours':12}
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.get(path).json()['hours']==24
    assert other.get(path).json()['templates']['confirmed']==''
    assert c.post(path,json=data|{'templates':templates|{'confirmed':'{{잘못된변수}}'}}).status_code==422
    assert c.post(path,json=data|{'templates':templates|{'confirmed':'https://example.com'}}).status_code==422

def test_template_rendering_only_known_values():
    assert bn.render_template('{{업체명}} / {{예약번호}}',{'업체명':'테스트','예약번호':'A-001'})=='테스트 / A-001'
    assert bn.render_template('{{업체명}}',{'업체명':'{{예약번호}}','예약번호':'A-001'})=='{{예약번호}}'
