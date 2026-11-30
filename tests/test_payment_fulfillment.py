import sqlite3
from dataclasses import replace
import pytest

from payment_verification import ExpectedPayment, ProviderPayment, PaymentMismatch
from payment_fulfillment import init_live_payments, bind_live_order, fulfill_verified_payment

ORDER = ExpectedPayment('pg', 'merchant', 'order-1', 24900)
PAID = ProviderPayment('pg', 'merchant', 'order-1', 'tx-1', 24900, 'KRW', 'paid')


@pytest.fixture
def db():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    init_live_payments(c)
    c.execute('CREATE TABLE grants(order_id TEXT PRIMARY KEY)')
    c.execute('BEGIN IMMEDIATE')
    bind_live_order(c, ORDER)
    yield c
    c.close()


def grant(c, order_id):
    c.execute('INSERT INTO grants VALUES(?)', (order_id,))


def counts(c):
    return tuple(c.execute('SELECT count(*) FROM '+table).fetchone()[0]
                 for table in ('verified_payment_receipt', 'grants'))


def test_duplicate_is_safe(db):
    assert fulfill_verified_payment(db, PAID, grant) is True
    assert fulfill_verified_payment(db, PAID, grant) is False
    assert counts(db) == (1, 1)
    assert db.execute('SELECT status FROM live_payment_order').fetchone()[0] == 'paid'


@pytest.mark.parametrize('change', [
    {'amount': 1}, {'status': 'pending'}, {'merchant': 'other'},
    {'order_id': 'sandbox-order'}, {'currency': 'USD'},
])
def test_mismatch_never_grants(db, change):
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db, replace(PAID, **change), grant)
    assert counts(db) == (0, 0)


def test_failed_grant_rolls_back_even_if_caller_catches(db):
    def broken(c, order_id):
        grant(c, order_id)
        raise RuntimeError('grant failed')
    with pytest.raises(RuntimeError):
        fulfill_verified_payment(db, PAID, broken)
    assert counts(db) == (0, 0)
    assert db.execute('SELECT status FROM live_payment_order').fetchone()[0] == 'pending'
    assert fulfill_verified_payment(db, PAID, grant)


def test_transaction_required(db):
    db.commit()
    with pytest.raises(RuntimeError):
        fulfill_verified_payment(db, PAID, grant)


def test_cross_order_transaction_reuse(db):
    bind_live_order(db, replace(ORDER, order_id='order-2'))
    assert fulfill_verified_payment(db, PAID, grant)
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db, replace(PAID, order_id='order-2'), grant)
    assert counts(db) == (1, 1)


def test_closed_order_cannot_be_reopened(db):
    db.execute("UPDATE live_payment_order SET status='cancelled'")
    with pytest.raises(PaymentMismatch):
        bind_live_order(db, ORDER)
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db, PAID, grant)
    assert counts(db) == (0, 0)


def test_wrong_transaction_on_paid_order(db):
    assert fulfill_verified_payment(db, PAID, grant)
    with pytest.raises(PaymentMismatch):
        fulfill_verified_payment(db, replace(PAID, transaction_id='tx-2'), grant)
    assert counts(db) == (1, 1)
