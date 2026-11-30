"""Channel draft isolation and export boundaries (no provider traffic)."""
from test_app import owner,post,setup_booking
import booking_notifications as bn

def test_channel_templates_are_independent():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    path='/api/booking-alert-channel-templates'
    defaults=dict(bn.DEFAULT_TEMPLATES)
    sms=defaults|{'confirmed':'{{업체명}} 예약 {{예약번호}}'}
    assert post(c,path,{'channel':'SMS','templates':sms})=={'templates':sms,'live':False}
    assert c.get(path+'?channel=알림톡').json()=={'templates':defaults,'live':False}
    assert c.get(path+'?channel=SMS').json()['templates']==sms
    assert c.post(path,json={'channel':'SMS','templates':defaults|{'received':'{{unknown}}'}}).status_code==422
    assert c.get(path+'?channel=SMS&agent=unowned').status_code==403
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.get(path+'?channel=SMS').json()['templates']==defaults

def test_history_export_respects_workspace_and_filters():
    c=owner();post(c,'/api/demo/billing',{'plan':'lite','addons':['email']})
    r=c.get('/api/booking-alert-history?export=true&days=7&state=attention')
    assert r.status_code==200
    assert r.json()['records']==[]
    assert r.json()['truncated'] is False
    assert c.get('/api/booking-alert-history?export=true&days=1').status_code==422
