"""SPECIAL Learning paid cycles. Only a trusted, verified payment adapter may write."""
from dataclasses import asdict, dataclass

from special_entitlements import PRICES
from store import db, dump, one, rows

MONTHLY_CREDITS = 20
PACKAGE = 'special_learning'


def init():
    with db(True) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS special_paid_checkout (
            ref TEXT PRIMARY KEY, ws TEXT NOT NULL REFERENCES workspace(id),
            amount INTEGER NOT NULL, UNIQUE(ref,ws)
        );
        CREATE TABLE IF NOT EXISTS special_paid_cycle (
            invoice TEXT PRIMARY KEY, checkout TEXT NOT NULL, ws TEXT NOT NULL,
            starts INTEGER NOT NULL, ends INTEGER NOT NULL, refunded INTEGER NOT NULL,
            FOREIGN KEY(checkout,ws) REFERENCES special_paid_checkout(ref,ws)
        );
        CREATE TABLE IF NOT EXISTS special_paid_event (
            event_id TEXT PRIMARY KEY, payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS special_paid_run (
            ws TEXT NOT NULL REFERENCES workspace(id), job TEXT NOT NULL,
            invoice TEXT NOT NULL REFERENCES special_paid_cycle(invoice),
            reserved INTEGER NOT NULL, charged INTEGER, created INTEGER NOT NULL,
            PRIMARY KEY(ws,job)
        );
        """)


def _identifier(value):
    return isinstance(value, str) and 1 <= len(value) <= 128 and value.isascii() and all(
        char.isalnum() or char in '-_:' for char in value)


@dataclass(frozen=True)
class PaymentEvent:
    event_id: str
    checkout: str
    invoice: str
    action: str
    starts: int
    ends: int
    amount: int
    currency: str


def bind_checkout(ref, workspace):
    if not _identifier(ref) or not _identifier(workspace):
        raise ValueError('invalid checkout binding')
    with db(True) as c:
        current = one(c, 'SELECT ws FROM special_paid_checkout WHERE ref=?', (ref,))
        if current:
            if current['ws'] != workspace:
                raise ValueError('checkout ownership conflict')
            return False
        c.execute('INSERT INTO special_paid_checkout VALUES(?,?,?)', (ref, workspace, PRICES[PACKAGE]))
        return True


def apply_verified_event(event):
    """Accept a full payment or full refund verified outside this module."""
    if (not isinstance(event, PaymentEvent) or
            not all(_identifier(value) for value in (event.event_id, event.checkout, event.invoice)) or
            event.action not in ('paid', 'refunded') or event.currency != 'KRW' or
            type(event.amount) is not int or type(event.starts) is not int or type(event.ends) is not int or
            not 0 < event.starts < event.ends < 2**63 or event.ends - event.starts > 32 * 86400):
        raise ValueError('invalid verified payment event')
    payload = dump(asdict(event))
    with db(True) as c:
        prior = one(c, 'SELECT payload FROM special_paid_event WHERE event_id=?', (event.event_id,))
        if prior:
            if prior['payload'] != payload:
                raise ValueError('event identity conflict')
            return False
        checkout = one(c, 'SELECT ws, amount FROM special_paid_checkout WHERE ref=?', (event.checkout,))
        if not checkout or checkout['amount'] != event.amount:
            raise ValueError('order binding or amount mismatch')
        ws = checkout['ws']
        cycle = one(c, 'SELECT * FROM special_paid_cycle WHERE invoice=?', (event.invoice,))
        if cycle and (cycle['checkout'], cycle['starts'], cycle['ends']) != (event.checkout, event.starts, event.ends):
            raise ValueError('invoice identity conflict')
        if not cycle:
            overlap = one(c, '''SELECT invoice FROM special_paid_cycle
                WHERE ws=? AND starts<? AND ends>?''', (ws, event.ends, event.starts))
            if overlap:
                raise ValueError('overlapping credit cycle')
            c.execute('INSERT INTO special_paid_cycle VALUES(?,?,?,?,?,?)',
                      (event.invoice, event.checkout, ws, event.starts, event.ends, int(event.action == 'refunded')))
        elif event.action == 'refunded':
            c.execute('UPDATE special_paid_cycle SET refunded=1 WHERE invoice=?', (event.invoice,))
        c.execute('INSERT INTO special_paid_event VALUES(?,?)', (event.event_id, payload))
        return True


def _active(c, workspace, stamp):
    return one(c, '''SELECT invoice, ends FROM special_paid_cycle
        WHERE ws=? AND starts<=? AND ends>? AND refunded=0''', (workspace, stamp, stamp))


def _used(c, workspace, invoice):
    return one(c, '''SELECT COALESCE(SUM(COALESCE(charged,reserved)),0) AS n FROM special_paid_run
        WHERE ws=? AND invoice=?''', (workspace, invoice))['n']


def balance(workspace, stamp):
    with db() as c:
        cycle = _active(c, workspace, stamp)
        if not cycle:
            return {'active': False, 'remaining': 0}
        return {'active': True, 'remaining': MONTHLY_CREDITS - _used(c, workspace, cycle['invoice']),
                'period_end': cycle['ends']}


def customer_usage(workspace, stamp):
    with db() as c:
        cycle = _active(c, workspace, stamp)
        latest = one(c, '''SELECT refunded FROM special_paid_cycle
            WHERE ws=? AND starts<=? ORDER BY starts DESC LIMIT 1''', (workspace, stamp))
        if not latest:
            return None
        history = rows(c, '''SELECT created, charged FROM special_paid_run
            WHERE ws=? AND charged>0 ORDER BY created DESC, job DESC LIMIT 30''', (workspace,))
        return {'status': 'active' if cycle else 'refunded' if latest['refunded'] else 'expired',
                'monthly_credits': MONTHLY_CREDITS, 'sandbox': False, 'history': history,
                'remaining': MONTHLY_CREDITS - _used(c, workspace, cycle['invoice']) if cycle else 0}


def reserve(workspace, job, maximum, stamp):
    if not _identifier(job) or type(maximum) is not int or not 1 <= maximum <= MONTHLY_CREDITS:
        raise ValueError('invalid reservation')
    with db(True) as c:
        prior = one(c, 'SELECT reserved FROM special_paid_run WHERE ws=? AND job=?', (workspace, job))
        if prior:
            if prior['reserved'] != maximum:
                raise ValueError('reservation conflict')
            return False
        cycle = _active(c, workspace, stamp)
        if not cycle:
            raise PermissionError('active subscription required')
        if _used(c, workspace, cycle['invoice']) + maximum > MONTHLY_CREDITS:
            raise ValueError('insufficient credits')
        c.execute('INSERT INTO special_paid_run VALUES(?,?,?,?,NULL,?)', (workspace, job, cycle['invoice'], maximum, stamp))
        return True


def settle(workspace, job, charged):
    """Settle the original cycle even if it expired or was refunded during execution."""
    if type(charged) is not int or charged < 0:
        raise ValueError('invalid charge')
    with db(True) as c:
        prior = one(c, 'SELECT reserved, charged FROM special_paid_run WHERE ws=? AND job=?', (workspace, job))
        if not prior or charged > prior['reserved']:
            raise ValueError('invalid settlement')
        if prior['charged'] is not None:
            if prior['charged'] != charged:
                raise ValueError('settlement conflict')
            return False
        c.execute('UPDATE special_paid_run SET charged=? WHERE ws=? AND job=?', (charged, workspace, job))
        return True
