import json

import httpx
import pytest

import special_learning_provider as provider
from special_entitlements import Grant
from special_usage import UsageLedger


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    ledger = UsageLedger(tmp_path / 'provider.sqlite3')
    ledger.provision('workspace', 'cycle', 20, 200_000)
    monkeypatch.setattr(provider.ai, 'KEY', 'test-transport-only')
    grant = Grant('workspace', 'special_learning', 1, 3, 'paid', 'test')
    return dict(ledger=ledger, grants=[grant], workspace='workspace', period='cycle',
                job_id='fixture-job', now=2, credit_limit=2, cost_limit=25_000,
                cost_per_credit=15_000, enabled=True)


def test_provider_evaluation_uses_same_key_bounded_calls_and_settles_once(pilot, monkeypatch):
    calls = []

    def post(url, *, headers, json: dict, timeout):
        assert url == 'https://api.openai.com/v1/responses'
        assert headers['Authorization'] == 'Bearer test-transport-only'
        calls.append((json['model'], json['max_output_tokens'], json['reasoning']['effort']))
        assert json['store'] is False
        content = {'reply': '불량인 할인 상품만 교환할 수 있습니다.'} if len(calls) == 1 else {'passed': False}
        return httpx.Response(200, json={
            'status': 'completed',
            'output': [{'content': [{'type': 'output_text', 'text': encode(content)}]}],
            'usage': {'input_tokens': 200, 'output_tokens': 60},
        })

    encode = json.dumps
    monkeypatch.setattr(provider.ai.httpx, 'post', post)
    assert provider.run_provider_evaluation(**pilot) == {
        'status': 'completed', 'charged_credits': 1, 'passed': False
    }
    assert calls == [(provider.MODEL, 256, 'low')] * 2
    assert provider.run_provider_evaluation(**pilot) == {'status': 'already_reserved'}
    snapshot = pilot['ledger'].snapshot('workspace', 'cycle')
    assert (snapshot['remaining_credits'], snapshot['actual_cost']) == (19, 2_000)


def test_disabled_unentitled_and_insufficient_job_budget_never_call_provider(pilot, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail('unexpected provider call')
    monkeypatch.setattr(provider.ai, 'call', unexpected)
    assert provider.run_provider_evaluation(**(pilot | {'enabled':False}))['status'] == 'disabled'
    assert provider.run_provider_evaluation(**(pilot | {'grants':[]}))['status'] == 'forbidden'
    assert provider.run_provider_evaluation(**(pilot | {'cost_limit':50}))['status'] == 'failed'
    assert pilot['ledger'].snapshot('workspace', 'cycle')['remaining_credits'] == 20


def test_missing_provider_usage_leaves_reservation_for_reconciliation(pilot, monkeypatch):
    monkeypatch.setattr(provider.ai, 'call', lambda *args, **kwargs: ({'reply':'sample'}, {}))
    assert provider.run_provider_evaluation(**pilot)['status'] == 'reconciliation_required'
    snapshot = pilot['ledger'].snapshot('workspace', 'cycle')
    assert (snapshot['pending_jobs'], snapshot['charged_credits']) == (1, 0)


def test_provider_failure_logs_stage_without_sensitive_details(pilot, monkeypatch, caplog):
    def post(*args, **kwargs):
        raise httpx.ConnectError('sensitive request details')

    monkeypatch.setattr(provider.ai.httpx, 'post', post)
    assert provider.run_provider_evaluation(**pilot)['status'] == 'reconciliation_required'
    assert 'stage=answer failure=ConnectError' in caplog.text
    assert 'sensitive request details' not in caplog.text


def test_paid_measurement_ledger_blocks_replay_even_when_usage_is_uncertain(tmp_path, monkeypatch):
    from scripts.special_learning_provider_check import inspect, run_once

    path = tmp_path / 'paid-check.sqlite3'
    monkeypatch.setattr(provider.ai, 'KEY', 'fake-transport')
    calls = []

    def call(*args, **kwargs):
        calls.append(1)
        raise httpx.ReadTimeout('provider result unknown')

    monkeypatch.setattr(provider.ai, 'call', call)
    assert inspect(path) == {'status':'not_started'}
    assert run_once(path, 25_000)['status'] == 'reconciliation_required'
    assert inspect(path)['usage']['reserved_cost'] == 25_000
    assert run_once(path, 25_000)['status'] == 'reconciliation_required'
    assert calls == [1]


def test_unresolved_paid_test_reconciles_once_without_customer_charge(tmp_path, monkeypatch):
    from scripts.special_learning_provider_check import JOB, PERIOD, WORKSPACE, inspect, run_once

    path = tmp_path / 'paid-check.sqlite3'
    ledger = UsageLedger(path)
    ledger.provision(WORKSPACE, PERIOD, 1, 25_000)
    assert ledger.reserve(WORKSPACE, PERIOD, JOB, 1, 25_000)
    assert ledger.reconcile_failed(WORKSPACE, PERIOD, JOB, 2300, 'usage-receipt-1')
    assert not ledger.reconcile_failed(WORKSPACE, PERIOD, JOB, 2300, 'usage-receipt-1')
    with pytest.raises(ValueError, match='evidence conflict'):
        ledger.reconcile_failed(WORKSPACE, PERIOD, JOB, 2301, 'usage-receipt-1')
    monkeypatch.setattr(provider.ai, 'call', lambda *a, **kw: pytest.fail('unexpected paid retry'))
    state = run_once(path, 25_000)
    assert state == inspect(path)
    assert state['status'] == 'settled'
    assert (state['usage']['actual_cost'], state['usage']['charged_credits']) == (2300, 0)


def test_provider_http_failure_preserves_receipt_before_settlement(pilot, monkeypatch):
    def post(*args, **kwargs):
        return httpx.Response(429, headers={'x-request-id':'req_pilot_rate_limited'})

    monkeypatch.setattr(provider.ai.httpx, 'post', post)
    assert provider.run_provider_evaluation(**pilot)['status'] == 'reconciliation_required'
    ledger = pilot['ledger']
    assert ledger.provider_receipts('workspace','cycle','fixture-job') == [
        {'stage':'answer','request_id':'req_pilot_rate_limited','http_status':429}
    ]
    assert ledger.provider_receipts('other','cycle','fixture-job') == []
    assert ledger.snapshot('workspace','cycle')['charged_credits'] == 0
