import sqlite3
from dataclasses import replace
import pytest
from payment_verification import ExpectedPayment, ProviderPayment, PaymentMismatch, verify_payment, init_receipts, reserve_receipt

ORDER = ExpectedPayment('test-pg','merchant-a','order-a',24900)
PAYMENT = ProviderPayment('test-pg','merchant-a','order-a','transaction-a',24900,'KRW','paid')

@pytest.mark.parametrize('change',[{'amount':1},{'amount':24900.0},{'currency':'USD'},{'merchant':'merchant-b'},{'order_id':'order-b'},{'provider':'other'},{'status':'pending'},{'status':'refunded'},{'transaction_id':''}])
def test_reject_mismatched_evidence(change):
    with pytest.raises(PaymentMismatch):verify_payment(ORDER,replace(PAYMENT,**change))

def test_duplicate_and_cross_order_binding():
    with sqlite3.connect(':memory:') as c:
        init_receipts(c)
        assert reserve_receipt(c,ORDER,PAYMENT) is True
        assert reserve_receipt(c,ORDER,PAYMENT) is False
        with pytest.raises(PaymentMismatch):reserve_receipt(c,replace(ORDER,order_id='order-b'),replace(PAYMENT,order_id='order-b'))
        with pytest.raises(PaymentMismatch):reserve_receipt(c,ORDER,replace(PAYMENT,transaction_id='transaction-b'))
        assert c.execute('SELECT count(*) FROM verified_payment_receipt').fetchone()[0]==1

def test_rollback_allows_retry():
    with sqlite3.connect(':memory:') as c:
        init_receipts(c)
        c.commit()
        assert reserve_receipt(c,ORDER,PAYMENT)
        c.rollback()
        assert reserve_receipt(c,ORDER,PAYMENT)
