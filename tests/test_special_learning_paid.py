from test_app import app
import pytest

from store import db, workspace
import special_learning_paid as paid


def test_verified_paid_learning_lifecycle():
    paid.init()
    with db(True) as c:
        ws = workspace(c, 'paid-test-owner')['id']
        other = workspace(c, 'paid-test-other')['id']
    assert paid.bind_checkout('checkout-paid', ws)
    with pytest.raises(ValueError, match='ownership'):
        paid.bind_checkout('checkout-paid', other)
    def event(id, invoice, action, start=100, finish=200):
        return paid.PaymentEvent(id, 'checkout-paid', invoice, action, start, finish, 39900, 'KRW')
    with pytest.raises(PermissionError):
        paid.reserve(ws, 'job', 1, 100)
    initial = event('paid-event', 'invoice-one', 'paid')
    assert paid.apply_verified_event(initial)
    assert not paid.apply_verified_event(initial)
    assert paid.balance(ws, 100)['remaining'] == 20
    assert paid.reserve(ws, 'job', 20, 100)
    assert not paid.reserve(ws, 'job', 20, 101)
    with pytest.raises(ValueError, match='insufficient'):
        paid.reserve(ws, 'another', 1, 101)
    assert paid.settle(ws, 'job', 2)
    assert not paid.settle(ws, 'job', 2)
    assert paid.balance(ws, 101)['remaining'] == 18
    assert not paid.balance(other, 101)['active']
    assert paid.apply_verified_event(event('refund-first', 'invoice-two', 'refunded', 200, 300))
    assert paid.apply_verified_event(event('paid-late', 'invoice-two', 'paid', 200, 300))
    assert not paid.balance(ws, 201)['active']
    assert paid.apply_verified_event(event('renewal', 'invoice-three', 'paid', 300, 400))
    assert paid.apply_verified_event(event('old-refund', 'invoice-one', 'refunded'))
    assert paid.balance(ws, 301)['remaining'] == 20
    assert not paid.reserve(ws, 'job', 20, 301)
    assert paid.apply_verified_event(event('current-refund', 'invoice-three', 'refunded', 300, 400))
    assert not paid.balance(ws, 301)['active']


def test_paid_history_exposes_only_finalized_customer_charges():
    paid.init()
    with db(True) as c:
        ws = workspace(c, 'paid-history-owner')['id']
        other = workspace(c, 'paid-history-other')['id']
    paid.bind_checkout('checkout-history', ws)
    paid.apply_verified_event(paid.PaymentEvent(
        'paid-history', 'checkout-history', 'invoice-history', 'paid', 100, 200, 39900, 'KRW'))
    assert paid.reserve(ws, 'first-paid-run', 5, 101)
    pending = paid.customer_usage(ws, 101)
    assert pending['remaining'] == 15 and not pending['history']
    paid.settle(ws, 'first-paid-run', 2)
    assert paid.customer_usage(ws, 102)['history'] == [{'created':101,'charged':2}]
    assert paid.customer_usage(other, 102) is None
