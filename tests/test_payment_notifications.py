from contextlib import contextmanager
from dataclasses import replace
import sqlite3
import pytest
from payment_verification import ExpectedPayment, ProviderPayment, PaymentMismatch
from payment_fulfillment import init_live_payments, bind_live_order
from payment_notifications import PaymentNotice, process_payment_notification, MAX_NOTIFICATION_BYTES

ORDER = ExpectedPayment('pg', 'merchant', 'order-1', 24900)
PAID = ProviderPayment('pg', 'merchant', 'order-1', 'tx-1', 24900, 'KRW', 'paid')


class Adapter:
    provider = 'pg'
    merchant = 'merchant'

    def __init__(self):
        self.calls = []
        self.evidence = PAID
        self.notice = PaymentNotice('tx-1')

    def authenticate_notice(self, body, headers):
        self.calls.append('auth')
        if headers.get('signature') != 'test-valid':
            raise PaymentMismatch('Unauthenticated')
        return self.notice

    def lookup_payment(self, transaction_id):
        self.calls.append('lookup')
        return self.evidence


@pytest.fixture
def env():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    init_live_payments(c)
    c.execute('CREATE TABLE grants(order_id TEXT PRIMARY KEY)')
    c.execute('BEGIN IMMEDIATE')
    bind_live_order(c, ORDER)
    c.commit()
    adapter = Adapter()

    @contextmanager
    def write_db():
        adapter.calls.append('db')
        c.execute('BEGIN IMMEDIATE')
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise

    yield c, adapter, write_db
    c.close()


def grant(c, order_id):
    c.execute('INSERT INTO grants VALUES(?)', (order_id,))


def process(env, body=b'{}', headers=None, callback=grant):
    _, adapter, write_db = env
    return process_payment_notification(adapter, body, {'signature':'test-valid'} if headers is None else headers, write_db, callback)


def assert_empty(c):
    assert c.execute('SELECT count(*) FROM grants').fetchone()[0] == 0
    assert c.execute('SELECT count(*) FROM verified_payment_receipt').fetchone()[0] == 0


def test_duplicate_and_authoritative_lookup(env):
    c, a, _ = env
    assert process(env, b'{"amount":1,"status":"failed"}') == 'fulfilled'
    assert process(env) == 'duplicate'
    assert a.calls == ['auth','lookup','db'] * 2
    assert c.execute('SELECT count(*) FROM grants').fetchone()[0] == 1


def test_invalid_signature_never_queries_provider(env):
    c, a, _ = env
    with pytest.raises(PaymentMismatch):
        process(env, headers={})
    assert a.calls == ['auth']
    assert_empty(c)


@pytest.mark.parametrize('body',[b'', b'x'*(MAX_NOTIFICATION_BYTES+1), '{}'])
def test_invalid_body_never_authenticates(env,body):
    c, a, _ = env
    with pytest.raises(PaymentMismatch):
        process(env,body)
    assert a.calls == []
    assert_empty(c)


@pytest.mark.parametrize('notice',[None, PaymentNotice(''), PaymentNotice('bad id')])
def test_invalid_notice_never_queries_provider(env,notice):
    c,a,_ = env
    a.notice = notice
    with pytest.raises(PaymentMismatch):
        process(env)
    assert a.calls == ['auth']
    assert_empty(c)


@pytest.mark.parametrize('change',[{'provider':'other'},{'merchant':'other'},{'transaction_id':'other'}])
def test_lookup_identity_rejected_before_db(env,change):
    c,a,_ = env
    a.evidence = replace(PAID,**change)
    with pytest.raises(PaymentMismatch):
        process(env)
    assert a.calls == ['auth','lookup']
    assert_empty(c)


@pytest.mark.parametrize('change',[{'amount':1},{'status':'pending'},{'order_id':'unknown'}])
def test_lookup_order_validation(env,change):
    c,a,_ = env
    a.evidence = replace(PAID,**change)
    with pytest.raises(PaymentMismatch):
        process(env)
    assert_empty(c)


def test_failed_grant_retriable(env):
    c,a,_ = env
    def broken(c,order_id):
        grant(c,order_id)
        raise RuntimeError('grant failed')
    with pytest.raises(RuntimeError):
        process(env,callback=broken)
    assert_empty(c)
    assert process(env) == 'fulfilled'


def test_unconfigured_provider(env):
    c,a,write_db = env
    with pytest.raises(PaymentMismatch):
        process_payment_notification(None,b'{}',{},write_db,grant)
    assert a.calls == []
    assert_empty(c)
