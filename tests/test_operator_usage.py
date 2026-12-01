import json

import httpx
import pytest

from test_app import owner, post
import ai
import store


def operator(monkeypatch):
    client = owner()
    slug = client.get('/api/me').json()['slug']
    with store.db() as c:
        account = store.one(c, 'SELECT owner FROM workspace WHERE slug=?', (slug,))
    monkeypatch.setattr(store, 'OPERATOR_OWNERS', {account['owner']})
    return client


def response(status=200, *, complete=True, model=None):
    return httpx.Response(status, headers={'x-request-id': 'mock-request'}, json={
        'model': model or ai.TRAIN,
        'status': 'completed' if complete else 'incomplete',
        'output': [{'content': [{'type': 'output_text', 'text': json.dumps({'rules': ['rule']})}]}],
        'usage': {'input_tokens': 100, 'input_tokens_details': {'cached_tokens': 20}, 'output_tokens': 10},
    })


def test_partial_training_and_successful_example_are_metered_independently(monkeypatch):
    admin = operator(monkeypatch)
    monkeypatch.setenv('OPERATOR_COST_USD_KRW', '1500')
    customer = owner()
    slug = customer.get('/api/me').json()['slug']
    with store.db(True) as c:
        c.execute('UPDATE workspace SET credits=1000 WHERE slug=?', (slug,))
    monkeypatch.setattr(ai, 'KEY', 'mock-only')
    for name, rate in [('INPUT', '2'), ('OUTPUT', '10'), ('CACHED', '0.10')]:
        monkeypatch.setenv(f'TRAIN_{name}_USD_PER_M', rate)
    calls = iter([response(), response(200, complete=False), response()])
    monkeypatch.setattr(ai.httpx, 'post', lambda *args, **kwargs: next(calls))
    job = post(customer, '/api/training/estimate', {'text': 'guide', 'conversation': 'x' * 13000})
    assert customer.post(f"/api/training/{job['id']}/run", json={}).status_code == 502
    assert customer.get('/api/me').json()['credits'] == 1000
    example = post(customer, '/api/faq', {'q': 'question', 'a': 'answer'})
    assert post(customer, f"/api/training/{example['id']}/run", {})['cost'] == 1
    assert customer.get('/api/operator/costs').status_code == 403
    report = admin.get('/api/operator/costs').json()
    account = next(r for r in report['accounts'] if r['slug'] == slug)
    assert (account['education_jobs'], account['education_credits'], account['calls']) == (1, 1, 3)
    assert account['education_usage_value_krw'] == pytest.approx(12.9)
    assert account['estimated_cost_usd'] == pytest.approx(3 * 0.000262)
    assert account['api_margin_krw'] is None
    sources = {r['source']: r['calls'] for r in report['sources'] if r['slug'] == slug}
    assert sources == {'training_conversation': 2, 'training_example': 1}
    detail = report['training_economics']
    assert detail['credit_unit_krw'] == 12.9
    failed = next(r for r in detail['jobs'] if r['id'] == job['id'])
    success = next(r for r in detail['jobs'] if r['id'] == example['id'])
    assert (failed['cost'], failed['calls'], failed['source']) == (0, 2, 'training_conversation')
    assert failed['api_usd'] == pytest.approx(2 * 0.000262)
    assert failed['api_assessment'] == 'unknown'
    assert (success['cost'], success['calls'], success['source']) == (1, 1, 'training_example')
    assert success['credit_value_krw'] == 12.9 and success['verified_revenue_krw'] is None
    assert success['api_krw'] == pytest.approx(0.39)
    assert success['api_assessment'] == 'within'
    assert success['material_chars'] == len('question => answer')
    assert success['material_images'] == 0
    assert (success['input_tokens'], success['output_tokens']) == (100, 10)
    assert success['api_margin_estimate_krw'] == pytest.approx(12.51)
    assert success['api_margin_estimate_percent'] == pytest.approx(97.0)
    path = '/api/operator/costs/' + slug + '/activity'
    assert customer.get(path).status_code == 403
    detail = admin.get(path)
    assert detail.status_code == 200
    assert {r['id'] for r in detail.json()['training_economics']['jobs']} == {job['id'], example['id']}
    assert len(detail.json()['calls']) == 3




