import logging
import pytest
from request_privacy import declared_body_error, redact_target, BookingTokenLogFilter


@pytest.mark.parametrize('lengths,status', [
    ([], None), (['0'], None), (['8000000'], None),
    (['8000001'], 413), (['-1'], 400), (['invalid'], 400),
    (['1', '1'], 400), (['1, 1'], 400), ([''], 400),
    (['1' * 21], 400),
])
def test_declared_length(lengths, status):
    result = declared_body_error(lengths)
    assert (result[0] if result else None) == status


@pytest.mark.parametrize('target,expected', [
    ('/api/inbox?q=secret', '/api/inbox'),
    ('/auth/google/callback?code=secret', '/auth/google/callback'),
    ('/booking-email/verify/secret', '/booking-email/verify/[redacted]'),
    ('/booking-email/unsubscribe/secret', '/booking-email/unsubscribe/[redacted]'),
    ('/api/session/secret/messages?x=secret', '/api/session/[redacted]/messages'),
    ('/api/booking/form/secret', '/api/booking/form/[redacted]'),
    ('/api/%73ession/secret/messages', '/api/session/[redacted]/messages'),
    ('/health', '/health'),
])
def test_target(target, expected):
    assert redact_target(target) == expected


def test_log_record_preserves_status():
    r = logging.LogRecord('uvicorn.access',20,'',0,'%s - "%s %s HTTP/%s" %d',
                          ('127.0.0.1','GET','/api/session/secret/messages','1.1',200),None)
    assert BookingTokenLogFilter().filter(r)
    assert 'secret' not in r.getMessage()
    assert r.getMessage().endswith('200')
