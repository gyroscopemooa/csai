"""Customer message preview must remain local and never charge or send."""
from test_app import setup_booking,post,public,draft,confirm,owner
from store import db,one
import booking_message_preview as bm

def test_customer_booking_message_preview(monkeypatch):
    c=setup_booking(auto=False)
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    path='/api/booking-message-preview/'+b['id']
    data={'channel':'SMS','phone':'01000000000','consent':True}
    assert c.post(path,json=data|{'consent':False}).status_code==422
    assert owner().get(path).status_code in (403,404)
    assert post(c,path,data)['verification_required']
    assert post(c,'/api/booking-message-preview-dispatch',{})['processed']==0
    post(c,path+'/verify',{'channel':'SMS'})
    assert post(c,'/api/booking-message-preview-dispatch',{})['processed']==1
    assert post(c,'/api/booking-message-preview-dispatch',{})['processed']==0
    assert not c.get(path).json()['channels']['알림톡']['active']
    post(c,'/api/bookings/'+b['id'],{'action':'approve'})
    assert post(c,'/api/booking-message-preview-dispatch',{})['processed']==1
    post(c,'/api/bookings/'+b['id'],{'action':'cancel'})
    assert post(c,'/api/booking-message-preview-dispatch',{})['processed']==1
    result=c.get(path).json()
    assert result['charges_applied'] is False and result['live'] is False
    assert {x['kind'] for x in result['channels']['SMS']['deliveries']}=={'received','confirmed','cancelled'}
    assert c.delete(path,params={'channel':'SMS'}).status_code==200
    assert not c.get(path).json()['channels']['SMS']['active']
    monkeypatch.setattr(bm,'SHARED_TEST',True)
    assert c.get(path).status_code==403
