from test_app import app, TestClient
import importlib
from special_evaluation_store import EvaluationStore
from special_local_fixture import approved_diagnostics

server = importlib.import_module('app')
PATH = '/api/special/preview'


def local_client(developer=False):
    c = TestClient(app, base_url='http://127.0.0.1:3000')
    assert c.get('/auth/demo').status_code == 200
    if developer:
        r = c.post('/api/demo/view', json={'mode': 'developer'})
        assert r.status_code == 200, r.text
    return c


def test_special_access_and_no_charge(tmp_path, monkeypatch):
    store = EvaluationStore(str(tmp_path / 'fixture.db'))
    monkeypatch.setattr(server, 'special_fixture_store', lambda: store)
    anon = TestClient(app, base_url='http://127.0.0.1:3000')
    assert anon.get(PATH).status_code == 401
    free = local_client()
    assert free.get(PATH).status_code == 403
    assert free.post(PATH+'/evaluate', json={}).status_code == 403
    c = local_client(True)
    before = c.get('/api/me').json()
    initial = c.get(PATH).json()
    assert initial['available_for_purchase'] is False
    assert initial['packages']['special_all'] == 99000
    assert initial['report']['status'] == 'no_verified_results'
    for _ in range(2):
        assert c.post(PATH+'/evaluate', json={}).status_code == 200
    result = c.get(PATH).json()
    assert result['report_kind'] == 'synthetic_retrieval_checks'
    assert result['report']['latest']['evaluated_cases'] == 4
    assert len(result['report']['trend']) == 1
    after = c.get('/api/me').json()
    for field in ('credits', 'remaining', 'plan', 'addons', 'entitlements', 'published'):
        assert before[field] == after[field]
    assert local_client(True).get(PATH).json()['report']['status'] == 'no_verified_results'


def test_special_remote_and_shared_denied(monkeypatch):
    c = local_client(True)
    remote = TestClient(app, base_url='https://example.invalid')
    remote.cookies.set('csai_session', c.cookies.get('csai_session'))
    assert remote.get(PATH).status_code == 403
    assert remote.post(PATH+'/evaluate', json={}).status_code == 403
    monkeypatch.setattr(server, 'SHARED_TEST', True)
    assert c.get(PATH).status_code == 403


def test_diagnostics_aggregate_only():
    data = {'faq': [{'q': '배송 기간', 'a': '2일'}, {'q': '배송기간?', 'a': '3일'}, {'q': '배송 기간', 'a': '2일'}]}
    assert approved_diagnostics(data) == {'status': 'measured', 'total': 3, 'distinct_questions': 1,
        'duplicate_count': 1, 'invalid_count': 0, 'review_group_count': 1}
    assert approved_diagnostics({'faq': 'bad'}) == {'status': 'unavailable'}


def test_learning_sandbox_settles_once_and_refund_revokes():
    path = '/api/special/learning/sandbox'
    client = local_client(True)
    before = client.get('/api/me').json()
    assert local_client().get(path).status_code == 403
    assert client.post(path, json={'action':'evaluate','request_id':'pre-subscription'}).status_code == 403
    subscribed = client.post(path, json={'action':'subscribe'}).json()
    assert subscribed['remaining'] == 20
    for i in range(20):
        response = client.post(path, json={'action':'evaluate','request_id':f'evaluation-{i:05}'})
        assert response.status_code == 200, response.text
        assert response.json()['remaining'] == 19 - i
    replay = client.post(path, json={'action':'evaluate','request_id':'evaluation-00000'}).json()
    assert len(replay['history']) == 20
    assert client.post(path, json={'action':'evaluate','request_id':'evaluation-extra'}).status_code == 409
    assert local_client(True).get(path).json()['status'] == 'unsubscribed'
    refunded = client.post(path, json={'action':'refund'}).json()
    assert (refunded['status'], refunded['remaining']) == ('refunded', 0)
    assert client.post(path, json={'action':'subscribe'}).json() == refunded
    assert client.post(path, json={'action':'evaluate','request_id':'evaluation-extra'}).status_code == 403
    after = client.get('/api/me').json()
    for field in ('credits', 'remaining', 'plan', 'addons'):
        assert before[field] == after[field]


def test_learning_billing_confirm_and_refund_control_entitlement():
    client = local_client(True)
    other = local_client(True)
    path = '/api/special/learning/sandbox'
    order = client.post('/api/billing/orders', json={'kind':'special_learning','client':'learning-billing'}).json()
    assert (order['status'], order['amount']) == ('pending', 39900)
    assert client.get(path).json()['remaining'] == 0
    order_url = '/api/billing/orders/' + order['id']
    assert other.post(order_url + '/sandbox-confirm', json={}).status_code == 404
    for _ in range(2):
        assert client.post(order_url + '/sandbox-confirm', json={}).json()['status'] == 'paid'
    assert client.get(path).json()['remaining'] == 20
    eval_result = client.post(path, json={'action':'evaluate','request_id':'billing-linked-run'}).json()
    assert eval_result['remaining'] == 19
    for _ in range(2):
        assert client.post(order_url + '/sandbox-refund', json={'confirmed':True}).json()['status'] == 'refunded'
    assert client.get(path).json()['status'] == 'refunded'
    assert other.get(path).json()['status'] == 'unsubscribed'


def test_customer_credit_usage_shows_only_own_history():
    path = '/api/credits/usage'
    client = local_client(True)
    other = local_client(True)
    assert TestClient(app).get(path).status_code == 401
    assert local_client().get(path).json()['special'] is None
    catalog = client.get('/api/config').json()['catalog']['education']
    pack = next(item for item in catalog if item['price'] > 0)
    order = client.post('/api/billing/orders', json={'kind':'education','sku':pack['id'],'client':'usage-education'})
    assert order.status_code == 200, order.text
    assert client.post('/api/billing/orders/'+order.json()['id']+'/sandbox-confirm', json={}).status_code == 200
    sandbox = '/api/special/learning/sandbox'
    assert client.post(sandbox, json={'action':'subscribe'}).status_code == 200
    assert client.post(sandbox, json={'action':'evaluate','request_id':'credit-screen-01'}).status_code == 200
    own = client.get(path).json()
    assert own['education_history'][0]['delta'] > 0
    assert own['special']['remaining'] == 19
    assert own['special']['history'][0]['charged'] == 1
    isolated = other.get(path).json()
    assert not isolated['education_history']
    assert not isolated['special']['history']
