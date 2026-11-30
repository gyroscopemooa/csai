"""Regression checks for booking policy and private PostgreSQL compatibility."""
from test_app import setup_booking,public,draft,confirm
from store import db,one
from postgres_store import Connection,SCHEMA
import pytest

def test_main_booking_requires_current_automation_ack():
    c=setup_booking(auto=True)
    u,t=public(c);b=draft(u,t)
    with db(True) as conn:
        ws=one(conn,'SELECT ws FROM session WHERE token=?',(c.cookies.get('csai_session'),))['ws']
        conn.execute('DELETE FROM automation_ack WHERE ws=?',(ws,))
    r=confirm(u,t,b)
    assert r.status_code==200
    assert r.json()['status']=='pending'

def test_postgres_metadata_queries_are_scoped():
    class Fake:
        def __init__(self):self.calls=[]
        def execute(self,sql,args=()):
            self.calls.append((sql,args))
            return None
    raw=Fake();conn=Connection(raw)
    conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='booking_message_preview'")
    assert raw.calls[-1][1]==(SCHEMA,'booking_message_preview')
    conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",('booking_mail_outbox',))
    assert raw.calls[-1][1]==(SCHEMA,'booking_mail_outbox')
    with pytest.raises(ValueError):
        conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",('workspace',))
    assert len(raw.calls)==2
