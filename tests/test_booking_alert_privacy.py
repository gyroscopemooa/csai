"""Privacy checks for reservation email links and retention audit."""
import logging
from test_app import owner,post,public,draft,confirm,setup_booking
from store import db,one
import booking_notifications as bn

def test_bearer_links_are_redacted_from_access_log():
    target='/booking-email/verify/secret-test-token?x=secret'
    r=logging.LogRecord('uvicorn.access',20,'',0,'%s - "%s %s HTTP/%s" %d',('127.0.0.1','GET',target,'1.1',200),None)
    assert bn.BookingTokenLogFilter().filter(r)
    assert 'secret' not in r.getMessage()
    assert '[redacted]' in r.getMessage()

def test_token_page_headers():
    r=bn.token_page('verify')
    assert r.headers['cache-control']=='no-store'
    assert r.headers['referrer-policy']=='no-referrer'
    assert "frame-ancestors 'none'" in r.headers['content-security-policy']

def test_optout_skips_queued_email_without_removing_records():
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    post(u,'/api/customer/bookings/'+b['id']+'/email',{'token':t,'confirmation':b['token'],'email':'privacy-test@example.com','consent':True})
    with db() as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        m=bn.contact(conn,ws,'',b['id'])
    assert u.post('/booking-email/unsubscribe/'+m['unsubscribe_token']).status_code==200
    info=c.get('/api/booking-notifications/'+b['id']).json()
    assert not info['active']
    assert info['deliveries'][0]['state']=='skipped'
    assert bn.tick(ws)==0
    audit=c.get('/api/booking-alert-retention').json()
    assert audit['automatic_deletion'] is False and audit['email_inactive']==1
    assert 'privacy-test' not in str(audit)
    other=owner();post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    assert other.get('/api/booking-alert-retention').json()['email_contacts']==0


def test_retention_review_protects_unresolved_and_recent_attempts():
    from store import now,uid
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':['email']})
    other=owner()
    post(other,'/api/demo/billing',{'plan':'lite','addons':['email']})
    t=now()
    old=t-100*86400
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        foreign=one(conn,'SELECT ws FROM session WHERE token=?',(other.cookies.get('csai_session'),))['ws']
        def add(workspace,state,retry,created=old):
            i=uid()
            conn.execute('INSERT INTO booking_mail_outbox(id,ws,agent,booking,generation,kind,event_key,status_snapshot,start_snapshot,state,created,retry_after) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                         (i,workspace,'','audit-booking','audit-generation','confirmed',i,'confirmed','',state,created,retry))
        for state in ('accepted','simulated','skipped'):
            add(ws,state,old)
        for state in ('queued','sending','uncertain','failed','rejected','unknown'):
            add(ws,state,old)
        add(ws,'accepted',t)
        add(ws,'accepted',t,t)
        add(foreign,'accepted',old)
    audit=c.get('/api/booking-alert-retention').json()
    assert audit['automatic_deletion'] is False
    assert audit['email_old_records']==10
    assert audit['email_old_terminal_review']==3
    assert audit['email_old_protected']==7
    assert other.get('/api/booking-alert-retention').json()['email_old_terminal_review']==1
    with db() as conn:
        assert one(conn,'SELECT count(*) AS n FROM booking_mail_outbox WHERE ws=?',(ws,))['n']==11


def test_expired_booking_email_cannot_be_verified(monkeypatch):
    from store import now
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    post(u,'/api/customer/bookings/'+b['id']+'/email',{'token':t,'confirmation':b['token'],'email':'expired-privacy@example.com','consent':True})
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        m=bn.contact(conn,ws,'',b['id'])
        conn.execute('UPDATE booking_mail_contact SET expires=? WHERE ws=? AND agent=? AND booking=?',(now(),ws,'',b['id']))
        conn.execute("UPDATE booking_mail_outbox SET state='simulated' WHERE ws=? AND booking=? AND kind='verify'",(ws,b['id']))
    assert u.post('/booking-email/verify/'+m['verify_token']).status_code==200
    assert c.post('/api/booking-notifications-demo/'+b['id']+'/verify',json={}).status_code==409
    assert c.get('/api/booking-notifications/'+b['id']).json()['verified'] is False
    assert c.get('/api/booking-alert-retention').json()['email_expired_unverified']==1


def test_replacing_email_preserves_history_and_skips_old_queue():
    from store import now
    c=setup_booking(auto=False)
    post(c,'/api/demo/billing',{'plan':'lite','addons':['auto_booking','email']})
    u,t=public(c);b=draft(u,t);assert confirm(u,t,b).status_code==200
    path='/api/customer/bookings/'+b['id']+'/email'
    body={'token':t,'confirmation':b['token'],'email':'old-privacy@example.com','consent':True}
    post(u,path,body)
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        old=bn.contact(conn,ws,'',b['id'])
        conn.execute('UPDATE booking_mail_contact SET updated=? WHERE ws=? AND agent=? AND booking=?',(now()-61,ws,'',b['id']))
    post(u,path,dict(body,email='new-privacy@example.com'))
    assert u.post('/booking-email/verify/'+old['verify_token']).status_code==200
    assert u.post('/booking-email/unsubscribe/'+old['unsubscribe_token']).status_code==200
    with db() as conn:
        new=bn.contact(conn,ws,'',b['id'])
        assert new['active'] and not new['verified'] and new['generation']!=old['generation']
        assert one(conn,'SELECT state FROM booking_mail_outbox WHERE ws=? AND booking=? AND generation=?',(ws,b['id'],old['generation']))['state']=='skipped'
        assert one(conn,'SELECT state FROM booking_mail_outbox WHERE ws=? AND booking=? AND generation=?',(ws,b['id'],new['generation']))['state']=='queued'
