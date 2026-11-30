"""Provider-neutral payment notification processing, disabled until an adapter exists.

An authenticated notification is only a hint to look up a transaction. Never
use notification amounts/status directly to grant a purchase. The adapter is
server-owned, selected by configured route, not by customer-supplied fields.
"""
from dataclasses import dataclass
import re
from payment_verification import ProviderPayment, PaymentMismatch
from payment_fulfillment import fulfill_verified_payment

MAX_NOTIFICATION_BYTES = 64 * 1024
TRANSACTION_ID = re.compile(r'[A-Za-z0-9._:/-]{1,200}')


@dataclass(frozen=True)
class PaymentNotice:
    transaction_id: str


def process_payment_notification(adapter, raw_body, headers, write_db, grant):
    """Authenticate, look up, and fulfill once. No HTTP route is registered.

    Adapter contract: provider/merchant are configured server-side;
    authenticate_notice validates the provider's actual signature or equivalent
    authentication and returns PaymentNotice; lookup_payment performs an
    authenticated server-to-server query returning normalized ProviderPayment.
    Network calls happen before opening the database write transaction.
    Failures propagate so the caller can retry or quarantine; only a committed
    fulfillment or identical duplicate may be acknowledged as successful.
    """
    if adapter is None:
        raise PaymentMismatch('Payment provider not configured')
    if type(raw_body) is not bytes or not 0 < len(raw_body) <= MAX_NOTIFICATION_BYTES:
        raise PaymentMismatch('Invalid notification size')
    notice = adapter.authenticate_notice(raw_body, headers)
    if not isinstance(notice, PaymentNotice) or not isinstance(notice.transaction_id, str) or not TRANSACTION_ID.fullmatch(notice.transaction_id):
        raise PaymentMismatch('Invalid authenticated notification')
    evidence = adapter.lookup_payment(notice.transaction_id)
    if not isinstance(evidence, ProviderPayment):
        raise PaymentMismatch('Invalid provider lookup')
    if (evidence.provider != adapter.provider or
            evidence.merchant != adapter.merchant or
            evidence.transaction_id != notice.transaction_id):
        raise PaymentMismatch('Provider lookup identity mismatch')
    with write_db() as c:
        fresh = fulfill_verified_payment(c, evidence, grant)
    return 'fulfilled' if fresh else 'duplicate'
