"""Queue recovery only classifies ambiguous sends; never calls the provider."""
import sqlite3
from test_app import owner
import booking_notifications as bn

def test_stale_recovery_scoped_and_idempotent(monkeypatch):
    conn=sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE booking_mail_outbox(id TEXT PRIMARY KEY,ws TEXT,state TEXT,retry_after INTEGER)')
    conn.executemany('INSERT INTO booking_mail_outbox VALUES(?,?,?,?)',[
        ('stale','a','sending',100),
        ('fresh','a','sending',3900),
        ('queued','a','queued',100),
        ('other','b','sending',100),
    ])
    monkeypatch.setattr(bn,'now',lambda:4000)
    assert bn.recover_stale(conn,'a')==1
    assert bn.recover_stale(conn,'a')==0
    assert dict(conn.execute('SELECT id,state FROM booking_mail_outbox'))=={
        'stale':'uncertain','fresh':'sending','queued':'queued','other':'sending'}
    conn.close()

def test_free_user_cannot_recover_booking_mail():
    c=owner()
    assert c.get('/api/booking-alert-diagnostics').status_code==403
    assert c.post('/api/booking-alert-recover',json={}).status_code==403
