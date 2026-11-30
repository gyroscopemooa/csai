"""Request metadata validation and access-log redaction without app imports."""
import logging
import re
from urllib.parse import unquote

MAX_DECLARED_BODY = 8_000_000
_SECRET_PATH = re.compile(r'(/booking-email/(?:verify|unsubscribe)/|/api/session/|/api/booking/form/)[^/?#\s]+')


def declared_body_error(lengths):
    """Validate declared length; the HTTP server must enforce actual body limits."""
    if not lengths:
        return None
    if len(lengths) != 1 or not re.fullmatch(r'[0-9]{1,20}', lengths[0]):
        return 400, 'Invalid content length'
    if int(lengths[0]) > MAX_DECLARED_BODY:
        return 413, 'Payload too large'
    return None


def redact_target(target):
    path = target.split('?', 1)[0].split('#', 1)[0]
    decoded = unquote(path)
    if _SECRET_PATH.search(decoded):
        return _SECRET_PATH.sub(r'\g<1>[redacted]', decoded).split('?', 1)[0].split('#', 1)[0]
    return path


class BookingTokenLogFilter(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5 and isinstance(record.args[2], str):
            args = list(record.args)
            args[2] = redact_target(args[2])
            record.args = tuple(args)
        return True
