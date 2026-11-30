import unittest
from store import ADD, PACK, dump, entitlements

class EmailPlanTests(unittest.TestCase):
    def test_free_push_not_email(self):
        w={'owner':'email-plan-test','plan':'free','addons':dump([])}
        self.assertIn('push',entitlements(w))
        self.assertNotIn('email',entitlements(w))

    def test_email_unified(self):
        for key in ('email','booking_alert','booking_pack'):
            w={'owner':'email-plan-test','plan':'lite','addons':dump([key])}
            self.assertTrue({'email','booking_alert','push'} <= entitlements(w))
        self.assertEqual(4900,ADD['email']['price'])
        self.assertEqual(24900,PACK['booking_pack']['price'])
        self.assertIn('email',PACK['booking_pack']['includes'])

if __name__=='__main__':
    unittest.main()
