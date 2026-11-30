"""Local Learning checkout and credit settlement in the application database."""
from store import db, one, rows, now, month
from special_local_fixture import execute_fixture

from special_learning_paid import MONTHLY_CREDITS


def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS special_learning_sandbox (
            ws TEXT NOT NULL REFERENCES workspace(id), period TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('active','refunded')),
            PRIMARY KEY(ws,period)
        );
        CREATE TABLE IF NOT EXISTS special_learning_sandbox_order (
            ws TEXT NOT NULL, period TEXT NOT NULL, order_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY(ws,period),
            FOREIGN KEY(ws,period) REFERENCES special_learning_sandbox(ws,period)
        );
        CREATE TABLE IF NOT EXISTS special_learning_sandbox_run (
            ws TEXT NOT NULL, period TEXT NOT NULL, request_id TEXT NOT NULL,
            charged INTEGER NOT NULL CHECK(charged=1), created INTEGER NOT NULL,
            passed INTEGER NOT NULL, total INTEGER NOT NULL,
            PRIMARY KEY(ws,period,request_id),
            FOREIGN KEY(ws,period) REFERENCES special_learning_sandbox(ws,period)
        );
        """)


def _state(c, ws, period):
    order = one(c, "SELECT status FROM special_learning_sandbox WHERE ws=? AND period=?", (ws, period))
    history = rows(c, """SELECT charged, created, passed, total FROM special_learning_sandbox_run
                        WHERE ws=? AND period=? ORDER BY created DESC,request_id DESC""", (ws, period))
    status = order['status'] if order else 'unsubscribed'
    used = sum(entry['charged'] for entry in history)
    return {'status': status, 'monthly_credits': MONTHLY_CREDITS,
            'remaining': MONTHLY_CREDITS - used if status == 'active' else 0,
            'history': history}


def confirm_order(c, ws, order_id):
    period = month()
    if one(c, 'SELECT status FROM special_learning_sandbox WHERE ws=? AND period=?', (ws, period)):
        return False
    c.execute("INSERT INTO special_learning_sandbox VALUES(?,?,'active')", (ws, period))
    c.execute('INSERT INTO special_learning_sandbox_order VALUES(?,?,?)', (ws, period, order_id))
    return True


def current_order(ws):
    with db() as c:
        return one(c, 'SELECT order_id FROM special_learning_sandbox_order WHERE ws=? AND period=?',
                   (ws, month()))


def refund_order(c, ws, order_id):
    c.execute("""UPDATE special_learning_sandbox SET status='refunded' WHERE ws=? AND period=(
                 SELECT period FROM special_learning_sandbox_order WHERE ws=? AND order_id=?)""",
              (ws, ws, order_id))


def update(ws, action=None, request_id=None):
    period = month()
    with db(write=action is not None) as c:
        if action == 'refund':
            c.execute("""UPDATE special_learning_sandbox SET status='refunded'
                         WHERE ws=? AND period=? AND status='active'""", (ws, period))
        elif action == 'evaluate':
            state = _state(c, ws, period)
            if state['status'] != 'active':
                raise PermissionError('sandbox subscription required')
            prior = one(c, """SELECT request_id FROM special_learning_sandbox_run
                              WHERE ws=? AND period=? AND request_id=?""", (ws, period, request_id))
            if prior:
                return state
            if not state['remaining']:
                raise ValueError('sandbox credits exhausted')
            # Only the deterministic fixture runs in this transaction. No network call.
            result = execute_fixture(ws)
            if not result or not result['complete']:
                raise RuntimeError('fixture failed')
            c.execute("""INSERT INTO special_learning_sandbox_run
                         (ws,period,request_id,charged,created,passed,total) VALUES(?,?,?,1,?,?,?)""",
                      (ws, period, request_id, now(), result['passed'], result['total']))
        return _state(c, ws, period)
