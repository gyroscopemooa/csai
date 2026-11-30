"""Regression checks for operator SMS and Alimtalk booking alerts (no network)."""
import sqlite3
from contextlib import contextmanager
from test_app import owner  # Initialize the isolated demo application.
import message_notifications as mn

def test_booking_review_messages_skip_samples_and_read_events(monkeypatch):
    conn=sqlite3.connect(':memory:')
    conn.row_factory=sqlite3.Row
    conn.executescript("""
    CREATE TABLE message_notify_config(ws TEXT,phone TEXT,kind TEXT,enabled INTEGER,verified INTEGER,updated INTEGER);
    CREATE TABLE message_balance(ws TEXT,kind TEXT,n INTEGER,PRIMARY KEY(ws,kind));
    CREATE TABLE event_log(id TEXT,ws TEXT,kind TEXT,seen INTEGER,created INTEGER);
    CREATE TABLE demo_sample_entity(ws TEXT,kind TEXT,id TEXT);
    CREATE TABLE message_notify_delivery(id TEXT,ws TEXT,event TEXT,kind TEXT,status TEXT,provider_id TEXT,created INTEGER,updated INTEGER);
    INSERT INTO message_notify_config VALUES('w','01000000000','SMS',1,1,100);
    INSERT INTO message_balance VALUES('w','SMS',5);
    INSERT INTO event_log VALUES('real','w','external_booking_review',0,101);
    INSERT INTO event_log VALUES('sample','w','external_booking_review',0,102);
    INSERT INTO event_log VALUES('read','w','external_booking_review',1,103);
    INSERT INTO event_log VALUES('other','other','external_booking_review',0,104);
    INSERT INTO demo_sample_entity VALUES('w','event','sample');
    """)
    @contextmanager
    def database(*args):
        yield conn
    monkeypatch.setattr(mn,'db',database)
    monkeypatch.setattr(mn,'getw',lambda c,ws: {'id':ws})
    monkeypatch.setattr(mn,'public_access',lambda w: True)
    monkeypatch.setattr(mn,'entitlements',lambda w: {'external_booking'})
    monkeypatch.setattr(mn,'now',lambda: 200)
    monkeypatch.setattr(mn,'DEMO',True)
    sent=[]
    monkeypatch.setattr(mn,'send',lambda row,conf: (sent.append(row['event']) or 'simulated',''))
    assert mn.dispatch('w')==1
    assert sent==['real']
    assert mn.balance(conn,'w','SMS')==4
    assert mn.dispatch('w')==0
    assert mn.balance(conn,'w','SMS')==4
    conn.close()
