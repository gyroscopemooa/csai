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


def workspace_id(c, conn):
    return store.one(conn,'SELECT ws FROM session WHERE token=?',
                     (c.cookies.get('csai_session'),))['ws']


def test_expiration_preserves_stored_settings_and_order():
    c=owner()
    current=order(c,'expire-preserve')
    assert approve(c,current['id']).status_code==200
    with store.db(True) as conn:
        ws=workspace_id(c,conn)
        conn.execute('UPDATE workspace SET enabled=1 WHERE id=?',(ws,))
        before=store.one(conn,'SELECT plan,settings,enabled,credits FROM workspace WHERE id=?',(ws,))
        conn.execute('UPDATE subscription SET period_end=? WHERE ws=?',(store.now(),ws))
        w=store.getw(conn,ws)
        assert w['plan']=='free' and w['enabled']==0 and not w['subscription_active']
        assert store.usage_period(w)==store.month()
        assert store.one(conn,'SELECT plan,settings,enabled,credits FROM workspace WHERE id=?',(ws,))==before
        assert store.one(conn,'SELECT status FROM checkout_order WHERE id=?',(current['id'],))['status']=='paid'


def test_future_period_and_unapproved_order_fail_closed():
    c=owner()
    current=order(c,'future-subscription')
    assert approve(c,current['id']).status_code==200
    with store.db(True) as conn:
        ws=workspace_id(c,conn)
        t=store.now()
        conn.execute('UPDATE subscription SET period_start=?,period_end=? WHERE ws=?',(t+3600,t+7200,ws))
        assert not store.getw(conn,ws)['subscription_active']
        conn.execute('UPDATE subscription SET period_start=? WHERE ws=?',(t-3600,ws))
        assert store.getw(conn,ws)['subscription_active']
        conn.execute("UPDATE checkout_order SET status='refunded' WHERE id=?",(current['id'],))
        w=store.getw(conn,ws)
        assert w['plan']=='free' and not w['subscription_active']
        assert store.usage_period(w)==store.month()


def test_foreign_order_cannot_enable_subscription():
    a,b=owner(),owner()
    current=order(a,'owner-subscription')
    other=order(b,'foreign-subscription')
    assert approve(a,current['id']).status_code==200
    assert approve(b,other['id']).status_code==200
    with store.db(True) as conn:
        ws=workspace_id(a,conn)
        conn.execute('UPDATE subscription SET order_id=? WHERE ws=?',(other['id'],ws))
        w=store.getw(conn,ws)
        assert not w['subscription_active'] and w['plan']=='free'



def test_failed_renewal_keeps_current_subscription():
    c=owner()
    current=order(c,'renewal-current')
    assert approve(c,current['id']).status_code==200
    before=c.get('/api/billing/history').json()['subscription']
    renewal=order(c,'renewal-failed','mini')
    failed=c.post('/api/billing/orders/'+renewal['id']+'/sandbox-fail',json={})
    assert failed.status_code==200 and failed.json()['status']=='failed'
    assert approve(c,renewal['id']).status_code==409
    assert c.get('/api/billing/history').json()['subscription']==before


def test_expired_refund_never_extends_period():
    c=owner()
    current=order(c,'expired-refund')
    assert approve(c,current['id']).status_code==200
    with store.db(True) as conn:
        ws=workspace_id(c,conn)
        end=store.now()-60
        conn.execute('UPDATE subscription SET period_end=? WHERE ws=?',(end,ws))
    path='/api/billing/orders/'+current['id']+'/sandbox-refund'
    for _ in range(2):
        response=c.post(path,json={'confirmed':True})
        assert response.status_code==200 and response.json()['status']=='refunded'
    assert c.get('/api/billing/history').json()['subscription']['period_end']==end


def test_unapproved_subscription_cannot_cancel_or_access_assistance():
    c=owner()
    current=order(c,'unapproved-subscription')
    assert approve(c,current['id']).status_code==200
    with store.db(True) as conn:
        conn.execute("UPDATE checkout_order SET status='refunded' WHERE id=?",(current['id'],))
    assert c.post('/api/billing/subscription/cancel',json={}).status_code==409
    assert c.get('/api/billing/assistance').json()['active'] is False
