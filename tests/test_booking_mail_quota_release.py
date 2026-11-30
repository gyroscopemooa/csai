"""No network: quota release and conservative provider outcome classification."""
from test_app import owner,post
from store import db,one,getw
import notifications as n
import booking_notifications as b
import httpx

def test_email_release_once_and_preserve_duplicate_guard():
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':['email']})
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        w=getw(conn,ws)
        initial=n.email_quota(conn,w)
        assert n.claim_email(conn,w,'release-test')
        assert n.email_quota(conn,w)['used']==initial['used']+1
        assert n.release_email(conn,ws,'release-test')
        assert not n.release_email(conn,ws,'release-test')
        assert not n.claim_email(conn,w,'release-test')
        assert n.email_quota(conn,w)==initial

def test_extra_email_release_once(monkeypatch):
    c=owner()
    post(c,'/api/demo/billing',{'plan':'lite','addons':['email']})
    monkeypatch.setattr(n,'MONTHLY_EMAIL_LIMIT',0)
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        w=getw(conn,ws)
        conn.execute("INSERT INTO message_balance VALUES(?,?,2) ON CONFLICT(ws,kind) DO UPDATE SET n=2",(ws,'이메일'))
        assert n.claim_email(conn,w,'extra-test')
        assert n.email_quota(conn,w)['extra']==1
        assert n.release_email(conn,ws,'extra-test')
        assert not n.release_email(conn,ws,'extra-test')
        assert n.email_quota(conn,w)['extra']==2

def test_provider_outcome_classification():
    assert b.response_state(httpx.Response(200,json={'id':'test'}))=='accepted'
    assert b.response_state(httpx.Response(422,json={'name':'validation_error'}))=='rejected'
    assert b.response_state(httpx.Response(429,json={'name':'rate_limit_exceeded'}))=='rejected'
    assert b.response_state(httpx.Response(409,json={'name':'concurrent_idempotent_requests'}))=='uncertain'
    assert b.response_state(httpx.Response(500,json={'name':'api_error'}))=='uncertain'
    assert b.response_state(httpx.Response(403,text='unknown'))=='uncertain'