def test_unattributed_unknown_calls_and_sandbox_stay_visible(monkeypatch):
    admin = operator(monkeypatch)
    slug = admin.get('/api/me').json()['slug']
    with store.db(True) as c:
        ws = store.one(c, 'SELECT id FROM workspace WHERE slug=?', (slug,))['id']
        c.execute('INSERT INTO checkout_order VALUES(?,?,?,?,?,?,?,?,?)',
                  (store.uid(), ws, 'education', '{}', 9000, 'paid', store.now(), store.now(), store.uid()))
    monkeypatch.setattr(ai, 'KEY', 'mock-only')
    monkeypatch.setattr(ai.httpx, 'post', lambda *a, **kw: response(model='unknown-billed-model'))
    ai.call('unknown-billed-model', 'guide', {})
    report = admin.get('/api/operator/costs').json()
    account = next(r for r in report['accounts'] if r['slug'] == slug)
    assert account['sandbox_paid_krw'] == 9000
    assert account['verified_revenue_krw'] is None
    assert any(r['source'] == 'unattributed' and r['slug'] is None and r['unknown_calls']
               for r in report['sources'])


def test_recent_chat_tests_keep_demo_and_provider_calls(monkeypatch):
    admin = operator(monkeypatch)
    slug = admin.get('/api/me').json()['slug']
    monkeypatch.setattr(ai, 'KEY', '')
    token = post(admin, '/api/session', {'test': True})['token']
    result = post(admin, '/api/chat', {'token': token, 'message': 'hello', 'clientMessageId': 'demo-test'})
    assert result['demo']
    with store.db(True) as c:
        ws = store.one(c, 'SELECT id FROM workspace WHERE slug=?', (slug,))['id']
        for source, model in [('chat_test', 'billed-test-model'), ('chat_customer', 'customer-model')]:
            c.execute(
                'INSERT INTO llm_call(id,ws,agent,source,model,state,created,estimated_cost_usd) VALUES(?,?,?,?,?,?,?,?)',
                (store.uid(), ws, '', source, model, 'completed', store.now()+1, 0.001),
            )
    report = admin.get('/api/operator/costs').json()
    recent = [r for r in report['recent_chat_tests'] if r['slug'] == slug]
    assert [(r['state'], r['model'], r['estimated_cost_usd']) for r in recent] == [
        ('completed', 'billed-test-model', 0.001),
        ('simulation', None, 0),
    ]
    assert all('result' not in r and 'id' not in r for r in recent)


