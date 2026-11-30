"""Booking alert access regressions, no delivery provider calls."""
from test_app import owner
from store import db,one
import booking_notifications as bn
import branding

def test_free_workspace_has_no_customer_message_preview_access():
    c=owner()
    assert c.get('/api/booking-alert-defaults').status_code==403
    assert c.get('/api/booking-alert-history').status_code==403
    assert c.post('/api/booking-message-preview-dispatch',json={}).status_code==403

def test_brand_booking_lookup_rechecks_capacity(monkeypatch):
    c=owner()
    with db() as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
    fake={'id':ws}
    monkeypatch.setattr(bn,'getw',lambda c,ws:fake)
    monkeypatch.setattr(bn,'entitlements',lambda w:{'extra_agent'})
    monkeypatch.setattr(branding,'brand_quantity',lambda w:1)
    queries=[]
    def lookup(c,q,args=()):
        queries.append(q)
        if 'agent_profile' in q:return {'id':'brand-b','slot':2}
        raise AssertionError('Inactive brand must not reach booking lookup')
    monkeypatch.setattr(bn,'one',lookup)
    assert bn.get_booking(None,ws,'brand-b','booking-b')==(None,None)
    assert len(queries)==1
