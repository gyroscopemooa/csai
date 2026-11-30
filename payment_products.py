"""Server-owned product binding for future live checkout.

This module is deliberately not registered as a public route. A trusted
checkout service must resolve and authorize the product against the catalog
before binding it. Fulfillment dispatches only the stored workspace and product,
never callback-supplied quantities or workspace identifiers.
"""
import json
from dataclasses import dataclass
from payment_verification import ExpectedPayment, PaymentMismatch
from payment_fulfillment import bind_live_order, init_live_payments, _require_transaction, _values

KINDS = frozenset(('subscription', 'education', 'message', 'memory_import', 'assistance'))


@dataclass(frozen=True)
class Purchase:
    workspace: str
    kind: str
    items: dict


def init_product_orders(c):
    init_live_payments(c)
    c.execute("""CREATE TABLE IF NOT EXISTS live_product_order(
        order_id TEXT PRIMARY KEY REFERENCES live_payment_order(order_id),
        workspace TEXT NOT NULL, kind TEXT NOT NULL, items TEXT NOT NULL
    )""")


def _snapshot(purchase):
    if not isinstance(purchase, Purchase) or not isinstance(purchase.workspace, str) or not purchase.workspace or len(purchase.workspace)>200:
        raise PaymentMismatch('Invalid workspace')
    if not isinstance(purchase.kind, str) or purchase.kind not in KINDS or not isinstance(purchase.items, dict):
        raise PaymentMismatch('Invalid product')
    if purchase.kind in ('education','message'):
        key = 'sku' if purchase.kind == 'education' else 'name'
        if set(purchase.items) != {key,'quantity'} or not isinstance(purchase.items[key],str) or not purchase.items[key] or type(purchase.items['quantity']) is not int or purchase.items['quantity'] <= 0:
            raise PaymentMismatch('Invalid purchased quantity')
    try:
        encoded = json.dumps(purchase.items, sort_keys=True, separators=(',',':'), ensure_ascii=True, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise PaymentMismatch('Invalid product snapshot') from exc
    if len(encoded)>16384:
        raise PaymentMismatch('Product snapshot too large')
    return purchase.workspace, purchase.kind, encoded


def bind_product_order(c, expected, purchase):
    """Bind a trusted catalog quote and immutable product in one transaction."""
    _require_transaction(c)
    snapshot = _snapshot(purchase)
    c.execute('SAVEPOINT product_order_binding')
    try:
        bind_live_order(c, expected)
        c.execute("""INSERT INTO live_product_order(order_id,workspace,kind,items)
            VALUES(?,?,?,?) ON CONFLICT(order_id) DO NOTHING""",
            (expected.order_id,*snapshot))
        row = c.execute("""SELECT workspace,kind,items FROM live_product_order
            WHERE order_id=?""",(expected.order_id,)).fetchone()
        if row is None or _values(row,('workspace','kind','items')) != snapshot:
            raise PaymentMismatch('Product already bound to another purchase')
    except BaseException:
        c.execute('ROLLBACK TO product_order_binding')
        c.execute('RELEASE product_order_binding')
        raise
    c.execute('RELEASE product_order_binding')


def product_grant(handlers):
    """Return a grant callback for fulfill_verified_payment.

    Handlers must be trusted database-only functions: (c, order_id, purchase).
    Missing handlers fail closed; this never falls back to sandbox fulfillment.
    """
    handlers = dict(handlers)
    def grant(c, order_id):
        _require_transaction(c)
        row = c.execute("""SELECT workspace,kind,items FROM live_product_order
            WHERE order_id=?""",(order_id,)).fetchone()
        if row is None:
            raise PaymentMismatch('Missing live product binding')
        workspace, kind, encoded = _values(row,('workspace','kind','items'))
        purchase = Purchase(workspace,kind,json.loads(encoded))
        if _snapshot(purchase) != (workspace,kind,encoded):
            raise PaymentMismatch('Invalid stored product snapshot')
        handler = handlers.get(kind)
        if not callable(handler):
            raise PaymentMismatch('Product fulfillment not enabled')
        handler(c,order_id,purchase)
    return grant
