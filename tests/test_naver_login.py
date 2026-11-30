from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

import app as csai


def test_naver_login_uses_one_time_state_and_reuses_workspace(monkeypatch):
    monkeypatch.setenv('NAVER_LOGIN_CLIENT_ID', 'test-client')
    monkeypatch.setenv('NAVER_LOGIN_CLIENT_SECRET', 'test-secret')
    monkeypatch.setattr(csai, 'APP_URL', 'http://127.0.0.1:3000')
    outbound = []

    def exchange(url, *, data, timeout):
        assert url == 'https://nid.naver.com/oauth2.0/token'
        assert data['grant_type'] == 'authorization_code'
        assert data['client_secret'] == 'test-secret'
        outbound.append(data['code'])
        return httpx.Response(200, json={'access_token': 'test-access'})

    def profile(url, *, headers, timeout):
        assert url == 'https://openapi.naver.com/v1/nid/me'
        assert headers['Authorization'] == 'Bearer test-access'
        return httpx.Response(200, json={'resultcode': '00', 'response': {'id': 'naver-regression-account', 'email': 'unused@example.com'}})

    monkeypatch.setattr(csai.httpx, 'post', exchange)
    monkeypatch.setattr(csai.httpx, 'get', profile)
    with TestClient(csai.app) as client:
        assert client.get('/api/config').json()['naver_configured']
        slugs = []
        for code in ('first', 'second'):
            start = client.get('/auth/naver', follow_redirects=False)
            url = urlsplit(start.headers['location'])
            assert url.hostname == 'nid.naver.com'
            query = parse_qs(url.query)
            assert query['redirect_uri'] == [csai.APP_URL + csai.NAVER_LOGIN_CALLBACK]
            assert 'client_secret' not in query
            params = {'state': query['state'][0], 'code': code}
            assert client.get(csai.NAVER_LOGIN_CALLBACK, params=dict(params, state='wrong')).status_code == 403
            assert client.get(csai.NAVER_LOGIN_CALLBACK, params=params, follow_redirects=False).status_code == 303
            account = client.get('/api/me').json()
            assert account['plan'] == 'free' and not account['operator']
            slugs.append(account['slug'])
            client.cookies.set(csai.NAVER_LOGIN_COOKIE, params['state'], path=csai.NAVER_LOGIN_CALLBACK)
            assert client.get(csai.NAVER_LOGIN_CALLBACK, params=params).status_code == 403
            assert client.post('/api/logout').status_code == 204

        assert slugs[0] == slugs[1]
        assert outbound == ['first', 'second']
        monkeypatch.delenv('NAVER_LOGIN_CLIENT_SECRET')
        assert not client.get('/api/config').json()['naver_configured']
        assert client.get('/auth/naver').status_code == 503