def test_paid_answer_usage_has_plan_value_without_verified_revenue(monkeypatch):
    admin = operator(monkeypatch)
    customer = owner()
    slug = customer.get('/api/me').json()['slug']
    with store.db(True) as c:
        ws = store.one(c, 'SELECT id FROM workspace WHERE slug=?', (slug,))['id']
        c.execute("UPDATE workspace SET plan='lite' WHERE id=?", (ws,))
        c.execute('INSERT INTO usage VALUES(?,?,?)', (ws, store.month(), 3))
        for kind, cost, created in [
            ('chat', 0.002692, store.now()),
            ('training', 1.0, store.now()),
            ('chat', 2.0, store.now() - 40 * 86400),
        ]:
            c.execute('INSERT INTO model_usage VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (store.uid(), ws, kind, 'test', 'actual', 10, 0, 10, cost, created))
    monkeypatch.setenv('OPERATOR_COST_USD_KRW', '1500')
    report = admin.get('/api/operator/costs').json()
    account = next(r for r in report['accounts'] if r['slug'] == slug)
    assert account['answers_used'] == 3
    assert account['answer_unit_krw'] == 83
    assert account['answer_usage_value_krw'] == 249
    assert account['consultation_comparison']['basis'] == 'period'
    assert account['consultation_comparison']['cost_krw'] == 4.04
    assert account['consultation_comparison']['difference_krw'] == 244.96
    assert account['education_usage_value_krw'] == 0
    assert account['verified_revenue_krw'] is None


def test_consultation_comparison_pairs_only_a_metered_answer(monkeypatch):
    admin = operator(monkeypatch)
    customer = owner()
    slug = customer.get('/api/me').json()['slug']
    with store.db(True) as c:
        ws = store.one(c, 'SELECT id FROM workspace WHERE slug=?', (slug,))['id']
        c.execute("UPDATE workspace SET plan='lite' WHERE id=?", (ws,))
    monkeypatch.setattr(ai, 'KEY', 'mock-only')
    monkeypatch.setenv('OPERATOR_COST_USD_KRW', '1500')
    monkeypatch.setattr(ai.httpx, 'post', lambda *args, **kw: response(model='gpt-6-luna'))

    def answer(*args, **kwargs):
        _, usage = ai.call('gpt-6-luna', 'guide', {})
        return {'reply': 'ok', '_usage': usage}

    monkeypatch.setattr(ai, 'answer', answer)
    token = post(customer, '/api/session', {'test': True})['token']
    post(customer, '/api/chat', {'token': token, 'message': 'hello', 'clientMessageId': 'metered-chat'})
    detail = admin.get('/api/operator/costs/' + slug + '/activity').json()['consultations'][0]
    assert (detail['channel'], detail['question_chars'], detail['reply_chars'], detail['unit_krw']) == ('test', 5, 2, 83)
    assert detail['calls'] == 1
    assert (detail['input_tokens'], detail['cached_input_tokens'], detail['output_tokens']) == (100, 20, 10)
    with store.db(True) as c:
        turn = store.one(c, 'SELECT activity,thread FROM operator_chat_thread WHERE activity=?', (detail['id'],))
        c.execute("INSERT INTO operator_chat_activity SELECT ?,ws,period,channel,question_chars,reply_chars,unit_krw,created FROM operator_chat_activity WHERE id=?", ('same-thread-second-turn',detail['id']))
        c.execute('INSERT INTO operator_chat_thread VALUES(?,?)', ('same-thread-second-turn',turn['thread']))
    activity = admin.get('/api/operator/costs/' + slug + '/activity').json()
    thread = activity['consultation_threads'][0]
    assert (thread['turns'], thread['calls'], thread['unmetered_turns']) == (2, 1, 1)
    assert thread['api_usd'] == detail['api_usd'] == thread['peak_usd']
    endpoint = '/api/operator/costs/' + slug + '/conversations/' + thread['thread']
    assert customer.get(endpoint).status_code == 403
    assert len(admin.get(endpoint).json()['turns']) == 2

    sample = admin.get('/api/operator/costs').json()['consultation_cost_sample']
    assert any(r['channel'] == 'test' and r['unit_krw'] == 83 and r['api_usd'] for r in sample)

    account = next(r for r in admin.get('/api/operator/costs').json()['accounts'] if r['slug'] == slug)
    assert account['consultation_comparison']['count'] == 1
    assert account['consultation_comparison']['value_krw'] == 83
    assert account['consultation_comparison']['difference_krw'] < 83


def test_operator_account_has_reference_value_without_revenue(monkeypatch):
    admin = operator(monkeypatch)
    slug = admin.get('/api/me').json()['slug']
    with store.db(True) as c:
        ws = store.one(c, 'SELECT id FROM workspace WHERE slug=?', (slug,))['id']
        c.execute('INSERT INTO operator_wallet VALUES(?,?,?,?) ON CONFLICT(ws) DO UPDATE SET chat_used=excluded.chat_used',
                  (ws, store.month(), 19, 0))
    account = next(r for r in admin.get('/api/operator/costs').json()['accounts'] if r['slug'] == slug)
    assert account['answer_reference_plan'] == 'LITE'
    assert account['answer_usage_value_krw'] == 1577
    assert account['verified_revenue_krw'] is None



def test_cost_reconciliation_is_operator_only_and_scoped(monkeypatch):
    import openai_costs

    admin = operator(monkeypatch)
    path = '/api/operator/costs/reconciliation'
    assert owner().get(path).status_code == 403
    monkeypatch.delenv('OPENAI_ADMIN_API_KEY', raising=False)
    assert admin.get(path).json() == {'status': 'unconfigured'}
    monkeypatch.setenv('OPENAI_ADMIN_API_KEY', 'fixture-cost-key')
    monkeypatch.setenv('OPENAI_COST_PROJECT_ID', 'proj_csai_fixture')
    current_day = store.now() // 86400 * 86400
    with store.db(True) as c:
        row = store.workspace(c, 'cost-reconcile-fixture')
        c.execute('INSERT INTO llm_call(id,ws,agent,source,model,state,created,estimated_cost_usd) VALUES(?,?,?,?,?,?,?,?)',
                  (store.uid(),row['id'],'','chat_test','fixture','completed',current_day-43200,0.10))

    def fetch(url, *, params, **kwargs):
        assert url == 'https://api.openai.com/v1/organization/costs'
        assert params['project_ids'] == ['proj_csai_fixture']
        assert params['end_time'] == current_day
        return httpx.Response(200, request=httpx.Request('GET', url), json={
            'has_more': False, 'data': [{'start_time': current_day-86400,
                'results': [{'amount': {'currency': 'usd', 'value': 0.25}}]}],
        })

    monkeypatch.setattr(openai_costs.httpx, 'get', fetch)
    report = admin.get(path).json()
    assert report['status'] == 'ok' and len(report['days']) == 7
    assert report['days'][-1]['difference_usd'] == 0.15
    assert report['days'][0]['difference_usd'] is None
