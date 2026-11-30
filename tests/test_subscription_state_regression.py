"""Subscription state regression checks on the isolated demo database."""
from test_app import owner, post
import store


def order(c, client, plan='lite'):
    return post(c,'/api/billing/orders',{'kind':'subscription','plan':plan,'client':client})


def approve(c, order_id):
    return c.post('/api/billing/orders/'+order_id+'/sandbox-confirm',json={})


def test_late_older_approval_does_not_replace_newer_subscription():
    c=owner()
    older=order(c,'older-subscription','lite')
    newer=order(c,'newer-subscription','mini')
    assert approve(c,newer['id']).status_code==200
    assert approve(c,older['id']).status_code==409
    history=c.get('/api/billing/history').json()
    assert history['subscription']['order_id']==newer['id']
    assert next(x for x in history['orders'] if x['id']==older['id'])['status']=='pending'


def test_newer_approval_and_paid_replay_preserve_current_subscription():
    c=owner()
    older=order(c,'first-subscription','lite')
    assert approve(c,older['id']).status_code==200
    newer=order(c,'next-subscription','mini')
    assert approve(c,newer['id']).status_code==200
    assert approve(c,older['id']).status_code==200
    assert c.get('/api/billing/history').json()['subscription']['order_id']==newer['id']


def test_cancellation_respects_sandbox_access(monkeypatch):
    c=owner()
    current=order(c,'cancel-subscription')
    assert approve(c,current['id']).status_code==200
    monkeypatch.setattr(store,'SHARED_TEST',True)
    assert c.post('/api/billing/subscription/cancel',json={}).status_code==403
    assert c.get('/api/billing/history').json()['subscription']['cancel_at_end']==0


def test_cancel_preserves_access_until_period_end():
    c=owner()
    current=order(c,'period-end-subscription')
    assert approve(c,current['id']).status_code==200
    before=c.get('/api/billing/history').json()['subscription']
    assert c.post('/api/billing/subscription/cancel',json={}).status_code==200
    after=c.get('/api/billing/history').json()['subscription']
    assert after['cancel_at_end']==1
    assert after['period_end']==before['period_end']
    assert after['order_id']==before['order_id']
