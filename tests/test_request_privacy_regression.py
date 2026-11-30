"""Regression checks for sensitive request data and error responses."""
import logging
import pytest
from test_app import owner, TestClient, app
import ai
from booking_notifications import BookingTokenLogFilter


@pytest.mark.parametrize('path', [
    '/booking-email/verify/private-token?email=private-email',
    '/booking-email/unsubscribe/private-token',
    '/api/session/private-token/messages?search=private-query',
    '/api/booking/form/private-token',
    '/auth/google/callback?code=private-code&state=private-state',
    '/api/inbox?q=private-query',
])
def test_access_log_redaction(path):
    r=logging.LogRecord('uvicorn.access',20,'',0,
        '%s - "%s %s HTTP/%s" %d',
        ('127.0.0.1','GET',path,'1.1',200),None)
    assert BookingTokenLogFilter().filter(r)
    assert 'private-' not in r.getMessage()
    assert 'HTTP/1.1' in r.getMessage()


def test_file_extraction_error_does_not_disclose_content(monkeypatch):
    c=owner()
    def broken(*args):
        raise ValueError('private customer content and secret path')
    monkeypatch.setattr(ai,'extract',broken)
    response=c.post('/api/files',json={'name':'test.txt','data':'YWJj'})
    assert response.status_code==422
    assert 'private customer' not in response.text
    assert 'secret path' not in response.text


@pytest.mark.parametrize('length',['-1','invalid','9000000'])
def test_invalid_content_length_rejected(length):
    c=TestClient(app)
    response=c.post('/api/chat',headers={'content-length':length},content=b'{}')
    assert response.status_code==(413 if length=='9000000' else 400)
