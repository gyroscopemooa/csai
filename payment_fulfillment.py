"""Internal live payment fulfillment; no public callback or PG credentials.

Only trusted server code may bind orders or supply an authenticated PG lookup.
Keep live bindings separate from sandbox orders. The grant callback must write
only to the same database connection (no commits or external side effects).
"""
from payment_verification import (
    ExpectedPayment, ProviderPayment, PaymentMismatch,
    init_receipts, reserve_receipt, verify_payment,
)


def init_live_payments(c):
    init_receipts(c)
    c.execute("""CREATE TABLE IF NOT EXISTS live_payment_order(
        order_id TEXT PRIMARY KEY, provider TEXT NOT NULL,
        merchant TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
        currency TEXT NOT NULL CHECK(currency='KRW'),
        status TEXT NOT NULL CHECK(status IN ('pending','paid','cancelled'))
    )""")


def _require_transaction(c):
    if hasattr(c, 'in_transaction'):
        active = c.in_transaction
    else:
        # The application's PostgreSQL adapter wraps a psycopg connection.
        status = getattr(getattr(getattr(c, 'raw', None), 'info', None),
                         'transaction_status', None)
        active = getattr(status, 'name', None) == 'INTRANS'
    if not active:
        raise RuntimeError('Caller must open a write transaction')


def _values(row, columns):
    return tuple(row[k] for k in columns) if hasattr(row, 'keys') else tuple(row)


def bind_live_order(c, expected):
    """Bind a server-priced order before contacting the payment provider."""
    _require_transaction(c)
    if not isinstance(expected, ExpectedPayment):
        raise PaymentMismatch('Invalid order')
    verify_payment(expected, ProviderPayment(
        expected.provider, expected.merchant, expected.order_id,
        'binding-validation', expected.amount, expected.currency, 'paid'))
    values = (expected.order_id, expected.provider, expected.merchant,
              expected.amount, expected.currency)
    c.execute("""INSERT INTO live_payment_order
        (order_id,provider,merchant,amount,currency,status)
        VALUES(?,?,?,?,?,'pending') ON CONFLICT(order_id) DO NOTHING""", values)
    row = c.execute("""SELECT order_id,provider,merchant,amount,currency,status
        FROM live_payment_order WHERE order_id=?""", (expected.order_id,)).fetchone()
    if _values(row, ('order_id','provider','merchant','amount','currency','status')) != (*values, 'pending'):
        raise PaymentMismatch('Live order already bound or closed')


def fulfill_verified_payment(c, evidence, grant):
    """Grant once after authoritative provider lookup; atomically roll back on error.

    The caller opens a write transaction and commits it only after success.
    A duplicate returns False, a newly fulfilled order returns True.
    """
    _require_transaction(c)
    if not isinstance(evidence, ProviderPayment):
        raise PaymentMismatch('Invalid payment evidence')
    c.execute('SAVEPOINT live_payment_fulfillment')
    try:
        row = c.execute("""SELECT provider,merchant,order_id,amount,currency,status
            FROM live_payment_order WHERE order_id=?""", (evidence.order_id,)).fetchone()
        if row is None:
            raise PaymentMismatch('Live order missing or closed')
        values = _values(row, ('provider','merchant','order_id','amount','currency','status'))
        if values[5] not in ('pending','paid'):
            raise PaymentMismatch('Live order missing or closed')
        expected = ExpectedPayment(*values[:5])
        fresh = reserve_receipt(c, expected, evidence)
        if values[5] == 'paid':
            if fresh:
                raise PaymentMismatch('Paid order missing receipt')
        else:
            if not fresh:
                raise PaymentMismatch('Pending order already has receipt')
            grant(c, expected.order_id)
            changed = c.execute("""UPDATE live_payment_order SET status='paid'
                WHERE order_id=? AND status='pending'""", (expected.order_id,))
            if changed.rowcount != 1:
                raise PaymentMismatch('Live order changed during fulfillment')
    except BaseException:
        c.execute('ROLLBACK TO live_payment_fulfillment')
        c.execute('RELEASE live_payment_fulfillment')
        raise
    c.execute('RELEASE live_payment_fulfillment')
    return fresh
