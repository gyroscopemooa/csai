import hashlib
import hmac
import unittest
from external_booking import alias,alias_token,candidate,valid_signature

class BookingEmailIntakeTests(unittest.TestCase):
    def test_alias_is_exact(self):
        token='a'*32
        base='booking@example.com'
        self.assertEqual(token,alias_token(base,alias(base,token)))
        self.assertEqual('',alias_token(base,alias('other@example.com',token)))
        self.assertEqual('',alias_token(base,alias('booking@example.net',token)))

    def test_signed_body_and_replay_window(self):
        secret='x'*32
        stamp='1000'
        body=b'{"recipient":"test"}'
        sig=hmac.new(secret.encode(),stamp.encode()+b'.'+body,hashlib.sha256).hexdigest()
        self.assertTrue(valid_signature(secret,stamp,body,sig,1000))
        self.assertFalse(valid_signature(secret,stamp,body+b'x',sig,1000))
        self.assertFalse(valid_signature(secret,stamp,body,sig,1301))

    def test_email_claims_are_only_candidates(self):
        raw=('From: test@example.com\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n'
             '예약번호: A123\r\n예약 상태: 확정\r\n결제 상태: 완료\r\n').encode()
        result=candidate(raw)
        self.assertEqual('A123',result['reference'])
        self.assertEqual('완료',result['reported_payment'])
        self.assertNotIn('paid',result)
        self.assertNotIn('confirmed',result)
