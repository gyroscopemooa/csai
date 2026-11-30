"""Internal payment verification contract, not a PG integration or public API.

Only a future server-side provider adapter may construct verified evidence after
an authenticated provider lookup. A callback or browser response is not proof.
"""
from dataclasses import dataclass
import re


class PaymentMismatch(ValueError):
    pass


@dataclass(frozen=True)
class ExpectedPayment:
    provider: str
    merchant: str
    order_id: str
    amount: int
    currency: str = 'KRW'


@dataclass(frozen=True)
class ProviderPayment:
    provider: str
    merchant: str
    order_id: str
    transaction_id: str
    amount: int
    currency: str
    status: str


def verify_payment(expected: ExpectedPayment, evidence: ProviderPayment):
    """Check normalized authoritative provider evidence against server order."""
    if not isinstance(expected, ExpectedPayment) or not isinstance(evidence, ProviderPayment):
        raise PaymentMismatch('Invalid payment evidence')
    for name in ('provider', 'merchant', 'order_id', 'currency'):
        value = getattr(expected, name)
        if not isinstance(value, str) or not value or getattr(evidence, name) != value:
            raise PaymentMismatch('Payment identity mismatch: ' + name)
    if expected.currency != 'KRW':
        raise PaymentMismatch('Unsupported currency')
    if type(expected.amount) is not int or expected.amount <= 0 or type(evidence.amount) is not int or evidence.amount != expected.amount:
        raise PaymentMismatch('Payment amount mismatch')
    if evidence.status != 'paid':
        raise PaymentMismatch('Payment not fully approved')
    if not isinstance(evidence.transaction_id, str) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,200}', evidence.transaction_id):
        raise PaymentMismatch('Invalid provider transaction identifier')
    return evidence


def init_receipts(c):
    c.execute('CREATE TABLE IF NOT EXISTS verified_payment_receipt(provider TEXT NOT NULL,merchant TEXT NOT NULL,transaction_id TEXT NOT NULL,order_id TEXT NOT NULL UNIQUE,amount INTEGER NOT NULL,currency TEXT NOT NULL,PRIMARY KEY(provider,merchant,transaction_id))')


def reserve_receipt(c, expected, evidence):
    """Reserve once inside caller's write transaction; no entitlement is granted.

    Future live fulfillment must reserve and grant in the same transaction.
    Identical duplicate returns False. A mismatched duplicate raises.
    """
    p = verify_payment(expected, evidence)
    inserted = c.execute('INSERT INTO verified_payment_receipt(provider,merchant,transaction_id,order_id,amount,currency) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING', (p.provider,p.merchant,p.transaction_id,p.order_id,p.amount,p.currency))
    if inserted.rowcount == 1:
        return True
    previous = c.execute('SELECT provider,merchant,transaction_id,order_id,amount,currency FROM verified_payment_receipt WHERE order_id=?', (p.order_id,)).fetchone()
    values = (p.provider,p.merchant,p.transaction_id,p.order_id,p.amount,p.currency)
    if previous is not None:
        existing = tuple(previous[k] for k in ('provider','merchant','transaction_id','order_id','amount','currency')) if hasattr(previous,'keys') else tuple(previous)
        if existing == values:
            return False
    raise PaymentMismatch('Payment receipt already bound to a different order or transaction')
