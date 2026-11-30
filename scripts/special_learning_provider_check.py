"""Inspect or explicitly run the single-case SPECIAL Learning provider pilot."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from special_entitlements import Grant
from special_learning_provider import run_provider_evaluation
from special_usage import UsageLedger
from store import DATA, now

WORKSPACE = 'operator-pilot'
PERIOD = 'learning-provider-v1'
JOB = 'curated-exchange-v1'
MAX_BUDGET = 25_000
LEDGER_PATH = DATA / 'special-learning-provider-pilot.sqlite3'


def inspect(path):
    if not path.exists():
        return {'status': 'not_started'}
    ledger = UsageLedger(path)
    try:
        usage = ledger.snapshot(WORKSPACE, PERIOD)
    except ValueError:
        return {'status': 'not_started'}
    status = ('reconciliation_required' if usage['pending_jobs'] else
              'settled' if usage['settled_jobs'] else 'ready')
    return {'status': status, 'usage': usage,
            'provider_receipts': ledger.provider_receipts(WORKSPACE, PERIOD, JOB)}


def run_once(path, budget):
    if type(budget) is not int or not 1 <= budget <= MAX_BUDGET:
        raise ValueError('invalid test budget')
    current = inspect(path)
    if current['status'] != 'not_started':
        return current
    ledger = UsageLedger(path)
    try:
        # Unique durable budget also prevents racing processes from resetting or
        # replenishing the pilot. A provisioned run is never retried automatically.
        ledger.provision(WORKSPACE, PERIOD, 1, budget)
    except sqlite3.IntegrityError:
        return inspect(path)
    stamp = now()
    grant = Grant(WORKSPACE, 'special_learning', stamp, stamp + 1, 'paid', 'isolated-pilot')
    result = run_provider_evaluation(ledger=ledger, grants=[grant], workspace=WORKSPACE,
        period=PERIOD, job_id=JOB, now=stamp, credit_limit=1, cost_limit=budget,
        cost_per_credit=budget, enabled=True)
    return {**inspect(path), 'evaluation': result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status', help='inspect the existing test ledger without calling the provider')
    run = sub.add_parser('run', help='perform a single curated paid test')
    run.add_argument('--budget-microusd', type=int, required=True,
                     metavar=f'1..{MAX_BUDGET}')
    reconcile = sub.add_parser('reconcile', help='record independently verified provider usage')
    reconcile.add_argument('--actual-microusd', type=int, required=True)
    reconcile.add_argument('--evidence-ref', required=True, help='opaque provider receipt or operator audit reference')
    args = parser.parse_args()
    if args.action == 'status':
        result = inspect(LEDGER_PATH)
    elif args.action == 'reconcile':
        if not LEDGER_PATH.exists():
            parser.error('no pilot ledger to reconcile')
        try:
            ledger = UsageLedger(LEDGER_PATH)
            recorded = ledger.reconcile_failed(WORKSPACE, PERIOD, JOB, args.actual_microusd, args.evidence_ref)
        except (ValueError, sqlite3.IntegrityError) as error:
            parser.error(str(error))
        result = {**inspect(LEDGER_PATH), 'reconciliation_recorded': recorded}
    else:
        if not 1 <= args.budget_microusd <= MAX_BUDGET:
            parser.error(f'test budget must be between 1 and {MAX_BUDGET} microdollars')
        import ai
        if not ai.KEY:
            parser.error('CSAI API key not configured')
        result = run_once(LEDGER_PATH, args.budget_microusd)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
